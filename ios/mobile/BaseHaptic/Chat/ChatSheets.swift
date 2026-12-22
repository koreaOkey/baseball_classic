import SwiftUI

// 담타존 이용 규칙 동의와 설정.

enum ChatRulesText {
    static let items: [(icon: String, title: String, body: String)] = [
        ("flame.fill", "거친 말이 오가는 곳이에요", "경기 보다가 답답한 마음을 한마디씩 털어놓는 곳이라 욕설이 섞일 수 있어요. 보기 불편하면 담타존 설정에서 '욕 가리기'를 켜 주세요."),
        ("person.fill.checkmark", "만 14세 이상만 쓸 수 있어요", "만 14세 미만은 담타존을 이용할 수 없어요."),
        ("nosign", "이런 글은 막아요", "협박, 성적인 표현, 혐오 표현, 전화번호 같은 개인정보, 링크와 다른 채팅방으로 부르는 글, 도배는 올라가지 않아요."),
        ("exclamationmark.bubble.fill", "신고와 정지", "글을 길게 누르면 신고하거나 그 사람 글을 안 볼 수 있어요. 신고가 쌓인 글은 가려지고, 반복하면 이 기기에서 글쓰기가 정지돼요. 신고 대응을 위해 글 기록은 30일 동안 보관한 뒤 지워요."),
    ]
}

/// 권리 침해 신고 연락처 한 줄. 메일 주소가 아직 없으면 "준비 중"으로 보인다.
struct ChatRightsContactView: View {
    var body: some View {
        VStack(alignment: .leading, spacing: AppSpacing.xs) {
            Text("권리 침해 신고")
                .font(AppFont.bodyBold)
                .foregroundColor(.white)
            Text("내 이름이나 정보가 들어간 글을 지워 달라고 요청할 수 있어요.")
                .font(AppFont.caption)
                .foregroundColor(AppColors.gray400)
            if ChatConstants.rightsContactEmail.isEmpty {
                Text("연락처 준비 중이에요")
                    .font(AppFont.captionMedium)
                    .foregroundColor(AppColors.gray300)
            } else {
                Text(ChatConstants.rightsContactEmail)
                    .font(AppFont.captionMedium)
                    .foregroundColor(AppColors.gray200)
                    .textSelection(.enabled)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }
}

private struct ChatRulesList: View {
    var body: some View {
        VStack(alignment: .leading, spacing: AppSpacing.lg) {
            ForEach(Array(ChatRulesText.items.enumerated()), id: \.offset) { _, item in
                HStack(alignment: .top, spacing: AppSpacing.md) {
                    Image(systemName: item.icon)
                        .font(AppFont.bodyLg)
                        .foregroundColor(AppColors.gray300)
                        .frame(width: AppSpacing.xxl)
                    VStack(alignment: .leading, spacing: AppSpacing.xs) {
                        Text(item.title)
                            .font(AppFont.bodyBold)
                            .foregroundColor(.white)
                        Text(item.body)
                            .font(AppFont.caption)
                            .foregroundColor(AppColors.gray400)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                }
            }
        }
    }
}

/// 처음 입장할 때 받는 이용 규칙 동의. 동의하지 않으면 이전 화면으로 돌아간다.
struct ChatRulesSheet: View {
    let onAgree: () -> Void
    let onDecline: () -> Void

    var body: some View {
        VStack(spacing: 0) {
            ScrollView {
                VStack(alignment: .leading, spacing: AppSpacing.xxl) {
                    VStack(alignment: .leading, spacing: AppSpacing.sm) {
                        Text("담타존 이용 규칙")
                            .font(AppFont.h3Bold)
                            .foregroundColor(.white)
                        Text("들어가기 전에 한 번만 확인해 주세요.")
                            .font(AppFont.body)
                            .foregroundColor(AppColors.gray400)
                    }
                    ChatRulesList()
                    ChatRightsContactView()
                        .padding(AppSpacing.lg)
                        .background(AppColors.gray900)
                        .cornerRadius(AppRadius.md)
                }
                .padding(AppSpacing.xxl)
            }

            VStack(spacing: AppSpacing.sm) {
                Button(action: onAgree) {
                    Text("만 14세 이상이며, 동의하고 들어가기")
                        .font(AppFont.bodyLgBold)
                        .foregroundColor(.white)
                        .frame(maxWidth: .infinity)
                        .frame(height: AppSpacing.buttonHeight)
                        .background(AppColors.blue600)
                        .cornerRadius(AppRadius.md)
                }
                Button(action: onDecline) {
                    Text("동의하지 않고 돌아가기")
                        .font(AppFont.bodyMedium)
                        .foregroundColor(AppColors.gray400)
                        .frame(maxWidth: .infinity)
                        .frame(height: AppSpacing.buttonHeight)
                }
            }
            .padding(.horizontal, AppSpacing.xxl)
            .padding(.bottom, AppSpacing.md)
        }
        .background(AppColors.gray950.ignoresSafeArea())
        .preferredColorScheme(.dark)
    }
}

/// 담타존 설정: 닉네임 다시 뽑기, 고정 닉네임(로그인 시), 욕 가리기, 이용 규칙, 권리 침해 신고 연락처.
struct ChatSettingsSheet: View {
    let selectedTeam: Team

    @ObservedObject private var sessionStore = ChatSessionStore.shared
    @ObservedObject private var authManager = AuthManager.shared
    @Environment(\.dismiss) private var dismiss
    @Environment(\.teamTheme) private var teamTheme
    @AppStorage(ChatPrefs.maskRoughKey) private var maskRough = false
    @State private var fixedNicknameInput = ""
    @State private var isBusy = false
    @State private var message: String?
    @State private var mutedCount = ChatPrefs.mutedSenders().count

    private var isLoggedIn: Bool {
        if case .loggedIn = authManager.authState { return true }
        return false
    }

    var body: some View {
        VStack(spacing: 0) {
            HStack {
                Text("담타존 설정")
                    .font(AppFont.h4Bold)
                    .foregroundColor(.white)
                Spacer()
                Button {
                    dismiss()
                } label: {
                    Image(systemName: "xmark")
                        .font(AppFont.bodyLgMedium)
                        .foregroundColor(AppColors.gray300)
                        .frame(width: AppSpacing.buttonHeight, height: AppSpacing.buttonHeight)
                }
                .accessibilityLabel("닫기")
            }
            .padding(.leading, AppSpacing.xxl)
            .padding(.trailing, AppSpacing.md)
            .padding(.top, AppSpacing.md)

            ScrollView {
                VStack(spacing: AppSpacing.md) {
                    nicknameCard
                    fixedNicknameCard
                    maskCard
                    if mutedCount > 0 { mutedCard }
                    card { ChatRulesList() }
                    card { ChatRightsContactView() }
                }
                .padding(AppSpacing.lg)
            }
        }
        .background(AppColors.gray950.ignoresSafeArea())
        .preferredColorScheme(.dark)
        .task {
            // 설정을 연 시점에 입장 정보가 없으면 한 번 받는다 (닉네임 표시용).
            _ = await sessionStore.session(team: selectedTeam)
        }
    }

    private func card<Content: View>(@ViewBuilder _ content: () -> Content) -> some View {
        content()
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(AppSpacing.lg)
            .background(AppColors.gray900)
            .cornerRadius(AppRadius.md)
    }

    private var nicknameCard: some View {
        card {
            VStack(alignment: .leading, spacing: AppSpacing.md) {
                Text("닉네임")
                    .font(AppFont.bodyBold)
                    .foregroundColor(.white)
                HStack(spacing: AppSpacing.md) {
                    Text(sessionStore.nickname.isEmpty ? "불러오는 중" : sessionStore.nickname)
                        .font(AppFont.bodyLgMedium)
                        .foregroundColor(sessionStore.nickname.isEmpty ? AppColors.gray500 : .white)
                    if sessionStore.fixed {
                        Text("고정")
                            .font(AppFont.microBold)
                            .foregroundColor(teamTheme.controlAccent)
                    }
                    Spacer(minLength: 0)
                    if !sessionStore.fixed {
                        Button {
                            reroll()
                        } label: {
                            Label("다시 뽑기", systemImage: "dice.fill")
                                .font(AppFont.captionBold)
                                .foregroundColor(.white)
                                .padding(.horizontal, AppSpacing.md)
                                .padding(.vertical, AppSpacing.sm)
                                .background(Capsule().fill(AppColors.gray700))
                        }
                        .buttonStyle(.plain)
                        .disabled(isBusy)
                    }
                }
                Text(sessionStore.fixed
                     ? "고정 닉네임을 쓰는 중이에요."
                     : "무작위 닉네임이에요. 10분에 3번까지 다시 뽑을 수 있어요.")
                    .font(AppFont.caption)
                    .foregroundColor(AppColors.gray400)
                if let message {
                    Text(message)
                        .font(AppFont.captionMedium)
                        .foregroundColor(AppColors.yellow400)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
        }
    }

    private var fixedNicknameCard: some View {
        card {
            VStack(alignment: .leading, spacing: AppSpacing.md) {
                Text("고정 닉네임")
                    .font(AppFont.bodyBold)
                    .foregroundColor(.white)
                if isLoggedIn {
                    HStack(spacing: AppSpacing.sm) {
                        TextField(
                            "",
                            text: $fixedNicknameInput,
                            prompt: Text("한글·영문·숫자 2~10자").foregroundColor(AppColors.gray500)
                        )
                        .font(AppFont.bodyLg)
                        .foregroundColor(.white)
                        .tint(teamTheme.controlAccent)
                        .textInputAutocapitalization(.never)
                        .autocorrectionDisabled()
                        .padding(.horizontal, AppSpacing.md)
                        .frame(height: 44)
                        .background(AppColors.gray800)
                        .cornerRadius(AppRadius.sm)

                        Button {
                            registerFixedNickname()
                        } label: {
                            Text(sessionStore.fixed ? "바꾸기" : "등록")
                                .font(AppFont.bodyBold)
                                .foregroundColor(.white)
                                .padding(.horizontal, AppSpacing.lg)
                                .frame(height: 44)
                                .background(AppColors.blue600)
                                .cornerRadius(AppRadius.sm)
                        }
                        .buttonStyle(.plain)
                        .disabled(isBusy || fixedNicknameInput.trimmingCharacters(in: .whitespaces).isEmpty)
                    }
                    Text("다른 사람과 겹치지 않는 이름 하나를 계속 쓸 수 있어요. 선수·구단·운영자로 보이는 이름은 쓸 수 없어요.")
                        .font(AppFont.caption)
                        .foregroundColor(AppColors.gray400)
                        .fixedSize(horizontal: false, vertical: true)
                } else {
                    Text("로그인하면 고정 닉네임을 쓸 수 있어요. 로그인은 설정 탭에서 할 수 있어요.")
                        .font(AppFont.caption)
                        .foregroundColor(AppColors.gray400)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
        }
    }

    private var maskCard: some View {
        card {
            HStack(spacing: AppSpacing.md) {
                VStack(alignment: .leading, spacing: AppSpacing.xs) {
                    Text("욕 가리기")
                        .font(AppFont.bodyBold)
                        .foregroundColor(.white)
                    Text("거친 말이 들어간 글을 가려서 보여 줘요.")
                        .font(AppFont.caption)
                        .foregroundColor(AppColors.gray400)
                }
                Spacer(minLength: 0)
                Toggle("", isOn: $maskRough)
                    .labelsHidden()
                    .tint(teamTheme.controlAccent)
            }
        }
    }

    private var mutedCard: some View {
        card {
            HStack(spacing: AppSpacing.md) {
                VStack(alignment: .leading, spacing: AppSpacing.xs) {
                    Text("안 보기로 한 사람 \(mutedCount)명")
                        .font(AppFont.bodyBold)
                        .foregroundColor(.white)
                    Text("이 기기에만 저장돼요.")
                        .font(AppFont.caption)
                        .foregroundColor(AppColors.gray400)
                }
                Spacer(minLength: 0)
                Button {
                    ChatPrefs.clearMutedSenders()
                    mutedCount = 0
                } label: {
                    Text("모두 풀기")
                        .font(AppFont.captionBold)
                        .foregroundColor(.white)
                        .padding(.horizontal, AppSpacing.md)
                        .padding(.vertical, AppSpacing.sm)
                        .background(Capsule().fill(AppColors.gray700))
                }
                .buttonStyle(.plain)
            }
        }
    }

    private func reroll() {
        isBusy = true
        message = nil
        Task {
            if case .failure(let error) = await sessionStore.session(team: selectedTeam, reroll: true) {
                message = error.message
            }
            isBusy = false
        }
    }

    private func registerFixedNickname() {
        let name = fixedNicknameInput.trimmingCharacters(in: .whitespaces)
        guard !name.isEmpty else { return }
        isBusy = true
        message = nil
        Task {
            if let error = await sessionStore.registerNickname(name, team: selectedTeam) {
                message = error.message
            } else {
                fixedNicknameInput = ""
                message = "고정 닉네임을 등록했어요"
            }
            isBusy = false
        }
    }
}
