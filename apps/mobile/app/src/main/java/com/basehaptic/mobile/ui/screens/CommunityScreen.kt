package com.basehaptic.mobile.ui.screens

import androidx.activity.compose.BackHandler
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.ChevronRight
import androidx.compose.material.icons.filled.Settings
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.SideEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.compose.LocalLifecycleOwner
import androidx.lifecycle.repeatOnLifecycle
import com.basehaptic.mobile.chat.ChatAvailability
import com.basehaptic.mobile.chat.ChatGame
import com.basehaptic.mobile.chat.ChatPrefs
import com.basehaptic.mobile.chat.ChatRoomInfo
import com.basehaptic.mobile.chat.ChatRoomList
import com.basehaptic.mobile.chat.ChatVentingBridge
import com.basehaptic.mobile.chat.ui.ChatRoomScreen
import com.basehaptic.mobile.chat.ui.ChatRulesDialog
import com.basehaptic.mobile.chat.ui.ChatSeatPickerDialog
import com.basehaptic.mobile.chat.ui.ChatSettingsDialog
import com.basehaptic.mobile.data.model.Team
import com.basehaptic.mobile.ui.theme.AppFont
import com.basehaptic.mobile.ui.theme.AppShapes
import com.basehaptic.mobile.ui.theme.AppSpacing
import com.basehaptic.mobile.ui.theme.Gray300
import com.basehaptic.mobile.ui.theme.Gray400
import com.basehaptic.mobile.ui.theme.Gray500
import com.basehaptic.mobile.ui.theme.Gray600
import com.basehaptic.mobile.ui.theme.Gray800
import com.basehaptic.mobile.ui.theme.Gray900
import com.basehaptic.mobile.ui.theme.Gray950
import com.basehaptic.mobile.ui.theme.LocalTeamTheme
import com.basehaptic.mobile.ui.theme.Red400
import com.basehaptic.mobile.venting.VentingFeatureFlag
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch

private const val ROOM_LIST_REFRESH_MS = 30_000L

/** 들어가려는 방. [room] 이 null 이면 그 경기의 내 방으로 간다. */
private data class ChatEntryRequest(
    val game: ChatGame,
    val room: ChatRoomInfo?,
    val fromLiveDetail: Boolean,
)

private data class ChatOpenRoom(
    val game: ChatGame,
    val room: ChatRoomInfo,
    val claimSeat: Boolean,
    val fromLiveDetail: Boolean,
)

/**
 * 커뮤니티 탭 = 담타존 방 목록. 방을 고르면 같은 탭 안에서 채팅 화면으로 바뀐다.
 *
 * - 방 목록은 이 탭이 보이는(STARTED) 동안, 방 안에 있지 않을 때만 30초마다 일반 조회한다.
 * - [entryGameId] 는 라이브 경기 상세의 담타존 버튼으로 들어온 경우. 그 경기의 내 방을 바로 열고,
 *   뒤로 가면 [onExit] 로 보고 있던 경기 상세로 돌아간다.
 */
@Composable
fun CommunityScreen(
    selectedTeam: Team,
    entryGameId: String? = null,
    onEntryConsumed: () -> Unit = {},
    onExit: () -> Unit = {},
    onRoomOpenChanged: (Boolean) -> Unit = {},
) {
    val context = LocalContext.current
    val lifecycleOwner = LocalLifecycleOwner.current
    val scope = rememberCoroutineScope()
    val roomList by ChatAvailability.rooms.collectAsState()

    var openRoom by remember { mutableStateOf<ChatOpenRoom?>(null) }
    var rulesFor by remember { mutableStateOf<ChatEntryRequest?>(null) }
    var seatPickerFor by remember { mutableStateOf<ChatEntryRequest?>(null) }
    var showSettings by remember { mutableStateOf(false) }
    var hideRough by remember { mutableStateOf(ChatPrefs.hideRough(context)) }
    var blockedCount by remember { mutableStateOf(ChatPrefs.blockedSenders(context).size) }

    val inRoom = openRoom != null
    SideEffect { onRoomOpenChanged(inRoom) }
    DisposableEffect(Unit) {
        onDispose { onRoomOpenChanged(false) }
    }

    LaunchedEffect(selectedTeam, inRoom, lifecycleOwner) {
        if (inRoom) return@LaunchedEffect
        lifecycleOwner.repeatOnLifecycle(Lifecycle.State.STARTED) {
            while (true) {
                ChatAvailability.refresh(selectedTeam, tolerant = true)
                delay(ROOM_LIST_REFRESH_MS)
            }
        }
    }

    fun cancelEntry(request: ChatEntryRequest) {
        if (request.fromLiveDetail) onExit()
    }

    fun enter(request: ChatEntryRequest) {
        if (!ChatPrefs.rulesAgreed(context)) {
            rulesFor = request
            return
        }
        val game = request.game
        val merged = game.rooms.firstOrNull { it.side == "ALL" && it.canEnter }
        if (merged != null) {
            openRoom = ChatOpenRoom(game, merged, claimSeat = true, fromLiveDetail = request.fromLiveDetail)
            return
        }
        val seatRoom = seatRoomOf(game, selectedTeam, ChatPrefs.seat(context, game.gameId))
        if (seatRoom == null) {
            seatPickerFor = request
            return
        }
        val target = (request.room ?: seatRoom).takeIf { it.canEnter }
        if (target == null) {
            cancelEntry(request)
            return
        }
        openRoom = ChatOpenRoom(
            game = game,
            room = target,
            claimSeat = target.id == seatRoom.id,
            fromLiveDetail = request.fromLiveDetail,
        )
    }

    // 라이브 경기 상세에서 넘어온 경우: 방 목록이 준비되면 그 경기의 내 방을 바로 연다.
    LaunchedEffect(entryGameId, roomList) {
        val gameId = entryGameId ?: return@LaunchedEffect
        val list = roomList ?: return@LaunchedEffect
        onEntryConsumed()
        val game = list.game(gameId)
        if (game != null && game.state == "open") {
            enter(ChatEntryRequest(game, room = null, fromLiveDetail = true))
        }
    }

    val current = openRoom
    val list = roomList
    if (current != null && list != null) {
        BackHandler {
            openRoom = null
            if (current.fromLiveDetail) onExit()
        }
        ChatRoomScreen(
            selectedTeam = selectedTeam,
            wsBase = list.ws,
            maxLength = list.maxLength,
            game = current.game,
            room = current.room,
            claimSeat = current.claimSeat,
            // 빠따존은 응원팀이 뛴 경기에서만 열린다.
            canOpenVenting = current.game.mine && current.claimSeat && VentingFeatureFlag.isEnabled(context),
            onBack = {
                openRoom = null
                if (current.fromLiveDetail) onExit()
            },
            onOpenVenting = {
                scope.launch { ChatVentingBridge.open(context, current.game.gameId, selectedTeam) }
            },
        )
    } else {
        ChatRoomListContent(
            list = list,
            selectedTeam = selectedTeam,
            seatOf = { game -> seatRoomOf(game, selectedTeam, ChatPrefs.seat(context, game.gameId)) },
            onOpenRoom = { game, room -> enter(ChatEntryRequest(game, room, fromLiveDetail = false)) },
            onSettings = {
                blockedCount = ChatPrefs.blockedSenders(context).size
                showSettings = true
            },
        )
    }

    rulesFor?.let { request ->
        ChatRulesDialog(
            requireAgreement = true,
            onAgree = {
                ChatPrefs.setRulesAgreed(context)
                rulesFor = null
                enter(request)
            },
            onDismiss = {
                // 동의하지 않으면 들어오기 전 화면으로.
                rulesFor = null
                cancelEntry(request)
            },
        )
    }
    seatPickerFor?.let { request ->
        ChatSeatPickerDialog(
            game = request.game,
            onPick = { room ->
                ChatPrefs.setSeat(context, request.game.gameId, room.id)
                seatPickerFor = null
                enter(request.copy(room = room))
            },
            onDismiss = {
                seatPickerFor = null
                cancelEntry(request)
            },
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
            blockedCount = blockedCount,
            onClearBlocked = {
                ChatPrefs.clearBlockedSenders(context)
                blockedCount = 0
            },
            onDismiss = { showSettings = false },
        )
    }
}

/**
 * 이 경기에서 내가 글을 쓰는 방. 응원팀 경기면 응원팀 방, 아니면 전에 고른 방([storedRoomId]).
 * 아직 고르지 않았으면 null.
 */
private fun seatRoomOf(game: ChatGame, team: Team, storedRoomId: String?): ChatRoomInfo? {
    if (game.mine && team != Team.NONE) {
        game.rooms.firstOrNull { room ->
            room.side != "ALL" && (
                room.team.equals(team.name, ignoreCase = true) ||
                    room.team == team.clubName ||
                    room.name == team.clubName ||
                    room.team == team.teamName ||
                    room.name == team.teamName
                )
        }?.let { return it }
    }
    return game.rooms.firstOrNull { it.id == storedRoomId }
}

@Composable
private fun ChatRoomListContent(
    list: ChatRoomList?,
    selectedTeam: Team,
    seatOf: (ChatGame) -> ChatRoomInfo?,
    onOpenRoom: (ChatGame, ChatRoomInfo) -> Unit,
    onSettings: () -> Unit,
) {
    Column(
        modifier = Modifier
            .fillMaxSize()
            .background(Gray950)
    ) {
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .padding(start = AppSpacing.xxl, end = AppSpacing.sm, top = AppSpacing.lg, bottom = AppSpacing.sm),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Column(modifier = Modifier.weight(1f)) {
                Text(
                    text = list?.title ?: "단톡방",
                    style = AppFont.h3Bold,
                    color = Color.White,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                )
                Text(
                    text = "담타존 · 경기 보다가 한마디 던지고 가는 곳",
                    style = AppFont.caption,
                    color = Gray500,
                )
            }
            IconButton(onClick = onSettings) {
                Icon(imageVector = Icons.Default.Settings, contentDescription = "담타존 설정", tint = Gray300)
            }
        }

        if (list == null) {
            Box(modifier = Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
                Text(text = "불러오는 중…", style = AppFont.body, color = Gray500)
            }
            return@Column
        }

        LazyColumn(
            modifier = Modifier.fillMaxSize(),
            verticalArrangement = Arrangement.spacedBy(AppSpacing.md),
            contentPadding = PaddingValues(
                horizontal = AppSpacing.lg,
                vertical = AppSpacing.sm,
            ),
        ) {
            if (list.status == "readonly") {
                item(key = "paused") {
                    Text(
                        text = "잠시 멈췄어요. 지금은 읽기만 할 수 있어요.",
                        style = AppFont.caption,
                        color = Red400,
                        modifier = Modifier.padding(horizontal = AppSpacing.sm),
                    )
                }
            }
            if (list.games.isEmpty()) {
                item(key = "empty") { EmptyRoomsCard(list) }
            }
            items(list.games, key = { it.gameId }) { game ->
                GameRoomsCard(
                    game = game,
                    seatRoom = seatOf(game),
                    showsMineBadge = game.mine && selectedTeam != Team.NONE,
                    onOpenRoom = { room -> onOpenRoom(game, room) },
                )
            }
            item(key = "bottom") { Spacer(modifier = Modifier.height(AppSpacing.xxl)) }
        }
    }
}

@Composable
private fun EmptyRoomsCard(list: ChatRoomList) {
    Surface(
        modifier = Modifier.fillMaxWidth(),
        shape = AppShapes.lg,
        color = Gray900,
    ) {
        Column(
            modifier = Modifier.padding(AppSpacing.xxl),
            horizontalAlignment = Alignment.CenterHorizontally,
        ) {
            Text(text = "오늘은 열린 방이 없어요", style = AppFont.bodyLgBold, color = Color.White)
            val next = list.next
            Spacer(modifier = Modifier.height(AppSpacing.sm))
            Text(
                text = if (next != null) {
                    "다음 경기  ${next.date} ${next.startTime}\n${next.awayName} vs ${next.homeName}"
                } else {
                    "경기가 시작되면 방이 열려요."
                },
                style = AppFont.body,
                color = Gray400,
                textAlign = TextAlign.Center,
            )
        }
    }
}

@Composable
private fun GameRoomsCard(
    game: ChatGame,
    seatRoom: ChatRoomInfo?,
    showsMineBadge: Boolean,
    onOpenRoom: (ChatRoomInfo) -> Unit,
) {
    val teamTheme = LocalTeamTheme.current
    Surface(
        modifier = Modifier.fillMaxWidth(),
        shape = AppShapes.lg,
        color = Gray900,
    ) {
        Column(modifier = Modifier.padding(AppSpacing.lg)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text(
                    text = when (game.status.uppercase()) {
                        "SCHEDULED" -> "${game.awayName} vs ${game.homeName}"
                        else -> "${game.awayName} ${game.awayScore} : ${game.homeScore} ${game.homeName}"
                    },
                    style = AppFont.bodyLgBold,
                    color = Color.White,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                    modifier = Modifier.weight(1f),
                )
                if (showsMineBadge) {
                    Surface(shape = AppShapes.pill, color = teamTheme.navIndicator.copy(alpha = 0.16f)) {
                        Text(
                            text = "내 팀 경기",
                            style = AppFont.tinyBold,
                            color = teamTheme.navIndicator,
                            modifier = Modifier.padding(horizontal = AppSpacing.sm, vertical = AppSpacing.xxs),
                        )
                    }
                }
            }
            Text(
                text = when (game.state) {
                    "scheduled" -> if (game.startTime.isNotBlank()) "${game.startTime} 시작 · 경기가 시작되면 열려요" else "경기가 시작되면 열려요"
                    "closed" -> "방이 닫혔어요"
                    else -> game.inning.ifBlank { "진행 중" }
                },
                style = AppFont.caption,
                color = Gray400,
                modifier = Modifier.padding(top = AppSpacing.xxs, bottom = AppSpacing.md),
            )
            Column(verticalArrangement = Arrangement.spacedBy(AppSpacing.sm)) {
                game.rooms.forEach { room ->
                    RoomRow(
                        room = room,
                        isSeat = seatRoom?.id == room.id || room.side == "ALL",
                        spectating = seatRoom != null && seatRoom.id != room.id && room.side != "ALL",
                        onClick = { onOpenRoom(room) },
                    )
                }
            }
        }
    }
}

@Composable
private fun RoomRow(
    room: ChatRoomInfo,
    isSeat: Boolean,
    spectating: Boolean,
    onClick: () -> Unit,
) {
    val enabled = room.canEnter
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .clip(AppShapes.md)
            .background(Gray800.copy(alpha = if (enabled) 1f else 0.4f))
            .clickable(enabled = enabled, onClick = onClick)
            .padding(horizontal = AppSpacing.md, vertical = AppSpacing.md),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Column(modifier = Modifier.weight(1f)) {
            Text(
                text = if (room.side == "ALL") "모두의 방" else "${room.name} 방",
                style = AppFont.bodySemibold,
                color = if (enabled) Color.White else Gray500,
            )
            val tag = when {
                room.state == "scheduled" -> "아직 열리지 않았어요"
                room.state == "closed" -> "닫힌 방"
                room.state == "readonly" -> "읽기만 할 수 있어요"
                spectating -> "구경만 할 수 있어요"
                isSeat && room.side != "ALL" -> "내 방"
                else -> null
            }
            if (tag != null) Text(text = tag, style = AppFont.micro, color = Gray400)
        }
        Text(
            text = "${room.count}명",
            style = AppFont.captionMedium,
            color = if (enabled) Gray300 else Gray600,
        )
        if (enabled) {
            Icon(
                imageVector = Icons.Default.ChevronRight,
                contentDescription = null,
                tint = Gray500,
            )
        }
    }
}
