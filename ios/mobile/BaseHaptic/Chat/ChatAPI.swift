import Foundation
import Supabase

// 담타존 일반 요청(방 목록·입장·보내기·신고)과 그 결과를 쥐는 객체.
// 실시간 받기는 ChatRoomViewModel 이 채팅 화면이 보이는 동안에만 연다.

struct ChatAPIError: Error, Equatable {
    let code: String
    /// 사용자에게 그대로 보여 줄 문구
    let message: String
    var retryAfter: Int?

    static let network = ChatAPIError(code: "network", message: "연결이 불안정해요. 잠시 뒤에 다시 시도해 주세요")
}

struct ChatSession: Equatable {
    let token: String
    let nickname: String
    let fixed: Bool
    let loggedIn: Bool
    let expiresAt: Date
    /// 응원팀 + 로그인 계정. 둘 중 하나가 바뀌면 다시 받는다.
    let key: String
}

enum ChatAPI {
    private static let timeout: TimeInterval = 8

    private static func request(
        path: String,
        method: String = "GET",
        query: [URLQueryItem] = [],
        body: [String: Any]? = nil,
        headers: [String: String] = [:]
    ) async -> (status: Int, json: [String: Any])? {
        guard var components = URLComponents(string: BackendConfig.baseURL.trimmingCharacters(in: CharacterSet(charactersIn: "/")) + path) else {
            return nil
        }
        if !query.isEmpty { components.queryItems = query }
        guard let url = components.url else { return nil }

        var request = URLRequest(url: url)
        request.httpMethod = method
        request.timeoutInterval = timeout
        request.setValue("application/json", forHTTPHeaderField: "Accept")
        for (name, value) in headers { request.setValue(value, forHTTPHeaderField: name) }
        if let body {
            request.setValue("application/json", forHTTPHeaderField: "Content-Type")
            request.httpBody = try? JSONSerialization.data(withJSONObject: body)
        }

        do {
            let (data, response) = try await URLSession.shared.data(for: request)
            let status = (response as? HTTPURLResponse)?.statusCode ?? 0
            let json = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any] ?? [:]
            return (status, json)
        } catch {
            return nil
        }
    }

    private static func error(status: Int, json: [String: Any]) -> ChatAPIError {
        let code = ChatJSON.string(json["code"])
        let message = ChatJSON.string(json["message"])
        let retryAfter = json["retryAfter"].map { ChatJSON.int($0) }
        return ChatAPIError(
            code: code.isEmpty ? "http_\(status)" : code,
            message: message.isEmpty ? "지금은 처리할 수 없어요. 잠시 뒤에 다시 시도해 주세요" : message,
            retryAfter: retryAfter
        )
    }

    static func teamCode(_ team: Team) -> String {
        team == .none ? "" : team.rawValue
    }

    static func fetchRooms(team: Team) async -> ChatRoomsFetch {
        let code = teamCode(team)
        let query = code.isEmpty ? [] : [URLQueryItem(name: "team", value: code)]
        guard let (status, json) = await request(path: "/chat/rooms", query: query), (200...299).contains(status) else {
            return .failed
        }
        return ChatRoomsResponse.parse(json)
    }

    static func openSession(team: Team, reroll: Bool, accessToken: String?, key: String) async -> Result<ChatSession, ChatAPIError> {
        var body: [String: Any] = ["deviceId": LiveViewSessionManager.installId, "team": teamCode(team)]
        if reroll { body["reroll"] = true }
        var headers: [String: String] = [:]
        if let accessToken { headers["Authorization"] = "Bearer \(accessToken)" }

        guard let (status, json) = await request(path: "/chat/session", method: "POST", body: body, headers: headers) else {
            return .failure(.network)
        }
        let token = ChatJSON.string(json["token"])
        guard (200...299).contains(status), !token.isEmpty else {
            return .failure(error(status: status, json: json))
        }
        let expiresIn = max(60, ChatJSON.int(json["expiresIn"]))
        return .success(
            ChatSession(
                token: token,
                nickname: ChatJSON.string(json["nickname"]),
                fixed: ChatJSON.bool(json["fixed"]),
                loggedIn: ChatJSON.bool(json["loggedIn"]),
                expiresAt: Date().addingTimeInterval(TimeInterval(expiresIn)),
                key: key
            )
        )
    }

    static func registerNickname(_ nickname: String, accessToken: String) async -> Result<String, ChatAPIError> {
        guard let (status, json) = await request(
            path: "/chat/nickname",
            method: "PUT",
            body: ["nickname": nickname],
            headers: ["Authorization": "Bearer \(accessToken)"]
        ) else {
            return .failure(.network)
        }
        guard (200...299).contains(status), ChatJSON.bool(json["ok"]) else {
            if status == 401 || status == 403, ChatJSON.string(json["code"]).isEmpty {
                return .failure(ChatAPIError(code: "login", message: "로그인이 풀렸어요. 다시 로그인해 주세요"))
            }
            return .failure(error(status: status, json: json))
        }
        return .success(ChatJSON.string(json["nickname"]))
    }

    /// 성공이면 nil. 글은 프레임으로 돌아온다.
    static func send(roomId: String, text: String, quick: Bool, token: String) async -> ChatAPIError? {
        guard let path = roomPath(roomId),
              let (status, json) = await request(
                path: path,
                method: "POST",
                body: ["text": text, "quick": quick],
                headers: ["X-Chat-Token": token]
              ) else {
            return .network
        }
        if (200...299).contains(status), ChatJSON.bool(json["ok"]) { return nil }
        return error(status: status, json: json)
    }

    static func report(roomId: String, messageId: String, reason: ChatReportReason, token: String) async -> ChatAPIError? {
        guard let (status, json) = await request(
            path: "/chat/reports",
            method: "POST",
            body: ["roomId": roomId, "messageId": messageId, "reason": reason.rawValue],
            headers: ["X-Chat-Token": token]
        ) else {
            return .network
        }
        if (200...299).contains(status), ChatJSON.bool(json["ok"]) { return nil }
        return error(status: status, json: json)
    }

    private static func roomPath(_ roomId: String) -> String? {
        guard let encoded = roomId.addingPercentEncoding(withAllowedCharacters: .urlPathAllowed) else { return nil }
        return "/chat/rooms/\(encoded)/messages"
    }
}

// MARK: - 입장 토큰

/// 입장 토큰(12시간)과 닉네임. 담타존 화면에 들어왔을 때 처음 받는다.
@MainActor
final class ChatSessionStore: ObservableObject {
    static let shared = ChatSessionStore()

    @Published private(set) var nickname = ""
    @Published private(set) var fixed = false
    @Published private(set) var loggedIn = false

    private var current: ChatSession?

    private func loginUserId() -> String? {
        if case .loggedIn(let userId, _, _) = AuthManager.shared.authState { return userId }
        return nil
    }

    private func accessToken() async -> String? {
        guard loginUserId() != nil else { return nil }
        return try? await SupabaseClientProvider.client.auth.session.accessToken
    }

    func session(team: Team, force: Bool = false, reroll: Bool = false) async -> Result<ChatSession, ChatAPIError> {
        let key = "\(ChatAPI.teamCode(team))|\(loginUserId() ?? "")"
        if !force, !reroll, let current, current.key == key, current.expiresAt.timeIntervalSinceNow > 120 {
            return .success(current)
        }
        let result = await ChatAPI.openSession(team: team, reroll: reroll, accessToken: await accessToken(), key: key)
        if case .success(let session) = result {
            current = session
            if nickname != session.nickname { nickname = session.nickname }
            if fixed != session.fixed { fixed = session.fixed }
            if loggedIn != session.loggedIn { loggedIn = session.loggedIn }
        }
        return result
    }

    /// 고정 닉네임 등록. 성공하면 토큰에 반영되도록 입장을 다시 받는다.
    func registerNickname(_ raw: String, team: Team) async -> ChatAPIError? {
        guard let accessToken = await accessToken() else {
            return ChatAPIError(code: "login", message: "로그인하면 고정 닉네임을 쓸 수 있어요")
        }
        switch await ChatAPI.registerNickname(raw, accessToken: accessToken) {
        case .failure(let error):
            return error
        case .success:
            if case .failure(let error) = await session(team: team, force: true) { return error }
            return nil
        }
    }
}

// MARK: - 방 목록

/// 방 목록 응답. 커뮤니티 탭 화면과 라이브 상세 버튼이 본다.
@MainActor
final class ChatRoomList: ObservableObject {
    @Published fileprivate(set) var response: ChatRoomsResponse?
}

/// 담타존이 켜져 있는지. 방 목록 조회(일반 요청)만 하고 실시간 연결은 만들지 않는다.
/// 응답이 `enabled:false`이거나 조회에 실패하면 탭과 버튼을 그리지 않는다.
@MainActor
final class ChatAvailability: ObservableObject {
    static let shared = ChatAvailability()

    /// 커뮤니티 탭 제목(서버의 title). nil 이면 탭을 그리지 않는다.
    /// 인원수가 바뀔 때마다 앱 전체가 다시 그려지지 않도록 방 목록(`list`)과 나눠 둔다.
    @Published private(set) var tabTitle: String?
    let list = ChatRoomList()

    private var lastFetch: Date?
    private var failures = 0
    private var inFlight = false

    @discardableResult
    func refresh(team: Team) async -> ChatRoomsResponse? {
        guard !inFlight else { return list.response }
        inFlight = true
        defer { inFlight = false }

        let result = await ChatAPI.fetchRooms(team: team)
        lastFetch = Date()
        switch result {
        case .enabled(let response):
            failures = 0
            apply(response)
        case .disabled:
            failures = 0
            apply(nil)
        case .failed:
            // 켜져 있던 것이 조회 한 번 실패했다고 보던 탭이 사라지지 않게, 연속 두 번 실패하면 내린다.
            failures += 1
            if failures >= 2 || list.response == nil { apply(nil) }
        }
        return list.response
    }

    /// 이미 켜져 있다고 알고 있을 때만, 마지막 조회가 오래됐으면 다시 받는다.
    func refreshIfEnabledAndStale(team: Team, maxAge: TimeInterval) async {
        guard tabTitle != nil else { return }
        if let lastFetch, Date().timeIntervalSince(lastFetch) < maxAge { return }
        await refresh(team: team)
    }

    /// 실시간 통로가 "꺼짐"으로 닫혔을 때.
    func markOff() {
        failures = 0
        apply(nil)
    }

    private func apply(_ response: ChatRoomsResponse?) {
        if list.response != response { list.response = response }
        let title = response?.title
        if tabTitle != title { tabTitle = title }
    }
}
