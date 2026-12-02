# This Python file uses the following encoding: utf-8
# @author runhey
# github https://github.com/runhey
import time

import random
import re

from module.logger import logger
from module.atom.image import RuleImage
from tasks.GameUi.default_pages import page_shirin

from tasks.GameUi.page import page_main, page_guild
from tasks.GameUi.game_ui import GameUi
from tasks.Component.Buy.buy import Buy
from tasks.RichMan.assets import RichManAssets
from tasks.RichMan.config import GuildStore
from tasks.RichMan.page import page_guild_store


class Guild(Buy, GameUi, RichManAssets):

    def _default_detect_categories(self) -> set[str]:
        categories = super()._default_detect_categories()
        categories.add("guild")
        return categories

    def execute_guild(self, con: GuildStore = None):
        if not con.enable:
            return
        logger.hr('Start guild', 1)
        self.goto_page(page_guild_store)
        logger.info('Enter guild store success')
        time.sleep(0.5)
        import numpy as np

        swipe_cnt, max_swipe = 0, 5
        mystery_ret, scrap_ret, skin_ret, gift_ret = False, False, False, False
        white_ret, exp_ret, souls_ret = False, False, False
        while swipe_cnt <= max_swipe:
            self.screenshot()
            prev_crop = self.device.image[140:580, 220:1020].astype(np.int16)
            if con.honor_gift and self.appear(self.I_GUILD_HONOR_GIFT, interval=1.5) and not gift_ret:  # 功勋礼包
                gift_ret = self._guild_honor_gift()
            if con.mystery_amulet and self.appear(self.I_GUILD_BLUE, interval=1.5) and not mystery_ret:  # 蓝票
                mystery_ret = self._guild_mystery_amulet()
            if con.black_daruma_scrap and self.appear(self.I_GUILD_SCRAP, interval=1.5) and not scrap_ret:  # 黑碎
                scrap_ret = self._guild_black_daruma_scrap()
            if con.skin_ticket and self.appear(self.I_GUILD_SKIN, interval=1.5) and not skin_ret:  # 皮肤券
                skin_ret = self._guild_skin_ticket(con.skin_ticket)
            if con.white_daruma and self.appear(self.I_GUILD_WHITE, interval=1.5) and not white_ret:  # 奉为达摩
                white_ret = self._guild_white_daruma()
            if con.exp_book_medium and self.appear(self.I_GUILD_EXP, interval=1.5) and not exp_ret:  # 经验手札·中
                exp_ret = self._guild_exp_book()
            if con.random_soul and self.appear(self.I_GUILD_SOULS, interval=1.5) and not souls_ret:  # 随机六星御魂
                souls_ret = self._guild_random_soul()
            all_done = (
                (not con.honor_gift or gift_ret)
                and (not con.mystery_amulet or mystery_ret)
                and (not con.black_daruma_scrap or scrap_ret)
                and (not con.skin_ticket or skin_ret)
                and (not con.white_daruma or white_ret)
                and (not con.exp_book_medium or exp_ret)
                and (not con.random_soul or souls_ret)
            )
            if all_done:
                logger.info('All guild store items processed')
                break
            if swipe_cnt >= max_swipe:
                break
            self.swipe(self.S_GUILD_STORE, interval=1.5)
            time.sleep(1.5)
            self.screenshot()
            curr_crop = self.device.image[140:580, 220:1020].astype(np.int16)
            diff = float(np.mean(np.abs(curr_crop - prev_crop)))
            logger.attr(max_swipe - swipe_cnt, 'remain swipe times')
            if diff < 2.0:
                logger.info(f'Guild store reached bottom (diff={diff:.2f}), stop swiping')
                break
            swipe_cnt += 1
        # 回去
        self.goto_page(page_shirin)

    def _guild_honor_gift(self):
        # 功勋礼包
        logger.hr('Guild honor gift', 2)
        self.screenshot()
        if not self.buy_check_money(self.O_GUILD_TOTAL, 210):
            return False
        number = self.check_remain(self.I_GUILD_HONOR_GIFT)
        if number == 0:
            logger.warning('No honor gift can buy')
            return True
        self.buy_more(self.I_GUILD_HONOR_GIFT)
        time.sleep(0.5)
        return True

    def _guild_mystery_amulet(self):
        # 蓝票
        logger.hr('Guild mystery amulet', 2)
        self.screenshot()
        if not self.buy_check_money(self.O_GUILD_TOTAL, 240):
            return False
        number = self.check_remain(self.I_GUILD_BLUE)
        if number == 0:
            logger.warning('No mystery amulet can buy')
            return True
        self.buy_more(self.I_GUILD_BLUE, number)
        time.sleep(0.5)
        return True

    def _guild_black_daruma_scrap(self):
        # 黑碎
        logger.hr('Guild black daruma scrap', 2)
        self.screenshot()
        if not self.buy_check_money(self.O_GUILD_TOTAL, 200):
            return False
        number = self.check_remain(self.I_GUILD_SCRAP)
        if number == 0:
            logger.warning('No black daruma can buy')
            return True
        self.buy_one(self.I_GUILD_SCRAP, self.I_GUILD_CHECK_SCRAP)
        time.sleep(0.5)
        return True

    def _guild_skin_ticket(self, num: int = 0):
        # 皮肤券
        logger.hr('Guild skin ticket', 2)
        if num == 0:
            logger.warning('No buy skin ticket')
            return False
        self.screenshot()
        if not self.buy_check_money(self.O_GUILD_TOTAL, 50):
            return False
        # 检查功勋商店皮肤券 本周剩余数量
        number = self.check_remain(self.I_GUILD_SKIN)
        if number == 0:
            logger.warning('No skin ticket can buy')
            return True
        # 购买功勋商店皮肤券
        buy_num = min(number, num)
        self.buy_more(self.I_GUILD_SKIN, buy_num)
        time.sleep(0.5)
        return True

    def _guild_white_daruma(self):
        # 奉为达摩（限购1，单价10）
        logger.hr('Guild white daruma', 2)
        self.screenshot()
        if not self.buy_check_money(self.O_GUILD_TOTAL, 10):
            return False
        number = self.check_remain(self.I_GUILD_WHITE)
        if number == 0:
            logger.warning('No white daruma can buy')
            return True
        ret = self._guild_buy_one(self.I_GUILD_WHITE)
        time.sleep(0.5)
        return ret

    def _guild_exp_book(self):
        # 经验手札·中（限购2，单价90）
        logger.hr('Guild exp book medium', 2)
        self.screenshot()
        if not self.buy_check_money(self.O_GUILD_TOTAL, 90):
            return False
        number = self.check_remain(self.I_GUILD_EXP)
        if number == 0:
            logger.warning('No exp book can buy')
            return True
        self.buy_more(self.I_GUILD_EXP)
        time.sleep(0.5)
        return True

    def _guild_random_soul(self):
        # 随机六星御魂（限购2，单价200）
        logger.hr('Guild random soul', 2)
        self.screenshot()
        if not self.buy_check_money(self.O_GUILD_TOTAL, 200):
            return False
        number = self.check_remain(self.I_GUILD_SOULS)
        if number == 0:
            logger.warning('No random soul can buy')
            return True
        self.buy_more(self.I_GUILD_SOULS)
        time.sleep(0.5)
        return True

    def _guild_buy_one(self, item_image: RuleImage) -> bool:
        """通用单买流程：点击商品图标后兼容单买弹窗（C_BUY_ONE）与多买弹窗（I_BUY_PLUS）。"""
        from tasks.GameUi.page import random_click

        opened = False
        for _ in range(3):
            self.screenshot()
            if self.appear_then_click(item_image, interval=1):
                time.sleep(0.8)
                opened = True
                break
        if not opened:
            return False

        self.screenshot()
        if self.appear(self.I_BUY_PLUS):
            self.buy_more(item_image)
            return True

        max_clicks = 4
        while max_clicks > 0:
            self.screenshot()
            if self.appear(self.I_BUY_RMB):
                logger.warning('OAS do not support buy with RMB')
                self.click(self.C_BUY_CANCEL, interval=1)
                return False
            if self.appear(self.I_BUY_SUCCESS):
                self.ui_click_until_smt_disappear(random_click(), self.I_BUY_SUCCESS, interval=0.8)
                logger.info('Get reward success')
                return True
            if self.ui_reward_appear_click():
                while 1:
                    self.screenshot()
                    if not self.appear(self.I_UI_REWARD, threshold=0.6):
                        logger.info('Get reward success')
                        break
                    if self.ui_reward_appear_click():
                        continue
                return True
            if self.click(self.C_BUY_ONE, interval=2.2):
                max_clicks -= 1
                continue
        logger.warning('Guild buy one click limit reached')
        return False

    def check_remain(self, image: RuleImage) -> int:
        # 基于图标中心与底边自适应计算“本周剩余数量”文字区域，兼容 74x73 与 93x84 等不同尺寸模板
        self.O_GUILD_REMAIN.roi[0] = (
            image.roi_front[0] + image.roi_front[2] // 2 - self.O_GUILD_REMAIN.roi[2] // 2
        )
        self.O_GUILD_REMAIN.roi[1] = image.roi_front[1] + image.roi_front[3] + 10
        logger.info(f'Image roi {image.roi_front}')
        logger.info(f'GUILD REMAIN roi {self.O_GUILD_REMAIN.roi}')
        self.screenshot()
        result = self.O_GUILD_REMAIN.ocr(self.device.image)
        logger.warning(result)
        result = result.replace('？', '2').replace('?', '2').replace(':', '；')
        try:
            result = re.findall(r'本周[剩刺][余条]数量(\d+)', result)[0]
            result = int(result)
        except:
            result = 0
        logger.info('Remain: %s' % result)
        return int(result)


if __name__ == '__main__':
    from module.config.config import Config
    from module.device.device import Device

    c = Config('日常1')
    d = Device(c)
    t = Guild(c, d)

    # t._guild_skin_ticket(5)
    t._guild_honor_gift()

