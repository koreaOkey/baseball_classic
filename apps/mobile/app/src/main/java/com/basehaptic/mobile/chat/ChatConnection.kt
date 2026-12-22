package com.basehaptic.mobile.chat

import android.net.Uri
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Job
import kotlinx.coroutines.channels.awaitClose
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.callbackFlow
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.Response
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import java.util.concurrent.TimeUnit

enum class ChatLink { CONNECTING, LIVE, RECONNECTING, CLOSED }

/**
 * 채팅 방 하나의 받기 연결(design D1, D4).
 *
 * - 채팅 화면이 보이는 동안에만 [start] 상태로 둔다. 화면이 정지되면 [stop] 으로 바로 끊는다.
 *   포그라운드 서비스나 백그라운드 유지는 없다.
 * - 끊기면 1→2→5→10초 간격으로 다시 붙는다(기존 경기 연결과 같은 간격). 다시 붙으면 서버가
 *   첫 프레임으로 최근 글만 다시 준다.
 * - 닫힘 프레임(t=x)을 받으면 다시 붙지 않는다. 단 입장 토큰 만료(r=session)는 토큰을 새로 받아 잇는다.
 * - 프레임 파싱은 OkHttp 읽기 스레드에서 하고, [onFrame] 은 [scope] 의 디스패처(메인)에서 프레임당 한 번 불린다.
 */
internal class ChatConnection(
    private val scope: CoroutineScope,
    private val wsBase: String,
    private val roomId: String,
    private val claimSeat: Boolean,
    private val tokenProvider: suspend (forceNew: Boolean) -> ChatResult<String>,
    private val onLink: (ChatLink) -> Unit,
    private val onFrame: (ChatFrame) -> Unit,
) {
    private var job: Job? = null

    val isRunning: Boolean get() = job?.isActive == true

    fun start() {
        if (isRunning) return
        job = scope.launch {
            var attempt = 0
            var forceNewToken = false
            onLink(ChatLink.CONNECTING)
            while (isActive) {
                val tokenResult = tokenProvider(forceNewToken)
                forceNewToken = false
                var terminal = false
                when (tokenResult) {
                    is ChatResult.Ok -> socketFrames(buildUrl(tokenResult.value)).collect { frame ->
                        when {
                            frame.type == "x" && frame.closeReason == "session" -> forceNewToken = true
                            frame.type == "x" -> {
                                terminal = true
                                onFrame(frame)
                            }
                            else -> {
                                attempt = 0
                                onLink(ChatLink.LIVE)
                                onFrame(frame)
                            }
                        }
                    }
                    is ChatResult.Fail -> if (tokenResult.failure.code == "closed") {
                        // 입장 단계에서 꺼져 있다고 답하면 다시 붙지 않는다.
                        terminal = true
                        onFrame(ChatFrame(type = "x", closeReason = "off", closeMessage = tokenResult.failure.message))
                    }
                }
                if (terminal) {
                    onLink(ChatLink.CLOSED)
                    break
                }
                onLink(ChatLink.RECONNECTING)
                delay(BACKOFF_MS[attempt.coerceAtMost(BACKOFF_MS.lastIndex)])
                attempt += 1
            }
        }
    }

    fun stop() {
        job?.cancel()
        job = null
    }

    private fun buildUrl(token: String): String {
        val seat = if (claimSeat) "&seat=1" else ""
        return "$wsBase/${Uri.encode(roomId)}?t=${Uri.encode(token)}$seat"
    }

    /** 소켓 하나의 수명. 소켓이 닫히거나 실패하면 흐름이 끝난다(예외로 끝내지 않는다). */
    private fun socketFrames(url: String): Flow<ChatFrame> = callbackFlow {
        val listener = object : WebSocketListener() {
            override fun onMessage(webSocket: WebSocket, text: String) {
                val frame = ChatJson.parseFrame(text) ?: return
                trySend(frame)
            }

            override fun onClosing(webSocket: WebSocket, code: Int, reason: String) {
                webSocket.close(1000, null)
            }

            override fun onClosed(webSocket: WebSocket, code: Int, reason: String) {
                close()
            }

            override fun onFailure(webSocket: WebSocket, t: Throwable, response: Response?) {
                close()
            }
        }
        val socket = try {
            client.newWebSocket(Request.Builder().url(url).build(), listener)
        } catch (t: IllegalArgumentException) {
            // 서버가 내려 준 통로 주소가 잘못된 경우
            close()
            null
        }
        val heartbeat = launch {
            while (true) {
                delay(HEARTBEAT_MS)
                socket?.send("ping")
            }
        }
        awaitClose {
            heartbeat.cancel()
            socket?.close(1000, "client closed")
        }
    }

    private companion object {
        val BACKOFF_MS = longArrayOf(1_000L, 2_000L, 5_000L, 10_000L)
        const val HEARTBEAT_MS = 15_000L

        // 채팅 화면에 처음 들어올 때 만든다. 앱 시작 때는 만들지 않는다.
        val client: OkHttpClient by lazy {
            OkHttpClient.Builder()
                .pingInterval(20, TimeUnit.SECONDS)
                .build()
        }
    }
}
