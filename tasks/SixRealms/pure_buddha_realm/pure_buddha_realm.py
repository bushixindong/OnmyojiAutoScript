import time
from typing import Callable

from module.atom.click import RuleClick
from module.atom.ocr import RuleOcr
from module.base.timer import Timer
from module.exception import TaskEnd
from module.logger import logger
from tasks.GlobalGame.assets import GlobalGameAssets
from tasks.SixRealms.pure_buddha_realm.base_pure_buddha_realm import BasePureBuddhaRealm
import tasks.SixRealms.pure_buddha_realm.page as pages


class PureBuddhaRealm(BasePureBuddhaRealm):
    """六道之门 · 净佛刹（速通流）"""

    O_PBR_INIT_BUFF = RuleOcr(
        roi=(100, 220, 1080, 120),
        area=(100, 220, 1080, 120),
        mode="Full",
        method="Default",
        keyword="大妖威势",
        name="pbr_init_buff",
    )

    def _default_detect_categories(self) -> set[str]:
        categories = super()._default_detect_categories()
        categories.add("six_realms")
        categories.add("pure_buddha_realm")
        return categories

    @property
    def pbr_page_handle_dict(self) -> dict[pages.Page, Callable]:
        return {
            pages.page_pure_buddha_realm: self.run_on_pbr,
            pages.page_pbr_prepare: self.run_on_pbr_prepare,
            pages.page_pbr_main: self.run_on_pbr_main,
            pages.page_pbr_boss: self.run_on_pbr_boss,
            pages.page_pbr_shop_land: self.run_on_pbr_shop,
            pages.page_pbr_mistery_land: self.run_on_pbr_mystery,
            pages.page_pbr_temper_land: self.run_on_pbr_temper,
            pages.page_pbr_chaos_land: self.run_on_pbr_chaos,
            pages.page_pbr_battle_land: self.run_on_pbr_battle,
            pages.page_pbr_challenge: self.run_on_pbr_challenge,
            pages.page_pbr_map: lambda: self.goto_page(pages.page_pbr_main),
            pages.page_pbr_exit: lambda: self.click(pages.random_click(ltrb=(True, False, False, False)), interval=1.2),
            pages.page_sr_prepare_exit: lambda: self.goto_page(pages.page_pbr_prepare),
            pages.page_sr_open_store: lambda: self.goto_page(pages.page_pbr_main),
            pages.page_battle_prepare: self.run_on_pbr_challenge,
            pages.page_battle: self.run_on_pbr_challenge,
            pages.page_battle_result: self.run_on_pbr_challenge,
            pages.page_reward: self.run_on_pbr_reward,
        }

    def run(self):
        self.before_run()
        logger.hr('Pure Buddha Realm', 1)
        try:
            while True:
                self.screenshot()
                current_page = self.get_current_page()
                if current_page is None:
                    time.sleep(0.5)
                    continue
                handle = self.pbr_page_handle_dict.get(current_page, None)
                if handle is None:
                    self.goto_page(pages.page_pure_buddha_realm)
                    continue
                try:
                    handle()
                except TaskEnd:
                    break
        finally:
            self.after_run()
        logger.info('Pure Buddha Realm task ended')

    def _leave_island_to_main(self, exit_btn, name: str):
        """退出免战岛屿并自动勾选「不再提醒」+ 点「确定」"""
        logger.info(f'[PureBuddhaRealm] Leave {name} directly')
        timeout = Timer(15).start()
        while not timeout.reached():
            self.screenshot()
            cur = self.get_current_page()
            if cur in (pages.page_pbr_main, pages.page_pbr_boss, pages.page_pure_buddha_realm):
                return
            # 退出二次确认弹窗：先勾选「不再提醒」再点「确定」
            if self.appear_then_click(self.I_SR_NOT_TIP, interval=1.0):
                continue
            if self.click_ui_confirm(interval=1.0):
                continue
            if self.appear_then_click(exit_btn, interval=1.2):
                continue

    def run_on_pbr_reward(self):
        """外层主循环结算/奖励弹窗处理"""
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

    def run_on_pbr(self):
        """净佛刹入口界面"""
        if self.appear_then_click(self.I_PBR_CONTINUE, interval=1):
            return
        if self.appear_then_click(self.I_PBR_START, interval=1):
            return

    def _pick_init_buff(self) -> bool:
        """开局选 BUFF：优先识别并选择「大妖威势」（只扫标题行、取单个命中框），未命中时兜底选第一个"""
        if not self.appear(self.I_MFIRST_SKILL):
            return False
        results = self.O_PBR_INIT_BUFF.detect_and_ocr(self.device.image)
        roi_x, roi_y = self.O_PBR_INIT_BUFF.roi[0], self.O_PBR_INIT_BUFF.roi[1]
        target_cx = None
        matched_text = None
        for kw in ('大妖威势', '大妖威能', '大妖', '威势'):
            for item in results:
                txt = str(getattr(item, 'ocr_text', '') or '').strip()
                if kw in txt:
                    box = item.box
                    x1 = float(box[0, 0]) + roi_x
                    x2 = float(box[1, 0]) + roi_x
                    target_cx = int((x1 + x2) / 2)
                    matched_text = txt
                    break
            if target_cx is not None:
                break
        if target_cx is not None:
            btn_x = max(120, min(1060, target_cx - 45))
            logger.info(f'[PureBuddhaRealm] Detected init buff "{matched_text}" at cx={target_cx}, click x={btn_x + 45}')
            btn = RuleClick(
                roi_front=(btn_x, 582, 90, 32),
                roi_back=(btn_x, 582, 90, 32),
                name='pbr_init_buff_dayao',
            )
            self.click(btn, interval=1.5)
            return True
        logger.warning('[PureBuddhaRealm] "大妖威势" not found in buff titles, fallback to first buff')
        return self.appear_then_click(self.I_MFIRST_SKILL, interval=1.5)

    def run_on_pbr_prepare(self):
        """开局准备流程：试炼式神确认 -> 阵容开启 -> 选法器 -> 选初始 BUFF（大妖威能）"""
        if self.click_ui_confirm(interval=1.5):
            return
        if self.appear_then_click(self.I_PBR_START_CONFIRM, interval=1.5):
            return
        if self.appear_then_click(self.I_PBR_START_CONFIRM2, interval=1.5):
            return
        if self.appear(self.I_PBR_WEAPON_TITLE) and self.appear_then_click(self.I_PBR_WEAPON_SELECT, interval=1.5):
            return
        if self._pick_init_buff():
            return

    def run_on_pbr_main(self):
        """净佛刹主界面：优先选可直接退出的免战岛（宁息 > 淬炼 > 神秘 > 混沌 > 鏖战）"""
        islands = [
            self.I_PBR_LAND_SHOP,
            self.I_PBR_LAND_TEMPER,
            self.I_PBR_LAND_MYSTERY,
            self.I_PBR_LAND_CHAOS,
            self.I_PBR_LAND_FIRE,
        ]
        self.choose_and_enter_island(islands)

    def run_on_pbr_boss(self):
        """破魔伏诛 BOSS 挑战"""
        logger.hr('Pure Buddha Realm BOSS')
        if self.enter_battle(self.I_PBR_BOSS_FIRE, boss_unlock=self.I_PK_BOSS_UNLOCK, boss_lock=self.I_PK_BOSS_LOCK):
            logger.info('Start boss battle')
            boss_win = self.run_general_battle(battle_key='boss', exit_matcher=pages.page_pure_buddha_realm)
            if not boss_win:
                self.screenshot()
                if self.get_current_page() == pages.page_pbr_boss:
                    logger.info('[PureBuddhaRealm] Returned to boss page for retry, re-entering boss battle')
                    return
            logger.info(f'[SixRealmsResult] {"win" if boss_win else "lose"}')
            raise TaskEnd

    def run_on_pbr_shop(self):
        """宁息之屿：直接退出"""
        self._leave_island_to_main(self.I_PK_STORE_EXIT, 'shop_land')

    def run_on_pbr_mystery(self):
        """神秘之屿：直接退出"""
        self._leave_island_to_main(GlobalGameAssets.I_UI_BACK_BLUE, 'mystery_land')

    def run_on_pbr_temper(self):
        """淬炼之屿：直接退出"""
        self._leave_island_to_main(self.I_PBR_TEMPER_EXIT, 'temper_land')

    def run_on_pbr_chaos(self):
        """混沌之屿：宝箱直接退出，精英怪开打"""
        logger.hr('chaos land')
        if self.appear(self.I_PK_CHAOS_EXIT):
            self._leave_island_to_main(self.I_PK_CHAOS_EXIT, 'chaos_box')
            return
        self.ui_click(self.C_NPC_FIRE_CENTER, self.I_PBR_BATTLE_FIRE, interval=0.8)
        if self.enter_battle(self.I_PBR_BATTLE_FIRE):
            logger.info('Start chaos elite battle')
            self.run_general_battle(battle_key='elite', exit_matcher=pages.page_pbr_main)

    def run_on_pbr_battle(self):
        """鏖战之屿：直接开打"""
        logger.hr('battle land')
        self.ui_click(self.C_NPC_FIRE_RIGHT, self.I_PBR_BATTLE_FIRE, interval=0.8)
        if self.enter_battle(self.I_PBR_BATTLE_FIRE):
            logger.info('Start normal battle')
            self.run_general_battle(battle_key='normal', exit_matcher=pages.page_pbr_main)

    def run_on_pbr_challenge(self):
        """挑战准备页 / 战斗中接管"""
        if self.enter_battle(self.I_PBR_BATTLE_FIRE):
            win = self.run_general_battle(battle_key='normal', exit_matcher=pages.page_pbr_main)
            self.screenshot()
            if self.get_current_page() == pages.page_pure_buddha_realm:
                logger.info(f'[SixRealmsResult] {"win" if win else "lose"}')
                raise TaskEnd
