import Foundation

/// 담타존 방 하나의 실시간 연결과 화면 상태.
///
/// - 연결은 채팅 화면이 보이는 동안에만 유지한다. 화면이 `start()`/`stop()`을 부른다 (design D1).
/// - 프레임 하나에 `state`를 한 번만 바꾼다 → 프레임당 화면 갱신 한 번 (design D3).
/// - 메모리에 쥐는 글은 최대 50개 (design D5).
@MainActor
final class ChatRoomViewModel: ObservableObject {

    enum Phase: Equatable {
        case connecting
        case live
        case reconnecting
        /// reason: closed | off | full | session
        case closed(reason: String, lost: Bool, message: String)
    }

    struct State: Equatable {
        var phase: Phase = .connecting
        var items: [ChatFlowItem] = []
        var score = ChatScore()
        var count = 0
        var sighs = 0
        /// 이 연결이 쓸 수 있는지 (첫 프레임의 w)
        var canWrite = false
        /// open | readonly
        var roomStatus = "open"
        var quickPhrases: [String] = []
        /// 내 발신자 표식(첫 프레임의 me). 내 글 구분용.
        var mySender = ""
    }

    struct Notice: Equatable {
        let id = UUID()
        let text: String
    }

    @Published private(set) var state = State()
    /// 거절 이유·경고·신고 결과 등 잠깐 보여 줄 안내
    @Published var notice: Notice?
    /// 정지·차단으로 입력이 잠겼을 때의 안내 문구
    @Published private(set) var sendLock: String?

    let target: ChatRoomTarget
    private let team: Team

    private var loopTask: Task<Void, Never>?
    private var socket: URLSessionWebSocketTask?
    private var unlockTask: Task<Void, Never>?
    private var pruneTask: Task<Void, Never>?
    /// 글·카드가 도착한 시각. 머무는 시간이 지나면 지운다.
    private var arrivals: [String: Date] = [:]
    private var mutedSenders: Set<String>

    init(target: ChatRoomTarget, team: Team) {
        self.target = target
        self.team = team
        mutedSenders = Set(ChatPrefs.mutedSenders())
        var initial = State()
        initial.score.home = target.game.homeScore
        initial.score.away = target.game.awayScore
        initial.score.inning = target.game.inning
        initial.score.status = target.game.status
        initial.count = target.room.count
        state = initial
    }

    var isWritable: Bool {
        state.phase == .live && state.canWrite && state.roomStatus == "open" && sendLock == nil
    }

    // MARK: - 연결

    /// 화면이 보이고 앱이 활성일 때 부른다. 닫힌 방은 `force`(다시 시도)일 때만 다시 붙는다.
    func start(force: Bool = false) {
        guard loopTask == nil else { return }
        if case .closed = state.phase {
            guard force else { return }
            state.phase = .connecting
        }
        loopTask = Task { [weak self] in
            await self?.run()
        }
        pruneTask = Task { [weak self] in
            while !Task.isCancelled {
                try? await Task.sleep(nanoseconds: 3_000_000_000)
                if Task.isCancelled { break }
                self?.pruneExpired()
            }
        }
    }

    /// 화면이 사라지거나 앱이 비활성이 되면 즉시 끊는다.
    func stop() {
        loopTask?.cancel()
        loopTask = nil
        pruneTask?.cancel()
        pruneTask = nil
        socket?.cancel(with: .goingAway, reason: nil)
        socket = nil
        if state.phase == .live || state.phase == .reconnecting {
            state.phase = .connecting
        }
    }

    /// 머무는 시간이 지난 글을 지운다. 조용한 방에서도 글이 남아 있지 않게 한다.
    @MainActor
    private func pruneExpired() {
        guard !state.items.isEmpty else { return }
        let limit = Date().addingTimeInterval(-ChatConstants.itemLifetime)
        let kept = state.items.filter { (arrivals[$0.id] ?? .distantPast) > limit }
        if kept.count != state.items.count {
            state.items = kept
            let alive = Set(kept.map(\.id))
            arrivals = arrivals.filter { alive.contains($0.key) }
        }
    }

    private enum FrameOutcome {
        case ok
        case ignored
        case terminal
        case session
    }

    private func run() async {
        var attempt = 0
        var sessionRetries = 0
        var forceSession = false

        while !Task.isCancelled {
            let result = await ChatSessionStore.shared.session(team: team, force: forceSession)
            if Task.isCancelled { return }
            forceSession = false

            var ended: FrameOutcome = .ignored
            switch result {
            case .failure(let error):
                if error.code == "closed" {
                    finish(reason: "off", lost: false, message: error.message)
                    return
                }
            case .success(let session):
                guard let url = socketURL(token: session.token) else {
                    finish(reason: "closed", lost: false, message: "")
                    return
                }
                let task = URLSession.shared.webSocketTask(with: url)
                socket = task
                task.resume()
                // 서버는 받은 글자를 연결 유지 신호로만 쓴다 (기존 경기 연결과 같은 15초 간격).
                let ping = Task {
                    while !Task.isCancelled {
                        try? await Task.sleep(nanoseconds: 15_000_000_000)
                        if Task.isCancelled { break }
                        task.send(.string("ping")) { _ in }
                    }
                }
                receiving: while !Task.isCancelled {
                    do {
                        let message = try await task.receive()
                        if Task.isCancelled { break receiving }
                        guard case .string(let text) = message else { continue }
                        switch apply(text) {
                        case .ok:
                            attempt = 0
                            sessionRetries = 0
                        case .ignored:
                            break
                        case .terminal:
                            ended = .terminal
                            break receiving
                        case .session:
                            ended = .session
                            break receiving
                        }
                    } catch {
                        break receiving
                    }
                }
                ping.cancel()
                task.cancel(with: .goingAway, reason: nil)
                if socket === task { socket = nil }
            }

            if Task.isCancelled { return }
            switch ended {
            case .terminal:
                loopTask = nil
                return
            case .session:
                // 입장 토큰이 만료됐다. 다시 받아 붙는다.
                sessionRetries += 1
                if sessionRetries > 2 {
                    finish(reason: "session", lost: false, message: "다시 들어와 주세요")
                    return
                }
                forceSession = true
            case .ok, .ignored:
                break
            }

            if state.phase != .reconnecting { state.phase = .reconnecting }
            let delays = ChatConstants.reconnectDelaysNs
            let delay = delays[min(attempt, delays.count - 1)]
            attempt = min(attempt + 1, delays.count - 1)
            try? await Task.sleep(nanoseconds: delay)
        }
    }

    private func finish(reason: String, lost: Bool, message: String) {
        var next = state
        next.items = []
        next.phase = .closed(reason: reason, lost: lost, message: message)
        state = next
        loopTask = nil
        if reason == "off" {
            ChatAvailability.shared.markOff()
        }
    }

    private func socketURL(token: String) -> URL? {
        var allowed = CharacterSet.alphanumerics
        allowed.insert(charactersIn: "-._~")
        guard let room = target.room.id.addingPercentEncoding(withAllowedCharacters: .urlPathAllowed),
              let encodedToken = token.addingPercentEncoding(withAllowedCharacters: allowed) else {
            return nil
        }
        let base = target.wsBase.trimmingCharacters(in: CharacterSet(charactersIn: "/"))
        var address = "\(base)/\(room)?t=\(encodedToken)"
        if target.claimSeat { address += "&seat=1" }
        return URL(string: address)
    }

    // MARK: - 프레임

    private func apply(_ text: String) -> FrameOutcome {
        guard let data = text.data(using: .utf8),
              let frame = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any],
              let type = frame["t"] as? String else {
            return .ignored
        }

        if type == "x" {
            let reason = ChatJSON.string(frame["r"])
            if reason == "session" { return .session }
            let known = ["closed", "off", "full"].contains(reason) ? reason : "closed"
            finish(reason: known, lost: ChatJSON.bool(frame["lost"]), message: ChatJSON.string(frame["msg"]))
            return .terminal
        }
        guard type == "i" || type == "f" else { return .ignored }

        var next = state
        let hidden = Set((frame["hd"] as? [Any] ?? []).map { ChatJSON.string($0) })
        var incoming: [ChatFlowItem] = []
        for raw in frame["m"] as? [[String: Any]] ?? [] {
            guard let message = ChatMessage(raw),
                  !hidden.contains(message.id),
                  !mutedSenders.contains(message.sender) else { continue }
            incoming.append(.message(message))
        }
        for raw in frame["c"] as? [[String: Any]] ?? [] {
            if let card = ChatCard(raw) { incoming.append(.card(card)) }
        }

        if type == "i" {
            // 다시 붙으면 최근 글만 새로 받는다.
            next.items = incoming
            next.canWrite = ChatJSON.bool(frame["w"])
            next.mySender = ChatJSON.string(frame["me"])
            arrivals.removeAll()
        } else {
            if !hidden.isEmpty {
                next.items.removeAll { hidden.contains($0.id) }
            }
            if !incoming.isEmpty {
                let known = Set(next.items.map(\.id))
                next.items.append(contentsOf: incoming.filter { !known.contains($0.id) })
            }
        }
        let now = Date()
        for item in incoming where arrivals[item.id] == nil { arrivals[item.id] = now }
        if next.items.count > ChatConstants.maxHeldItems {
            next.items.removeFirst(next.items.count - ChatConstants.maxHeldItems)
        }

        if let count = frame["u"] { next.count = ChatJSON.int(count) }
        if let sighs = frame["h"] { next.sighs = ChatJSON.int(sighs) }
        if let score = frame["g"] as? [String: Any], !score.isEmpty { next.score = ChatScore(score) }
        if let status = frame["st"] as? String, !status.isEmpty { next.roomStatus = status }
        if let phrases = frame["qp"] as? [String] { next.quickPhrases = phrases }
        next.phase = .live

        if next != state { state = next }
        return .ok
    }

    // MARK: - 보내기·신고·안 보기

    /// 접수되면 true. 글은 다음 프레임에 실려 돌아온다.
    @discardableResult
    func send(_ raw: String, quick: Bool) async -> Bool {
        let text = raw.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !text.isEmpty, isWritable else { return false }
        guard text.count <= target.maxLength else {
            notice = Notice(text: "\(target.maxLength)자까지 쓸 수 있어요")
            return false
        }

        var error = await sendOnce(text, quick: quick, forceSession: false)
        if error?.code == "session" {
            error = await sendOnce(text, quick: quick, forceSession: true)
        }
        guard let error else { return true }

        switch error.code {
        case "muted":
            lockSending(error.message, seconds: error.retryAfter ?? 180)
        case "banned":
            lockSending(error.message, seconds: nil)
        case "readonly_room":
            if state.canWrite { state.canWrite = false }
            notice = Notice(text: error.message)
        case "readonly":
            if state.roomStatus != "readonly" { state.roomStatus = "readonly" }
            notice = Notice(text: error.message)
        default:
            // link, phone, invite, blocked, selfharm, too_long, empty, slow_down(경고), closed 등 — 서버 문구 그대로
            notice = Notice(text: error.message)
        }
        return false
    }

    private func sendOnce(_ text: String, quick: Bool, forceSession: Bool) async -> ChatAPIError? {
        switch await ChatSessionStore.shared.session(team: team, force: forceSession) {
        case .failure(let error):
            return error
        case .success(let session):
            return await ChatAPI.send(roomId: target.room.id, text: text, quick: quick, token: session.token)
        }
    }

    private func lockSending(_ message: String, seconds: Int?) {
        sendLock = message
        unlockTask?.cancel()
        guard let seconds else { return }
        unlockTask = Task { [weak self] in
            try? await Task.sleep(nanoseconds: UInt64(max(1, seconds)) * 1_000_000_000)
            guard !Task.isCancelled else { return }
            self?.sendLock = nil
        }
    }

    func report(_ message: ChatMessage, reason: ChatReportReason) async {
        var error: ChatAPIError?
        switch await ChatSessionStore.shared.session(team: team) {
        case .failure(let failure):
            error = failure
        case .success(let session):
            error = await ChatAPI.report(roomId: target.room.id, messageId: message.id, reason: reason, token: session.token)
        }
        if let error {
            notice = Notice(text: error.message)
            return
        }
        // 신고한 글은 내 화면에서 바로 치운다.
        state.items.removeAll { $0.id == message.id }
        notice = Notice(text: "신고했어요")
    }

    /// 이 사람 안 보기 — 발신자 표식을 기기 안에만 저장한다.
    func muteSender(of message: ChatMessage) {
        guard !message.sender.isEmpty else { return }
        ChatPrefs.addMutedSender(message.sender)
        mutedSenders.insert(message.sender)
        state.items.removeAll { item in
            if case .message(let other) = item { return other.sender == message.sender }
            return false
        }
        notice = Notice(text: "이 사람 글은 이제 보이지 않아요")
    }

    func reloadMutedSenders() {
        mutedSenders = Set(ChatPrefs.mutedSenders())
    }

}
