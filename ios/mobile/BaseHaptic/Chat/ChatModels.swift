import Foundation

// 담타존(경기 중 실시간 채팅) 모델·기기 안 저장값. 코드 식별자는 chat.
// 서버 계약: openspec/changes/add-live-game-chat/design.md, backend/api/app/chat/hub.py 머리말.

enum ChatConstants {
    /// 권리 침해 신고(내가 언급된 글 삭제 요청) 연락처.
    /// TODO(담타존): 메일 주소가 정해지면 채운다. 비어 있으면 화면에 "준비 중"으로 보인다.
    static let rightsContactEmail = ""

    /// 메모리에 쥐는 글 상한 (design D5)
    static let maxHeldItems = 50
    /// 글이 화면에 머무는 시간(초). Android와 같은 값.
    static let itemLifetime: TimeInterval = 45
    /// 화면에 그리는 글 수 (design D5)
    static let maxVisibleItems = 12
    /// 방 목록 갱신 간격 — 커뮤니티 탭이 보이는 동안에만 (design D1)
    static let roomListPollNs: UInt64 = 30_000_000_000
    /// 기존 경기 연결과 같은 재연결 간격 1→2→5→10초
    static let reconnectDelaysNs: [UInt64] = [1_000_000_000, 2_000_000_000, 5_000_000_000, 10_000_000_000]
    static let defaultMaxLength = 40
}

// MARK: - 방 목록

struct ChatRoomInfo: Identifiable, Equatable {
    let id: String
    /// H(홈) | A(원정) | ALL(양 팀 합침)
    let side: String
    let team: String
    let name: String
    let count: Int
    /// open | readonly | scheduled | closed
    let state: String

    var isEnterable: Bool { state == "open" || state == "readonly" }
    var label: String { side == "ALL" || name.isEmpty ? "양 팀 한 방" : "\(name) 방" }
}

struct ChatGame: Identifiable, Equatable {
    let gameId: String
    let homeName: String
    let awayName: String
    let homeScore: Int
    let awayScore: Int
    let inning: String
    let status: String
    let startTime: String
    /// open | scheduled | closed
    let state: String
    let mine: Bool
    let rooms: [ChatRoomInfo]

    var id: String { gameId }
    var hasEnterableRoom: Bool { state == "open" && rooms.contains(where: { $0.isEnterable }) }
}

struct ChatNextGame: Equatable {
    let gameId: String
    let date: String
    let startTime: String
    let homeName: String
    let awayName: String
}

struct ChatRoomsResponse: Equatable {
    let title: String
    let status: String
    let mode: String
    /// 채팅 통로 주소 (design D12 — 코드에 넣지 않고 응답에서 받는다)
    let wsBase: String
    let maxLength: Int
    let games: [ChatGame]
    let next: ChatNextGame?
}

enum ChatRoomsFetch {
    case enabled(ChatRoomsResponse)
    case disabled
    case failed
}

enum ChatJSON {
    static func int(_ value: Any?) -> Int {
        if let number = value as? NSNumber { return number.intValue }
        if let text = value as? String, let parsed = Int(text) { return parsed }
        return 0
    }

    static func string(_ value: Any?) -> String {
        if let text = value as? String { return text }
        if let number = value as? NSNumber { return number.stringValue }
        return ""
    }

    static func bool(_ value: Any?) -> Bool {
        if let number = value as? NSNumber { return number.boolValue }
        return false
    }
}

extension ChatRoomsResponse {
    static func parse(_ json: [String: Any]) -> ChatRoomsFetch {
        guard ChatJSON.bool(json["enabled"]) else { return .disabled }
        let wsBase = ChatJSON.string(json["ws"])
        guard !wsBase.isEmpty else { return .failed }

        let games: [ChatGame] = (json["games"] as? [[String: Any]] ?? []).compactMap { game in
            let gameId = ChatJSON.string(game["gameId"])
            guard !gameId.isEmpty else { return nil }
            let rooms: [ChatRoomInfo] = (game["rooms"] as? [[String: Any]] ?? []).compactMap { room in
                let roomId = ChatJSON.string(room["id"])
                guard !roomId.isEmpty else { return nil }
                return ChatRoomInfo(
                    id: roomId,
                    side: ChatJSON.string(room["side"]),
                    team: ChatJSON.string(room["team"]),
                    name: ChatJSON.string(room["name"]),
                    count: ChatJSON.int(room["count"]),
                    state: ChatJSON.string(room["state"])
                )
            }
            return ChatGame(
                gameId: gameId,
                homeName: ChatJSON.string(game["homeName"]),
                awayName: ChatJSON.string(game["awayName"]),
                homeScore: ChatJSON.int(game["homeScore"]),
                awayScore: ChatJSON.int(game["awayScore"]),
                inning: ChatJSON.string(game["inning"]),
                status: ChatJSON.string(game["status"]),
                startTime: ChatJSON.string(game["startTime"]),
                state: ChatJSON.string(game["state"]),
                mine: ChatJSON.bool(game["mine"]),
                rooms: rooms
            )
        }

        var next: ChatNextGame?
        if let raw = json["next"] as? [String: Any] {
            next = ChatNextGame(
                gameId: ChatJSON.string(raw["gameId"]),
                date: ChatJSON.string(raw["date"]),
                startTime: ChatJSON.string(raw["startTime"]),
                homeName: ChatJSON.string(raw["homeName"]),
                awayName: ChatJSON.string(raw["awayName"])
            )
        }

        let title = ChatJSON.string(json["title"])
        let maxLength = ChatJSON.int(json["maxLength"])
        return .enabled(
            ChatRoomsResponse(
                title: title.isEmpty ? "단톡방" : title,
                status: ChatJSON.string(json["status"]),
                mode: ChatJSON.string(json["mode"]),
                wsBase: wsBase,
                maxLength: maxLength > 0 ? maxLength : ChatConstants.defaultMaxLength,
                games: games,
                next: next
            )
        )
    }
}

// MARK: - 프레임

struct ChatMessage: Equatable {
    let id: String
    let nickname: String
    let team: String
    /// 발신자 표식 — "이 사람 안 보기"에 쓴다 (닉네임을 다시 뽑아도 같다)
    let sender: String
    let text: String
    let fixed: Bool
    /// 거친 말 표시 — "욕 가리기"를 켠 사람에게만 가려 보인다
    let rough: Bool
    let quick: Bool

    init?(_ json: [String: Any]) {
        let id = ChatJSON.string(json["i"])
        let text = ChatJSON.string(json["x"])
        guard !id.isEmpty, !text.isEmpty else { return nil }
        self.id = id
        self.text = text
        nickname = ChatJSON.string(json["n"])
        team = ChatJSON.string(json["k"])
        sender = ChatJSON.string(json["s"])
        fixed = ChatJSON.bool(json["f"])
        rough = ChatJSON.bool(json["r"])
        quick = ChatJSON.bool(json["q"])
    }
}

struct ChatCard: Equatable {
    let id: String
    let text: String
    let kind: String

    init?(_ json: [String: Any]) {
        let text = ChatJSON.string(json["x"])
        guard !text.isEmpty else { return nil }
        let rawId = ChatJSON.string(json["i"])
        id = "card-" + (rawId.isEmpty ? UUID().uuidString : rawId)
        self.text = text
        kind = ChatJSON.string(json["k"])
    }
}

enum ChatFlowItem: Identifiable, Equatable {
    case message(ChatMessage)
    case card(ChatCard)

    var id: String {
        switch self {
        case .message(let message): return message.id
        case .card(let card): return card.id
        }
    }
}

struct ChatScore: Equatable {
    var home = 0
    var away = 0
    var inning = ""
    var status = ""

    init() {}

    init(_ json: [String: Any]) {
        home = ChatJSON.int(json["hs"])
        away = ChatJSON.int(json["as"])
        inning = ChatJSON.string(json["in"])
        status = ChatJSON.string(json["st"])
    }
}

/// 들어갈 방 하나. 방 목록 응답에서 만든다.
struct ChatRoomTarget: Identifiable, Equatable {
    let game: ChatGame
    let room: ChatRoomInfo
    /// true 면 `seat=1`로 붙어 이 방을 내 쓰기 방으로 고정한다. false 면 구경.
    let claimSeat: Bool
    let wsBase: String
    let maxLength: Int
    /// 라이브 경기 상세의 버튼으로 들어왔는지 (뒤로 가면 경기 상세로 돌아간다)
    let fromLiveDetail: Bool

    var id: String { room.id }
}

enum ChatReportReason: String, CaseIterable, Identifiable {
    case abuse, hate, sexual, spam, privacy, other

    var id: String { rawValue }

    var label: String {
        switch self {
        case .abuse: return "욕설·비방"
        case .hate: return "혐오 표현"
        case .sexual: return "성적인 표현"
        case .spam: return "도배·광고"
        case .privacy: return "개인정보 노출"
        case .other: return "기타"
        }
    }
}

// MARK: - 기기 안 저장값 (서버 저장 없음)

enum ChatPrefs {
    static let rulesAgreedKey = "chat_rules_agreed"
    /// 욕 가리기 — 기본 꺼짐
    static let maskRoughKey = "chat_mask_rough"
    private static let mutedSendersKey = "chat_muted_senders"
    private static let seatsKey = "chat_seats"
    private static let mutedLimit = 300
    private static let seatsLimit = 20

    static var rulesAgreed: Bool {
        get { UserDefaults.standard.bool(forKey: rulesAgreedKey) }
        set { UserDefaults.standard.set(newValue, forKey: rulesAgreedKey) }
    }

    static func mutedSenders() -> [String] {
        UserDefaults.standard.stringArray(forKey: mutedSendersKey) ?? []
    }

    /// 발신자 표식은 기기 + 경기로 만들어져 경기가 바뀌면 쓸모가 없어진다. 최근 것만 남긴다.
    static func addMutedSender(_ mark: String) {
        guard !mark.isEmpty else { return }
        var marks = mutedSenders().filter { $0 != mark }
        marks.append(mark)
        if marks.count > mutedLimit { marks.removeFirst(marks.count - mutedLimit) }
        UserDefaults.standard.set(marks, forKey: mutedSendersKey)
    }

    static func clearMutedSenders() {
        UserDefaults.standard.removeObject(forKey: mutedSendersKey)
    }

    /// 응원팀이 그 경기의 두 팀이 아닐 때 고른 방 (경기 아이디 → 방 아이디).
    static func seat(gameId: String) -> String? {
        (UserDefaults.standard.dictionary(forKey: seatsKey) as? [String: String])?[gameId]
    }

    static func setSeat(gameId: String, roomId: String) {
        var seats = (UserDefaults.standard.dictionary(forKey: seatsKey) as? [String: String]) ?? [:]
        seats[gameId] = roomId
        // 경기 아이디는 날짜로 시작한다. 오래된 경기부터 버린다.
        if seats.count > seatsLimit {
            for key in seats.keys.sorted().prefix(seats.count - seatsLimit) {
                seats.removeValue(forKey: key)
            }
        }
        UserDefaults.standard.set(seats, forKey: seatsKey)
    }
}
