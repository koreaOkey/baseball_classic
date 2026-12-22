package com.basehaptic.mobile.chat

import android.content.Context
import com.basehaptic.mobile.data.BackendGamesRepository
import com.basehaptic.mobile.data.model.Team
import com.basehaptic.mobile.venting.LiveRegretProvider
import com.basehaptic.mobile.venting.ServerRegretProvider
import com.basehaptic.mobile.venting.VentingFeatureFlag
import com.basehaptic.mobile.venting.ui.VentingFlowController
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.async
import kotlinx.coroutines.withContext

/**
 * 진 팀 방이 닫혔을 때 "빠따존 가기"로 분풀이 플로우를 연다.
 * 패배 푸시 딥링크(MainActivity)와 같은 순서로 컨텍스트를 만든다: 서버 regret-top5 → 없으면 로컬 규칙.
 * 컨텍스트를 만들지 못하면 false.
 */
internal object ChatVentingBridge {

    suspend fun open(context: Context, gameId: String, myTeam: Team): Boolean {
        if (myTeam == Team.NONE || !VentingFeatureFlag.isEnabled(context)) return false
        VentingFlowController.showLoading()
        val ventingContext = withContext(Dispatchers.IO) {
            runCatching {
                val stateD = async { BackendGamesRepository.fetchGameState(gameId) }
                val boxscoreD = async { BackendGamesRepository.fetchGameBoxscore(gameId) }
                val regretD = async { BackendGamesRepository.fetchVentingRegretTop5(gameId) }
                val state = stateD.await()
                val boxscore = boxscoreD.await()
                val regret = regretD.await()
                val serverContext = regret?.let {
                    ServerRegretProvider.buildContext(
                        gameId = gameId,
                        state = state,
                        boxscore = boxscore,
                        myTeam = myTeam,
                        regret = it,
                    )
                }
                serverContext ?: run {
                    val liveState = state ?: return@run null
                    val events = BackendGamesRepository
                        .fetchGameEvents(gameId, after = 0, limit = 50)
                        ?.items.orEmpty()
                    LiveRegretProvider.buildContext(liveState, events, boxscore, myTeam)
                }
            }.getOrNull()
        }
        return if (ventingContext != null) {
            VentingFlowController.open(ventingContext, backLabel = "담타존", entrySource = "chat_closed")
            true
        } else {
            VentingFlowController.dismissLoading()
            false
        }
    }
}
