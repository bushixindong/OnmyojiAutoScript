import time

import random
from module.atom.image import RuleImage
from module.exception import TaskEnd
from module.logger import logger
from tasks.SixRealms.moon_sea.base_moon_sea import BaseMoonSea

import tasks.SixRealms.moon_sea.page as pages
from typing import Callable


class MoonSea(BaseMoonSea):
    """月之海"""

    def _default_detect_categories(self) -> set[str]:
        categories = super()._default_detect_categories()
        categories.add("six_realms")
        categories.add("moon_sea")
        return categories

    @property
    def ms_page_handle_dict(self) -> dict[pages.Page, Callable]:
        return {
            pages.page_moon_sea: self.run_on_ms,
            pages.page_ms_prepare: self.run_on_ms_prepare,
            pages.page_ms_main: self.run_on_ms_main,
            pages.page_ms_shop_land: self.run_on_ms_store,
            pages.page_ms_mistery_land: self.run_on_ms_mistery,
            pages.page_ms_chaos_land: self.run_on_ms_chaos,
            pages.page_ms_star_land: self.run_on_ms_star,
            pages.page_ms_battle_land: self.run_on_ms_battle,
            pages.page_ms_challenge: self.run_on_ms_challenge,
            pages.page_ms_map: lambda : self.goto_page(pages.page_ms_main),
            pages.page_ms_exit: lambda : self.click(pages.random_click(ltrb=(True, False, False, False)), interval=1.2),
            pages.page_sr_prepare_exit: lambda : self.goto_page(pages.page_ms_prepare),
            pages.page_sr_open_store: lambda : self.goto_page(pages.page_ms_main),
            pages.page_battle_prepare: self.run_on_ms_challenge,
            pages.page_battle: self.run_on_ms_challenge,
            pages.page_battle_result: self.run_on_ms_challenge,
            pages.page_reward: self.run_on_ms_reward,
        }

    def run(self):
        self.before_run()
        logger.hr('Moon Sea', 1)
        try:
            while True:
                self.screenshot()
                current_page = self.get_current_page()
                if current_page is None:
                    time.sleep(0.5)
                    continue
                handle = self.ms_page_handle_dict.get(current_page, None)
                if handle is None:
                    self.goto_page(pages.page_moon_sea)
                    continue
                try:
                    handle()
                except TaskEnd:
                    break
        finally:
            self.after_run()
        logger.info('Moon Sea task ended')

    def run_on_ms_reward(self):
        """外层主循环遇到结算/奖励弹窗时，优先处理双倍/万相赐福等模态弹窗，再点空白处领奖"""
        if self.appear(self.I_SR_CHECK_BUY_BOX):
            self.appear_then_click(self.I_SR_NOT_TIP, interval=1.5)
            self.appear_then_click(self.I_UI_CANCEL, interval=1.5)
            return
        if self.appear(self.I_BOSS_SHUTU):
            if self.appear_then_click(self.I_SR_DOUBLE_REWARD_USE, interval=1.5):
                return
        elif self.appear_then_click(self.I_SR_DOUBLE_REWARD_CANCEL, interval=1.5):
            return
        if self.click_ui_confirm(interval=1.5):
            return
        self.click(pages.random_click(), interval=1.2)

    def run_on_ms(self):
        """月之海界面"""
        if self.appear_then_click(self.I_MCONINUE, interval=1):
            return
        if self.appear_then_click(self.I_MSTART, interval=1):
            return

    def run_on_ms_prepare(self):
        """进入月之海主界面前的准备界面"""
        if self.click_ui_confirm(interval=1.5):
            return
        if self.appear_then_click(self.I_MSTART_CONFIRM, interval=1.5) or \
                self.appear_then_click(self.I_MSTART_CONFIRM2, interval=1.5):
            return
        if self.appear_then_click(self.I_MFIRST_SKILL, interval=1.5):
            self.cnt_skill101 = 1
            self.record_ms_event('init_skill101')
            return

    def _filter_island(self, appeared_islands: list[RuleImage]) -> list[RuleImage]:
        remain_turns = self.get_remain_turns(self.O_REMAIN_TURNS)
        if remain_turns != 99:
            self.last_remain_turns = remain_turns
        live_coin = self.get_coin_num(self.O_COIN_NUM)
        if live_coin > 0:
            self.coin_num = live_coin
        appeared_names = [land.name for land in appeared_islands]
        appeared_shop = self.appear(self.I_MS_LAND_SHOP)
        # 剩余回合数<=1&商店未出现&柔风未达4级&金币足够买柔风, 则手动开启商店拼一把
        if remain_turns <= 1 and not appeared_shop and self.cnt_skill101 < 4 and self.coin_num >= 300:
            self.record_ms_event(f'manual_open_shop(seen={appeared_names})')
            self.open_shop(self.I_M_STORE_ACTIVITY, pages.page_ms_shop_land)
            return []
        # 柔风未达4级时: 出现商店&岛屿数量>=2&金币不够买柔风&剩余回合数>1, 则不选择商店, 先攒金币
        # 柔风已达4级后: 直接进商店秒退即可快速消耗1回合，不再过滤商店
        if self.cnt_skill101 < 4 and appeared_shop and len(appeared_islands) >= 2 and self.coin_num < 300 and remain_turns > 1:
            logger.info('Money is not enough, choose other land')
            appeared_islands.remove(self.I_MS_LAND_SHOP)
        chosen = appeared_islands[0].name if appeared_islands else 'none'
        self.record_ms_event(f'island_pick(seen={appeared_names}->choose={chosen})')
        return appeared_islands

    def run_on_ms_main(self):
        """月之海主界面 执行策略选岛屿"""
        if self.appear(self.I_BOSS_FIRE_PREPARE) and \
                self.enter_battle(self.I_BOSS_FIRE, boss_unlock=self.I_BOSS_TEAM_UNLOCK, boss_lock=self.I_BOSS_TEAM_LOCK):
            summary = ' -> '.join(self.run_trace) if self.run_trace else '(empty)'
            if self.cnt_skill101 < 4:
                logger.warning(
                    f'[MoonSeaSummary] Boss start with skill101={self.cnt_skill101} (<4!), '
                    f'coin={self.coin_num}, trace: {summary}'
                )
            else:
                logger.info(
                    f'[MoonSeaSummary] Boss start with skill101={self.cnt_skill101} (OK), '
                    f'coin={self.coin_num}, steps={len(self.run_trace)}'
                )
            logger.info('Start boss battle')
            boss_win = self.run_general_battle(battle_key='boss', exit_matcher=pages.page_moon_sea)
            logger.info(f'[SixRealmsResult] {"win" if boss_win else "lose"}')
            raise TaskEnd
        # 优先级：商店 > 神秘 > 混沌 > 星之屿 > 战斗
        islands = [self.I_MS_LAND_SHOP, self.I_MS_LAND_MYSTERY, self.I_MS_LAND_CHAOS, self.I_MS_LAND_STAR, self.I_MS_LAND_FIRE]
        self.choose_and_enter_island(islands)

    def run_on_ms_challenge(self):
        """月之海挑战界面"""
        if self.enter_battle(self.I_BATTLE_FIRE):
            win = self.run_general_battle(battle_key="normal", exit_matcher=pages.page_ms_main)
            self.screenshot()
            if self.get_current_page() == pages.page_moon_sea:
                logger.info(f'[SixRealmsResult] {"win" if win else "lose"}')
                raise TaskEnd

    def run_on_ms_store(self):
        """宁息商店"""
        logger.hr('shop land')
        if self.cnt_skill101 >= 4:
            logger.info('Skill level is enough (>=4), skip shopping')
            self.record_ms_event('shop_skip(>=4)')
            self.goto_page(pages.page_ms_main)
            return
        before_coin = self.coin_num
        self.coin_num, buy_times = self.buy_skill(self.I_STORE_SKILL_101, 300, self.O_COIN_NUM,
                                       self.I_STORE_REFRESH, self.O_STORE_REFRESH_TIME)
        self.cnt_skill101 += buy_times
        logger.info(f'Skill 101 level: {self.cnt_skill101}')
        self.record_ms_event(f'shop_done(bought={buy_times},coin={before_coin}->{self.coin_num})')
        self.goto_page(pages.page_ms_main)

    def run_on_ms_mistery(self):
        """神秘之屿 转换/仿造"""
        logger.hr('mistery land')
        if not self.appear(self.I_MISTERY_IMITATE):
            logger.info('Do not transfer skill')
            self.record_ms_event('mystery_transfer_skip')
            self.goto_page(pages.page_ms_main)
            return
        logger.info('Imitate skill')
        if self.cnt_skill101 >= 4:
            logger.info('Skill level is enough (>=4), skip imitating')
            self.record_ms_event('mystery_imitate_skip(>=4)')
            self.goto_page(pages.page_ms_main)
            return
        if not self.appear_then_click(self.I_MISTERY_IMITATE_SKILL_101):
            self.record_ms_event('mystery_no_skill101')
            self.goto_page(pages.page_ms_main)
            return
        max_imitate = random.randint(2, 3)
        imitated = False
        while True:
            self.screenshot()
            if self.get_current_page() == pages.page_ms_main:
                break
            if max_imitate <= 0:
                logger.warning("Skill level may be maxed out, skip")
                break
            if self.appear(self.I_MISTERY_IMITATE_SUCCESS):
                self.click(pages.random_click(), interval=1.5)
                imitated = True
                continue
            if self.click_ui_confirm(interval=1.5):
                imitated = True
                continue
            if self.appear_then_click(self.I_MISTERY_IMITATE, interval=2.5):
                max_imitate -= 1
        self.cnt_skill101 += 1 if imitated else 0
        logger.info(f'Skill 101 level: {self.cnt_skill101}')
        self.record_ms_event(f'mystery_imitate_done(ok={imitated})')
        logger.info('Finish Imitate')
        self.goto_page(pages.page_ms_main)

    def run_on_ms_chaos(self):
        """混沌之屿 宝箱/精英"""
        logger.hr('chaos land')
        is_box: bool = self.appear(self.I_CHAOS_BOX_EXIT)
        if is_box:
            logger.info('Do not get box')
            self.goto_page(pages.page_ms_main)
            return
        self.ui_click(self.C_NPC_FIRE_CENTER, self.I_BATTLE_FIRE, interval=0.8)
        if self.enter_battle(self.I_BATTLE_FIRE):
            logger.info('Start elite battle')
            self.run_general_battle(battle_key="elite", exit_matcher=pages.page_ms_main)

    def run_on_ms_star(self):
        """星之屿 红蛋/星之子"""
        logger.hr('star land')
        self.ui_click(self.C_NPC_FIRE_LEFT, self.I_BATTLE_FIRE, interval=0.8)
        if self.enter_battle(self.I_BATTLE_FIRE):
            logger.info('Start star red egg battle')
            self.run_general_battle(battle_key="normal", exit_matcher=pages.page_ms_main)

    def run_on_ms_battle(self):
        """鏖战之屿 普通怪"""
        logger.hr('fire land')
        self.ui_click(self.C_NPC_FIRE_RIGHT, self.I_BATTLE_FIRE, interval=0.8)
        if self.enter_battle(self.I_BATTLE_FIRE):
            logger.info('Start normal battle')
            self.run_general_battle(battle_key="normal", exit_matcher=pages.page_ms_main)


if __name__ == '__main__':
    from module.config.config import Config
    from module.device.device import Device

    c = Config('日常1')
    d = Device(c)
    t = MoonSea(c, d)
    t.screenshot()

    t.run_moon_sea()
