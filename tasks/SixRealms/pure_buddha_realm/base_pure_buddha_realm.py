import time

from module.base.timer import Timer
from module.logger import logger
import tasks.SixRealms.pure_buddha_realm.page as pages
from tasks.Component.GeneralBattle.config_general_battle import GeneralBattleConfig
from tasks.Component.GeneralBattle.general_battle import GeneralBattle, BattleContext, BattleAction, ExitMatcher
from tasks.SixRealms.common import SixRealmsCommon


class BasePureBuddhaRealm(GeneralBattle, SixRealmsCommon):
    """净佛刹基础战斗与页面识别管理"""

    # 首领关卡失败最多重新挑战次数（第 1 次失败重打，第 2 次失败放弃）
    BOSS_MAX_RETRY = 1
    # 点击「重新挑战」后等待重新进入战斗的最长时间（秒）
    BOSS_RETRY_WAIT_TIMEOUT = 15.0

    def before_run(self):
        self._boss_retry_count = 0
        self._boss_retrying = False
        self._boss_giveup_fallback_timer: Timer | None = None

        pages.page_battle = self.navigator.resolve_page(pages.page_battle)
        if not hasattr(pages.page_battle, '_sr_orig_recognizer'):
            pages.page_battle._sr_orig_recognizer = pages.page_battle.recognizer
        pages.page_battle.recognizer = pages.any_of(self.I_BOSS_SKIP, pages.page_battle._sr_orig_recognizer)

        pages.page_battle_result = self.navigator.resolve_page(pages.page_battle_result)
        if not hasattr(pages.page_battle_result, '_sr_orig_recognizer'):
            pages.page_battle_result._sr_orig_recognizer = pages.page_battle_result.recognizer
        pages.page_battle_result.recognizer = pages.any_of(
            self.I_BOSS_BATTLE_AGAIN, self.I_BOSS_BATTLE_GIVEUP,
            self.I_SELECT_3, self.I_PBR_SKILL_REFRESH,
            self.I_UI_CONFIRM_SAMLL, self.I_UI_NEW_CONFIRM, self.I_UI_CONFIRM,
            pages.page_battle_result._sr_orig_recognizer,
        )

        pages.page_reward = self.navigator.resolve_page(pages.page_reward)
        if not hasattr(pages.page_reward, '_sr_orig_recognizer'):
            pages.page_reward._sr_orig_recognizer = pages.page_reward.recognizer
        pages.page_reward.recognizer = pages.any_of(
            self.I_COIN, self.I_SR_DOUBLE_REWARD_USE,
            self.I_SR_DOUBLE_REWARD_CANCEL, self.I_SR_CHECK_BUY_BOX,
            self.I_BOSS_GET_EXP, self.I_KP_BOSS_SHARE, self.I_BOSS_SHARE,
            self.I_BOSS_SHUTU, self.I_MS_SKILL_UNLOCK,
            pages.page_reward._sr_orig_recognizer,
        )

    def after_run(self):
        for page in (pages.page_battle, pages.page_battle_result, pages.page_reward):
            resolved = self.navigator.resolve_page(page)
            if hasattr(resolved, '_sr_orig_recognizer'):
                resolved.recognizer = resolved._sr_orig_recognizer

    def _mark_boss_retry_started(self, context: BattleContext, config: GeneralBattleConfig) -> None:
        """确认已重新进入首领战斗，递增重试计数并重置本轮战斗上下文"""
        self._boss_retry_count += 1
        self._boss_retrying = False
        self._boss_giveup_fallback_timer = None
        logger.info(
            f'[PureBuddhaRealm] Boss retry battle started '
            f'(retry {self._boss_retry_count}/{self.BOSS_MAX_RETRY})'
        )
        self._reset_round_context(context, config, continuous_count=context.continuous_count + 1)

    def _handle_prepare(self, context: BattleContext, config: GeneralBattleConfig) -> BattleAction:
        if getattr(self, '_boss_retrying', False):
            self._mark_boss_retry_started(context, config)
        return super()._handle_prepare(context, config)

    def _handle_in_battle(self, context: BattleContext, config: GeneralBattleConfig) -> BattleAction:
        if getattr(self, '_boss_retrying', False):
            self._mark_boss_retry_started(context, config)
        if self.appear_then_click(self.I_BOSS_SKIP, interval=0.8):
            return BattleAction.CONTINUE
        return super()._handle_in_battle(context, config)

    def _handle_missing_battle_page(
        self,
        context: BattleContext,
        config: GeneralBattleConfig,
        exit_matcher: ExitMatcher | None,
    ) -> BattleAction:
        if getattr(self, '_boss_retrying', False):
            # 若点「重新挑战」后退回首领挑战页，交由外层 run_on_pbr_boss 重新开打
            if self._evaluate_exit_matcher(pages.page_pbr_boss):
                self._boss_retry_count += 1
                self._boss_retrying = False
                self._boss_giveup_fallback_timer = None
                logger.info(
                    f'[PureBuddhaRealm] Boss retry returned to boss page '
                    f'(retry {self._boss_retry_count}/{self.BOSS_MAX_RETRY})'
                )
                return BattleAction.EXIT_LOSE
            if context.reward_no_battle_ts is None:
                context.reward_no_battle_ts = time.time()
                return BattleAction.CONTINUE
            if time.time() - context.reward_no_battle_ts < self.BOSS_RETRY_WAIT_TIMEOUT:
                return BattleAction.CONTINUE
            logger.warning('[PureBuddhaRealm] Boss retry transition timeout, exit battle loop')
            self._boss_retrying = False
        return super()._handle_missing_battle_page(context, config, exit_matcher)

    def _handle_result(self, context: BattleContext, config: GeneralBattleConfig) -> BattleAction:
        context.reward_no_battle_ts = None
        # 万相赐福购买弹窗优先取消，防止误点确定
        if self.appear(self.I_SR_CHECK_BUY_BOX):
            self.appear_then_click(self.I_SR_NOT_TIP, interval=1.5)
            self.appear_then_click(self.I_UI_CANCEL, interval=1.5)
            return BattleAction.CONTINUE
        # BOSS 战失败弹窗：第 1 次失败点「重新挑战」，第 2 次失败再点「放弃前行」
        retry_count = getattr(self, '_boss_retry_count', 0)
        if retry_count < self.BOSS_MAX_RETRY:
            if self.appear(self.I_BOSS_BATTLE_AGAIN):
                context.is_win = False
                if not getattr(self, '_boss_retrying', False):
                    logger.info(
                        f'[PureBuddhaRealm] Boss battle failed '
                        f'(attempt {retry_count + 1}/{self.BOSS_MAX_RETRY + 1}), click retry'
                    )
                self._boss_retrying = True
                self._boss_giveup_fallback_timer = None
                self.click(self.I_BOSS_BATTLE_AGAIN, interval=1.2)
                return BattleAction.CONTINUE
            if self.appear(self.I_BOSS_BATTLE_GIVEUP):
                context.is_win = False
                # 防淡入阶段漏检「重新挑战」，等待 2.5s 仍未出现再兜底放弃
                if self._boss_giveup_fallback_timer is None:
                    self._boss_giveup_fallback_timer = Timer(2.5).start()
                    return BattleAction.CONTINUE
                if not self._boss_giveup_fallback_timer.reached():
                    return BattleAction.CONTINUE
                logger.warning('[PureBuddhaRealm] Retry button not found on boss defeat dialog, fallback to give up')
                self._boss_retrying = False
                self.click(self.I_BOSS_BATTLE_GIVEUP, interval=0.8)
                return BattleAction.CONTINUE
        elif self.appear(self.I_BOSS_BATTLE_GIVEUP):
            context.is_win = False
            self._boss_retrying = False
            logger.info(
                f'[PureBuddhaRealm] Boss battle failed '
                f'(attempt {retry_count + 1}/{self.BOSS_MAX_RETRY + 1}), give up'
            )
            self.click(self.I_BOSS_BATTLE_GIVEUP, interval=0.8)
            return BattleAction.CONTINUE
        # 二次确认弹窗
        if self.appear(self.I_UI_CONFIRM_SAMLL):
            self.click(self.I_UI_CONFIRM_SAMLL, interval=0.8)
            return BattleAction.CONTINUE
        if self.appear_then_click(self.I_SR_NOT_TIP, interval=0.8):
            return BattleAction.CONTINUE
        if self.click_ui_confirm(interval=0.8):
            return BattleAction.CONTINUE
        # 战后选技能：速通流直接拿第一个技能（输出增益）或最右侧兜底
        if self.appear(self.I_SELECT_3, interval=1.2) or self.appear(self.I_PBR_SKILL_REFRESH, interval=1.2):
            context.is_win = True
            if self.appear_then_click(self.I_SELECT_0, interval=1.0):
                logger.info('[PureBuddhaRealm] Pick skill slot 0')
                return BattleAction.CONTINUE
            if self.appear_then_click(self.I_SELECT_3, interval=1.0):
                logger.info('[PureBuddhaRealm] Pick skill slot 3')
                return BattleAction.CONTINUE
        return BattleAction.CONTINUE

    def _handle_reward(self, context: BattleContext, config: GeneralBattleConfig) -> BattleAction:
        context.reward_no_battle_ts = None
        if self.appear(self.I_BOSS_SHUTU):
            context.is_win = True
        if context.is_win and self.appear_then_click(self.I_SR_DOUBLE_REWARD_USE, interval=1.5):
            return BattleAction.CONTINUE
        if not context.is_win and self.appear_then_click(self.I_SR_DOUBLE_REWARD_CANCEL, interval=1.5):
            return BattleAction.CONTINUE
        if self.appear(self.I_SR_CHECK_BUY_BOX):
            self.appear_then_click(self.I_SR_NOT_TIP, interval=1.5)
            self.appear_then_click(self.I_UI_CANCEL, interval=1.5)
            return BattleAction.CONTINUE
        self.click(pages.random_click(), interval=1.2)
        if context.last_page != pages.page_reward:
            self.device.click_record_clear()
        return BattleAction.CONTINUE
