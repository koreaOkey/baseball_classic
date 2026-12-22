package com.basehaptic.mobile.chat.ui

import android.app.Activity
import android.content.Context
import android.content.ContextWrapper
import android.os.SystemClock
import android.provider.Settings
import android.view.WindowManager
import androidx.compose.animation.core.Animatable
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.snap
import androidx.compose.animation.core.tween
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.consumeWindowInsets
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.navigationBars
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.wrapContentHeight
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material.icons.automirrored.filled.Send
import androidx.compose.material.icons.filled.Lock
import androidx.compose.material.icons.filled.Settings
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.OutlinedTextFieldDefaults
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.key
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clipToBounds
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import androidx.lifecycle.compose.LocalLifecycleOwner
import com.basehaptic.mobile.chat.CHAT_ITEM_LIFETIME_MS
import com.basehaptic.mobile.chat.CHAT_MAX_ITEMS_ON_SCREEN
import com.basehaptic.mobile.chat.ChatCard
import com.basehaptic.mobile.chat.ChatFlowItem
import com.basehaptic.mobile.chat.ChatGame
import com.basehaptic.mobile.chat.ChatLink
import com.basehaptic.mobile.chat.ChatMessage
import com.basehaptic.mobile.chat.ChatPrefs
import com.basehaptic.mobile.chat.ChatRoomController
import com.basehaptic.mobile.chat.ChatRoomInfo
import com.basehaptic.mobile.chat.ChatRoomUi
import com.basehaptic.mobile.chat.ChatSessionStore
import com.basehaptic.mobile.data.model.Team
import com.basehaptic.mobile.ui.theme.AppFont
import com.basehaptic.mobile.ui.theme.AppShapes
import com.basehaptic.mobile.ui.theme.AppSpacing
import com.basehaptic.mobile.ui.theme.Blue400
import com.basehaptic.mobile.ui.theme.Gray200
import com.basehaptic.mobile.ui.theme.Gray300
import com.basehaptic.mobile.ui.theme.Gray400
import com.basehaptic.mobile.ui.theme.Gray500
import com.basehaptic.mobile.ui.theme.Gray600
import com.basehaptic.mobile.ui.theme.Gray700
import com.basehaptic.mobile.ui.theme.Gray800
import com.basehaptic.mobile.ui.theme.Gray900
import com.basehaptic.mobile.ui.theme.Gray950
import com.basehaptic.mobile.ui.theme.LocalTeamTheme
import com.basehaptic.mobile.ui.theme.Red500
import com.basehaptic.mobile.ui.theme.Yellow400
import com.basehaptic.mobile.ui.theme.Yellow500
import kotlinx.coroutines.delay

private const val FADE_OUT_MS = 2_000
private const val RISE_IN_MS = 260

/**
 * 담타존 채팅 화면. 다크 전용.
 * 위에서부터 점수·이닝 한 줄, 인원수·한숨 횟수, 흘러가는 글, 빠른 문구, 입력란.
 * 연결은 이 화면이 시작(STARTED) 상태인 동안에만 유지하고, 정지되거나 화면을 떠나면 바로 끊는다.
 */
@Composable
fun ChatRoomScreen(
    selectedTeam: Team,
    wsBase: String,
    maxLength: Int,
    game: ChatGame,
    room: ChatRoomInfo,
    claimSeat: Boolean,
    canOpenVenting: Boolean,
    onBack: () -> Unit,
    onOpenVenting: () -> Unit,
) {
    val context = LocalContext.current
    val lifecycleOwner = LocalLifecycleOwner.current
    val scope = rememberCoroutineScope()
    val controller = remember(room.id, claimSeat, selectedTeam) {
        ChatRoomController(
            context = context,
            scope = scope,
            team = selectedTeam,
            wsBase = wsBase,
            roomId = room.id,
            claimSeat = claimSeat,
        )
    }

    // 화면이 보일 때만 연결한다. addObserver 는 현재 상태까지의 이벤트를 다시 보내 주므로
    // 이미 시작 상태면 바로 ON_START 가 온다.
    DisposableEffect(lifecycleOwner, controller) {
        val observer = LifecycleEventObserver { _, event ->
            when (event) {
                Lifecycle.Event.ON_START -> controller.start()
                Lifecycle.Event.ON_STOP -> controller.stop()
                else -> Unit
            }
        }
        lifecycleOwner.lifecycle.addObserver(observer)
        onDispose {
            lifecycleOwner.lifecycle.removeObserver(observer)
            controller.stop()
        }
    }

    // 입력란이 키보드에 가리지 않게 이 화면에서만 창 크기를 줄이는 방식으로 바꾼다(Android 14 이하).
    DisposableEffect(Unit) {
        val window = context.findActivity()?.window
        val previous = window?.attributes?.softInputMode
        window?.setSoftInputMode(WindowManager.LayoutParams.SOFT_INPUT_ADJUST_RESIZE)
        onDispose {
            if (window != null && previous != null) window.setSoftInputMode(previous)
        }
    }

    val motionEnabled = remember { systemAnimationsEnabled(context) }
    var hideRough by remember { mutableStateOf(ChatPrefs.hideRough(context)) }
    var showSettings by remember { mutableStateOf(false) }
    var actionTarget by remember { mutableStateOf<ChatMessage?>(null) }
    var reportTarget by remember { mutableStateOf<ChatMessage?>(null) }
    val session by ChatSessionStore.session.collectAsState()
    val ui = controller.ui

    Column(
        modifier = Modifier
            .fillMaxSize()
            .background(Gray950)
            // Android 15+ 는 화면 끝까지 그리는 방식이 강제라 창 크기가 줄지 않는다. 그때는 키보드 높이만큼
            // 직접 띄운다(내비게이션 바 높이는 바깥 Scaffold 가 이미 띄웠으므로 뺀다). 그 이전 버전은
            // 위의 창 크기 조절이 처리하고 이 값은 0 이다.
            .consumeWindowInsets(WindowInsets.navigationBars)
            .imePadding()
    ) {
        RoomTopBar(
            title = if (room.side == "ALL") "${game.awayName} vs ${game.homeName}" else "${room.name} 방",
            nickname = session?.nickname,
            onBack = onBack,
            onSettings = { showSettings = true },
        )
        ScoreLine(game = game, ui = ui)
        StatsLine(ui = ui)

        Box(
            modifier = Modifier
                .weight(1f)
                .fillMaxWidth()
        ) {
            if (ui.closeReason != null) {
                ClosedPanel(
                    reason = ui.closeReason,
                    message = ui.closeMessage,
                    showVenting = ui.lost && canOpenVenting,
                    onRetry = { controller.retry() },
                    onBack = onBack,
                    onOpenVenting = onOpenVenting,
                )
            } else {
                ChatFlow(
                    items = ui.items,
                    hideRough = hideRough,
                    showTeam = room.side == "ALL",
                    mySender = controller.mySender,
                    motionEnabled = motionEnabled,
                    onLongPress = { message -> actionTarget = message },
                    modifier = Modifier
                        .fillMaxSize()
                        .padding(horizontal = AppSpacing.lg),
                )
                if (ui.link == ChatLink.CONNECTING || ui.link == ChatLink.RECONNECTING) {
                    Surface(
                        modifier = Modifier
                            .align(Alignment.TopCenter)
                            .padding(top = AppSpacing.sm),
                        shape = AppShapes.pill,
                        color = Gray800,
                    ) {
                        Text(
                            text = if (ui.link == ChatLink.CONNECTING) "들어가는 중…" else "다시 연결하는 중…",
                            style = AppFont.micro,
                            color = Gray300,
                            modifier = Modifier.padding(horizontal = AppSpacing.md, vertical = AppSpacing.xs),
                        )
                    }
                } else if (ui.link == ChatLink.LIVE && ui.items.isEmpty()) {
                    Text(
                        text = "아직 조용해요. 먼저 한마디 던져 보세요.",
                        style = AppFont.body,
                        color = Gray600,
                        modifier = Modifier.align(Alignment.Center),
                    )
                }
            }
        }

        if (ui.closeReason == null) {
            controller.notice?.let { notice ->
                Text(
                    text = notice,
                    style = AppFont.caption,
                    color = Yellow400,
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(horizontal = AppSpacing.lg, vertical = AppSpacing.xs),
                )
            }
            ComposerArea(
                controller = controller,
                ui = ui,
                maxLength = maxLength,
            )
        }
    }

    actionTarget?.let { target ->
        ChatMessageActionDialog(
            message = target,
            onReport = {
                actionTarget = null
                reportTarget = target
            },
            onBlock = {
                actionTarget = null
                controller.block(target.sender)
            },
            onDismiss = { actionTarget = null },
        )
    }
    reportTarget?.let { target ->
        ChatReportDialog(
            onPick = { reason ->
                reportTarget = null
                controller.report(target.id, reason)
            },
            onDismiss = { reportTarget = null },
        )
    }
    if (showSettings) {
        ChatSettingsDialog(
            selectedTeam = selectedTeam,
            hideRough = hideRough,
            onHideRoughChange = { enabled ->
                hideRough = enabled
                ChatPrefs.setHideRough(context, enabled)
            },
            blockedCount = controller.blockedCount,
            onClearBlocked = { controller.clearBlocked() },
            onDismiss = { showSettings = false },
        )
    }
}

@Composable
private fun RoomTopBar(
    title: String,
    nickname: String?,
    onBack: () -> Unit,
    onSettings: () -> Unit,
) {
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .padding(horizontal = AppSpacing.xs, vertical = AppSpacing.xs),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        IconButton(onClick = onBack) {
            Icon(
                imageVector = Icons.AutoMirrored.Filled.ArrowBack,
                contentDescription = "뒤로",
                tint = Color.White,
            )
        }
        Column(modifier = Modifier.weight(1f)) {
            Text(
                text = title,
                style = AppFont.bodyLgBold,
                color = Color.White,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
            )
            Text(
                text = if (nickname.isNullOrBlank()) "담타존" else "담타존 · $nickname",
                style = AppFont.micro,
                color = Gray500,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
            )
        }
        IconButton(onClick = onSettings) {
            Icon(
                imageVector = Icons.Default.Settings,
                contentDescription = "담타존 설정",
                tint = Gray300,
            )
        }
    }
}

@Composable
private fun ScoreLine(game: ChatGame, ui: ChatRoomUi) {
    val score = ui.score
    val home = score?.home ?: game.homeScore
    val away = score?.away ?: game.awayScore
    val status = score?.status?.ifBlank { null } ?: game.status
    val inning = score?.inning?.ifBlank { null } ?: game.inning
    val tail = when (status.uppercase()) {
        "FINISHED" -> "경기 종료"
        "SCHEDULED" -> game.startTime.ifBlank { "경기 전" }
        else -> inning
    }
    Surface(
        modifier = Modifier
            .fillMaxWidth()
            .padding(horizontal = AppSpacing.lg),
        shape = AppShapes.md,
        color = Gray900,
    ) {
        Text(
            text = buildString {
                append("${game.awayName} $away : $home ${game.homeName}")
                if (tail.isNotBlank()) append("  ·  $tail")
            },
            style = AppFont.bodySemibold,
            color = Color.White,
            textAlign = TextAlign.Center,
            maxLines = 1,
            overflow = TextOverflow.Ellipsis,
            modifier = Modifier.padding(horizontal = AppSpacing.md, vertical = AppSpacing.sm),
        )
    }
}

@Composable
private fun StatsLine(ui: ChatRoomUi) {
    Text(
        text = "지금 ${ui.count}명  ·  최근 1분 한숨 ${ui.sighs}번",
        style = AppFont.micro,
        color = Gray500,
        textAlign = TextAlign.Center,
        modifier = Modifier
            .fillMaxWidth()
            .padding(top = AppSpacing.sm, bottom = AppSpacing.xs),
    )
}

/**
 * 흘러가는 한마디. 말풍선 없이 아래에서 나타나고, 위로 밀려 올라갈수록 흐려지며,
 * 일정 시간이 지나면 사라진다. 지난 글 스크롤은 없다.
 */
@Composable
private fun ChatFlow(
    items: List<ChatFlowItem>,
    hideRough: Boolean,
    showTeam: Boolean,
    mySender: String?,
    motionEnabled: Boolean,
    onLongPress: (ChatMessage) -> Unit,
    modifier: Modifier = Modifier,
) {
    val shown = if (items.size > CHAT_MAX_ITEMS_ON_SCREEN) items.takeLast(CHAT_MAX_ITEMS_ON_SCREEN) else items
    Box(
        modifier = modifier.clipToBounds(),
        contentAlignment = Alignment.BottomStart,
    ) {
        Column(
            modifier = Modifier
                .fillMaxWidth()
                .wrapContentHeight(align = Alignment.Bottom, unbounded = true)
                .padding(bottom = AppSpacing.sm),
            verticalArrangement = Arrangement.spacedBy(AppSpacing.sm),
        ) {
            shown.forEachIndexed { index, item ->
                key(item.key) {
                    FlowRow(
                        item = item,
                        fromBottom = shown.lastIndex - index,
                        motionEnabled = motionEnabled,
                    ) { visible ->
                        val message = item.message
                        val card = item.card
                        if (message != null) {
                            val mine = mySender != null && message.sender == mySender
                            MessageLine(
                                message = message,
                                hidden = hideRough && message.rough,
                                showTeam = showTeam,
                                mine = mine,
                                onLongPress = { if (!mine && visible()) onLongPress(message) },
                            )
                        } else if (card != null) {
                            EventCardLine(card)
                        }
                    }
                }
            }
        }
    }
}

@Composable
private fun FlowRow(
    item: ChatFlowItem,
    fromBottom: Int,
    motionEnabled: Boolean,
    content: @Composable (visible: () -> Boolean) -> Unit,
) {
    val rise = remember { Animatable(if (motionEnabled && item.animateIn) 0f else 1f) }
    val life = remember { Animatable(1f) }
    LaunchedEffect(Unit) {
        if (rise.value < 1f) rise.animateTo(1f, tween(RISE_IN_MS))
    }
    LaunchedEffect(Unit) {
        val remaining = CHAT_ITEM_LIFETIME_MS - FADE_OUT_MS - (SystemClock.elapsedRealtime() - item.at)
        if (remaining > 0) delay(remaining)
        if (motionEnabled) life.animateTo(0f, tween(FADE_OUT_MS)) else life.snapTo(0f)
    }
    val depth = animateFloatAsState(
        targetValue = depthAlpha(fromBottom),
        animationSpec = if (motionEnabled) tween(300) else snap(),
        label = "chatDepth",
    )
    // 불투명도와 위치만 바꾼다(레이어 단계에서만 다시 그림 → 재구성 없음).
    Box(
        modifier = Modifier
            .fillMaxWidth()
            .graphicsLayer {
                alpha = depth.value * rise.value * life.value
                translationY = (1f - rise.value) * 14.dp.toPx()
            }
    ) {
        content { life.value > 0.2f }
    }
}

/** 아래 3줄은 또렷하게, 그 위로는 한 줄마다 흐려진다. */
private fun depthAlpha(fromBottom: Int): Float =
    if (fromBottom <= 2) 1f else (1f - (fromBottom - 2) * 0.1f).coerceAtLeast(0.1f)

@Composable
private fun MessageLine(
    message: ChatMessage,
    hidden: Boolean,
    showTeam: Boolean,
    mine: Boolean,
    onLongPress: () -> Unit,
) {
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .pointerInput(message.id, mine) {
                detectTapGestures(onLongPress = { onLongPress() })
            },
        verticalAlignment = Alignment.Top,
    ) {
        Text(
            text = buildString {
                if (showTeam && message.team.isNotBlank()) append("[${teamLabel(message.team)}] ")
                append(message.nickname)
            },
            style = if (message.fixed) AppFont.captionBold else AppFont.captionMedium,
            color = when {
                mine -> Blue400
                message.fixed -> Gray200
                else -> Gray400
            },
            maxLines = 1,
            modifier = Modifier.padding(top = 2.dp),
        )
        Spacer(modifier = Modifier.width(AppSpacing.sm))
        Text(
            text = if (hidden) "가려진 글" else message.text,
            style = AppFont.bodyLg,
            color = if (hidden) Gray600 else Color.White,
            modifier = Modifier.weight(1f),
        )
    }
}

@Composable
private fun EventCardLine(card: ChatCard) {
    Surface(
        shape = AppShapes.sm,
        color = Yellow500.copy(alpha = 0.08f),
        border = BorderStroke(1.dp, Yellow500.copy(alpha = 0.35f)),
    ) {
        Text(
            text = card.text,
            style = AppFont.captionBold,
            color = Yellow400,
            modifier = Modifier.padding(horizontal = AppSpacing.md, vertical = AppSpacing.xs),
        )
    }
}

@Composable
private fun ComposerArea(
    controller: ChatRoomController,
    ui: ChatRoomUi,
    maxLength: Int,
) {
    val teamTheme = LocalTeamTheme.current
    var text by rememberSaveable { mutableStateOf("") }

    // 도배로 쉬는 동안만 1초마다 남은 시간을 다시 센다.
    var now by remember { mutableStateOf(SystemClock.elapsedRealtime()) }
    val mutedUntil = controller.mutedUntil
    LaunchedEffect(mutedUntil) {
        now = SystemClock.elapsedRealtime()
        while (now < mutedUntil) {
            delay(1_000)
            now = SystemClock.elapsedRealtime()
        }
    }
    val mutedSeconds = ((mutedUntil - now + 999) / 1000).coerceAtLeast(0)

    val lockText = when {
        ui.link != ChatLink.LIVE -> null
        controller.banned -> "이 경기에서는 글을 보낼 수 없어요"
        ui.roomStatus != "open" -> "잠시 멈췄어요. 지금은 읽기만 할 수 있어요"
        !controller.writable -> "구경 중이에요. 이 방에서는 읽기만 할 수 있어요"
        mutedSeconds > 0 -> "${mutedSeconds}초 뒤에 다시 보낼 수 있어요"
        else -> null
    }
    val enabled = ui.link == ChatLink.LIVE && lockText == null

    Column(
        modifier = Modifier
            .fillMaxWidth()
            .background(Gray900)
            .padding(horizontal = AppSpacing.md, vertical = AppSpacing.sm),
    ) {
        if (lockText != null) {
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(vertical = AppSpacing.sm),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.Center,
            ) {
                Icon(
                    imageVector = Icons.Default.Lock,
                    contentDescription = null,
                    tint = Gray500,
                    modifier = Modifier
                        .padding(end = AppSpacing.xs)
                        .height(AppSpacing.lg),
                )
                Text(text = lockText, style = AppFont.caption, color = Gray400)
            }
        }
        if (ui.quickPhrases.isNotEmpty()) {
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .horizontalScroll(rememberScrollState()),
                horizontalArrangement = Arrangement.spacedBy(AppSpacing.sm),
            ) {
                ui.quickPhrases.forEach { phrase ->
                    Surface(
                        shape = AppShapes.pill,
                        color = if (enabled) Gray800 else Gray800.copy(alpha = 0.4f),
                        modifier = Modifier.clickable(enabled = enabled && !controller.sending) {
                            controller.send(phrase, quick = true)
                        },
                    ) {
                        Text(
                            text = phrase,
                            style = AppFont.captionMedium,
                            color = if (enabled) Gray200 else Gray600,
                            modifier = Modifier.padding(horizontal = AppSpacing.md, vertical = AppSpacing.sm),
                        )
                    }
                }
            }
            Spacer(modifier = Modifier.height(AppSpacing.sm))
        }
        Row(verticalAlignment = Alignment.CenterVertically) {
            val submit = {
                controller.send(text, quick = false, onAccepted = { text = "" })
            }
            OutlinedTextField(
                value = text,
                onValueChange = { next ->
                    val singleLine = next.replace('\n', ' ')
                    if (singleLine.length <= maxLength) text = singleLine
                },
                enabled = enabled,
                singleLine = true,
                placeholder = {
                    Text(
                        text = if (enabled) "한마디 (${maxLength}자까지)" else "지금은 쓸 수 없어요",
                        style = AppFont.body,
                        color = Gray600,
                    )
                },
                textStyle = AppFont.bodyLg,
                shape = AppShapes.md,
                keyboardOptions = KeyboardOptions(imeAction = ImeAction.Send),
                keyboardActions = KeyboardActions(onSend = { submit() }),
                colors = OutlinedTextFieldDefaults.colors(
                    focusedTextColor = Color.White,
                    unfocusedTextColor = Color.White,
                    disabledTextColor = Gray600,
                    cursorColor = Color.White,
                    focusedBorderColor = Gray600,
                    unfocusedBorderColor = Gray700,
                    disabledBorderColor = Gray800,
                    focusedContainerColor = Gray950,
                    unfocusedContainerColor = Gray950,
                    disabledContainerColor = Gray950,
                ),
                modifier = Modifier.weight(1f),
            )
            Text(
                text = "${text.length}/$maxLength",
                style = AppFont.tiny,
                color = Gray500,
                modifier = Modifier.padding(horizontal = AppSpacing.sm),
            )
            IconButton(
                onClick = submit,
                enabled = enabled && text.isNotBlank() && !controller.sending,
            ) {
                Icon(
                    imageVector = Icons.AutoMirrored.Filled.Send,
                    contentDescription = "보내기",
                    tint = if (enabled && text.isNotBlank()) teamTheme.navIndicator else Gray600,
                )
            }
        }
    }
}

@Composable
private fun ClosedPanel(
    reason: String,
    message: String?,
    showVenting: Boolean,
    onRetry: () -> Unit,
    onBack: () -> Unit,
    onOpenVenting: () -> Unit,
) {
    val (title, body) = when (reason) {
        "closed" -> "방이 닫혔어요" to (if (showVenting) "오늘은 졌네요. 남은 건 빠따존에서 풀고 가세요." else "경기가 끝나 이 방은 문을 닫았어요.")
        "off" -> "지금은 닫혀 있어요" to "담타존이 잠시 쉬고 있어요."
        "full" -> "지금은 자리가 찼어요" to "잠시 뒤에 다시 들어와 주세요."
        else -> "방에 들어갈 수 없어요" to (message ?: "잠시 뒤에 다시 시도해 주세요.")
    }
    Column(
        modifier = Modifier
            .fillMaxSize()
            .padding(AppSpacing.xxl),
        verticalArrangement = Arrangement.Center,
        horizontalAlignment = Alignment.CenterHorizontally,
    ) {
        Text(text = title, style = AppFont.h4Bold, color = Color.White)
        Spacer(modifier = Modifier.height(AppSpacing.sm))
        Text(text = body, style = AppFont.body, color = Gray400, textAlign = TextAlign.Center)
        Spacer(modifier = Modifier.height(AppSpacing.xxl))
        if (showVenting) {
            Button(
                onClick = onOpenVenting,
                colors = ButtonDefaults.buttonColors(containerColor = Red500, contentColor = Color.White),
                shape = AppShapes.md,
                modifier = Modifier
                    .fillMaxWidth()
                    .height(AppSpacing.buttonHeight),
            ) {
                Text(text = "빠따존 가기", style = AppFont.bodyLgMedium)
            }
            Spacer(modifier = Modifier.height(AppSpacing.sm))
        }
        if (reason == "full") {
            Button(
                onClick = onRetry,
                colors = ButtonDefaults.buttonColors(containerColor = Gray800, contentColor = Color.White),
                shape = AppShapes.md,
                modifier = Modifier
                    .fillMaxWidth()
                    .height(AppSpacing.buttonHeight),
            ) {
                Text(text = "다시 시도", style = AppFont.bodyLgMedium)
            }
            Spacer(modifier = Modifier.height(AppSpacing.sm))
        }
        TextButton(onClick = onBack) {
            Text(text = "돌아가기", style = AppFont.bodyMedium, color = Gray300)
        }
    }
}

private fun teamLabel(raw: String): String {
    val team = Team.fromString(raw.uppercase())
    return if (team == Team.NONE) raw else team.clubName
}

/** 시스템 "애니메이션 끄기"(애니메이터 길이 배율 0)면 false. */
private fun systemAnimationsEnabled(context: Context): Boolean =
    Settings.Global.getFloat(context.contentResolver, Settings.Global.ANIMATOR_DURATION_SCALE, 1f) > 0f

private tailrec fun Context.findActivity(): Activity? = when (this) {
    is Activity -> this
    is ContextWrapper -> baseContext.findActivity()
    else -> null
}
