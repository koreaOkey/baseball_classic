package com.basehaptic.mobile.chat

import android.net.Uri
import android.util.Log
import com.basehaptic.mobile.BuildConfig
import okhttp3.MediaType.Companion.toMediaTypeOrNull
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import org.json.JSONObject
import java.util.concurrent.TimeUnit

/** 서버가 거절했거나 닿지 못했을 때. message 는 서버가 준 한국어 문구(없으면 기본 문구)다. */
data class ChatFailure(
    val code: String,
    val message: String,
    val retryAfterSec: Int = 0,
)

sealed class ChatResult<out T> {
    data class Ok<T>(val value: T) : ChatResult<T>()
    data class Fail(val failure: ChatFailure) : ChatResult<Nothing>()
}

/**
 * 담타존 일반 요청(방 목록·입장·보내기·신고·닉네임). 모두 블로킹이라 IO 디스패처에서 부른다.
 * 실시간 받기는 [ChatConnection] 이 맡는다. 새 라이브러리 없이 앱에 이미 있는 OkHttp 만 쓴다.
 */
internal object ChatApi {
    private const val TAG = "ChatApi"
    private const val NETWORK_MESSAGE = "연결이 불안정해요. 잠시 뒤에 다시 시도해 주세요"

    private val client: OkHttpClient by lazy {
        OkHttpClient.Builder()
            .callTimeout(10, TimeUnit.SECONDS)
            .build()
    }
    private val jsonMedia = "application/json; charset=utf-8".toMediaTypeOrNull()

    private fun base(): String = BuildConfig.BACKEND_BASE_URL.trimEnd('/')

    /** [failed] 는 서버에 닿지 못했거나 응답을 읽지 못한 경우. 꺼져 있으면 list=null, failed=false. */
    data class RoomsFetch(val list: ChatRoomList?, val failed: Boolean)

    fun fetchRooms(teamCode: String): RoomsFetch {
        val url = if (teamCode.isBlank()) {
            "${base()}/chat/rooms"
        } else {
            "${base()}/chat/rooms?team=${Uri.encode(teamCode)}"
        }
        val request = Request.Builder().url(url).header("Accept", "application/json").get().build()
        return try {
            client.newCall(request).execute().use { response ->
                if (!response.isSuccessful) return RoomsFetch(null, failed = true)
                RoomsFetch(ChatJson.parseRoomList(response.body?.string().orEmpty()), failed = false)
            }
        } catch (t: Throwable) {
            Log.w(TAG, "rooms fetch failed: ${t.javaClass.simpleName}")
            RoomsFetch(null, failed = true)
        }
    }

    fun openSession(
        deviceId: String,
        teamCode: String,
        reroll: Boolean,
        authToken: String?,
        userId: String?,
    ): ChatResult<ChatSession> {
        val body = JSONObject()
            .put("deviceId", deviceId)
            .put("team", teamCode)
            .put("reroll", reroll)
        val builder = Request.Builder()
            .url("${base()}/chat/session")
            .post(body.toString().toRequestBody(jsonMedia))
        if (!authToken.isNullOrBlank()) builder.header("Authorization", "Bearer $authToken")
        return call(builder.build()) { json ->
            val token = json.optString("token", "")
            if (token.isBlank()) return@call null
            val loggedIn = json.optBoolean("loggedIn", false)
            ChatSession(
                token = token,
                nickname = json.optString("nickname", ""),
                fixed = json.optBoolean("fixed", false),
                loggedIn = loggedIn,
                expiresAtMs = System.currentTimeMillis() + json.optLong("expiresIn", 43_200L) * 1000L,
                teamCode = teamCode,
                userId = if (loggedIn) userId else null,
            )
        }
    }

    fun registerNickname(nickname: String, authToken: String): ChatResult<String> {
        val request = Request.Builder()
            .url("${base()}/chat/nickname")
            .put(JSONObject().put("nickname", nickname).toString().toRequestBody(jsonMedia))
            .header("Authorization", "Bearer $authToken")
            .build()
        return call(request) { json -> json.optString("nickname", nickname) }
    }

    /** 성공하면 서버가 붙인 글 아이디. */
    fun send(roomId: String, text: String, quick: Boolean, token: String): ChatResult<String> {
        val request = Request.Builder()
            .url("${base()}/chat/rooms/${Uri.encode(roomId)}/messages")
            .post(JSONObject().put("text", text).put("quick", quick).toString().toRequestBody(jsonMedia))
            .header("X-Chat-Token", token)
            .build()
        return call(request) { json -> json.optString("id", "") }
    }

    fun report(roomId: String, messageId: String, reason: String, token: String): ChatResult<Unit> {
        val body = JSONObject()
            .put("roomId", roomId)
            .put("messageId", messageId)
            .put("reason", reason)
        val request = Request.Builder()
            .url("${base()}/chat/reports")
            .post(body.toString().toRequestBody(jsonMedia))
            .header("X-Chat-Token", token)
            .build()
        return call(request) { }
    }

    /**
     * 응답 규칙: 2xx 이고 ok 가 false 가 아니면 성공. 그 밖에는 {ok:false, code, message} 를 읽는다.
     * 형식 검증 실패(FastAPI 422 detail)처럼 code 가 없는 응답은 "invalid" 로 묶는다.
     */
    private fun <T> call(request: Request, onOk: (JSONObject) -> T?): ChatResult<T> {
        return try {
            client.newCall(request).execute().use { response ->
                val json = runCatching { JSONObject(response.body?.string().orEmpty()) }.getOrNull()
                    ?: JSONObject()
                val accepted = response.isSuccessful && json.optBoolean("ok", true)
                if (accepted) {
                    val value = onOk(json)
                    if (value != null) return ChatResult.Ok(value)
                }
                val code = json.optString("code", "").ifBlank {
                    if (response.code == 401) "auth" else "invalid"
                }
                val message = (if (json.isNull("message")) "" else json.optString("message", "")).ifBlank {
                    when (code) {
                        "auth" -> "로그인이 풀렸어요. 다시 로그인해 주세요"
                        else -> "지금은 처리할 수 없어요. 잠시 뒤에 다시 시도해 주세요"
                    }
                }
                ChatResult.Fail(ChatFailure(code, message, json.optInt("retryAfter", 0)))
            }
        } catch (t: Throwable) {
            Log.w(TAG, "request failed: ${t.javaClass.simpleName}")
            ChatResult.Fail(ChatFailure("network", NETWORK_MESSAGE))
        }
    }
}
