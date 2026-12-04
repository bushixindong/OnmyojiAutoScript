from module.logger import logger
import tasks.SixRealms.moon_sea.page as pages
from tasks.Component.GeneralBattle.config_general_battle import GeneralBattleConfig
from tasks.Component.GeneralBattle.general_battle import GeneralBattle, BattleContext, BattleAction
from tasks.SixRealms.common import SixRealmsCommon


class BaseMoonSea(GeneralBattle, SixRealmsCommon):
    coin_num = 0  # 钱币数量
    cnt_skill101 = 0  # 柔风等级
    last_remain_turns = 20  # 最近一次识别到的剩余回合数
    run_trace: list[str] = []  # 本局决策轨迹

    def record_ms_event(self, event: str):
        entry = f'T{self.last_remain_turns}|S{self.cnt_skill101}|C{self.coin_num}|{event}'
        self.run_trace.append(entry)
        logger.info(f'[MoonSeaTrace] {entry}')

    def before_run(self):
        self.coin_num = 0
        self.cnt_skill101 = 0
        self.last_remain_turns = 20
        self.run_trace = []
        pages.page_battle = self.navigator.resolve_page(pages.page_battle)
        if not hasattr(pages.page_battle, '_sr_orig_recognizer'):
            pages.page_battle._sr_orig_recognizer = pages.page_battle.recognizer
        pages.page_battle.recognizer = pages.any_of(self.I_BOSS_SKIP, pages.page_battle._sr_orig_recognizer)
        pages.page_battle_result = self.navigator.resolve_page(pages.page_battle_result)
        if not hasattr(pages.page_battle_result, '_sr_orig_recognizer'):
            pages.page_battle_result._sr_orig_recognizer = pages.page_battle_result.recognizer
        pages.page_battle_result.recognizer = pages.any_of(
            self.I_BOSS_BATTLE_AGAIN, self.I_BOSS_BATTLE_GIVEUP,
            self.I_SELECT_3, self.I_SKILL_REFRESH,
            self.I_UI_CONFIRM_SAMLL, self.I_UI_NEW_CONFIRM, self.I_UI_CONFIRM,
            pages.page_battle_result._sr_orig_recognizer,
        )
        pages.page_reward = self.navigator.resolve_page(pages.page_reward)
        if not hasattr(pages.page_reward, '_sr_orig_recognizer'):
            pages.page_reward._sr_orig_recognizer = pages.page_reward.recognizer
        pages.page_reward.recognizer = pages.any_of(self.I_COIN, self.I_SR_DOUBLE_REWARD_USE,
                                                    self.I_SR_DOUBLE_REWARD_CANCEL, self.I_SR_CHECK_BUY_BOX,
                                                    self.I_BOSS_GET_EXP, self.I_BOSS_SHARE,
                                                    self.I_BOSS_SHUTU, self.I_MS_SKILL_UNLOCK,
                                                    pages.page_reward._sr_orig_recognizer)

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
        # 万相赐福购买弹窗带确定/取消按钮，优先取消，防止误点确定去购买
        if self.appear(self.I_SR_CHECK_BUY_BOX):
            self.appear_then_click(self.I_SR_NOT_TIP, interval=1.5)
            self.appear_then_click(self.I_UI_CANCEL, interval=1.5)
            return BattleAction.CONTINUE
        # 打输了, 直接放弃
        if self.appear(self.I_BOSS_BATTLE_GIVEUP):
            context.is_win = False
            self.click(self.I_BOSS_BATTLE_GIVEUP, interval=0.8)
            return BattleAction.CONTINUE
        # 放弃之后的2次弹窗确认 / 刷新技能消耗万相铃确认弹窗（先勾「不再提醒」再点「确定」）
        if self.appear(self.I_UI_CONFIRM_SAMLL):
            self.click(self.I_UI_CONFIRM_SAMLL, interval=0.8)
            return BattleAction.CONTINUE
        if self.appear_then_click(self.I_SR_NOT_TIP, interval=0.8):
            return BattleAction.CONTINUE
        if self.click_ui_confirm(interval=0.8):
            return BattleAction.CONTINUE
        # 选择一个技能
        if self.appear(self.I_SELECT_3, interval=1.5) and self.appear(self.I_SKILL_REFRESH):
            context.is_win = True
            self.coin_num = self.get_coin_num(self.O_COIN_NUM)
            has_roufeng = self.appear(self.I_SKILL101)
            # 柔风未达到4级保底且未刷出柔风时，按岛屿出率刷新（每次50万相）；达到4级后不再刷新，快速推进
            if not has_roufeng and self.cnt_skill101 < 4:
                refreshed = getattr(context, '_ms_skill_refreshed', 0)
                is_elite = (context.battle_key == 'elite')
                max_refresh = 2 if is_elite else 1
                min_coin = 100 if is_elite else 650
                can_refresh = refreshed < max_refresh and self.coin_num >= min_coin
                if can_refresh and self.appear_then_click(self.I_SKILL_REFRESH, interval=1.5):
                    setattr(context, '_ms_skill_refreshed', refreshed + 1)
                    self.record_ms_event(f'skill_refresh({context.battle_key})#{refreshed + 1}')
                    return BattleAction.CONTINUE
            # 未达到4级柔风保底前，没出柔风时优先拿万相铃(I_SELECT_3)攒钱去宁息商店买柔风
            preferred_skills = [self.I_SKILL101] if self.cnt_skill101 < 4 else [self.I_SKILL101, self.I_SKILL105]
            select_btn = self.get_skill_select(preferred_skills)
            if self.appear_then_click(select_btn, interval=1):
                if has_roufeng:
                    self.cnt_skill101 += 1
                    logger.info(f'Skill101 level: {self.cnt_skill101}')
                self.record_ms_event(
                    f'skill_pick({context.battle_key}):roufeng={has_roufeng},'
                    f'refreshed={getattr(context, "_ms_skill_refreshed", 0)},btn={select_btn.name}'
                )
        return BattleAction.CONTINUE

    def _handle_reward(self, context: BattleContext, config: GeneralBattleConfig) -> BattleAction:
        context.reward_no_battle_ts = None
        if self.appear(self.I_BOSS_SHUTU):  # 极表示boss战赢了
            context.is_win = True
        if context.is_win and self.appear_then_click(self.I_SR_DOUBLE_REWARD_USE, interval=1.5):
            return BattleAction.CONTINUE
        if not context.is_win and self.appear_then_click(self.I_SR_DOUBLE_REWARD_CANCEL, interval=1.5):
            return BattleAction.CONTINUE
        if self.appear(self.I_SR_CHECK_BUY_BOX): # 是否前往购买万相赐福
            self.appear_then_click(self.I_SR_NOT_TIP, interval=1.5)
            self.appear_then_click(self.I_UI_CANCEL, interval=1.5)
            return BattleAction.CONTINUE
        if self.appear(self.I_COIN, interval=2):
            self.coin_num += self.get_coin_num(self.I_COIN)
            logger.info(f'Current coin: {self.coin_num}')
        self.click(pages.random_click(), interval=1.2)
        if context.last_page != pages.page_reward:
            self.device.click_record_clear()
        return BattleAction.CONTINUE
