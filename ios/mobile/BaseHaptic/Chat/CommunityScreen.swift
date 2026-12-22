import SwiftUI

/// 커뮤니티 탭: 오늘 경기별 담타존 방 목록. 방을 고르면 같은 자리에서 채팅 화면으로 바뀐다.
///
/// - 방 목록은 이 목록이 보이는 동안에만 30초마다 일반 조회로 다시 받는다 (design D1).
/// - 실시간 연결은 여기서 만들지 않는다. 채팅 화면(ChatRoomScreen)이 보일 때만 연다.
struct CommunityScreen: View {
    let selectedTeam: Team
    /// 라이브 경기 상세의 담타존 버튼으로 들어온 경기. 그 경기의 내 팀 방을 바로 연다.
    let entryGameId: String?
    /// 버튼으로 들어온 방에서 뒤로 가기 → 보고 있던 경기 상세로
    let onExitEntry: () -> Void
    let onOpenVenting: (String) -> Void
    /// 채팅 화면이 떠 있는지 (하단 탭 바를 숨기는 데 쓴다)
    @Binding var isRoomOpen: Bool

    @ObservedObject private var list = ChatAvailability.shared.list
    @Environment(\.scenePhase) private var scenePhase
    @Environment(\.teamTheme) private var teamTheme
    @State private var activeRoom: ChatRoomTarget?
    @State private var pendingRoom: ChatRoomTarget?
    @State private var seatPick: SeatPick?
    @State private var showRules = false
    @State private var showSettings = false
    @State private var entryHandled = false

    private struct SeatPick: Identifiable {
        let game: ChatGame
        let fromLiveDetail: Bool
        var id: String { game.gameId }
    }

    var body: some View {
        Group {
            if let activeRoom {
                ChatRoomScreen(
                    target: activeRoom,
                    selectedTeam: selectedTeam,
                    onBack: { leave(activeRoom) },
                    onOpenVenting: onOpenVenting
                )
                .id(activeRoom.id)
            } else {
                roomList
            }
        }
        .background(AppColors.gray950.ignoresSafeArea())
        .preferredColorScheme(.dark)
        .onChange(of: activeRoom?.id) { _, roomId in
            isRoomOpen = roomId != nil
        }
        .onDisappear { isRoomOpen = false }
        .task(id: entryGameId) { await openEntryGameIfNeeded() }
        .confirmationDialog(
            "어느 방에 앉을까요?",
            isPresented: Binding(get: { seatPick != nil }, set: { if !$0 { seatPick = nil } }),
            titleVisibility: .visible,
            presenting: seatPick
        ) { pick in
            ForEach(pick.game.rooms.filter { $0.isEnterable }) { room in
                Button("\(room.label)에 앉기") {
                    ChatPrefs.setSeat(gameId: pick.game.gameId, roomId: room.id)
                    enter(game: pick.game, room: room, claimSeat: true, fromLiveDetail: pick.fromLiveDetail)
                }
            }
            Button("취소", role: .cancel) {
                if pick.fromLiveDetail { onExitEntry() }
            }
        } message: { _ in
            Text("앉은 방에서만 글을 쓸 수 있고, 경기가 끝날 때까지 바꿀 수 없어요. 다른 방은 구경만 할 수 있어요.")
        }
        .fullScreenCover(isPresented: $showRules) {
            ChatRulesSheet(
                onAgree: {
                    ChatPrefs.rulesAgreed = true
                    showRules = false
                    if let pendingRoom {
                        self.pendingRoom = nil
                        activeRoom = pendingRoom
                    }
                },
                onDecline: {
                    // 동의하지 않으면 이전 화면으로
                    showRules = false
                    let wasFromLiveDetail = pendingRoom?.fromLiveDetail == true
                    pendingRoom = nil
                    if wasFromLiveDetail { onExitEntry() }
                }
            )
        }
        .sheet(isPresented: $showSettings) {
            ChatSettingsSheet(selectedTeam: selectedTeam)
        }
    }

    // MARK: - 방 목록

    private var roomList: some View {
        VStack(spacing: 0) {
            HStack(alignment: .firstTextBaseline) {
                VStack(alignment: .leading, spacing: AppSpacing.xs) {
                    Text("담타존")
                        .font(AppFont.h3Bold)
                        .foregroundColor(.white)
                    Text("경기 중에만 열리는 \(list.response?.title ?? "단톡방")")
                        .font(AppFont.caption)
                        .foregroundColor(AppColors.gray400)
                }
                Spacer()
                Button {
                    showSettings = true
                } label: {
                    Image(systemName: "gearshape")
                        .font(AppFont.h4)
                        .foregroundColor(AppColors.gray300)
                        .frame(width: AppSpacing.buttonHeight, height: AppSpacing.buttonHeight)
                }
                .accessibilityLabel("담타존 설정")
            }
            .padding(.horizontal, AppSpacing.xxl)
            .padding(.top, AppSpacing.xl)
            .padding(.bottom, AppSpacing.md)

            ScrollView {
                LazyVStack(spacing: AppSpacing.md) {
                    if let response = list.response {
                        if response.status == "readonly" {
                            noticeCard(icon: "pause.circle.fill", text: "지금은 잠시 멈췄어요. 읽기만 할 수 있어요.")
                        }
                        ForEach(response.games) { game in
                            gameCard(game)
                        }
                        if let next = response.next {
                            nextGameCard(next)
                        } else if response.games.isEmpty {
                            noticeCard(icon: "moon.zzz.fill", text: "오늘은 열리는 방이 없어요.")
                        }
                    }
                    Spacer().frame(height: AppSpacing.bottomSafeSpacer)
                }
                .padding(.horizontal, AppSpacing.lg)
            }
        }
        // 목록이 보이고 앱이 활성일 때만 30초마다 다시 받는다. 채팅 화면으로 바뀌거나 다른 탭으로 가면 멈춘다.
        .task(id: scenePhase) {
            guard scenePhase == .active else { return }
            while !Task.isCancelled {
                await ChatAvailability.shared.refresh(team: selectedTeam)
                try? await Task.sleep(nanoseconds: ChatConstants.roomListPollNs)
            }
        }
    }

    private func gameCard(_ game: ChatGame) -> some View {
        VStack(alignment: .leading, spacing: AppSpacing.md) {
            HStack(spacing: AppSpacing.sm) {
                Text(gameStateLabel(game))
                    .font(AppFont.microBold)
                    .foregroundColor(game.state == "open" ? AppColors.red400 : AppColors.gray400)
                    .padding(.horizontal, AppSpacing.sm)
                    .padding(.vertical, AppSpacing.xxs)
                    .background(
                        Capsule().fill((game.state == "open" ? AppColors.red500 : AppColors.gray600).opacity(0.18))
                    )
                Text("\(game.awayName) \(game.awayScore) : \(game.homeScore) \(game.homeName)")
                    .font(AppFont.bodyLgBold)
                    .foregroundColor(.white)
                    .monospacedDigit()
                    .lineLimit(1)
                Spacer(minLength: 0)
                if game.mine {
                    Text("내 팀")
                        .font(AppFont.microBold)
                        .foregroundColor(teamTheme.controlAccent)
                }
            }
            ForEach(game.rooms) { room in
                roomRow(game: game, room: room)
            }
        }
        .padding(AppSpacing.lg)
        .background(AppColors.gray900)
        .cornerRadius(AppRadius.md)
    }

    private func roomRow(game: ChatGame, room: ChatRoomInfo) -> some View {
        let enterable = game.state == "open" && room.isEnterable
        return Button {
            select(game: game, room: room, fromLiveDetail: false)
        } label: {
            HStack(spacing: AppSpacing.md) {
                Image(systemName: "bubble.left.and.bubble.right.fill")
                    .font(AppFont.bodyLg)
                    .foregroundColor(enterable ? teamTheme.controlAccent : AppColors.gray600)
                VStack(alignment: .leading, spacing: AppSpacing.xxs) {
                    Text(room.label)
                        .font(AppFont.labelBold)
                        .foregroundColor(enterable ? .white : AppColors.gray500)
                    Text(roomSubtitle(game: game, room: room))
                        .font(AppFont.micro)
                        .foregroundColor(AppColors.gray400)
                }
                Spacer(minLength: 0)
                if enterable {
                    Label("\(room.count)명", systemImage: "person.2.fill")
                        .font(AppFont.microMedium)
                        .foregroundColor(AppColors.gray300)
                    Image(systemName: "chevron.right")
                        .font(AppFont.micro)
                        .foregroundColor(AppColors.gray500)
                }
            }
            .padding(AppSpacing.md)
            .background(AppColors.gray800)
            .cornerRadius(AppRadius.sm)
        }
        .buttonStyle(.plain)
        .disabled(!enterable)
    }

    private func nextGameCard(_ next: ChatNextGame) -> some View {
        VStack(alignment: .leading, spacing: AppSpacing.sm) {
            Text("다음 경기")
                .font(AppFont.microBold)
                .foregroundColor(AppColors.gray400)
            Text("\(next.awayName) vs \(next.homeName)")
                .font(AppFont.bodyLgBold)
                .foregroundColor(.white)
            Text([next.date, next.startTime].filter { !$0.isEmpty }.joined(separator: " ") + " · 경기가 시작하면 방이 열려요")
                .font(AppFont.caption)
                .foregroundColor(AppColors.gray400)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(AppSpacing.lg)
        .background(AppColors.gray900)
        .cornerRadius(AppRadius.md)
    }

    private func noticeCard(icon: String, text: String) -> some View {
        HStack(spacing: AppSpacing.md) {
            Image(systemName: icon)
                .foregroundColor(AppColors.gray500)
            Text(text)
                .font(AppFont.body)
                .foregroundColor(AppColors.gray400)
            Spacer(minLength: 0)
        }
        .padding(AppSpacing.lg)
        .background(AppColors.gray900)
        .cornerRadius(AppRadius.md)
    }

    private func gameStateLabel(_ game: ChatGame) -> String {
        switch game.state {
        case "open": return game.inning.isEmpty ? "LIVE" : game.inning
        case "scheduled": return game.startTime.isEmpty ? "경기 전" : "\(game.startTime) 시작"
        default: return "종료"
        }
    }

    private func roomSubtitle(game: ChatGame, room: ChatRoomInfo) -> String {
        switch room.state {
        case "scheduled": return "경기가 시작하면 열려요"
        case "closed": return "닫혔어요"
        case "readonly": return "잠시 멈춤 · 읽기만"
        default: break
        }
        if game.state != "open" { return game.state == "scheduled" ? "경기가 시작하면 열려요" : "닫혔어요" }
        switch seatRelation(game: game, room: room) {
        case .mine: return "내 방 · 글쓰기"
        case .other: return "구경만"
        case .undecided: return "앉을 방을 골라 주세요"
        }
    }

    // MARK: - 들어가기

    private enum SeatRelation {
        case mine
        case other
        case undecided
    }

    /// 이 방이 내 쓰기 방인지 (design D9). 응원팀 경기면 자동, 아니면 한 번 고른 방.
    private func seatRelation(game: ChatGame, room: ChatRoomInfo) -> SeatRelation {
        if room.side == "ALL" { return .mine }
        if game.mine, selectedTeam != .none {
            return Team.fromBackendName(room.team) == selectedTeam || Team.fromBackendName(room.name) == selectedTeam
                ? .mine : .other
        }
        guard let seat = ChatPrefs.seat(gameId: game.gameId) else { return .undecided }
        return seat == room.id ? .mine : .other
    }

    private func select(game: ChatGame, room: ChatRoomInfo, fromLiveDetail: Bool) {
        guard game.state == "open", room.isEnterable else { return }
        switch seatRelation(game: game, room: room) {
        case .mine:
            enter(game: game, room: room, claimSeat: true, fromLiveDetail: fromLiveDetail)
        case .other:
            enter(game: game, room: room, claimSeat: false, fromLiveDetail: fromLiveDetail)
        case .undecided:
            seatPick = SeatPick(game: game, fromLiveDetail: fromLiveDetail)
        }
    }

    private func enter(game: ChatGame, room: ChatRoomInfo, claimSeat: Bool, fromLiveDetail: Bool) {
        guard let response = list.response else { return }
        let target = ChatRoomTarget(
            game: game,
            room: room,
            claimSeat: claimSeat,
            wsBase: response.wsBase,
            maxLength: response.maxLength,
            fromLiveDetail: fromLiveDetail
        )
        if ChatPrefs.rulesAgreed {
            activeRoom = target
        } else {
            // 처음 들어올 때는 이용 규칙 동의가 먼저다. 동의해야 글이 보인다.
            pendingRoom = target
            showRules = true
        }
    }

    private func leave(_ room: ChatRoomTarget) {
        activeRoom = nil
        if room.fromLiveDetail { onExitEntry() }
    }

    /// 라이브 경기 상세에서 넘어왔으면 그 경기의 내 팀 방을 바로 연다.
    private func openEntryGameIfNeeded() async {
        guard let entryGameId, !entryHandled else { return }
        entryHandled = true
        var response = list.response
        if response?.games.contains(where: { $0.gameId == entryGameId }) != true {
            response = await ChatAvailability.shared.refresh(team: selectedTeam)
        }
        guard let game = response?.games.first(where: { $0.gameId == entryGameId }), game.hasEnterableRoom else {
            return
        }
        let rooms = game.rooms.filter { $0.isEnterable }
        if let mine = rooms.first(where: { seatRelation(game: game, room: $0) == .mine }) {
            enter(game: game, room: mine, claimSeat: true, fromLiveDetail: true)
        } else if rooms.contains(where: { seatRelation(game: game, room: $0) == .undecided }) {
            seatPick = SeatPick(game: game, fromLiveDetail: true)
        } else if let first = rooms.first {
            enter(game: game, room: first, claimSeat: false, fromLiveDetail: true)
        }
    }
}

// MARK: - 라이브 경기 상세의 담타존 버튼

/// 라이브 경기 상세에 얹는 버튼. 방 목록 응답에 그 경기의 열린 방이 있을 때만 그린다.
/// 담타존이 꺼져 있으면(탭이 없으면) 아무 요청도 하지 않는다. 실시간 연결은 만들지 않는다.
struct ChatLiveEntryButton: View {
    let gameId: String?
    let onOpen: (String) -> Void

    @ObservedObject private var list = ChatAvailability.shared.list
    @AppStorage("selected_team") private var selectedTeamRaw = Team.none.rawValue

    private var openGameId: String? {
        guard let gameId, !gameId.isEmpty,
              let game = list.response?.games.first(where: { $0.gameId == gameId }),
              game.hasEnterableRoom else {
            return nil
        }
        return game.gameId
    }

    var body: some View {
        Group {
            if let openGameId {
                Button {
                    onOpen(openGameId)
                } label: {
                    HStack(spacing: AppSpacing.sm) {
                        Image(systemName: "bubble.left.and.bubble.right.fill")
                        Text("담타존")
                    }
                    .font(AppFont.captionBold)
                    .foregroundColor(.white)
                    .padding(.horizontal, AppSpacing.lg)
                    .frame(height: 52)
                    .background(AppColors.gray950.opacity(0.92))
                    .clipShape(Capsule())
                    .overlay(Capsule().stroke(AppColors.gray600, lineWidth: 1.5))
                    .shadow(radius: 6)
                }
                .buttonStyle(.plain)
                .padding(.trailing, AppSpacing.lg)
                .padding(.bottom, 28)
            }
        }
        .task(id: gameId) {
            // 경기가 막 시작했을 수 있으니, 켜져 있을 때만 오래된 목록을 한 번 다시 받는다.
            await ChatAvailability.shared.refreshIfEnabledAndStale(team: Team.fromString(selectedTeamRaw), maxAge: 60)
        }
    }
}
