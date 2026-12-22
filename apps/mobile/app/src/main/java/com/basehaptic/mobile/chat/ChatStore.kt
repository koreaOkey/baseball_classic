package com.basehaptic.mobile.chat

import android.content.Context
import android.os.SystemClock
import com.basehaptic.mobile.auth.SupabaseClientProvider
import com.basehaptic.mobile.data.LiveViewSessionRegistrar
import com.basehaptic.mobile.data.model.Team
import io.github.jan.supabase.auth.auth
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext

/** 응원팀 코드(서버 `team` 값). 응원팀이 없으면 빈 문자열. */
internal fun Team.chatCode(): String = if (this == Team.NONE) "" else name

/** 기기 안에만 두는 담타존 설정: 규칙 동의, 욕 가리기, 안 보기 목록, 경기별로 고른 방. */
internal object ChatPrefs {
    private const val PREFS_NAME = "chat_prefs"
    private const val KEY_RULES_AGREED = "rules_agreed_v1"
    private const val KEY_HIDE_ROUGH = "hide_rough"
    private const val KEY_BLOCKED = "blocked_senders"
    private const val KEY_SEATS = "seats"
    private const val MAX_BLOCKED = 300
    private const val MAX_SEATS = 30

    private fun prefs(context: Context) =
        context.applicationContext.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)

    fun rulesAgreed(context: Context): Boolean = prefs(context).getBoolean(KEY_RULES_AGREED, false)

    fun setRulesAgreed(context: Context) {
        prefs(context).edit().putBoolean(KEY_RULES_AGREED, true).apply()
    }

    /** 욕 가리기. 기본은 꺼짐. */
    fun hideRough(context: Context): Boolean = prefs(context).getBoolean(KEY_HIDE_ROUGH, false)

    fun setHideRough(context: Context, enabled: Boolean) {
        prefs(context).edit().putBoolean(KEY_HIDE_ROUGH, enabled).apply()
    }

    /** "이 사람 안 보기"로 저장한 발신자 표식. 서버에는 보내지 않는다. */
    fun blockedSenders(context: Context): Set<String> =
        prefs(context).getString(KEY_BLOCKED, "").orEmpty().split('\n').filter { it.isNotBlank() }.toSet()

    fun blockSender(context: Context, mark: String): Set<String> {
        if (mark.isBlank()) return blockedSenders(context)
        // 표식은 경기마다 달라져 계속 쌓이므로 오래된 것부터 버린다.
        val ordered = prefs(context).getString(KEY_BLOCKED, "").orEmpty()
            .split('\n').filter { it.isNotBlank() && it != mark } + mark
        val trimmed = ordered.takeLast(MAX_BLOCKED)
        prefs(context).edit().putString(KEY_BLOCKED, trimmed.joinToString("\n")).apply()
        return trimmed.toSet()
    }

    fun clearBlockedSenders(context: Context) {
        prefs(context).edit().remove(KEY_BLOCKED).apply()
    }

    /** 응원팀 경기가 아닐 때 이 경기에서 고른 방 아이디. */
    fun seat(context: Context, gameId: String): String? = seats(context)[gameId]

    fun setSeat(context: Context, gameId: String, roomId: String) {
        val next = (seats(context) - gameId).entries.map { it.key to it.value } + (gameId to roomId)
        val body = next.takeLast(MAX_SEATS).joinToString("\n") { "${it.first}\t${it.second}" }
        prefs(context).edit().putString(KEY_SEATS, body).apply()
    }

    private fun seats(context: Context): Map<String, String> =
        prefs(context).getString(KEY_SEATS, "").orEmpty().split('\n').mapNotNull { line ->
            val parts = line.split('\t')
            if (parts.size == 2 && parts[0].isNotBlank()) parts[0] to parts[1] else null
        }.toMap(LinkedHashMap())
}

/**
 * 입장 토큰(12시간)과 닉네임. 메모리에만 둔다 — 담타존 화면에 들어올 때만 서버에 묻는다.
 * 기기 식별자는 앱이 이미 쓰는 설치 식별자를 재사용한다(design D8).
 */
internal object ChatSessionStore {
    private const val EXPIRY_MARGIN_MS = 5 * 60 * 1000L
    private val mutex = Mutex()
    private val _session = MutableStateFlow<ChatSession?>(null)
    val session: StateFlow<ChatSession?> = _session.asStateFlow()

    fun currentUserId(): String? = runCatching {
        SupabaseClientProvider.client.auth.currentSessionOrNull()?.user?.id
    }.getOrNull()

    fun authToken(): String? = runCatching {
        SupabaseClientProvider.client.auth.currentSessionOrNull()?.accessToken
    }.getOrNull()

    fun invalidate() {
        _session.value = null
    }

    /** 쓸 수 있는 토큰이 있으면 그대로 돌려주고, 없거나 [force]·[reroll]이면 새로 받는다. */
    suspend fun obtain(
        context: Context,
        team: Team,
        force: Boolean = false,
        reroll: Boolean = false,
    ): ChatResult<ChatSession> = mutex.withLock {
        val teamCode = team.chatCode()
        val userId = currentUserId()
        val cached = _session.value
        if (!force && !reroll && cached != null &&
            cached.teamCode == teamCode &&
            cached.userId == userId &&
            cached.expiresAtMs - System.currentTimeMillis() > EXPIRY_MARGIN_MS
        ) {
            return@withLock ChatResult.Ok(cached)
        }
        val appContext = context.applicationContext
        val result = withContext(Dispatchers.IO) {
            ChatApi.openSession(
                deviceId = LiveViewSessionRegistrar.installId(appContext),
                teamCode = teamCode,
                reroll = reroll,
                authToken = authToken(),
                userId = userId,
            )
        }
        if (result is ChatResult.Ok) _session.value = result.value
        result
    }
}

/**
 * 담타존이 켜져 있는지와 방 목록. 값이 null 이면 커뮤니티 탭과 라이브 상세의 버튼을 그리지 않는다.
 * 연결을 만들지 않는 일반 조회 한 번이다. 주기 조회는 커뮤니티 탭이 보일 때만 그 화면이 돌린다.
 */
object ChatAvailability {
    private val mutex = Mutex()
    private val _rooms = MutableStateFlow<ChatRoomList?>(null)
    val rooms: StateFlow<ChatRoomList?> = _rooms.asStateFlow()

    private var lastFetchElapsed = 0L
    private var lastTeamCode: String? = null
    private var consecutiveFailures = 0

    /**
     * [tolerant] 는 탭을 보고 있는 동안의 주기 조회용: 한 번 실패는 직전 목록을 유지하고
     * 두 번 연속 실패하면 내린다. 그 밖의 조회는 실패 즉시 내린다.
     */
    suspend fun refresh(team: Team, tolerant: Boolean = false): ChatRoomList? = mutex.withLock {
        val teamCode = team.chatCode()
        val fetch = withContext(Dispatchers.IO) { ChatApi.fetchRooms(teamCode) }
        lastFetchElapsed = SystemClock.elapsedRealtime()
        val fetched = fetch.list
        if (fetched != null) {
            consecutiveFailures = 0
            lastTeamCode = teamCode
            _rooms.value = fetched
        } else if (!fetch.failed) {
            // 서버가 꺼져 있다고 답했다.
            consecutiveFailures = 0
            lastTeamCode = teamCode
            _rooms.value = null
        } else {
            consecutiveFailures += 1
            val keep = tolerant && consecutiveFailures < 2 && lastTeamCode == teamCode
            if (!keep) _rooms.value = null
        }
        _rooms.value
    }

    suspend fun refreshIfStale(team: Team, maxAgeMs: Long) {
        val age = SystemClock.elapsedRealtime() - lastFetchElapsed
        if (lastFetchElapsed == 0L || age >= maxAgeMs || lastTeamCode != team.chatCode()) {
            refresh(team)
        }
    }
}
