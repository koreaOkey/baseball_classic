package com.basehaptic.mobile.chat

import android.content.Context
import android.os.SystemClock
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import com.basehaptic.mobile.data.model.Team
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

/** 흘러가는 글 한 줄(글 또는 이벤트 카드). */
data class ChatFlowItem(
    val key: String,
    val message: ChatMessage? = null,
    val card: ChatCard? = null,
    /** 도착 시각(elapsedRealtime). 이 시각부터 [CHAT_ITEM_LIFETIME_MS] 뒤에 흐려져 사라진다. */
    val at: Long,
    /** 첫 프레임으로 한꺼번에 받은 글은 떠오르는 움직임 없이 그린다. */
    val animateIn: Boolean,
)

const val CHAT_ITEM_LIFETIME_MS = 45_000L

data class ChatRoomUi(
    val link: ChatLink = ChatLink.CONNECTING,
    val items: List<ChatFlowItem> = emptyList(),
    val count: Int = 0,
    val sighs: Int = 0,
    val score: ChatScore? = null,
    val roomStatus: String = "open",
    val canWrite: Boolean = false,
    val quickPhrases: List<String> = emptyList(),
    val closeReason: String? = null,
    val closeMessage: String? = null,
    val lost: Boolean = false,
)

/**
 * 채팅 화면 하나의 상태. 화면이 composition 에 있는 동안만 살고, 연결은 [start]~[stop] 사이에만 있다.
 * 프레임 하나에 [ui] 를 한 번만 바꾼다(design D3: 프레임당 화면 갱신 한 번).
 */
internal class ChatRoomController(
    context: Context,
    private val scope: CoroutineScope,
    private val team: Team,
    wsBase: String,
    private val roomId: String,
    private val claimSeat: Boolean,
) {
    private val appContext = context.applicationContext

    var ui by mutableStateOf(ChatRoomUi())
        private set
    var notice by mutableStateOf<String?>(null)
        private set
    var sending by mutableStateOf(false)
        private set
    var banned by mutableStateOf(false)
        private set
    /** 도배로 쉬는 중이면 풀리는 시각(elapsedRealtime), 아니면 0. */
    var mutedUntil by mutableStateOf(0L)
        private set
    var blockedCount by mutableStateOf(0)
        private set
    /** 내가 보낸 글에서 알아낸 내 발신자 표식(내 글에는 신고·안 보기를 띄우지 않는다). */
    var mySender by mutableStateOf<String?>(null)
        private set

    private var blocked: Set<String> = ChatPrefs.blockedSenders(appContext).also { blockedCount = it.size }
    private val mySentIds = HashSet<String>()
    /** 들어올 때 방이 잠시 멈춰 있어 쓰기 가능 여부를 못 받은 경우, 내 방이라고 보고 열리면 쓰게 한다. */
    private var seatAssumed = false
    private var noticeJob: Job? = null

    private val connection = ChatConnection(
        scope = scope,
        wsBase = wsBase,
        roomId = roomId,
        claimSeat = claimSeat,
        tokenProvider = { forceNew ->
            when (val result = ChatSessionStore.obtain(appContext, team, force = forceNew)) {
                is ChatResult.Ok -> ChatResult.Ok(result.value.token)
                is ChatResult.Fail -> result
            }
        },
        onLink = { link -> if (ui.link != link && ui.closeReason == null) ui = ui.copy(link = link) },
        onFrame = ::applyFrame,
    )

    val writable: Boolean
        get() = (ui.canWrite || seatAssumed) && ui.roomStatus == "open" && ui.closeReason == null

    fun start() = connection.start()

    fun stop() = connection.stop()

    /** 자리가 찼을 때 등 닫힘 안내에서 다시 시도. */
    fun retry() {
        connection.stop()
        ui = ChatRoomUi()
        connection.start()
    }

    private fun applyFrame(frame: ChatFrame) {
        if (frame.type == "x") {
            // 방이 닫히면 쥐고 있던 글을 지운다.
            ui = ui.copy(
                link = ChatLink.CLOSED,
                items = emptyList(),
                closeReason = frame.closeReason ?: "closed",
                closeMessage = frame.closeMessage,
                lost = frame.lost,
            )
            return
        }
        val now = SystemClock.elapsedRealtime()
        val first = frame.type == "i"
        val hidden = frame.hidden.toSet()

        frame.me?.let { mySender = it }
        if (mySentIds.isNotEmpty()) {
            frame.messages.firstOrNull { it.id in mySentIds }?.let { mine ->
                if (mine.sender.isNotBlank()) mySender = mine.sender
            }
        }

        // 다시 붙으면 서버가 최근 글을 처음부터 다시 주므로 목록을 갈아 끼운다.
        var items = if (first) emptyList() else ui.items
        if (items.isNotEmpty()) {
            items = items.filter { item ->
                now - item.at < CHAT_ITEM_LIFETIME_MS && (hidden.isEmpty() || item.message?.id !in hidden)
            }
        }
        if (frame.cards.isNotEmpty() || frame.messages.isNotEmpty()) {
            val seen = items.mapTo(HashSet()) { it.key }
            val added = ArrayList<ChatFlowItem>(frame.cards.size + frame.messages.size)
            frame.cards.forEach { card ->
                val key = "c:${card.id}"
                if (seen.add(key)) added += ChatFlowItem(key = key, card = card, at = now, animateIn = !first)
            }
            frame.messages.forEach { message ->
                if (message.id in hidden || message.sender in blocked) return@forEach
                val key = "m:${message.id}"
                if (seen.add(key)) added += ChatFlowItem(key = key, message = message, at = now, animateIn = !first)
            }
            items = (items + added).takeLast(CHAT_MAX_ITEMS_IN_MEMORY)
        }

        val roomStatus = frame.roomStatus ?: ui.roomStatus
        if (first) {
            seatAssumed = claimSeat && frame.canWrite != true && roomStatus != "open"
        }
        ui = ui.copy(
            link = ChatLink.LIVE,
            items = items,
            count = frame.count ?: ui.count,
            sighs = frame.sighs ?: ui.sighs,
            score = frame.score ?: ui.score,
            roomStatus = roomStatus,
            canWrite = if (first) frame.canWrite == true else ui.canWrite,
            quickPhrases = frame.quickPhrases ?: ui.quickPhrases,
        )
    }

    fun send(text: String, quick: Boolean, onAccepted: () -> Unit = {}) {
        val body = text.trim()
        if (body.isEmpty() || sending || !writable) return
        if (mutedUntil > SystemClock.elapsedRealtime()) return
        sending = true
        scope.launch {
            try {
                var result = sendOnce(body, quick, forceNewSession = false)
                if (result is ChatResult.Fail && result.failure.code == "session") {
                    result = sendOnce(body, quick, forceNewSession = true)
                }
                when (result) {
                    is ChatResult.Ok -> {
                        if (result.value.isNotBlank()) {
                            if (mySentIds.size > 200) mySentIds.clear()
                            mySentIds += result.value
                        }
                        onAccepted()
                    }
                    is ChatResult.Fail -> handleSendFailure(result.failure)
                }
            } finally {
                sending = false
            }
        }
    }

    private suspend fun sendOnce(body: String, quick: Boolean, forceNewSession: Boolean): ChatResult<String> {
        val session = when (val result = ChatSessionStore.obtain(appContext, team, force = forceNewSession)) {
            is ChatResult.Ok -> result.value
            is ChatResult.Fail -> return result
        }
        return withContext(Dispatchers.IO) { ChatApi.send(roomId, body, quick, session.token) }
    }

    private fun handleSendFailure(failure: ChatFailure) {
        when (failure.code) {
            "muted" -> {
                val seconds = if (failure.retryAfterSec > 0) failure.retryAfterSec else 180
                mutedUntil = SystemClock.elapsedRealtime() + seconds * 1000L
            }
            "banned" -> banned = true
            "readonly_room" -> {
                seatAssumed = false
                ui = ui.copy(canWrite = false)
            }
        }
        // 자해 표현 안내(상담전화)는 읽을 시간을 더 준다.
        showNotice(failure.message, if (failure.code == "selfharm") 12_000L else 4_000L)
    }

    fun showNotice(message: String, durationMs: Long = 4_000L) {
        noticeJob?.cancel()
        notice = message
        noticeJob = scope.launch {
            delay(durationMs)
            notice = null
        }
    }

    fun report(messageId: String, reason: String) {
        scope.launch {
            var result = reportOnce(messageId, reason, forceNewSession = false)
            if (result is ChatResult.Fail && result.failure.code == "session") {
                result = reportOnce(messageId, reason, forceNewSession = true)
            }
            when (result) {
                is ChatResult.Ok -> showNotice("신고했어요. 확인할게요")
                is ChatResult.Fail -> showNotice(result.failure.message)
            }
        }
    }

    private suspend fun reportOnce(messageId: String, reason: String, forceNewSession: Boolean): ChatResult<Unit> {
        val session = when (val result = ChatSessionStore.obtain(appContext, team, force = forceNewSession)) {
            is ChatResult.Ok -> result.value
            is ChatResult.Fail -> return result
        }
        return withContext(Dispatchers.IO) { ChatApi.report(roomId, messageId, reason, session.token) }
    }

    /** 이 사람 안 보기: 표식을 기기에 저장하고 화면에 있던 그 사람 글도 지운다. */
    fun block(sender: String) {
        if (sender.isBlank()) return
        blocked = ChatPrefs.blockSender(appContext, sender)
        blockedCount = blocked.size
        ui = ui.copy(items = ui.items.filterNot { it.message?.sender == sender })
        showNotice("이 사람의 글을 더 보지 않아요")
    }

    fun clearBlocked() {
        ChatPrefs.clearBlockedSenders(appContext)
        blocked = emptySet()
        blockedCount = 0
    }
}
