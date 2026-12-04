from module.logger import logger
import tasks.SixRealms.pure_buddha_realm.page as pages
from tasks.Component.GeneralBattle.config_general_battle import GeneralBattleConfig
from tasks.Component.GeneralBattle.general_battle import GeneralBattle, BattleContext, BattleAction
from tasks.SixRealms.common import SixRealmsCommon


class BasePureBuddhaRealm(GeneralBattle, SixRealmsCommon):
    """净佛刹基础战斗与页面识别管理"""

    def before_run(self):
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

    def _handle_in_battle(self, context: BattleContext, config: GeneralBattleConfig) -> BattleAction:
        if self.appear_then_click(self.I_BOSS_SKIP, interval=0.8):
            return BattleAction.CONTINUE
        return super()._handle_in_battle(context, config)

    def _handle_result(self, context: BattleContext, config: GeneralBattleConfig) -> BattleAction:
        context.reward_no_battle_ts = None
        # 万相赐福购买弹窗优先取消，防止误点确定
        if self.appear(self.I_SR_CHECK_BUY_BOX):
            self.appear_then_click(self.I_SR_NOT_TIP, interval=1.5)
            self.appear_then_click(self.I_UI_CANCEL, interval=1.5)
            return BattleAction.CONTINUE
        # BOSS 打输直接放弃
        if self.appear(self.I_BOSS_BATTLE_GIVEUP):
            context.is_win = False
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
