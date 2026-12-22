import SwiftUI

/// 담타존 채팅 화면. 위에서부터 점수·이닝 한 줄, 인원수·한숨 횟수, 글 흐름, 빠른 문구, 입력란.
/// 말풍선 없이 아래에서 나타나 위로 갈수록 흐려진다. 지난 글 스크롤은 없다.
struct ChatRoomScreen: View {
    let target: ChatRoomTarget
    let selectedTeam: Team
    let onBack: () -> Void
    /// 진 팀 방이 닫혔을 때 빠따존으로 (경기 아이디)
    let onOpenVenting: (String) -> Void

    @StateObject private var viewModel: ChatRoomViewModel
    @Environment(\.scenePhase) private var scenePhase
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @Environment(\.teamTheme) private var teamTheme
    @AppStorage(ChatPrefs.maskRoughKey) private var maskRough = false
    @State private var inputText = ""
    @State private var isVisible = false
    @State private var isSending = false
    @State private var showSettings = false
    @FocusState private var inputFocused: Bool

    init(target: ChatRoomTarget, selectedTeam: Team, onBack: @escaping () -> Void, onOpenVenting: @escaping (String) -> Void) {
        self.target = target
        self.selectedTeam = selectedTeam
        self.onBack = onBack
        self.onOpenVenting = onOpenVenting
        _viewModel = StateObject(wrappedValue: ChatRoomViewModel(target: target, team: selectedTeam))
    }

    private var state: ChatRoomViewModel.State { viewModel.state }

    var body: some View {
        VStack(spacing: 0) {
            topBar
            scoreLine
            metaLine

            if case .closed(let reason, let lost, let message) = state.phase {
                closedNotice(reason: reason, lost: lost, message: message)
            } else {
                flow
                quickPhrases
                inputArea
            }
        }
        .background(AppColors.gray950.ignoresSafeArea())
        .preferredColorScheme(.dark)
        .overlay(alignment: .bottom) {
            if let notice = viewModel.notice {
                Text(notice.text)
                    .font(AppFont.captionMedium)
                    .foregroundColor(.white)
                    .multilineTextAlignment(.center)
                    .padding(.horizontal, AppSpacing.lg)
                    .padding(.vertical, AppSpacing.md)
                    .background(AppColors.gray800)
                    .clipShape(Capsule())
                    .padding(.horizontal, AppSpacing.xxl)
                    .padding(.bottom, 132)
                    .transition(.opacity)
            }
        }
        .animation(reduceMotion ? nil : .easeInOut(duration: 0.2), value: viewModel.notice)
        .task(id: viewModel.notice?.id) {
            guard viewModel.notice != nil else { return }
            try? await Task.sleep(nanoseconds: 3_000_000_000)
            if !Task.isCancelled { viewModel.notice = nil }
        }
        // 연결은 이 화면이 보이고 앱이 활성일 때만 유지한다 (design D1).
        .onAppear {
            isVisible = true
            if scenePhase == .active { viewModel.start() }
        }
        .onDisappear {
            isVisible = false
            viewModel.stop()
        }
        .onChange(of: scenePhase) { _, phase in
            if phase == .active {
                if isVisible { viewModel.start() }
            } else {
                viewModel.stop()
            }
        }
        .sheet(isPresented: $showSettings, onDismiss: { viewModel.reloadMutedSenders() }) {
            ChatSettingsSheet(selectedTeam: selectedTeam)
        }
    }

    // MARK: - 위쪽

    private var topBar: some View {
        ZStack {
            HStack(spacing: AppSpacing.xs) {
                Button(action: onBack) {
                    Image(systemName: "arrow.left")
                        .font(AppFont.h4)
                        .foregroundColor(.white)
                        .frame(width: AppSpacing.buttonHeight, height: AppSpacing.buttonHeight)
                }
                .accessibilityLabel("뒤로")
                Spacer()
                Button {
                    inputFocused = false
                    showSettings = true
                } label: {
                    Image(systemName: "gearshape")
                        .font(AppFont.h4)
                        .foregroundColor(AppColors.gray300)
                        .frame(width: AppSpacing.buttonHeight, height: AppSpacing.buttonHeight)
                }
                .accessibilityLabel("담타존 설정")
            }
            VStack(spacing: AppSpacing.xxs) {
                Text("담타존")
                    .font(AppFont.h5Bold)
                    .foregroundColor(.white)
                Text(target.room.label)
                    .font(AppFont.micro)
                    .foregroundColor(AppColors.gray400)
            }
        }
        .padding(.horizontal, AppSpacing.sm)
        .padding(.top, AppSpacing.sm)
    }

    private var scoreLine: some View {
        HStack(spacing: AppSpacing.sm) {
            Text(target.game.awayName)
                .font(AppFont.bodyMedium)
                .foregroundColor(AppColors.gray300)
            Text("\(state.score.away) : \(state.score.home)")
                .font(AppFont.bodyLgBold)
                .foregroundColor(.white)
                .monospacedDigit()
            Text(target.game.homeName)
                .font(AppFont.bodyMedium)
                .foregroundColor(AppColors.gray300)
            if !state.score.inning.isEmpty {
                Text("·")
                    .foregroundColor(AppColors.gray600)
                Text(state.score.inning)
                    .font(AppFont.captionMedium)
                    .foregroundColor(AppColors.gray400)
            }
        }
        .lineLimit(1)
        .frame(maxWidth: .infinity)
        .padding(.vertical, AppSpacing.sm)
        .accessibilityElement(children: .combine)
    }

    private var metaLine: some View {
        HStack(spacing: AppSpacing.md) {
            Label("\(state.count)명", systemImage: "person.2.fill")
            Label("한숨 \(state.sighs)회", systemImage: "wind")
            if statusText != nil || !canType {
                Text(statusText ?? "구경 중")
                    .font(AppFont.microBold)
                    .foregroundColor(AppColors.yellow400)
                    .padding(.horizontal, AppSpacing.sm)
                    .padding(.vertical, AppSpacing.xxs)
                    .background(Capsule().fill(AppColors.yellow500.opacity(0.14)))
            }
        }
        .font(AppFont.micro)
        .foregroundColor(AppColors.gray400)
        .frame(maxWidth: .infinity)
        .padding(.bottom, AppSpacing.sm)
        .overlay(alignment: .bottom) {
            Rectangle().fill(AppColors.gray800).frame(height: 1)
        }
    }

    /// 연결 상태 안내 (연결 중일 때만)
    private var statusText: String? {
        switch state.phase {
        case .connecting: return "연결 중"
        case .reconnecting: return "다시 연결하는 중"
        case .live, .closed: return nil
        }
    }

    /// 입력란을 열어 둘지. 연결 중에는 잠그지 않고(보내기만 막는다) 읽기 전용일 때만 잠근다.
    private var canType: Bool {
        if state.phase == .live {
            return state.canWrite && state.roomStatus == "open"
        }
        return target.claimSeat
    }

    // MARK: - 글 흐름

    private var flow: some View {
        let visible = Array(state.items.suffix(ChatConstants.maxVisibleItems))
        return VStack(alignment: .leading, spacing: AppSpacing.md) {
            ForEach(Array(visible.enumerated()), id: \.element.id) { index, item in
                ChatFlowRow(
                    item: item,
                    maskRough: maskRough,
                    mySender: state.mySender,
                    accent: teamTheme.controlAccent,
                    onReport: { message, reason in
                        Task { await viewModel.report(message, reason: reason) }
                    },
                    onMute: { message in
                        viewModel.muteSender(of: message)
                    }
                )
                .opacity(Self.fade(fromBottom: visible.count - 1 - index))
                .transition(reduceMotion ? .identity : .move(edge: .bottom).combined(with: .opacity))
            }
        }
        .padding(.horizontal, AppSpacing.xl)
        .padding(.bottom, AppSpacing.md)
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .bottomLeading)
        .clipped()
        .contentShape(Rectangle())
        .onTapGesture { inputFocused = false }
        // 떠오르는 움직임은 위치·불투명도만 쓴다. "움직임 줄이기"가 켜져 있으면 끈다 (design D5).
        .animation(reduceMotion ? nil : .easeOut(duration: 0.25), value: state.items.last?.id)
        .overlay {
            if state.items.isEmpty, state.phase == .live {
                Text("아직 조용해요. 한마디 털어놓아 보세요.")
                    .font(AppFont.body)
                    .foregroundColor(AppColors.gray500)
            }
        }
    }

    /// 맨 아래(가장 새 글)가 1, 위로 갈수록 흐려진다.
    private static func fade(fromBottom position: Int) -> Double {
        max(0.1, 1.0 - Double(position) * 0.085)
    }

    // MARK: - 빠른 문구·입력

    private var quickPhrases: some View {
        ScrollView(.horizontal, showsIndicators: false) {
            HStack(spacing: AppSpacing.sm) {
                ForEach(state.quickPhrases, id: \.self) { phrase in
                    Button {
                        Task { await viewModel.send(phrase, quick: true) }
                    } label: {
                        Text(phrase)
                            .font(AppFont.captionMedium)
                            .foregroundColor(viewModel.isWritable ? .white : AppColors.gray600)
                            .padding(.horizontal, AppSpacing.md)
                            .padding(.vertical, AppSpacing.sm)
                            .background(Capsule().fill(AppColors.gray800))
                    }
                    .buttonStyle(.plain)
                    .disabled(!viewModel.isWritable)
                }
            }
            .padding(.horizontal, AppSpacing.lg)
        }
        .padding(.vertical, AppSpacing.sm)
    }

    @ViewBuilder
    private var inputArea: some View {
        if let lock = viewModel.sendLock {
            lockedBar(icon: "hand.raised.fill", text: lock)
        } else if !canType {
            lockedBar(
                icon: "lock.fill",
                text: state.roomStatus == "readonly"
                    ? "잠시 멈췄어요. 지금은 읽기만 할 수 있어요"
                    : "구경 중이에요. 이 방은 읽기만 할 수 있어요"
            )
        } else {
            HStack(spacing: AppSpacing.sm) {
                TextField(
                    "",
                    text: $inputText,
                    prompt: Text("한마디 (\(target.maxLength)자)").foregroundColor(AppColors.gray500)
                )
                .font(AppFont.bodyLg)
                .foregroundColor(.white)
                .tint(teamTheme.controlAccent)
                .focused($inputFocused)
                .submitLabel(.send)
                .onSubmit { submit() }
                .onChange(of: inputText) { _, value in
                    if value.count > target.maxLength {
                        inputText = String(value.prefix(target.maxLength))
                    }
                }

                Text("\(inputText.count)/\(target.maxLength)")
                    .font(AppFont.tiny)
                    .foregroundColor(AppColors.gray500)
                    .monospacedDigit()

                Button(action: submit) {
                    Image(systemName: "arrow.up.circle.fill")
                        .font(AppFont.h2)
                        .foregroundColor(canSubmit ? teamTheme.controlAccent : AppColors.gray700)
                }
                .disabled(!canSubmit)
                .accessibilityLabel("보내기")
            }
            .padding(.leading, AppSpacing.lg)
            .padding(.trailing, AppSpacing.md)
            .padding(.vertical, AppSpacing.sm)
            .background(AppColors.gray900)
            .cornerRadius(AppRadius.xl)
            .padding(.horizontal, AppSpacing.md)
            .padding(.bottom, AppSpacing.sm)
        }
    }

    private func lockedBar(icon: String, text: String) -> some View {
        HStack(spacing: AppSpacing.sm) {
            Image(systemName: icon)
            Text(text)
        }
        .font(AppFont.caption)
        .foregroundColor(AppColors.gray400)
        .frame(maxWidth: .infinity)
        .padding(.vertical, AppSpacing.lg)
        .background(AppColors.gray900)
        .cornerRadius(AppRadius.xl)
        .padding(.horizontal, AppSpacing.md)
        .padding(.bottom, AppSpacing.sm)
    }

    private var canSubmit: Bool {
        viewModel.isWritable && !isSending && !inputText.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
    }

    private func submit() {
        guard canSubmit else { return }
        let text = inputText
        inputText = ""
        isSending = true
        Task {
            let accepted = await viewModel.send(text, quick: false)
            isSending = false
            // 거절되면 고쳐 보낼 수 있게 되돌려 둔다.
            if !accepted, inputText.isEmpty { inputText = text }
        }
    }

    // MARK: - 닫힘

    private func closedNotice(reason: String, lost: Bool, message: String) -> some View {
        VStack(spacing: AppSpacing.lg) {
            Spacer()
            Image(systemName: reason == "full" ? "person.3.fill" : "moon.zzz.fill")
                .font(AppFont.h2)
                .foregroundColor(AppColors.gray500)
            Text(closedTitle(reason: reason, message: message))
                .font(AppFont.h5Bold)
                .foregroundColor(.white)
                .multilineTextAlignment(.center)
            Text(closedBody(reason: reason, lost: lost))
                .font(AppFont.body)
                .foregroundColor(AppColors.gray400)
                .multilineTextAlignment(.center)

            if reason == "full" || reason == "session" {
                Button {
                    viewModel.start(force: true)
                } label: {
                    Text("다시 시도")
                        .font(AppFont.bodyLgMedium)
                        .foregroundColor(.white)
                        .frame(maxWidth: .infinity)
                        .frame(height: AppSpacing.buttonHeight)
                        .background(AppColors.gray800)
                        .cornerRadius(AppRadius.md)
                }
            }
            if lost, VentingFeatureFlag.isEnabled, selectedTeam != .none {
                Button {
                    onOpenVenting(target.game.gameId)
                } label: {
                    Text("빠따존 가기")
                        .font(AppFont.bodyLgBold)
                        .foregroundColor(.white)
                        .frame(maxWidth: .infinity)
                        .frame(height: AppSpacing.buttonHeight)
                        .background(AppColors.red500)
                        .cornerRadius(AppRadius.md)
                }
            }
            Button(action: onBack) {
                Text("나가기")
                    .font(AppFont.bodyLgMedium)
                    .foregroundColor(AppColors.gray300)
                    .frame(maxWidth: .infinity)
                    .frame(height: AppSpacing.buttonHeight)
            }
            Spacer()
        }
        .padding(.horizontal, AppSpacing.xxl)
        .frame(maxWidth: .infinity, maxHeight: .infinity)
    }

    private func closedTitle(reason: String, message: String) -> String {
        if !message.isEmpty { return message }
        switch reason {
        case "full": return "지금은 자리가 찼어요"
        case "off": return "지금은 닫혀 있어요"
        case "session": return "다시 들어와 주세요"
        default: return "방이 닫혔어요"
        }
    }

    private func closedBody(reason: String, lost: Bool) -> String {
        switch reason {
        case "full": return "잠시 뒤에 다시 들어와 주세요."
        case "off": return "담타존이 잠시 쉬고 있어요."
        case "session": return "연결을 확인하지 못했어요."
        default:
            return lost
                ? "오늘 경기는 여기까지예요. 남은 분은 빠따존에서 풀어요."
                : "오늘 경기는 여기까지예요. 글은 모두 사라졌어요."
        }
    }
}

// MARK: - 글 한 줄

private struct ChatFlowRow: View {
    let item: ChatFlowItem
    let maskRough: Bool
    var mySender = ""
    let accent: Color
    let onReport: (ChatMessage, ChatReportReason) -> Void
    let onMute: (ChatMessage) -> Void

    var body: some View {
        switch item {
        case .message(let message):
            let masked = maskRough && message.rough
            let mine = !mySender.isEmpty && message.sender == mySender
            HStack(alignment: .firstTextBaseline, spacing: AppSpacing.sm) {
                HStack(spacing: AppSpacing.xxs) {
                    Text(message.nickname)
                        .font(AppFont.microMedium)
                        .foregroundColor(mine ? accent : AppColors.gray400)
                    if message.fixed {
                        Image(systemName: "checkmark.seal.fill")
                            .font(AppFont.tiny)
                            .foregroundColor(accent)
                            .accessibilityLabel("고정 닉네임")
                    }
                }
                .lineLimit(1)
                .layoutPriority(1)
                Text(masked ? "가려진 글이에요" : message.text)
                    .font(AppFont.bodyLg)
                    .foregroundColor(masked ? AppColors.gray500 : .white)
                    .lineLimit(2)
                    .fixedSize(horizontal: false, vertical: true)
                Spacer(minLength: 0)
            }
            .contentShape(Rectangle())
            // 길게 누르기 → 신고(사유 선택)·이 사람 안 보기
            .contextMenu {
              // 내 글에는 신고·안 보기를 띄우지 않는다.
              if !mine {
                Menu {
                    ForEach(ChatReportReason.allCases) { reason in
                        Button(reason.label) { onReport(message, reason) }
                    }
                } label: {
                    Label("신고", systemImage: "exclamationmark.bubble")
                }
                Button {
                    onMute(message)
                } label: {
                    Label("이 사람 안 보기", systemImage: "eye.slash")
                }
              }
            }
        case .card(let card):
            HStack(spacing: AppSpacing.sm) {
                Image(systemName: Self.cardIcon(card.kind))
                Text(card.text)
                    .lineLimit(1)
            }
            .font(AppFont.captionBold)
            .foregroundColor(AppColors.yellow400)
            .padding(.horizontal, AppSpacing.md)
            .padding(.vertical, AppSpacing.sm)
            .background(Capsule().fill(AppColors.gray800))
            .frame(maxWidth: .infinity, alignment: .center)
        }
    }

    private static func cardIcon(_ kind: String) -> String {
        switch kind {
        case "error": return "exclamationmark.triangle.fill"
        case "homerun": return "arrow.up.right.circle.fill"
        case "dp": return "arrow.triangle.2.circlepath"
        case "reversal": return "arrow.up.arrow.down.circle.fill"
        default: return "baseball.fill"
        }
    }
}
