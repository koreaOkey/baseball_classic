package com.basehaptic.mobile

import android.Manifest
import android.app.Notification
import android.app.NotificationManager
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.provider.Settings
import android.util.Log
import androidx.activity.ComponentActivity
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.compose.BackHandler
import androidx.activity.compose.setContent
import androidx.activity.result.contract.ActivityResultContracts
import com.google.android.play.core.appupdate.AppUpdateManagerFactory
import com.google.android.play.core.appupdate.AppUpdateOptions
import com.google.android.play.core.install.InstallStateUpdatedListener
import com.google.android.play.core.install.model.AppUpdateType
import com.google.android.play.core.install.model.InstallStatus
import com.google.android.play.core.install.model.UpdateAvailability
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.*
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.Saver
import androidx.compose.runtime.saveable.listSaver
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.snapshots.SnapshotStateList
import kotlinx.coroutines.launch
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import androidx.core.content.ContextCompat
import androidx.core.app.NotificationManagerCompat
import androidx.compose.ui.text.style.TextOverflow
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import androidx.lifecycle.repeatOnLifecycle
import androidx.lifecycle.compose.LocalLifecycleOwner
import com.basehaptic.mobile.auth.AuthManager
import com.basehaptic.mobile.auth.AuthState
import com.basehaptic.mobile.auth.SupabaseClientProvider
import io.github.jan.supabase.auth.handleDeeplinks
import com.basehaptic.mobile.chat.ChatAvailability
import com.basehaptic.mobile.data.BackendGamesRepository
import com.basehaptic.mobile.data.LiveViewSessionRegistrar
import com.basehaptic.mobile.data.LiveScoreAdLedger
import com.basehaptic.mobile.data.WatchSyncAdLedger
import com.basehaptic.mobile.data.model.Game
import com.basehaptic.mobile.data.model.GameWeatherSummary
import com.basehaptic.mobile.data.model.GameStatus
import com.basehaptic.mobile.data.model.StadiumCheerThemeStore
import com.basehaptic.mobile.data.model.Team
import com.basehaptic.mobile.data.model.TeamDisplayNameStyle
import com.basehaptic.mobile.data.model.ThemeCategory
import com.basehaptic.mobile.data.model.ThemeData
import com.basehaptic.mobile.data.model.ThemeStore
import com.basehaptic.mobile.data.ThemeRepository
import com.basehaptic.mobile.push.BaseHapticMessagingService
import com.basehaptic.mobile.push.LiveScoreNotificationManager
import com.basehaptic.mobile.push.NotificationIntentBus
import com.basehaptic.mobile.push.NotificationChannels
import com.basehaptic.mobile.push.PushSetup
import com.basehaptic.mobile.push.TeamSubscriptionRegistrar
import com.basehaptic.mobile.service.GameSyncForegroundService
import com.basehaptic.mobile.ui.screens.*
import com.basehaptic.mobile.ui.theme.AppFont
import com.basehaptic.mobile.ui.theme.AppSpacing
import com.basehaptic.mobile.ui.theme.BaseHapticTheme
import com.basehaptic.mobile.ui.theme.Gray500
import com.basehaptic.mobile.ui.theme.Gray800
import com.basehaptic.mobile.ui.theme.LocalTeamTheme
import com.basehaptic.mobile.ui.theme.Gray900
import com.basehaptic.mobile.wear.WatchCompanionStatus
import com.basehaptic.mobile.wear.WatchCompanionStatusRepository
import com.basehaptic.mobile.wear.WearThemeSyncManager
import com.basehaptic.mobile.wear.WearWatchSyncBridge
import com.basehaptic.mobile.ui.components.RewardedAdManager
import com.basehaptic.mobile.ui.components.RewardedAdFormat
import com.basehaptic.mobile.ui.components.RewardedAdResult
import com.google.android.gms.ads.MobileAds
import com.google.android.gms.ads.RequestConfiguration
import java.time.LocalDate
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.async
import kotlinx.coroutines.awaitAll
import kotlinx.coroutines.withContext

private const val REQUEST_CODE_IN_APP_UPDATE = 9001
private const val SHOW_STORE_TAB = true
private const val SHOW_MY_TEAM_TAB = false
private const val DEBUG_FORCE_EMPTY_HOME_GAMES_FOR_UPDATE_QA = false
private const val ACTION_DEBUG_POST_LIVE_SCORE =
    "com.basehaptic.mobile.DEBUG_POST_LIVE_SCORE"
private const val USER_PREFS_NAME = "basehaptic_user_prefs"
private const val KEY_SELECTED_TEAM = "selected_team"
private const val KEY_TEAM_DISPLAY_NAME_STYLE = "team_display_name_style"
private const val KEY_TEAM_DISPLAY_NAME_PROMPT_SEEN = "team_display_name_prompt_seen"
private const val KEY_UNLOCKED_THEME_IDS = "unlocked_theme_ids"
private const val KEY_ACTIVE_THEME_ID = "active_theme_id"
// 워치 페이스 테마와 무관하게 응원 시 풀스크린에 적용될 테마. ThemeStore와 별도로 StadiumCheerThemeStore에서 매칭.
private const val KEY_ACTIVE_CHEER_THEME_ID = "active_cheer_theme_id"
private const val KEY_LAST_SEEN_UPDATE_VERSION = "last_seen_update_version"
private const val KEY_LAST_SEEN_FEATURE_GUIDE_VERSION = "last_seen_feature_guide_version"
private const val KEY_LAST_NOTIFICATION_SETTINGS_CHECK_VERSION = "last_notification_settings_check_version"
private const val KEY_SYNCED_GAME_ID = "synced_game_id"
private const val KEY_SYNCED_MY_TEAM = "synced_my_team"
private const val KEY_ACTIVE_LIVE_SCORE_GAME_ID = "active_live_score_game_id"
private const val ANDROID_STORE_URL = "market://details?id=com.basehaptic.mobile"

private fun compareVersionNames(left: String, right: String): Int {
    val leftParts = left.split(".", "-", "_").mapNotNull { it.toIntOrNull() }
    val rightParts = right.split(".", "-", "_").mapNotNull { it.toIntOrNull() }
    val count = maxOf(leftParts.size, rightParts.size)
    for (index in 0 until count) {
        val l = leftParts.getOrElse(index) { 0 }
        val r = rightParts.getOrElse(index) { 0 }
        if (l != r) return l.compareTo(r)
    }
    return 0
}

internal fun requiresServerUpdate(currentVersion: String, config: BackendGamesRepository.AppConfig): Boolean {
    val minVersion = config.minSupportedVersion.takeIf { it.isNotBlank() }
    val latestVersion = config.latestVersion.takeIf { it.isNotBlank() }
    if (minVersion != null && compareVersionNames(currentVersion, minVersion) < 0) return true
    return config.forceUpdate &&
        latestVersion != null &&
        compareVersionNames(currentVersion, latestVersion) < 0
}

private fun isNotificationRuntimePermissionMissing(context: Context): Boolean {
    return Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU &&
        ContextCompat.checkSelfPermission(context, Manifest.permission.POST_NOTIFICATIONS) !=
        PackageManager.PERMISSION_GRANTED
}

private fun isLiveScoreNotificationPermissionBlocked(context: Context): Boolean {
    return isNotificationRuntimePermissionMissing(context) ||
        !NotificationManagerCompat.from(context).areNotificationsEnabled()
}

private fun liveScoreNotificationSettingsIssue(context: Context): String? {
    NotificationChannels.ensureCreated(context)
    if (isLiveScoreNotificationPermissionBlocked(context)) {
        return "앱 알림이 꺼져 있어 득점·홈런 알림을 잠금화면에서 받을 수 없습니다."
    }
    if (Build.VERSION.SDK_INT < Build.VERSION_CODES.O) return null

    val manager = context.getSystemService(NotificationManager::class.java) ?: return null
    val channel = manager.getNotificationChannel(NotificationChannels.LIVE_SCORE_ALERTS_ID)
        ?: return "라이브 스코어 주요 이벤트 알림 채널을 확인해야 합니다."

    return when {
        channel.importance < NotificationManager.IMPORTANCE_HIGH ->
            "라이브 스코어 주요 이벤트 알림이 무음 또는 낮은 중요도로 설정되어 있습니다."
        !channel.shouldVibrate() ->
            "라이브 스코어 주요 이벤트 알림의 진동이 꺼져 있습니다."
        channel.lockscreenVisibility == Notification.VISIBILITY_SECRET ->
            "라이브 스코어 주요 이벤트 알림이 잠금화면에서 숨김으로 설정되어 있습니다."
        else -> null
    }
}

private fun openLiveScoreNotificationSettings(context: Context) {
    val intent = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
        Intent(Settings.ACTION_CHANNEL_NOTIFICATION_SETTINGS).apply {
            putExtra(Settings.EXTRA_APP_PACKAGE, context.packageName)
            putExtra(Settings.EXTRA_CHANNEL_ID, NotificationChannels.LIVE_SCORE_ALERTS_ID)
        }
    } else {
        Intent(Settings.ACTION_APP_NOTIFICATION_SETTINGS).apply {
            putExtra(Settings.EXTRA_APP_PACKAGE, context.packageName)
        }
    }
    runCatching {
        context.startActivity(intent)
    }.onFailure {
        context.startActivity(
            Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS).apply {
                data = Uri.parse("package:${context.packageName}")
            }
        )
    }
}

private fun loadSavedGameId(context: Context, key: String): String? {
    val prefs = context.getSharedPreferences(USER_PREFS_NAME, Context.MODE_PRIVATE)
    val saved = prefs.getString(key, null)?.takeIf { it.isNotBlank() } ?: return null
    // 게임 ID 는 YYYYMMDD 로 시작한다. 지난 날짜 경기의 관람 상태가 앱 재시작 때
    // 복원되면 워치 동기화 service 가 되살아나 "관람 중" 알림이 반복 표시되므로
    // 오늘 경기만 복원하고 나머지는 폐기한다.
    val todayPrefix = LocalDate.now().format(java.time.format.DateTimeFormatter.BASIC_ISO_DATE)
    if (!saved.startsWith(todayPrefix)) {
        prefs.edit().remove(key).apply()
        return null
    }
    return saved
}

class MainActivity : ComponentActivity() {
    private val appUpdateManager by lazy { AppUpdateManagerFactory.create(this) }
    private val installStateUpdatedListener = InstallStateUpdatedListener { state ->
        if (state.installStatus() == InstallStatus.DOWNLOADED) {
            // 다운로드 완료 — 앱 재시작으로 설치 완료
            appUpdateManager.completeUpdate()
        }
    }

    private fun checkForAppUpdate() {
        appUpdateManager.appUpdateInfo.addOnSuccessListener { appUpdateInfo ->
            if (appUpdateInfo.updateAvailability() == UpdateAvailability.UPDATE_AVAILABLE &&
                appUpdateInfo.isUpdateTypeAllowed(AppUpdateType.IMMEDIATE)
            ) {
                try {
                    appUpdateManager.startUpdateFlowForResult(
                        appUpdateInfo,
                        this,
                        AppUpdateOptions.newBuilder(AppUpdateType.IMMEDIATE).build(),
                        REQUEST_CODE_IN_APP_UPDATE
                    )
                } catch (e: Exception) {
                    Log.e("InAppUpdate", "Failed to start update flow", e)
                }
            }
        }
    }

    private fun loadSavedTeamOrNull(): Team? {
        val savedTeamName = getSharedPreferences(USER_PREFS_NAME, MODE_PRIVATE)
            .getString(KEY_SELECTED_TEAM, null)
            .orEmpty()
        if (savedTeamName.isBlank()) return null

        val parsed = Team.fromString(savedTeamName)
        return parsed.takeIf { it != Team.NONE }
    }

    private fun persistSelectedTeam(team: Team) {
        if (team == Team.NONE) return
        getSharedPreferences(USER_PREFS_NAME, MODE_PRIVATE)
            .edit()
            .putString(KEY_SELECTED_TEAM, team.name)
            .apply()
        TeamSubscriptionRegistrar.syncIfNeeded(this)
    }

    private fun loadTeamDisplayNameStyle(): TeamDisplayNameStyle {
        return TeamDisplayNameStyle.fromString(
            getSharedPreferences(USER_PREFS_NAME, MODE_PRIVATE)
                .getString(KEY_TEAM_DISPLAY_NAME_STYLE, null)
        )
    }

    private fun persistTeamDisplayNameStyle(style: TeamDisplayNameStyle) {
        getSharedPreferences(USER_PREFS_NAME, MODE_PRIVATE)
            .edit()
            .putString(KEY_TEAM_DISPLAY_NAME_STYLE, style.name)
            .apply()
        TeamSubscriptionRegistrar.syncIfNeeded(this)
    }

    private fun loadTeamDisplayNamePromptSeen(): Boolean {
        return getSharedPreferences(USER_PREFS_NAME, MODE_PRIVATE)
            .getBoolean(KEY_TEAM_DISPLAY_NAME_PROMPT_SEEN, false)
    }

    private fun persistTeamDisplayNamePromptSeen() {
        getSharedPreferences(USER_PREFS_NAME, MODE_PRIVATE)
            .edit()
            .putBoolean(KEY_TEAM_DISPLAY_NAME_PROMPT_SEEN, true)
            .apply()
    }

    private fun loadUnlockedThemeIds(): Set<String> {
        val saved = getSharedPreferences(USER_PREFS_NAME, MODE_PRIVATE)
            .getStringSet(KEY_UNLOCKED_THEME_IDS, null) ?: emptySet()
        return saved + "default"
    }

    private fun persistUnlockedThemeIds(ids: Set<String>) {
        getSharedPreferences(USER_PREFS_NAME, MODE_PRIVATE)
            .edit()
            .putStringSet(KEY_UNLOCKED_THEME_IDS, ids)
            .apply()
    }

    private fun loadActiveThemeId(): String? {
        return getSharedPreferences(USER_PREFS_NAME, MODE_PRIVATE)
            .getString(KEY_ACTIVE_THEME_ID, null)
    }

    private fun persistActiveThemeId(themeId: String?) {
        getSharedPreferences(USER_PREFS_NAME, MODE_PRIVATE)
            .edit()
            .putString(KEY_ACTIVE_THEME_ID, themeId)
            .apply()
    }

    private fun loadActiveCheerThemeId(): String? {
        return getSharedPreferences(USER_PREFS_NAME, MODE_PRIVATE)
            .getString(KEY_ACTIVE_CHEER_THEME_ID, null)
    }

    private fun persistActiveCheerThemeId(themeId: String?) {
        getSharedPreferences(USER_PREFS_NAME, MODE_PRIVATE)
            .edit()
            .putString(KEY_ACTIVE_CHEER_THEME_ID, themeId)
            .apply()
    }

    private fun loadLastSeenUpdateVersion(): String =
        getSharedPreferences(USER_PREFS_NAME, MODE_PRIVATE)
            .getString(KEY_LAST_SEEN_UPDATE_VERSION, null)
            .orEmpty()

    private fun persistLastSeenUpdateVersion(version: String) {
        getSharedPreferences(USER_PREFS_NAME, MODE_PRIVATE)
            .edit()
            .putString(KEY_LAST_SEEN_UPDATE_VERSION, version)
            .apply()
    }

    private fun loadLastSeenFeatureGuideVersion(): String {
        return getSharedPreferences(USER_PREFS_NAME, MODE_PRIVATE)
            .getString(KEY_LAST_SEEN_FEATURE_GUIDE_VERSION, null)
            .orEmpty()
    }

    private fun persistLastSeenFeatureGuideVersion(version: String) {
        if (version.isBlank()) return
        getSharedPreferences(USER_PREFS_NAME, MODE_PRIVATE)
            .edit()
            .putString(KEY_LAST_SEEN_FEATURE_GUIDE_VERSION, version)
            .apply()
    }

    private fun loadLastNotificationSettingsCheckVersion(): String {
        return getSharedPreferences(USER_PREFS_NAME, MODE_PRIVATE)
            .getString(KEY_LAST_NOTIFICATION_SETTINGS_CHECK_VERSION, null)
            .orEmpty()
    }

    private fun persistLastNotificationSettingsCheckVersion(version: String) {
        if (version.isBlank()) return
        getSharedPreferences(USER_PREFS_NAME, MODE_PRIVATE)
            .edit()
            .putString(KEY_LAST_NOTIFICATION_SETTINGS_CHECK_VERSION, version)
            .apply()
    }

    private fun handleAuthDeeplink(intent: Intent) {
        try {
            SupabaseClientProvider.client.handleDeeplinks(intent) {}
        } catch (e: Exception) {
            e.printStackTrace()
        }
    }

    private fun handleNotificationIntent(intent: Intent?) {
        if (intent == null) return
        // 포그라운드(onMessageReceived→showNotification)에서는 커스텀 extra 가 실리지만,
        // 백그라운드 notification 탭은 onMessageReceived 를 안 거치고 OS 가 FCM 원본 data 키를
        // 런처 인텐트 extra 로 넣는다. 두 경로 모두 지원하려면 원본 키(game_id/kind)도 읽어야 한다.
        val gameId = (intent.getStringExtra(BaseHapticMessagingService.EXTRA_GAME_ID)
            ?: intent.getStringExtra("game_id")).orEmpty()
        if (gameId.isBlank()) return
        val venting = intent.getBooleanExtra(BaseHapticMessagingService.EXTRA_VENTING, false) ||
            intent.getStringExtra("kind") == "venting_loss"
        NotificationIntentBus.post(
            gameId = gameId,
            homeTeam = intent.getStringExtra(BaseHapticMessagingService.EXTRA_HOME_TEAM)
                ?: intent.getStringExtra("home_team"),
            awayTeam = intent.getStringExtra(BaseHapticMessagingService.EXTRA_AWAY_TEAM)
                ?: intent.getStringExtra("away_team"),
            openHomeOnly = true,
            venting = venting,
        )
    }

    private fun handleDebugLiveScoreIntent(intent: Intent?): Boolean {
        if (!BuildConfig.DEBUG || intent?.action != ACTION_DEBUG_POST_LIVE_SCORE) return false
        val highlight = intent.getBooleanExtra("highlight", false)
        getSharedPreferences(USER_PREFS_NAME, MODE_PRIVATE)
            .edit()
            .putBoolean(LiveScoreNotificationManager.KEY_LOCK_SCREEN_LIVE_SCORE_ENABLED, true)
            .apply()
        val eventType = if (highlight) "SCORE" else "HIT"
        val eventText = if (highlight) "김현수 적시타 · 1점 추가" else "경기 진행 상황을 업데이트 중입니다"
        val state = BackendGamesRepository.LiveGameState(
            gameId = "debug-live-score-preview",
            homeTeam = Team.LG.name,
            awayTeam = Team.KIA.name,
            homeTeamId = Team.LG,
            awayTeamId = Team.KIA,
            homeScore = if (highlight) 5 else 4,
            awayScore = 3,
            inning = "9회초",
            status = GameStatus.LIVE,
            ball = 2,
            strike = 1,
            out = 1,
            baseFirst = true,
            baseSecond = false,
            baseThird = highlight,
            pitcher = "임찬규",
            batter = "김현수",
            pitcherPitchCount = 87,
            lastEventType = eventType
        )
        // progress_style: 삼성 Now bar 등록 검증용 ProgressStyle 프로토타입(검증 완료, 제거 예정).
        // promoted_proto: 진행바 없는 BSO 중심 promoted UI 후보 미리보기(highlight와 조합 가능).
        val posted = when {
            intent.getBooleanExtra("promoted_proto", false) ->
                LiveScoreNotificationManager.postPromotedUiPrototype(
                    context = this,
                    state = state,
                    highlight = highlight,
                    eventText = if (highlight) eventText else null
                )
            intent.getBooleanExtra("progress_style", false) ->
                LiveScoreNotificationManager.postProgressStylePrototype(this, state)
            else -> LiveScoreNotificationManager.post(
                context = this,
                state = state,
                latestEventType = eventType,
                latestEventDescription = eventText,
                highlightEvent = highlight,
                // force_style=promoted|classic — 검증용 스타일 강제(생략 시 설정 선택을 따름).
                forceStyle = when (intent.getStringExtra("force_style")?.lowercase()) {
                    "promoted" -> LiveScoreNotificationManager.Style.PROMOTED
                    "classic" -> LiveScoreNotificationManager.Style.CLASSIC
                    else -> null
                }
            )
        }
        Log.d("LiveScoreDebug", "debug live score notification posted=$posted highlight=$highlight")
        return true
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        handleAuthDeeplink(intent)
        if (handleDebugLiveScoreIntent(intent)) return
        handleNotificationIntent(intent)
    }

    override fun onResume() {
        super.onResume()
        // 즉시 업데이트 플로우가 중단된 경우 앱 사용 전에 다시 이어간다.
        appUpdateManager.appUpdateInfo.addOnSuccessListener { info ->
            if (info.updateAvailability() == UpdateAvailability.DEVELOPER_TRIGGERED_UPDATE_IN_PROGRESS &&
                info.isUpdateTypeAllowed(AppUpdateType.IMMEDIATE)
            ) {
                try {
                    appUpdateManager.startUpdateFlowForResult(
                        info,
                        this,
                        AppUpdateOptions.newBuilder(AppUpdateType.IMMEDIATE).build(),
                        REQUEST_CODE_IN_APP_UPDATE
                    )
                } catch (e: Exception) {
                    Log.e("InAppUpdate", "Failed to resume immediate update flow", e)
                }
            } else if (info.installStatus() == InstallStatus.DOWNLOADED) {
                appUpdateManager.completeUpdate()
            }
        }
    }

    override fun onDestroy() {
        super.onDestroy()
        appUpdateManager.unregisterListener(installStateUpdatedListener)
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        if (handleDebugLiveScoreIntent(intent)) {
            moveTaskToBack(true)
            return
        }
        appUpdateManager.registerListener(installStateUpdatedListener)
        checkForAppUpdate()
        MobileAds.initialize(this)
        MobileAds.setRequestConfiguration(
            RequestConfiguration.Builder()
                .setTestDeviceIds(listOf(
                    // Logcat에서 "Use new ConsentDebugSettings.Builder().addTestDeviceHashedId("XXXX")" 확인 후 추가
                    // "여기에_기기_해시_ID_붙여넣기"
                ))
                .build()
        )
        AuthManager.initialize()
        handleAuthDeeplink(intent)
        PushSetup.initialize(this)
        handleDebugLiveScoreIntent(intent)
        handleNotificationIntent(intent)
        val currentVersion = com.basehaptic.mobile.BuildConfig.VERSION_NAME
        val savedTeam = loadSavedTeamOrNull()
        val initialTeam = savedTeam ?: Team.NONE
        val initialShowOnboarding = savedTeam == null
        val initialTeamDisplayNameStyle = loadTeamDisplayNameStyle()
        val initialTeamDisplayNamePromptSeen = loadTeamDisplayNamePromptSeen()
        val initialUnlockedIds = loadUnlockedThemeIds()
        val initialActiveThemeId = loadActiveThemeId()
        val initialActiveTheme = initialActiveThemeId?.let { id ->
            ThemeStore.allThemes.find { it.id == id }
        }
        val initialActiveCheerThemeId = loadActiveCheerThemeId()
        val initialActiveCheerTheme = initialActiveCheerThemeId?.let { id ->
            StadiumCheerThemeStore.allThemes.find { it.id == id }
        }

        setContent {
            // ??猷⑦듃?먯꽌 ?좏깮 ? ?곹깭瑜?愿由ы븯怨??섏쐞 ?붾㈃?쇰줈 ?꾨떖
            var selectedTeam by remember { mutableStateOf(initialTeam) }
            var teamDisplayNameStyle by remember { mutableStateOf(initialTeamDisplayNameStyle) }
            var teamDisplayNamePromptSeen by remember { mutableStateOf(initialTeamDisplayNamePromptSeen) }
            var showOnboarding by remember { mutableStateOf(initialShowOnboarding) }

            BaseHapticTheme(
                selectedTeam = selectedTeam,
                teamDisplayNameStyle = teamDisplayNameStyle
            ) {
                androidx.compose.foundation.layout.Box {
                BaseHapticApp(
                    selectedTeam = selectedTeam,
                    onTeamChanged = { team ->
                        selectedTeam = team
                        persistSelectedTeam(team)
                    },
                    teamDisplayNameStyle = teamDisplayNameStyle,
                    onTeamDisplayNameStyleChanged = { style ->
                        teamDisplayNameStyle = style
                        persistTeamDisplayNameStyle(style)
                    },
                    teamDisplayNamePromptSeen = teamDisplayNamePromptSeen,
                    onTeamDisplayNamePromptSeen = {
                        teamDisplayNamePromptSeen = true
                        persistTeamDisplayNamePromptSeen()
                    },
                    showOnboarding = showOnboarding,
                    onOnboardingComplete = { team, style ->
                        selectedTeam = team
                        teamDisplayNameStyle = style
                        persistSelectedTeam(team)
                        persistTeamDisplayNameStyle(style)
                        teamDisplayNamePromptSeen = true
                        persistTeamDisplayNamePromptSeen()
                        showOnboarding = false
                    },
                    isExistingUserAtLaunch = savedTeam != null,
                    initialUnlockedThemeIds = initialUnlockedIds,
                    initialActiveTheme = initialActiveTheme,
                    initialActiveCheerTheme = initialActiveCheerTheme,
                    onPersistUnlockedThemeIds = ::persistUnlockedThemeIds,
                    onPersistActiveThemeId = ::persistActiveThemeId,
                    onPersistActiveCheerThemeId = ::persistActiveCheerThemeId,
                    loadLastSeenUpdateVersion = ::loadLastSeenUpdateVersion,
                    onPersistLastSeenUpdateVersion = ::persistLastSeenUpdateVersion,
                    loadLastSeenFeatureGuideVersion = ::loadLastSeenFeatureGuideVersion,
                    onPersistLastSeenFeatureGuideVersion = ::persistLastSeenFeatureGuideVersion,
                    loadLastNotificationSettingsCheckVersion = ::loadLastNotificationSettingsCheckVersion,
                    onPersistLastNotificationSettingsCheckVersion = ::persistLastNotificationSettingsCheckVersion,
                    onRequestNotificationPermission = { PushSetup.requestNotificationPermission(this@MainActivity) },
                )
                // 분풀이 플로우 풀스크린 오버레이 (홈카드·라이브 진입 공용, DEBUG 게이트)
                com.basehaptic.mobile.venting.ui.VentingFlowHost()
                // 보상형 광고 로드 대기 안내 — 모든 광고 유닛(워치·잠금화면·테마) 공통
                com.basehaptic.mobile.ui.components.RewardedAdLoadingOverlay()
                }
            }
        }
    }
}

@Composable
fun BaseHapticApp(
    selectedTeam: Team,
    onTeamChanged: (Team) -> Unit,
    teamDisplayNameStyle: TeamDisplayNameStyle,
    onTeamDisplayNameStyleChanged: (TeamDisplayNameStyle) -> Unit,
    teamDisplayNamePromptSeen: Boolean,
    onTeamDisplayNamePromptSeen: () -> Unit,
    showOnboarding: Boolean,
    onOnboardingComplete: (Team, TeamDisplayNameStyle) -> Unit,
    isExistingUserAtLaunch: Boolean = false,
    initialUnlockedThemeIds: Set<String> = setOf("default"),
    initialActiveTheme: ThemeData? = null,
    initialActiveCheerTheme: ThemeData? = null,
    onPersistUnlockedThemeIds: (Set<String>) -> Unit = {},
    onPersistActiveThemeId: (String?) -> Unit = {},
    onPersistActiveCheerThemeId: (String?) -> Unit = {},
    loadLastSeenUpdateVersion: () -> String = { "" },
    onPersistLastSeenUpdateVersion: (String) -> Unit = {},
    loadLastSeenFeatureGuideVersion: () -> String = { "" },
    onPersistLastSeenFeatureGuideVersion: (String) -> Unit = {},
    loadLastNotificationSettingsCheckVersion: () -> String = { "" },
    onPersistLastNotificationSettingsCheckVersion: (String) -> Unit = {},
    onRequestNotificationPermission: () -> Unit = {},
) {
    val authState by AuthManager.authState.collectAsState()
    val coroutineScope = rememberCoroutineScope()
    val context = LocalContext.current
    val lifecycleOwner = LocalLifecycleOwner.current
    // 회전·분할화면·프로세스 킬에도 라이브 관람 위치를 잃지 않도록 내비게이션 핵심 상태는 rememberSaveable 로 보존
    var currentView by rememberSaveable(stateSaver = ScreenSaver) { mutableStateOf<Screen>(Screen.Home) }
    val navigationHistory = rememberSaveable(saver = NavigationHistorySaver) { mutableStateListOf<Screen>() }
    var activeTheme by remember { mutableStateOf(initialActiveTheme) }
    var activeCheerTheme by remember { mutableStateOf(initialActiveCheerTheme) }
    var selectedGameId by rememberSaveable { mutableStateOf<String?>(null) }
    var syncedGameId by remember { mutableStateOf(loadSavedGameId(context, KEY_SYNCED_GAME_ID)) }
    var activeLiveScoreGameId by remember { mutableStateOf(loadSavedGameId(context, KEY_ACTIVE_LIVE_SCORE_GAME_ID)) }
    var registeredLiveScoreSessionGameId by remember { mutableStateOf<String?>(null) }
    var registeredWatchSessionGameId by remember { mutableStateOf<String?>(null) }
    var showWatchSyncDialog by rememberSaveable { mutableStateOf(false) }
    // showLiveScoreDialog 는 pendingLiveScoreGame(Game 객체, 저장 불가)에 의존하므로 remember 유지 — 잃어도 재요청 가능
    var showLiveScoreDialog by remember { mutableStateOf(false) }
    var showLiveScoreNotificationPermissionDialog by remember { mutableStateOf(false) }
    var resumeLiveScoreAfterNotificationSettings by remember { mutableStateOf(false) }
    var showGameNotStartedDialog by remember { mutableStateOf(false) }
    var pendingWatchSyncGameId by rememberSaveable { mutableStateOf<String?>(null) }
    var pendingWatchSyncNavigateToLive by rememberSaveable { mutableStateOf(false) }
    var pendingWatchSyncHomeTeam by rememberSaveable { mutableStateOf("") }
    var pendingWatchSyncAwayTeam by rememberSaveable { mutableStateOf("") }
    var pendingLiveScoreGame by remember { mutableStateOf<Game?>(null) }
    var requiredUpdateConfig by remember { mutableStateOf<BackendGamesRepository.AppConfig?>(null) }
    val observedMyTeamGameStatus = remember { mutableStateMapOf<String, GameStatus>() }
    val autoPromptedLiveGames = remember { mutableStateMapOf<String, Boolean>() }
    var unlockedThemeIds by remember { mutableStateOf(initialUnlockedThemeIds) }
    var pendingReleaseNote by remember { mutableStateOf<com.basehaptic.mobile.data.model.ReleaseNote?>(null) }
    var showFeatureGuide by remember { mutableStateOf(false) }
    var showExistingTeamDisplayNamePrompt by remember { mutableStateOf(false) }
    var pendingTeamDisplayNameStyle by remember(teamDisplayNameStyle) { mutableStateOf(teamDisplayNameStyle) }
    var pendingNotificationSettingsIssue by remember { mutableStateOf<String?>(null) }
    var todayGamesSnapshot by remember(selectedTeam) { mutableStateOf<List<Game>>(emptyList()) }
    var todayGamesLoadedDate by remember(selectedTeam) { mutableStateOf<LocalDate?>(null) }
    var todayGamesReloadToken by remember(selectedTeam) { mutableStateOf(0) }
    // 담타존: 방 목록 응답이 있을 때만(서버에서 켜져 있을 때만) 커뮤니티 탭과 라이브 상세 버튼을 그린다.
    val chatRooms by ChatAvailability.rooms.collectAsState()
    var chatEntryGameId by rememberSaveable { mutableStateOf<String?>(null) }
    var chatRoomOpen by remember { mutableStateOf(false) }
    val notificationPermissionLauncher = rememberLauncherForActivityResult(
        contract = ActivityResultContracts.RequestPermission()
    ) { granted ->
        val game = pendingLiveScoreGame
        if (granted && game != null && game.status == GameStatus.LIVE) {
            showLiveScoreDialog = true
        } else if (!granted) {
            pendingLiveScoreGame = null
        }
    }
    fun requestWatchSyncPrompt(
        gameId: String,
        navigateToLive: Boolean,
        homeTeam: String = "",
        awayTeam: String = "",
    ) {
        if (syncedGameId == gameId) return
        if (!activeLiveScoreGameId.isNullOrBlank() && activeLiveScoreGameId != gameId) {
            activeLiveScoreGameId = null
            LiveScoreNotificationManager.remove(context)
        }
        pendingWatchSyncGameId = gameId
        pendingWatchSyncNavigateToLive = navigateToLive
        pendingWatchSyncHomeTeam = homeTeam
        pendingWatchSyncAwayTeam = awayTeam
        showWatchSyncDialog = true
    }

    fun showNotificationSettingsPromptIfNeeded(currentVersion: String) {
        if (currentVersion.isBlank()) return
        if (loadLastNotificationSettingsCheckVersion() == currentVersion) return
        onPersistLastNotificationSettingsCheckVersion(currentVersion)
        pendingNotificationSettingsIssue = liveScoreNotificationSettingsIssue(context)
    }

    // 홈 피처 가이드는 신규 설치 1회만 — 한 번이라도 보았거나 미노출 처리(업데이트 사용자)되면 다시 띄우지 않는다.
    fun showFeatureGuideIfNeeded(currentVersion: String): Boolean {
        if (currentVersion.isBlank()) return false
        if (loadLastSeenFeatureGuideVersion().isNotEmpty()) return false
        showFeatureGuide = true
        return true
    }

    fun dismissFeatureGuide() {
        val currentVersion = com.basehaptic.mobile.BuildConfig.VERSION_NAME
        onPersistLastSeenFeatureGuideVersion(currentVersion)
        showFeatureGuide = false
        showNotificationSettingsPromptIfNeeded(currentVersion)
    }

    fun applyTeamDisplayNameStyle(style: TeamDisplayNameStyle) {
        onTeamDisplayNameStyleChanged(style)
        onTeamDisplayNamePromptSeen()
        com.basehaptic.mobile.wear.WearSettingsSyncManager.syncTeamDisplayNameStyleToWatch(context, style)
        TeamSubscriptionRegistrar.syncIfNeeded(context)
        if (authState is AuthState.LoggedIn) {
            coroutineScope.launch {
                try {
                    withContext(Dispatchers.IO) {
                        ThemeRepository.saveTeamDisplayNameStyle(style.name)
                    }
                } catch (e: Exception) { e.printStackTrace() }
            }
        }
    }

    fun navigateTo(targetView: Screen) {
        if (targetView == currentView) return
        navigationHistory.add(currentView)
        currentView = targetView
    }

    fun closeWatchSyncDialog() {
        showWatchSyncDialog = false
        pendingWatchSyncGameId = null
        pendingWatchSyncHomeTeam = ""
        pendingWatchSyncAwayTeam = ""
        pendingWatchSyncNavigateToLive = false
    }

    fun confirmPendingWatchSync() {
        val gameId = pendingWatchSyncGameId
        if (gameId.isNullOrBlank()) {
            closeWatchSyncDialog()
            return
        }
        val shouldNavigate = pendingWatchSyncNavigateToLive

        fun completeSync() {
            syncedGameId = gameId
            if (!activeLiveScoreGameId.isNullOrBlank() && activeLiveScoreGameId != gameId) {
                activeLiveScoreGameId = null
                LiveScoreNotificationManager.remove(context)
            }
            closeWatchSyncDialog()
            if (shouldNavigate && currentView != Screen.LiveGame) {
                navigateTo(Screen.LiveGame)
            }
            android.widget.Toast.makeText(context, "워치와 동기화되었습니다", android.widget.Toast.LENGTH_SHORT).show()
        }

        if (WatchSyncAdLedger.hasViewed(context, gameId)) {
            completeSync()
            return
        }

        showWatchSyncDialog = false
        // 광고 게이트 정책: 보상 획득(REWARD_EARNED) 또는 광고 자체 로드 실패(LOAD_FAILED, no-fill/네트워크)만 통과.
        // 보상 전에 광고를 닫으면(DISMISSED_WITHOUT_REWARD) 거부, 중복 요청(BUSY)은 pending 상태를 건드리지 않는 no-op.
        RewardedAdManager.loadAndShowAd(
            context = context,
            adUnitId = RewardedAdManager.WATCH_SYNC_AD_UNIT,
            format = RewardedAdFormat.REWARDED_INTERSTITIAL,
        ) { result ->
            when (result) {
                RewardedAdResult.REWARD_EARNED -> {
                    WatchSyncAdLedger.markViewed(context, gameId)
                    completeSync()
                }
                RewardedAdResult.LOAD_FAILED -> completeSync()
                RewardedAdResult.DISMISSED_WITHOUT_REWARD -> closeWatchSyncDialog()
                RewardedAdResult.BUSY -> Unit
            }
        }
    }

    fun applyWatchSyncResponse(gameId: String, accepted: Boolean) {
        if (gameId.isBlank()) return

        if (accepted) {
            NotificationManagerCompat.from(context).cancel(gameId.hashCode())
            selectedGameId = gameId
            pendingWatchSyncGameId = gameId
            pendingWatchSyncNavigateToLive = true
            pendingWatchSyncHomeTeam = ""
            pendingWatchSyncAwayTeam = ""
            confirmPendingWatchSync()
        } else if (pendingWatchSyncGameId == gameId) {
            closeWatchSyncDialog()
        }
    }

    fun closeLiveScoreDialog() {
        showLiveScoreDialog = false
        pendingLiveScoreGame = null
    }

    fun openRequiredUpdateStore() {
        val url = requiredUpdateConfig?.storeUrl?.takeIf { it.isNotBlank() } ?: ANDROID_STORE_URL
        runCatching {
            context.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(url)))
        }.onFailure {
            context.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse("https://play.google.com/store/apps/details?id=com.basehaptic.mobile")))
        }
    }

    fun confirmPendingLiveScore() {
        val game = pendingLiveScoreGame ?: run {
            closeLiveScoreDialog()
            return
        }

        fun completeLiveScoreStart() {
            if (!syncedGameId.isNullOrBlank() && syncedGameId != game.id) {
                syncedGameId = null
            }
            context.getSharedPreferences(USER_PREFS_NAME, android.content.Context.MODE_PRIVATE)
                .edit()
                .putBoolean(LiveScoreNotificationManager.KEY_LOCK_SCREEN_LIVE_SCORE_ENABLED, true)
                .apply()
            activeLiveScoreGameId = game.id
            closeLiveScoreDialog()
        }

        if (LiveScoreAdLedger.hasViewed(context, game.id)) {
            completeLiveScoreStart()
            return
        }

        showLiveScoreDialog = false
        // 광고 게이트 정책: 보상 획득 또는 광고 로드 실패만 통과, 조기 닫기는 거부, BUSY 는 no-op (confirmPendingWatchSync 와 동일)
        RewardedAdManager.loadAndShowAd(
            context = context,
            adUnitId = RewardedAdManager.LIVE_SCORE_AD_UNIT,
            format = RewardedAdFormat.REWARDED_INTERSTITIAL,
        ) { result ->
            when (result) {
                RewardedAdResult.REWARD_EARNED -> {
                    LiveScoreAdLedger.markViewed(context, game.id)
                    completeLiveScoreStart()
                }
                RewardedAdResult.LOAD_FAILED -> completeLiveScoreStart()
                RewardedAdResult.DISMISSED_WITHOUT_REWARD -> closeLiveScoreDialog()
                RewardedAdResult.BUSY -> Unit
            }
        }
    }

    fun toggleHomeLiveScore(game: Game) {
        if (activeLiveScoreGameId == game.id) {
            activeLiveScoreGameId = null
            LiveScoreNotificationManager.remove(context)
            return
        }

        if (game.status != GameStatus.LIVE) {
            showGameNotStartedDialog = true
            return
        }

        if (isLiveScoreNotificationPermissionBlocked(context)) {
            pendingLiveScoreGame = game
            showLiveScoreNotificationPermissionDialog = true
            return
        }

        pendingLiveScoreGame = game
        showLiveScoreDialog = true
    }

    fun consumePendingWatchSyncResponse() {
        while (true) {
            val response = WearWatchSyncBridge.consumePendingResponse(context) ?: break
            applyWatchSyncResponse(
                gameId = response.gameId,
                accepted = response.accepted
            )
        }
    }

    fun navigateBack(): Boolean {
        if (showWatchSyncDialog) {
            closeWatchSyncDialog()
            return true
        }
        if (navigationHistory.isNotEmpty()) {
            currentView = navigationHistory.removeAt(navigationHistory.lastIndex)
            return true
        }
        if (currentView != Screen.Home) {
            currentView = Screen.Home
            return true
        }
        return false
    }

    val canHandleBack =
        showWatchSyncDialog || navigationHistory.isNotEmpty() || currentView != Screen.Home
    BackHandler(enabled = canHandleBack) {
        navigateBack()
    }

    DisposableEffect(context) {
        val receiver = object : BroadcastReceiver() {
            override fun onReceive(context: android.content.Context?, intent: Intent?) {
                if (intent?.action == WearWatchSyncBridge.ACTION_WATCH_SYNC_RESPONSE) {
                    consumePendingWatchSyncResponse()
                }
            }
        }
        val filter = IntentFilter(WearWatchSyncBridge.ACTION_WATCH_SYNC_RESPONSE)
        // 앱 내부 브로드캐스트만 수신 — 외부 앱 노출 차단
        ContextCompat.registerReceiver(context, receiver, filter, ContextCompat.RECEIVER_NOT_EXPORTED)
        consumePendingWatchSyncResponse()

        onDispose {
            context.unregisterReceiver(receiver)
        }
    }

    // Supabase 테마/설정 동기화 (로그인 시)
    LaunchedEffect(authState) {
        if (authState is AuthState.LoggedIn) {
            try {
                val ids = withContext(Dispatchers.IO) { ThemeRepository.fetchUnlockedThemeIds() }
                unlockedThemeIds = ids
                onPersistUnlockedThemeIds(ids)

                val settings = withContext(Dispatchers.IO) { ThemeRepository.fetchUserSettings() }
                if (settings.activeThemeId != null) {
                    activeTheme = ThemeStore.allThemes.find { it.id == settings.activeThemeId }
                    onPersistActiveThemeId(settings.activeThemeId)
                }
                if (settings.selectedTeam != null) {
                    val serverTeam = Team.fromString(settings.selectedTeam)
                    if (serverTeam != Team.NONE && serverTeam != selectedTeam) {
                        onTeamChanged(serverTeam)
                    }
                }
                if (settings.teamDisplayNameStyle != null) {
                    val serverStyle = TeamDisplayNameStyle.fromString(settings.teamDisplayNameStyle)
                    if (serverStyle != teamDisplayNameStyle) {
                        onTeamDisplayNameStyleChanged(serverStyle)
                    }
                    onTeamDisplayNamePromptSeen()
                }
            } catch (e: Exception) {
                e.printStackTrace()
            }
        }
    }

    LaunchedEffect(Unit) {
        val config = withContext(Dispatchers.IO) {
            BackendGamesRepository.fetchAppConfig(
                platform = "android",
                version = com.basehaptic.mobile.BuildConfig.VERSION_NAME
            )
        }
        if (config != null && requiresServerUpdate(com.basehaptic.mobile.BuildConfig.VERSION_NAME, config)) {
            requiredUpdateConfig = config
        }
    }

    LaunchedEffect(selectedTeam, teamDisplayNameStyle) {
        if (selectedTeam != Team.NONE) {
            WearThemeSyncManager.syncThemeToWatch(context, selectedTeam, activeTheme?.id)
            com.basehaptic.mobile.wear.WearSettingsSyncManager.syncTeamDisplayNameStyleToWatch(context, teamDisplayNameStyle)
        }
    }

    // 워치에 사용자 설정 초기 동기화 (영상 알림 토글, 라이브 알림 마스터 스위치)
    LaunchedEffect(teamDisplayNameStyle) {
        val prefs = context.getSharedPreferences("basehaptic_user_prefs", android.content.Context.MODE_PRIVATE)
        val videoEnabled = prefs.getBoolean("event_video_enabled", true)
        val liveHapticEnabled = prefs.getBoolean("live_haptic_enabled", true)
        com.basehaptic.mobile.wear.WearSettingsSyncManager.syncEventVideoEnabledToWatch(context, videoEnabled)
        com.basehaptic.mobile.wear.WearSettingsSyncManager.syncLiveHapticEnabledToWatch(context, liveHapticEnabled)
        com.basehaptic.mobile.wear.WearSettingsSyncManager.syncTeamDisplayNameStyleToWatch(context, teamDisplayNameStyle)
    }

    LaunchedEffect(showOnboarding, teamDisplayNamePromptSeen, selectedTeam) {
        if (!showOnboarding && selectedTeam != Team.NONE && !teamDisplayNamePromptSeen) {
            pendingTeamDisplayNameStyle = teamDisplayNameStyle
            showExistingTeamDisplayNamePrompt = true
        }
    }

    DisposableEffect(
        lifecycleOwner,
        selectedTeam,
        resumeLiveScoreAfterNotificationSettings,
        pendingLiveScoreGame
    ) {
        val observer = LifecycleEventObserver { _, event ->
            if (event == Lifecycle.Event.ON_RESUME) {
                // 매 ON_RESUME 마다 새로 fetch — 같은 날 안에서도 SCHEDULED→LIVE 전이를 반영.
                todayGamesReloadToken += 1
                if (resumeLiveScoreAfterNotificationSettings) {
                    resumeLiveScoreAfterNotificationSettings = false
                    val game = pendingLiveScoreGame
                    if (!isLiveScoreNotificationPermissionBlocked(context) &&
                        game != null &&
                        game.status == GameStatus.LIVE
                    ) {
                        showLiveScoreDialog = true
                    } else if (isLiveScoreNotificationPermissionBlocked(context)) {
                        pendingLiveScoreGame = null
                    }
                }
            }
        }
        lifecycleOwner.lifecycle.addObserver(observer)
        onDispose {
            lifecycleOwner.lifecycle.removeObserver(observer)
        }
    }

    LaunchedEffect(selectedTeam, todayGamesReloadToken) {
        if (selectedTeam == Team.NONE) {
            todayGamesSnapshot = emptyList()
            todayGamesLoadedDate = null
            return@LaunchedEffect
        }

        // 첫 진입: 캐시로 즉시 페인트 (이미 채워져 있으면 스킵해 깜빡임 방지)
        if (todayGamesSnapshot.isEmpty()) {
            val cachedGames = runCatching {
                withContext(Dispatchers.IO) {
                    BackendGamesRepository.peekTodayGamesCache(context.applicationContext, selectedTeam)
                }
            }.getOrNull().orEmpty()
            if (cachedGames.isNotEmpty()) {
                todayGamesSnapshot = cachedGames
            }
        }

        // 항상 네트워크에서 갱신 — 점수/상태(LIVE) 변경 반영.
        val freshGames = runCatching {
            withContext(Dispatchers.IO) {
                BackendGamesRepository.fetchTodayGamesCached(context.applicationContext, selectedTeam)
            }
        }.getOrNull()
        if (freshGames != null) {
            // 날씨 하이드레이션(경기당 네트워크 호출, KMA 지연 시 수 초)을 기다리지 않고
            // 경기 데이터를 먼저 페인트한다. 이전 스냅샷의 날씨는 동기적으로 보존.
            val paintedGames = mergePreservedGameWeather(
                games = freshGames,
                previousGames = todayGamesSnapshot
            )
            todayGamesSnapshot = paintedGames
            todayGamesLoadedDate = LocalDate.now()

            todayGamesSnapshot = hydrateMissingGameWeather(paintedGames)
        }
    }

    // 폴링 service 는 제거됨 (백엔드 visible push 가 응원팀 경기 시작 알림 대체).
    // Service 는 워치 관람 시작 시점부터만 가동 (아래 LaunchedEffect).

    // Start/stop streaming via service when watch sync or live_score lockscreen card changes.
    LaunchedEffect(activeLiveScoreGameId, syncedGameId, selectedTeam) {
        context.getSharedPreferences(USER_PREFS_NAME, android.content.Context.MODE_PRIVATE)
            .edit()
            .putString(KEY_SYNCED_GAME_ID, syncedGameId.orEmpty())
            .putString(KEY_SYNCED_MY_TEAM, selectedTeam.name)
            .putString(KEY_ACTIVE_LIVE_SCORE_GAME_ID, activeLiveScoreGameId.orEmpty())
            .putBoolean(
                LiveScoreNotificationManager.KEY_LOCK_SCREEN_LIVE_SCORE_ENABLED,
                !activeLiveScoreGameId.isNullOrBlank()
            )
            .apply()

        val previousLiveScore = registeredLiveScoreSessionGameId
        if (!previousLiveScore.isNullOrBlank() && previousLiveScore != activeLiveScoreGameId) {
            LiveViewSessionRegistrar.setActive(
                context = context,
                gameId = previousLiveScore,
                surface = "android",
                active = false,
                myTeam = selectedTeam.name,
            )
        }
        if (!activeLiveScoreGameId.isNullOrBlank() && activeLiveScoreGameId != previousLiveScore) {
            LiveViewSessionRegistrar.setActive(
                context = context,
                gameId = activeLiveScoreGameId!!,
                surface = "android",
                active = true,
                myTeam = selectedTeam.name,
            )
        }
        registeredLiveScoreSessionGameId = activeLiveScoreGameId

        val previousWatch = registeredWatchSessionGameId
        if (!previousWatch.isNullOrBlank() && previousWatch != syncedGameId) {
            LiveViewSessionRegistrar.setActive(
                context = context,
                gameId = previousWatch,
                surface = "wearos",
                active = false,
                myTeam = selectedTeam.name,
            )
        }
        if (!syncedGameId.isNullOrBlank() && syncedGameId != previousWatch) {
            LiveViewSessionRegistrar.setActive(
                context = context,
                gameId = syncedGameId!!,
                surface = "wearos",
                active = true,
                myTeam = selectedTeam.name,
            )
        }
        registeredWatchSessionGameId = syncedGameId
    }

    LaunchedEffect(syncedGameId, activeLiveScoreGameId, selectedTeam) {
        val gameId = syncedGameId ?: activeLiveScoreGameId
        if (!gameId.isNullOrBlank()) {
            val intent = Intent(context, GameSyncForegroundService::class.java).apply {
                action = GameSyncForegroundService.ACTION_START_STREAMING
                putExtra(GameSyncForegroundService.EXTRA_GAME_ID, gameId)
                putExtra(GameSyncForegroundService.EXTRA_SELECTED_TEAM, selectedTeam.name)
                putExtra(GameSyncForegroundService.EXTRA_WATCH_SYNC_ENABLED, syncedGameId == gameId)
                putExtra(GameSyncForegroundService.EXTRA_LIVE_SCORE_ENABLED, activeLiveScoreGameId == gameId)
            }
            context.startService(intent)
        } else {
            val intent = Intent(context, GameSyncForegroundService::class.java).apply {
                action = GameSyncForegroundService.ACTION_STOP_STREAMING
            }
            context.startService(intent)
        }
    }

    // 푸시 알림 탭 → MainActivity 진입 시 NotificationIntentBus 로 게임 정보 전달.
    // 항상 홈으로 착지 → 그 위에 광고 게이트가 있는 워치 관람 팝업. 취소 시 홈 유지.
    // 워치 미설치는 팝업 없이 홈에 머문다.
    val pendingNotificationIntent by NotificationIntentBus.pending.collectAsState()
    LaunchedEffect(pendingNotificationIntent) {
        val pending = pendingNotificationIntent ?: return@LaunchedEffect
        if (showOnboarding) {
            NotificationIntentBus.consume()
            return@LaunchedEffect
        }

        // 패배 분풀이 딥링크 (kind=venting_loss) — DEBUG 게이트 뒤에서만 소비.
        // 홈 착지 후 서버 regret-top5(폴백: 로컬 규칙)로 컨텍스트를 만들어 분풀이 플로우를 연다.
        if (pending.venting && com.basehaptic.mobile.venting.VentingFeatureFlag.isEnabled(context)) {
            // 탭 즉시 로딩 오버레이(💢+스피너)를 띄워 데이터 로드 동안 홈이 보이는 플래시를 없앤다.
            com.basehaptic.mobile.venting.ui.VentingFlowController.showLoading()
            selectedGameId = pending.gameId
            if (currentView != Screen.Home) {
                navigateTo(Screen.Home)
            }
            val ventingContext = withContext(Dispatchers.IO) {
                val prefsTeam = context.applicationContext
                    .getSharedPreferences("basehaptic_user_prefs", android.content.Context.MODE_PRIVATE)
                    .getString("selected_team", null)
                val myTeam = prefsTeam?.let { Team.fromString(it) } ?: Team.NONE
                if (myTeam == Team.NONE) return@withContext null
                // 3개 호출을 병렬로 — 순차면 합산(≈1초)돼 홈이 잠깐 보이는 딜레이가 생긴다.
                val stateD = async { BackendGamesRepository.fetchGameState(pending.gameId) }
                val boxscoreD = async { BackendGamesRepository.fetchGameBoxscore(pending.gameId) }
                val regretD = async { BackendGamesRepository.fetchVentingRegretTop5(pending.gameId) }
                val state = stateD.await()
                val boxscore = boxscoreD.await()
                val regret = regretD.await()
                val serverContext = regret?.let {
                    com.basehaptic.mobile.venting.ServerRegretProvider.buildContext(
                        gameId = pending.gameId,
                        state = state,
                        boxscore = boxscore,
                        myTeam = myTeam,
                        regret = it
                    )
                }
                serverContext ?: run {
                    val liveState = state ?: return@run null
                    val events = BackendGamesRepository
                        .fetchGameEvents(pending.gameId, after = 0, limit = 50)
                        ?.items.orEmpty()
                    com.basehaptic.mobile.venting.LiveRegretProvider
                        .buildContext(liveState, events, boxscore, myTeam)
                }
            }
            if (ventingContext != null) {
                com.basehaptic.mobile.venting.ui.VentingFlowController.open(
                    ventingContext,
                    backLabel = "경기",
                    entrySource = "loss_push"
                )
            } else {
                // 컨텍스트 못 만들면 로딩만 내리고 홈에 머문다.
                com.basehaptic.mobile.venting.ui.VentingFlowController.dismissLoading()
            }
            NotificationIntentBus.consume()
            return@LaunchedEffect
        }

        selectedGameId = pending.gameId
        if (currentView != Screen.Home) {
            navigateTo(Screen.Home)
        }
        if (pending.openHomeOnly) {
            NotificationIntentBus.consume()
            return@LaunchedEffect
        }
        val status = withContext(Dispatchers.IO) {
            WatchCompanionStatusRepository.getStatus(context.applicationContext)
        }
        if (status is WatchCompanionStatus.Installed) {
            requestWatchSyncPrompt(
                gameId = pending.gameId,
                navigateToLive = true,
                homeTeam = pending.homeTeam.orEmpty(),
                awayTeam = pending.awayTeam.orEmpty(),
            )
        }
        NotificationIntentBus.consume()
    }

    // 담타존 켜짐 여부: 앱이 화면에 올라올 때 일반 조회 한 번(5분 안에 받은 값이 있으면 건너뜀).
    // 연결은 만들지 않는다. 주기 조회는 커뮤니티 탭이 보일 때만 그 화면이 한다.
    LaunchedEffect(lifecycleOwner, selectedTeam, showOnboarding) {
        if (showOnboarding) return@LaunchedEffect
        lifecycleOwner.repeatOnLifecycle(Lifecycle.State.STARTED) {
            ChatAvailability.refreshIfStale(selectedTeam, maxAgeMs = 5 * 60 * 1000L)
        }
    }
    // 라이브 상세에 들어올 때 버튼을 그릴지 정하려고 1분 넘은 값이면 한 번 다시 받는다.
    LaunchedEffect(currentView, selectedTeam) {
        if (currentView == Screen.LiveGame) {
            ChatAvailability.refreshIfStale(selectedTeam, maxAgeMs = 60 * 1000L)
        }
    }
    // 보고 있는 중에 꺼지면 탭이 사라지므로 이전 화면으로 돌려보낸다.
    LaunchedEffect(chatRooms == null, currentView) {
        if (chatRooms == null && currentView == Screen.Community) {
            chatEntryGameId = null
            navigateBack()
        }
    }

    if (showOnboarding) {
        OnboardingScreen(
            onComplete = { team, style ->
                onOnboardingComplete(team, style)
            },
            initialSelectedTeam = selectedTeam,
            initialDisplayNameStyle = teamDisplayNameStyle,
            authState = authState,
            onSignInWithKakao = {
                coroutineScope.launch { AuthManager.signInWithKakao() }
            }
        )
    } else {
        Scaffold(
            bottomBar = {
                val inChatRoom = currentView == Screen.Community && chatRoomOpen
                if (currentView != Screen.LiveGame && currentView != Screen.WatchTest && !inChatRoom) {
                    BottomNavigationBar(
                        currentView = currentView,
                        communityTabTitle = chatRooms?.title,
                        onNavigate = { navigateTo(it) }
                    )
                }
            }
        ) { paddingValues ->
            Box(
                modifier = Modifier
                    .fillMaxSize()
                    .padding(paddingValues)
            ) {
                when (currentView) {
                    Screen.Home -> HomeScreen(
                        selectedTeam = selectedTeam,
                        todayGames = if (BuildConfig.DEBUG && DEBUG_FORCE_EMPTY_HOME_GAMES_FOR_UPDATE_QA) {
                            emptyList()
                        } else {
                            todayGamesSnapshot
                        },
                        syncedGameId = syncedGameId,
                        activeLiveScoreGameId = activeLiveScoreGameId,
                        showUpdateHighlights = showFeatureGuide,
                        onDismissUpdateHighlights = { dismissFeatureGuide() },
                        onToggleWatchSync = { game ->
                            if (syncedGameId == game.id) {
                                syncedGameId = null
                            } else if (game.status != GameStatus.LIVE) {
                                showGameNotStartedDialog = true
                            } else {
                                requestWatchSyncPrompt(
                                    gameId = game.id,
                                    navigateToLive = false,
                                    homeTeam = game.homeTeamId.displayName(teamDisplayNameStyle),
                                    awayTeam = game.awayTeamId.displayName(teamDisplayNameStyle),
                                )
                            }
                        },
                        onToggleLiveScore = { game ->
                            toggleHomeLiveScore(game)
                        },
                        onSelectGame = { game ->
                            selectedGameId = game.id
                            navigateTo(Screen.LiveGame)
                        }
                    )
                    Screen.LiveGame -> LiveGameScreen(
                        gameId = selectedGameId,
                        syncedGameId = syncedGameId,
                        onSetSyncedGame = { next -> syncedGameId = next },
                        onBack = { navigateBack() },
                        // 방이 열려 있는 경기에서만 담타존 버튼을 그린다(시작 전·닫힘이면 없음).
                        showChatButton = chatRooms?.game(selectedGameId)?.state == "open",
                        onOpenChat = {
                            chatEntryGameId = selectedGameId
                            navigateTo(Screen.Community)
                        }
                    )
                    Screen.Community -> CommunityScreen(
                        selectedTeam = selectedTeam,
                        entryGameId = chatEntryGameId,
                        onEntryConsumed = { chatEntryGameId = null },
                        onExit = { navigateBack() },
                        onRoomOpenChanged = { open -> chatRoomOpen = open }
                    )
                    Screen.Store -> ThemeStoreScreen(
                        activeTheme = activeTheme,
                        activeCheerTheme = activeCheerTheme,
                        unlockedThemeIds = unlockedThemeIds,
                        onApplyTheme = { theme ->
                            activeTheme = theme
                            onPersistActiveThemeId(theme?.id)
                            WearThemeSyncManager.syncThemeToWatch(context, selectedTeam, theme?.id)
                            if (authState is AuthState.LoggedIn) {
                                coroutineScope.launch {
                                    try {
                                        withContext(Dispatchers.IO) {
                                            ThemeRepository.saveActiveTheme(theme?.id)
                                        }
                                    } catch (e: Exception) { e.printStackTrace() }
                                }
                            }
                        },
                        onApplyCheerTheme = { theme ->
                            // 응원 테마는 워치 페이스 테마와 무관하게 별도 영속화. WearThemeSyncManager 호출 X.
                            // TODO(stadium-cheer): 활성화 시 워치에 active_cheer_theme_id 동기화 + 풀스크린 응원 화면이 이 테마로 렌더링되도록 연결.
                            activeCheerTheme = theme
                            onPersistActiveCheerThemeId(theme?.id)
                        },
                        onUnlockTheme = { theme ->
                            // 광고 게이트 정책: 보상 획득 또는 광고 로드 실패만 해금, 조기 닫기·BUSY 는 no-op (워치 동기화 게이트와 동일)
                            RewardedAdManager.loadAndShowAd(
                                context = context,
                                adUnitId = RewardedAdManager.THEME_STORE_AD_UNIT,
                            ) { result ->
                                val granted = result == RewardedAdResult.REWARD_EARNED ||
                                    result == RewardedAdResult.LOAD_FAILED
                                if (!granted) return@loadAndShowAd
                                unlockedThemeIds = unlockedThemeIds + theme.id
                                onPersistUnlockedThemeIds(unlockedThemeIds)
                                if (theme.id.startsWith("cheer_")) {
                                    activeCheerTheme = theme
                                    onPersistActiveCheerThemeId(theme.id)
                                } else {
                                    activeTheme = theme
                                    onPersistActiveThemeId(theme.id)
                                    WearThemeSyncManager.syncThemeToWatch(context, selectedTeam, theme.id)
                                }
                                if (authState is AuthState.LoggedIn) {
                                    coroutineScope.launch {
                                        try {
                                            withContext(Dispatchers.IO) {
                                                ThemeRepository.saveUnlock(theme.id)
                                                if (!theme.id.startsWith("cheer_")) {
                                                    ThemeRepository.saveActiveTheme(theme.id)
                                                }
                                            }
                                        } catch (e: Exception) { e.printStackTrace() }
                                    }
                                }
                            }
                        },
                    )
                    Screen.Settings -> SettingsScreen(
                        selectedTeam = selectedTeam,
                        teamDisplayNameStyle = teamDisplayNameStyle,
                        onChangeTeam = { team ->
                            onTeamChanged(team)
                            if (authState is AuthState.LoggedIn) {
                                coroutineScope.launch {
                                    try {
                                        withContext(Dispatchers.IO) {
                                            ThemeRepository.saveSelectedTeam(team.name)
                                        }
                                    } catch (e: Exception) { e.printStackTrace() }
                                }
                            }
                        },
                        onChangeTeamDisplayNameStyle = { style ->
                            applyTeamDisplayNameStyle(style)
                        },
                        onOpenWatchTest = { navigateTo(Screen.WatchTest) },
                        authState = authState,
                        onSignInWithKakao = {
                            coroutineScope.launch { AuthManager.signInWithKakao() }
                        },
                        onSignOut = {
                            coroutineScope.launch { AuthManager.signOut() }
                        },
                        onDeleteAccount = {
                            AuthManager.deleteAccount(context)
                        }
                    )
                    Screen.WatchTest -> WatchTestScreen(
                        selectedTeam = selectedTeam,
                        onBack = { navigateBack() }
                    )
                    // TODO(my-team-tab): 컨테이너에 응원 랭킹·향후 팀별 뉴스 임베드.
                    Screen.MyTeam -> MyTeamScreen(
                        selectedTeam = selectedTeam,
                        todayGames = todayGamesSnapshot,
                    )
                }
            }
        }

        if (showExistingTeamDisplayNamePrompt && selectedTeam != Team.NONE) {
            TeamDisplayNameStyleDialog(
                team = selectedTeam,
                selectedStyle = pendingTeamDisplayNameStyle,
                onStyleSelected = { pendingTeamDisplayNameStyle = it },
                onConfirm = {
                    applyTeamDisplayNameStyle(pendingTeamDisplayNameStyle)
                    showExistingTeamDisplayNamePrompt = false
                },
                onDismiss = {
                    applyTeamDisplayNameStyle(teamDisplayNameStyle)
                    showExistingTeamDisplayNamePrompt = false
                }
            )
        }

        if (showWatchSyncDialog && pendingWatchSyncGameId != null) {
            val hasViewedAd = WatchSyncAdLedger.hasViewed(context, pendingWatchSyncGameId!!)
            val suffix = if (hasViewedAd) "" else "광고 관람 후 동기화됩니다."
            val dialogMessage = if (
                pendingWatchSyncHomeTeam.isNotEmpty() && pendingWatchSyncAwayTeam.isNotEmpty()
            ) {
                listOf("$pendingWatchSyncAwayTeam vs $pendingWatchSyncHomeTeam", suffix)
                    .filter { it.isNotBlank() }
                    .joinToString("\n")
            } else {
                suffix.ifBlank { "워치 동기화를 시작할까요?" }
            }
            AlertDialog(
                onDismissRequest = { closeWatchSyncDialog() },
                title = { Text(text = "워치로 보시겠습니까?") },
                text = { Text(text = dialogMessage) },
                confirmButton = {
                    TextButton(
                        onClick = {
                            confirmPendingWatchSync()
                        }
                    ) {
                        Text("확인")
                    }
                },
                dismissButton = {
                    TextButton(
                        onClick = {
                            closeWatchSyncDialog()
                        }
                    ) {
                        Text("취소")
                    }
                }
            )
        }

        if (showLiveScoreDialog && pendingLiveScoreGame != null) {
            val hasViewedAd = LiveScoreAdLedger.hasViewed(context, pendingLiveScoreGame!!.id)
            AlertDialog(
                onDismissRequest = { closeLiveScoreDialog() },
                title = { Text(text = "잠금화면에서 보시겠습니까?") },
                text = {
                    Text(
                        text = if (hasViewedAd) {
                            "잠금화면 라이브 스코어를 시작할까요?"
                        } else {
                            "광고 관람 후 경기 확인 가능합니다."
                        }
                    )
                },
                confirmButton = {
                    TextButton(
                        onClick = {
                            confirmPendingLiveScore()
                        }
                    ) {
                        Text("확인")
                    }
                },
                dismissButton = {
                    TextButton(
                        onClick = {
                            closeLiveScoreDialog()
                        }
                    ) {
                        Text("취소")
                    }
                }
            )
        }

        if (showGameNotStartedDialog) {
            AlertDialog(
                onDismissRequest = { showGameNotStartedDialog = false },
                title = { Text(text = "경기 시작 전입니다.") },
                confirmButton = {
                    TextButton(onClick = { showGameNotStartedDialog = false }) {
                        Text("확인")
                    }
                }
            )
        }

        if (showLiveScoreNotificationPermissionDialog) {
            AlertDialog(
                onDismissRequest = {
                    showLiveScoreNotificationPermissionDialog = false
                    pendingLiveScoreGame = null
                },
                title = { Text(text = "알림 허용이 필요합니다") },
                text = {
                    Text(text = "경기 확인을 위해서는 알림 허용이 필요합니다.")
                },
                confirmButton = {
                    TextButton(
                        onClick = {
                            showLiveScoreNotificationPermissionDialog = false
                            if (isNotificationRuntimePermissionMissing(context)) {
                                notificationPermissionLauncher.launch(Manifest.permission.POST_NOTIFICATIONS)
                            } else {
                                resumeLiveScoreAfterNotificationSettings = true
                                openLiveScoreNotificationSettings(context)
                            }
                        }
                    ) {
                        Text("알림 허용")
                    }
                },
                dismissButton = {
                    TextButton(
                        onClick = {
                            showLiveScoreNotificationPermissionDialog = false
                            pendingLiveScoreGame = null
                        }
                    ) {
                        Text("취소")
                    }
                }
            )
        }

        requiredUpdateConfig?.let { config ->
            AlertDialog(
                onDismissRequest = {},
                title = { Text(text = config.updateTitle.ifBlank { "업데이트가 필요합니다" }) },
                text = {
                    Text(
                        text = config.updateMessage.ifBlank {
                            "안정적인 서비스 운영을 위해 최신 버전으로 업데이트해 주세요."
                        }
                    )
                },
                confirmButton = {
                    Button(onClick = { openRequiredUpdateStore() }) {
                        Text(text = "업데이트")
                    }
                }
            )
        }

        if (
            requiredUpdateConfig == null &&
            pendingReleaseNote == null &&
            !showFeatureGuide &&
            pendingNotificationSettingsIssue != null
        ) {
            AlertDialog(
                onDismissRequest = { pendingNotificationSettingsIssue = null },
                title = { Text(text = "알림 설정을 확인해 주세요") },
                text = {
                    Text(
                        text = "경기 시작, 진행상황 알림을 위해 알림 허용이 필요합니다."
                    )
                },
                confirmButton = {
                    TextButton(
                        onClick = {
                            pendingNotificationSettingsIssue = null
                            if (isNotificationRuntimePermissionMissing(context)) {
                                onRequestNotificationPermission()
                            } else {
                                openLiveScoreNotificationSettings(context)
                            }
                        }
                    ) {
                        Text("알림 설정")
                    }
                },
                dismissButton = {
                    TextButton(onClick = { pendingNotificationSettingsIssue = null }) {
                        Text("나중에")
                    }
                }
            )
        }

        pendingReleaseNote?.let { note ->
            com.basehaptic.mobile.ui.components.WhatsNewDialog(
                note = note,
                onConfirm = {
                    pendingReleaseNote = null
                    // 업데이트 사용자는 안내 모달만 — 홈 피처 가이드로 이어가지 않는다.
                    showNotificationSettingsPromptIfNeeded(com.basehaptic.mobile.BuildConfig.VERSION_NAME)
                }
            )
        }
    }

    LaunchedEffect(showOnboarding) {
        if (showOnboarding) return@LaunchedEffect
        val currentVersion = com.basehaptic.mobile.BuildConfig.VERSION_NAME
        if (currentVersion.isEmpty()) return@LaunchedEffect

        // 노출 정책: 신규 설치 = 온보딩 → 홈 피처 가이드(1회), 업데이트 = 업데이트 안내 모달만.
        val lastSeen = loadLastSeenUpdateVersion()
        if (lastSeen.isEmpty()) {
            onPersistLastSeenUpdateVersion(currentVersion)
            if (isExistingUserAtLaunch) {
                // 키 도입 이전 버전에서 온 기존 사용자: 업데이트 안내만, 가이드는 미노출 처리
                onPersistLastSeenFeatureGuideVersion(currentVersion)
                val note = com.basehaptic.mobile.data.model.ReleaseNotes.notes(currentVersion)
                if (note != null) {
                    pendingReleaseNote = note
                } else {
                    showNotificationSettingsPromptIfNeeded(currentVersion)
                }
            } else {
                // 신규 설치: 업데이트 안내 없이 홈 피처 가이드만
                if (!showFeatureGuideIfNeeded(currentVersion)) {
                    showNotificationSettingsPromptIfNeeded(currentVersion)
                }
            }
            return@LaunchedEffect
        }
        if (lastSeen == currentVersion) {
            // 같은 버전 재실행: 신규 설치 직후 가이드를 끝내지 못한 경우만 재개
            if (!showFeatureGuideIfNeeded(currentVersion)) {
                // DEBUG: 카피·이미지 확인용으로 업데이트 안내 모달을 매 실행 노출.
                // 가이드 재개가 우선이며, 신규 설치(빈 lastSeen) 경로는 그대로다.
                val debugNote = if (com.basehaptic.mobile.BuildConfig.DEBUG) {
                    com.basehaptic.mobile.data.model.ReleaseNotes.notes(currentVersion)
                        ?: com.basehaptic.mobile.data.model.ReleaseNotes.latest()
                } else {
                    null
                }
                if (debugNote != null) {
                    pendingReleaseNote = debugNote
                } else {
                    showNotificationSettingsPromptIfNeeded(currentVersion)
                }
            }
            return@LaunchedEffect
        }

        // 업데이트: 안내 모달만 노출, 가이드는 미노출 처리
        onPersistLastSeenUpdateVersion(currentVersion)
        onPersistLastSeenFeatureGuideVersion(currentVersion)

        val note = com.basehaptic.mobile.data.model.ReleaseNotes.notes(currentVersion)
        if (note != null) {
            pendingReleaseNote = note
        } else {
            showNotificationSettingsPromptIfNeeded(currentVersion)
        }
    }
}

internal fun BackendGamesRepository.GameWeatherHourly.toGameStartWeatherSummary(): GameWeatherSummary? {
    val item = items.firstOrNull { it.isGameStartForecast } ?: items.firstOrNull() ?: return null
    val timeLabel = item.timeLabel.ifBlank { gameStartTime.orEmpty() }.ifBlank { null }
    val condition = item.condition.ifBlank { "예보" }
    val displayText = buildString {
        append(stadiumShortName.ifBlank { stadiumName })
        timeLabel?.let { append(" · ").append(it).append(" 기준") }
        append(" · ").append(condition)
        item.temperatureC?.let { append(" ").append(it).append("°") }
        item.precipitationProbability?.let { append(" · 강수 ").append(it).append("%") }
    }
    return GameWeatherSummary(
        stadiumCode = stadiumCode,
        stadiumName = stadiumName,
        stadiumShortName = stadiumShortName,
        forecastDate = item.forecastDate.ifBlank { null },
        forecastTime = item.forecastTime.ifBlank { null },
        forecastTimeLabel = timeLabel,
        condition = condition,
        temperatureC = item.temperatureC,
        precipitationProbability = item.precipitationProbability,
        precipitationType = item.precipitationType,
        windSpeedMps = item.windSpeedMps,
        isIndoor = false,
        displayText = displayText
    )
}

private fun mergePreservedGameWeather(
    games: List<Game>,
    previousGames: List<Game>
): List<Game> {
    val previousWeatherByGameId = previousGames
        .mapNotNull { game -> game.weather?.let { weather -> game.id to weather } }
        .toMap()

    return games.map { game ->
        if (game.weather == null) {
            previousWeatherByGameId[game.id]?.let { game.copy(weather = it) } ?: game
        } else {
            game
        }
    }
}

private suspend fun hydrateMissingGameWeather(
    games: List<Game>
): List<Game> = withContext(Dispatchers.IO) {
    games.map { game ->
        if (game.weather != null || (game.status != GameStatus.SCHEDULED && game.status != GameStatus.LIVE)) {
            CompletableDeferred(game)
        } else {
            async {
                val fetchedWeather = runCatching {
                    BackendGamesRepository.fetchGameHourlyWeather(
                        gameId = game.id,
                        targetDate = LocalDate.now()
                    )?.toGameStartWeatherSummary()
                }.getOrNull()
                if (fetchedWeather != null) game.copy(weather = fetchedWeather) else game
            }
        }
    }.awaitAll()
}

@Composable
fun BottomNavigationBar(
    currentView: Screen,
    communityTabTitle: String? = null,
    onNavigate: (Screen) -> Unit
) {
    val teamTheme = LocalTeamTheme.current

    NavigationBar(
        containerColor = Gray900,
        tonalElevation = 0.dp,
        windowInsets = NavigationBarDefaults.windowInsets
    ) {
        BottomNavItem(
            icon = Icons.Default.Home,
            label = "홈",
            selected = currentView == Screen.Home,
            onClick = { onNavigate(Screen.Home) },
            activeColor = teamTheme.navIndicator
        )

        // 담타존이 켜져 있을 때만 탭을 그린다. 제목은 서버가 준 "〈응원팀〉 단톡방".
        if (communityTabTitle != null) {
            BottomNavItem(
                icon = Icons.Default.Message,
                label = communityTabTitle,
                selected = currentView == Screen.Community,
                onClick = { onNavigate(Screen.Community) },
                activeColor = teamTheme.navIndicator
            )
        }

        if (SHOW_STORE_TAB) {
            BottomNavItem(
                icon = Icons.Default.ShoppingBag,
                label = "상점",
                selected = currentView == Screen.Store,
                onClick = { onNavigate(Screen.Store) },
                activeColor = teamTheme.navIndicator
            )
        }

        // TODO(my-team-tab): 1차 콘텐츠는 응원팀 랭킹, 향후 팀별 뉴스 추가.
        if (SHOW_MY_TEAM_TAB) {
            BottomNavItem(
                icon = Icons.Default.Star,
                label = "내 팀",
                selected = currentView == Screen.MyTeam,
                onClick = { onNavigate(Screen.MyTeam) },
                activeColor = teamTheme.navIndicator
            )
        }

        BottomNavItem(
            icon = Icons.Default.Settings,
            label = "설정",
            selected = currentView == Screen.Settings,
            onClick = { onNavigate(Screen.Settings) },
            activeColor = teamTheme.navIndicator
        )
    }
}

@Composable
fun RowScope.BottomNavItem(
    icon: ImageVector,
    label: String,
    selected: Boolean,
    onClick: () -> Unit,
    activeColor: Color
) {
    NavigationBarItem(
        icon = {
            Icon(
                imageVector = icon,
                contentDescription = label,
                modifier = Modifier.size(AppSpacing.xl)
            )
        },
        label = {
            Text(
                text = label,
                style = AppFont.tinyBold,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis
            )
        },
        selected = selected,
        onClick = onClick,
        colors = NavigationBarItemDefaults.colors(
            selectedIconColor = activeColor,
            selectedTextColor = activeColor,
            unselectedIconColor = Gray500,
            unselectedTextColor = Gray500,
            indicatorColor = activeColor.copy(alpha = 0.08f),
            disabledIconColor = Gray800,
            disabledTextColor = Gray800
        )
    )
}

sealed class Screen {
    object Home : Screen()
    object LiveGame : Screen()
    object Community : Screen()
    object Store : Screen()
    object Settings : Screen()
    object WatchTest : Screen()
    object MyTeam : Screen()
}

// rememberSaveable 용 Screen <-> String 매핑 (R8 난독화와 무관하게 안정적인 이름 사용)
private fun screenToName(screen: Screen): String = when (screen) {
    Screen.Home -> "Home"
    Screen.LiveGame -> "LiveGame"
    Screen.Community -> "Community"
    Screen.Store -> "Store"
    Screen.Settings -> "Settings"
    Screen.WatchTest -> "WatchTest"
    Screen.MyTeam -> "MyTeam"
}

private fun screenFromName(name: String): Screen = when (name) {
    "LiveGame" -> Screen.LiveGame
    "Community" -> Screen.Community
    "Store" -> Screen.Store
    "Settings" -> Screen.Settings
    "WatchTest" -> Screen.WatchTest
    "MyTeam" -> Screen.MyTeam
    else -> Screen.Home
}

private val ScreenSaver = Saver<Screen, String>(
    save = { screenToName(it) },
    restore = { screenFromName(it) }
)

private val NavigationHistorySaver = listSaver<SnapshotStateList<Screen>, String>(
    save = { history -> history.map(::screenToName) },
    restore = { saved ->
        mutableStateListOf<Screen>().apply { addAll(saved.map(::screenFromName)) }
    }
)
