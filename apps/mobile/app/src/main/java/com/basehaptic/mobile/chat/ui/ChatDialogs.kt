package com.basehaptic.mobile.chat.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.Message
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.OutlinedTextFieldDefaults
import androidx.compose.material3.Switch
import androidx.compose.material3.SwitchDefaults
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.shadow
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import com.basehaptic.mobile.auth.AuthManager
import com.basehaptic.mobile.auth.AuthState
import com.basehaptic.mobile.chat.CHAT_RIGHTS_CONTACT_EMAIL
import com.basehaptic.mobile.chat.ChatApi
import com.basehaptic.mobile.chat.ChatGame
import com.basehaptic.mobile.chat.ChatMessage
import com.basehaptic.mobile.chat.ChatResult
import com.basehaptic.mobile.chat.ChatRoomInfo
import com.basehaptic.mobile.chat.ChatSessionStore
import com.basehaptic.mobile.data.model.Team
import com.basehaptic.mobile.ui.theme.AppFont
import com.basehaptic.mobile.ui.theme.AppShapes
import com.basehaptic.mobile.ui.theme.AppSpacing
import com.basehaptic.mobile.ui.theme.Gray300
import com.basehaptic.mobile.ui.theme.Gray400
import com.basehaptic.mobile.ui.theme.Gray500
import com.basehaptic.mobile.ui.theme.Gray600
import com.basehaptic.mobile.ui.theme.Gray700
import com.basehaptic.mobile.ui.theme.Gray800
import com.basehaptic.mobile.ui.theme.Gray900
import com.basehaptic.mobile.ui.theme.Gray950
import com.basehaptic.mobile.ui.theme.LocalTeamTheme
import com.basehaptic.mobile.ui.theme.Red400
import com.basehaptic.mobile.ui.theme.Yellow400
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

private val REPORT_REASONS = listOf(
    "abuse" to "협박·괴롭힘",
    "hate" to "혐오 표현",
    "sexual" to "성적인 표현",
    "spam" to "도배·광고",
    "privacy" to "개인정보 노출",
    "other" to "그 밖의 문제",
)

private fun rightsContactText(): String =
    CHAT_RIGHTS_CONTACT_EMAIL.ifBlank { "준비 중이에요 (곧 안내할게요)" }

/** 라이브 경기 상세 오른쪽 아래의 담타존 버튼. 빠따존 버튼(왼쪽 아래)과 같은 모양. */
@Composable
fun ChatLiveEntryButton(
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
) {
    val teamTheme = LocalTeamTheme.current
    Box(
        modifier = modifier
            .padding(end = 16.dp, bottom = 28.dp)
            .size(52.dp)
            .shadow(6.dp, CircleShape)
            .clip(CircleShape)
            .background(Gray950.copy(alpha = 0.92f))
            .border(1.5.dp, teamTheme.navIndicator.copy(alpha = 0.6f), CircleShape)
            .clickable { onClick() },
        contentAlignment = Alignment.Center,
    ) {
        Icon(
            imageVector = Icons.AutoMirrored.Filled.Message,
            contentDescription = "담타존",
            tint = Color.White,
            modifier = Modifier.size(22.dp),
        )
    }
}

/** 처음 들어올 때의 이용 규칙 동의. [requireAgreement] 가 false 면 다시 보기용이다. */
@Composable
fun ChatRulesDialog(
    requireAgreement: Boolean,
    onAgree: () -> Unit,
    onDismiss: () -> Unit,
) {
    AlertDialog(
        onDismissRequest = onDismiss,
        containerColor = Gray900,
        title = { Text(text = "담타존 이용 규칙", style = AppFont.h5Bold, color = Color.White) },
        text = {
            Column(
                modifier = Modifier.verticalScroll(rememberScrollState()),
                verticalArrangement = Arrangement.spacedBy(AppSpacing.md),
            ) {
                RuleItem(
                    "거친 말이 오가는 곳이에요",
                    "경기 보다가 답답할 때 한마디씩 던지고 가는 곳이에요. 욕설이 섞인 글이 보일 수 있어요. " +
                        "보기 불편하면 담타존 설정에서 \"욕 가리기\"를 켜세요.",
                )
                RuleItem("만 14세 이상만 쓸 수 있어요", "만 14세 미만은 이용할 수 없어요.")
                RuleItem(
                    "이런 글은 막아요",
                    "협박, 성적인 표현, 혐오 표현, 전화번호 같은 개인정보, 링크, 다른 채팅방으로 부르는 글, 도배.",
                )
                RuleItem(
                    "신고와 정지",
                    "글을 길게 누르면 신고하거나 그 사람 글을 안 볼 수 있어요. 신고가 쌓인 글은 자동으로 가려지고 " +
                        "쓴 기기는 글쓰기가 정지될 수 있어요. 신고 대응을 위해 글과 작성 기기 정보를 30일 동안 보관해요.",
                )
                RuleItem(
                    "권리 침해 신고",
                    "본인이 언급된 글의 삭제를 요청하려면 여기로 알려 주세요.\n${rightsContactText()}",
                )
            }
        },
        confirmButton = {
            TextButton(onClick = onAgree) {
                Text(
                    text = if (requireAgreement) "동의하고 들어가기" else "확인",
                    style = AppFont.bodyMedium,
                    color = Color.White,
                )
            }
        },
        dismissButton = if (requireAgreement) {
            {
                TextButton(onClick = onDismiss) {
                    Text(text = "돌아가기", style = AppFont.bodyMedium, color = Gray400)
                }
            }
        } else {
            null
        },
    )
}

@Composable
private fun RuleItem(title: String, body: String) {
    Column {
        Text(text = title, style = AppFont.bodyBold, color = Color.White)
        Spacer(modifier = Modifier.height(AppSpacing.xxs))
        Text(text = body, style = AppFont.caption, color = Gray300)
    }
}

/** 응원팀 경기가 아닐 때 어느 방에 앉을지 한 번 고른다. 고르면 그 경기가 끝날 때까지 바꿀 수 없다. */
@Composable
fun ChatSeatPickerDialog(
    game: ChatGame,
    onPick: (ChatRoomInfo) -> Unit,
    onDismiss: () -> Unit,
) {
    AlertDialog(
        onDismissRequest = onDismiss,
        containerColor = Gray900,
        title = { Text(text = "어느 방에 앉을까요?", style = AppFont.h5Bold, color = Color.White) },
        text = {
            Column(verticalArrangement = Arrangement.spacedBy(AppSpacing.sm)) {
                Text(
                    text = "앉은 방에서만 글을 쓸 수 있고, 이 경기가 끝날 때까지 바꿀 수 없어요. 다른 방은 구경만 할 수 있어요.",
                    style = AppFont.caption,
                    color = Gray300,
                )
                game.rooms.filter { it.canEnter }.forEach { room ->
                    DialogRow(text = "${room.name} 방", trailing = "${room.count}명", onClick = { onPick(room) })
                }
            }
        },
        confirmButton = {},
        dismissButton = {
            TextButton(onClick = onDismiss) {
                Text(text = "취소", style = AppFont.bodyMedium, color = Gray400)
            }
        },
    )
}

@Composable
fun ChatMessageActionDialog(
    message: ChatMessage,
    onReport: () -> Unit,
    onBlock: () -> Unit,
    onDismiss: () -> Unit,
) {
    AlertDialog(
        onDismissRequest = onDismiss,
        containerColor = Gray900,
        title = {
            Text(
                text = message.nickname,
                style = AppFont.bodyLgBold,
                color = Color.White,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
            )
        },
        text = {
            Column(verticalArrangement = Arrangement.spacedBy(AppSpacing.sm)) {
                Text(
                    text = message.text,
                    style = AppFont.caption,
                    color = Gray400,
                    maxLines = 2,
                    overflow = TextOverflow.Ellipsis,
                )
                DialogRow(text = "신고", color = Red400, onClick = onReport)
                DialogRow(text = "이 사람 안 보기", onClick = onBlock)
            }
        },
        confirmButton = {},
        dismissButton = {
            TextButton(onClick = onDismiss) {
                Text(text = "닫기", style = AppFont.bodyMedium, color = Gray400)
            }
        },
    )
}

@Composable
fun ChatReportDialog(
    onPick: (reason: String) -> Unit,
    onDismiss: () -> Unit,
) {
    AlertDialog(
        onDismissRequest = onDismiss,
        containerColor = Gray900,
        title = { Text(text = "신고 사유", style = AppFont.h5Bold, color = Color.White) },
        text = {
            Column(verticalArrangement = Arrangement.spacedBy(AppSpacing.sm)) {
                REPORT_REASONS.forEach { (code, label) ->
                    DialogRow(text = label, onClick = { onPick(code) })
                }
            }
        },
        confirmButton = {},
        dismissButton = {
            TextButton(onClick = onDismiss) {
                Text(text = "취소", style = AppFont.bodyMedium, color = Gray400)
            }
        },
    )
}

@Composable
private fun DialogRow(
    text: String,
    onClick: () -> Unit,
    color: Color = Color.White,
    trailing: String? = null,
) {
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .clip(AppShapes.sm)
            .background(Gray800)
            .clickable { onClick() }
            .padding(horizontal = AppSpacing.md, vertical = AppSpacing.md),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Text(text = text, style = AppFont.bodyMedium, color = color, modifier = Modifier.weight(1f))
        if (trailing != null) Text(text = trailing, style = AppFont.caption, color = Gray400)
    }
}

/**
 * 담타존 설정: 닉네임 다시 뽑기, 고정 닉네임(로그인 사용자), 욕 가리기, 안 보기 풀기,
 * 이용 규칙과 권리 침해 신고 연락처.
 */
@Composable
fun ChatSettingsDialog(
    selectedTeam: Team,
    hideRough: Boolean,
    onHideRoughChange: (Boolean) -> Unit,
    blockedCount: Int,
    onClearBlocked: () -> Unit,
    onDismiss: () -> Unit,
) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    val authState by AuthManager.authState.collectAsState()
    val session by ChatSessionStore.session.collectAsState()
    val loggedIn = authState is AuthState.LoggedIn
    var busy by remember { mutableStateOf(false) }
    var status by remember { mutableStateOf<String?>(null) }
    var fixedInput by remember { mutableStateOf("") }
    var showRules by remember { mutableStateOf(false) }

    // 설정을 방 밖(방 목록)에서 열었을 때도 지금 닉네임을 보여 준다.
    LaunchedEffect(loggedIn, selectedTeam) {
        val result = ChatSessionStore.obtain(context, selectedTeam)
        if (result is ChatResult.Fail) status = result.failure.message
    }

    AlertDialog(
        onDismissRequest = onDismiss,
        containerColor = Gray900,
        title = { Text(text = "담타존 설정", style = AppFont.h5Bold, color = Color.White) },
        text = {
            Column(
                modifier = Modifier.verticalScroll(rememberScrollState()),
                verticalArrangement = Arrangement.spacedBy(AppSpacing.md),
            ) {
                // 닉네임
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Column(modifier = Modifier.weight(1f)) {
                        Text(text = "닉네임", style = AppFont.micro, color = Gray500)
                        Text(
                            text = session?.nickname?.ifBlank { null } ?: "불러오는 중…",
                            style = AppFont.bodyLgBold,
                            color = Color.White,
                            maxLines = 1,
                            overflow = TextOverflow.Ellipsis,
                        )
                        if (session?.fixed == true) {
                            Text(text = "고정 닉네임을 쓰는 중이에요", style = AppFont.micro, color = Gray400)
                        }
                    }
                    TextButton(
                        enabled = !busy && session != null && session?.fixed != true,
                        onClick = {
                            busy = true
                            status = null
                            scope.launch {
                                val result = ChatSessionStore.obtain(context, selectedTeam, reroll = true)
                                if (result is ChatResult.Fail) status = result.failure.message
                                busy = false
                            }
                        },
                    ) {
                        Text(text = "다시 뽑기", style = AppFont.bodyMedium)
                    }
                }

                HorizontalDivider(color = Gray800)

                // 고정 닉네임
                Text(text = "고정 닉네임", style = AppFont.bodyBold, color = Color.White)
                if (!loggedIn) {
                    Text(
                        text = "로그인하면 나만 쓰는 고정 닉네임을 정할 수 있어요. 로그인은 앱 설정에서 할 수 있어요.",
                        style = AppFont.caption,
                        color = Gray400,
                    )
                } else {
                    Text(
                        text = "2~10자, 한글·영문·숫자·밑줄. 선수·구단·운영자로 보이는 이름은 쓸 수 없어요.",
                        style = AppFont.caption,
                        color = Gray400,
                    )
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        OutlinedTextField(
                            value = fixedInput,
                            onValueChange = { next -> if (next.length <= 10) fixedInput = next.trim() },
                            singleLine = true,
                            enabled = !busy,
                            placeholder = {
                                Text(
                                    text = if (session?.fixed == true) "바꿀 닉네임" else "닉네임",
                                    style = AppFont.body,
                                    color = Gray600,
                                )
                            },
                            textStyle = AppFont.bodyLg,
                            shape = AppShapes.md,
                            colors = OutlinedTextFieldDefaults.colors(
                                focusedTextColor = Color.White,
                                unfocusedTextColor = Color.White,
                                cursorColor = Color.White,
                                focusedBorderColor = Gray600,
                                unfocusedBorderColor = Gray700,
                                focusedContainerColor = Gray950,
                                unfocusedContainerColor = Gray950,
                                disabledContainerColor = Gray950,
                            ),
                            modifier = Modifier.weight(1f),
                        )
                        TextButton(
                            enabled = !busy && fixedInput.length >= 2,
                            onClick = {
                                busy = true
                                status = null
                                scope.launch {
                                    val authToken = ChatSessionStore.authToken()
                                    if (authToken == null) {
                                        status = "로그인이 풀렸어요. 다시 로그인해 주세요"
                                    } else {
                                        val saved = withContext(Dispatchers.IO) {
                                            ChatApi.registerNickname(fixedInput, authToken)
                                        }
                                        when (saved) {
                                            is ChatResult.Ok -> {
                                                // 토큰에 새 닉네임이 들어가도록 입장 토큰을 다시 받는다.
                                                val renewed = ChatSessionStore.obtain(context, selectedTeam, force = true)
                                                status = if (renewed is ChatResult.Ok) {
                                                    fixedInput = ""
                                                    "고정 닉네임을 등록했어요"
                                                } else {
                                                    "등록했어요. 방에 다시 들어오면 적용돼요"
                                                }
                                            }
                                            is ChatResult.Fail -> status = saved.failure.message
                                        }
                                    }
                                    busy = false
                                }
                            },
                        ) {
                            Text(text = "등록", style = AppFont.bodyMedium)
                        }
                    }
                }
                status?.let { Text(text = it, style = AppFont.caption, color = Yellow400) }

                HorizontalDivider(color = Gray800)

                // 욕 가리기
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Column(modifier = Modifier.weight(1f)) {
                        Text(text = "욕 가리기", style = AppFont.bodyBold, color = Color.White)
                        Text(text = "거친 말이 들어간 글을 가려서 보여 줘요", style = AppFont.caption, color = Gray400)
                    }
                    Switch(
                        checked = hideRough,
                        onCheckedChange = onHideRoughChange,
                        colors = SwitchDefaults.colors(
                            checkedTrackColor = LocalTeamTheme.current.navIndicator,
                            uncheckedTrackColor = Gray700,
                            uncheckedBorderColor = Gray700,
                        ),
                    )
                }

                if (blockedCount > 0) {
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Text(
                            text = "안 보기로 한 사람 ${blockedCount}명",
                            style = AppFont.body,
                            color = Gray300,
                            modifier = Modifier.weight(1f),
                        )
                        TextButton(onClick = onClearBlocked) {
                            Text(text = "모두 풀기", style = AppFont.bodyMedium)
                        }
                    }
                }

                HorizontalDivider(color = Gray800)

                TextButton(onClick = { showRules = true }) {
                    Text(text = "이용 규칙 보기", style = AppFont.bodyMedium)
                }
                Column {
                    Text(text = "권리 침해 신고 연락처", style = AppFont.bodyBold, color = Color.White)
                    Text(
                        text = "본인이 언급된 글의 삭제를 요청할 수 있어요.\n${rightsContactText()}",
                        style = AppFont.caption,
                        color = Gray400,
                    )
                }
            }
        },
        confirmButton = {
            TextButton(onClick = onDismiss) {
                Text(text = "닫기", style = AppFont.bodyMedium, color = Color.White)
            }
        },
    )

    if (showRules) {
        ChatRulesDialog(
            requireAgreement = false,
            onAgree = { showRules = false },
            onDismiss = { showRules = false },
        )
    }
}
