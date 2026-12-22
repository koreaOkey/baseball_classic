package com.basehaptic.mobile.chat

import org.json.JSONArray
import org.json.JSONObject

/**
 * 담타존(경기 중 실시간 채팅) 응답·프레임 모델.
 * 기존 data.model 과 같이 org.json 수동 파싱만 쓴다(리플렉션 직렬화 없음 → R8 keep 규칙 불필요).
 */

/** TODO(chat): 권리 침해 신고 연락처 메일이 정해지면 채운다. 비어 있으면 화면에 "준비 중"으로 나온다. */
const val CHAT_RIGHTS_CONTACT_EMAIL = ""

const val CHAT_DEFAULT_MAX_LENGTH = 40

/** 메모리에 쥐는 글 상한 (design D5). */
const val CHAT_MAX_ITEMS_IN_MEMORY = 50

/** 화면에 그리는 글 수 (design D5: 12개 안팎). */
const val CHAT_MAX_ITEMS_ON_SCREEN = 12

data class ChatRoomInfo(
    val id: String,
    val side: String, // H | A | ALL
    val team: String,
    val name: String,
    val count: Int,
    val state: String, // open | readonly | scheduled | closed
) {
    val canEnter: Boolean get() = state == "open" || state == "readonly"
}

data class ChatGame(
    val gameId: String,
    val homeName: String,
    val awayName: String,
    val homeScore: Int,
    val awayScore: Int,
    val inning: String,
    val status: String,
    val startTime: String,
    val state: String, // open | scheduled | closed
    val mine: Boolean,
    val rooms: List<ChatRoomInfo>,
)

data class ChatNextGame(
    val gameId: String,
    val date: String,
    val startTime: String,
    val homeName: String,
    val awayName: String,
)

data class ChatRoomList(
    val title: String,
    val status: String,
    val mode: String,
    val ws: String,
    val maxLength: Int,
    val games: List<ChatGame>,
    val next: ChatNextGame?,
) {
    fun game(gameId: String?): ChatGame? = games.firstOrNull { it.gameId == gameId }
}

data class ChatSession(
    val token: String,
    val nickname: String,
    val fixed: Boolean,
    val loggedIn: Boolean,
    val expiresAtMs: Long,
    val teamCode: String,
    val userId: String?,
)

data class ChatMessage(
    val id: String,
    val nickname: String,
    val team: String,
    val sender: String,
    val text: String,
    val fixed: Boolean,
    val rough: Boolean,
)

data class ChatCard(
    val id: String,
    val text: String,
    val kind: String,
)

data class ChatScore(
    val home: Int,
    val away: Int,
    val inning: String,
    val status: String,
)

/** 서버가 0.5초마다 묶어 보내는 프레임 하나. 없는 필드는 null/빈 목록. */
data class ChatFrame(
    val type: String, // i 첫 프레임 | f 묶음 | x 닫힘
    val messages: List<ChatMessage> = emptyList(),
    val cards: List<ChatCard> = emptyList(),
    val hidden: List<String> = emptyList(),
    /** 내 발신자 표식(첫 프레임만). 내 글 구분용. */
    val me: String? = null,
    val sighs: Int? = null,
    val count: Int? = null,
    val score: ChatScore? = null,
    val roomStatus: String? = null,
    val quickPhrases: List<String>? = null,
    val canWrite: Boolean? = null,
    val closeReason: String? = null,
    val closeMessage: String? = null,
    val lost: Boolean = false,
)

internal object ChatJson {

    /** 꺼져 있거나 모양이 맞지 않으면 null. */
    fun parseRoomList(body: String): ChatRoomList? {
        val root = runCatching { JSONObject(body) }.getOrNull() ?: return null
        if (!root.optBoolean("enabled", false)) return null
        val ws = root.optString("ws", "")
        if (ws.isBlank()) return null
        val games = root.optJSONArray("games").objects().map { game ->
            ChatGame(
                gameId = game.optString("gameId", ""),
                homeName = game.optString("homeName", ""),
                awayName = game.optString("awayName", ""),
                homeScore = game.optInt("homeScore", 0),
                awayScore = game.optInt("awayScore", 0),
                inning = game.cleanString("inning"),
                status = game.optString("status", ""),
                startTime = game.cleanString("startTime"),
                state = game.optString("state", "closed"),
                mine = game.optBoolean("mine", false),
                rooms = game.optJSONArray("rooms").objects().map { room ->
                    ChatRoomInfo(
                        id = room.optString("id", ""),
                        side = room.optString("side", ""),
                        team = room.cleanString("team"),
                        name = room.cleanString("name"),
                        count = room.optInt("count", 0),
                        state = room.optString("state", "closed"),
                    )
                }.filter { it.id.isNotBlank() },
            )
        }.filter { it.gameId.isNotBlank() }
        val next = root.optJSONObject("next")?.let { item ->
            ChatNextGame(
                gameId = item.optString("gameId", ""),
                date = item.cleanString("date"),
                startTime = item.cleanString("startTime"),
                homeName = item.cleanString("homeName"),
                awayName = item.cleanString("awayName"),
            )
        }
        return ChatRoomList(
            title = root.cleanString("title").ifBlank { "단톡방" },
            status = root.optString("status", "open"),
            mode = root.optString("mode", "team"),
            ws = ws.trimEnd('/'),
            maxLength = root.optInt("maxLength", CHAT_DEFAULT_MAX_LENGTH).coerceIn(1, 200),
            games = games,
            next = next,
        )
    }

    fun parseFrame(text: String): ChatFrame? {
        val root = runCatching { JSONObject(text) }.getOrNull() ?: return null
        val type = root.optString("t", "")
        if (type != "i" && type != "f" && type != "x") return null
        if (type == "x") {
            return ChatFrame(
                type = type,
                closeReason = root.optString("r", "closed"),
                closeMessage = root.cleanString("msg").ifBlank { null },
                lost = root.optBoolean("lost", false),
            )
        }
        val messages = root.optJSONArray("m").objects().mapNotNull { item ->
            val id = item.optString("i", "")
            if (id.isBlank()) return@mapNotNull null
            ChatMessage(
                id = id,
                nickname = item.cleanString("n"),
                team = item.cleanString("k"),
                sender = item.cleanString("s"),
                text = item.cleanString("x"),
                fixed = item.truthy("f"),
                rough = item.truthy("r"),
            )
        }
        val cards = root.optJSONArray("c").objects().mapNotNull { item ->
            val body = item.cleanString("x")
            if (body.isBlank()) return@mapNotNull null
            ChatCard(id = item.optString("i", body), text = body, kind = item.cleanString("k"))
        }
        val hidden = root.optJSONArray("hd").strings()
        val score = root.optJSONObject("g")?.takeIf { it.length() > 0 }?.let { g ->
            ChatScore(
                home = g.optInt("hs", 0),
                away = g.optInt("as", 0),
                inning = g.cleanString("in"),
                status = g.cleanString("st"),
            )
        }
        return ChatFrame(
            type = type,
            messages = messages,
            cards = cards,
            hidden = hidden,
            me = root.cleanString("me").ifBlank { null },
            sighs = if (root.has("h")) root.optInt("h", 0) else null,
            count = if (root.has("u")) root.optInt("u", 0) else null,
            score = score,
            roomStatus = root.cleanString("st").ifBlank { null },
            quickPhrases = if (root.has("qp")) root.optJSONArray("qp").strings() else null,
            canWrite = if (root.has("w")) root.truthy("w") else null,
        )
    }

    private fun JSONArray?.objects(): List<JSONObject> {
        if (this == null) return emptyList()
        return (0 until length()).mapNotNull { optJSONObject(it) }
    }

    private fun JSONArray?.strings(): List<String> {
        if (this == null) return emptyList()
        return (0 until length()).mapNotNull { index ->
            if (isNull(index)) null else optString(index, "").takeIf { it.isNotBlank() }
        }
    }

    /** JSON null 을 "null" 문자열로 읽지 않는다. */
    private fun JSONObject.cleanString(key: String): String =
        if (isNull(key)) "" else optString(key, "")

    /** 서버가 true/1 어느 쪽으로 보내도 읽는다. */
    private fun JSONObject.truthy(key: String): Boolean {
        if (isNull(key)) return false
        return when (val value = opt(key)) {
            is Boolean -> value
            is Number -> value.toInt() != 0
            else -> false
        }
    }
}
