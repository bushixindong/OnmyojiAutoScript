# This Python file uses the following encoding: utf-8
# @author runhey
# github https://github.com/runhey
from time import sleep
from datetime import datetime, time

from module.exception import TaskEnd
from module.logger import logger

from tasks.GameUi.game_ui import GameUi
from tasks.GameUi.page import page_hunt_kirin, page_shikigami_records
from tasks.Component.GeneralBattle.general_battle import GeneralBattle
from tasks.Component.GeneralInvite.general_invite import GeneralInvite
from tasks.Component.SwitchSoul.switch_soul import SwitchSoul
from tasks.Hunt.assets import HuntAssets


class ScriptTask(GameUi, GeneralBattle, GeneralInvite, SwitchSoul, HuntAssets):

    def run(self):
        self.con_time = self.config.hunt.hunt_time
        if not self.check_datetime():
            raise TaskEnd('Hunt')

        switch_soul = self.config.hunt.switch_soul_config
        if switch_soul.enable:
            self.goto_page(page_shikigami_records)
            self.run_switch_soul(switch_soul.switch_group_team)
        if switch_soul.enable_switch_by_name:
            self.goto_page(page_shikigami_records)
            self.run_switch_soul_by_name(switch_soul.group_name, switch_soul.team_name)

        self.goto_page(page_hunt_kirin)
        self.kirin()
        sleep(1)

        self.plan_next_kirin()
        raise TaskEnd('Hunt')

    def _days_until_next_kirin(self, now: datetime, include_today: bool = False) -> int:
        # 周一(0) ~ 周四(3) 为麒麟日
        start = 0 if include_today else 1
        for delta in range(start, 8):
            wd = (now.weekday() + delta) % 7
            if 0 <= wd <= 3:
                return delta
        return 1

    def check_datetime(self) -> bool:
        """
        检查日期和时间：仅周一~周四 06:00-23:00 执行麒麟
        """
        now = datetime.now()
        day_of_week = now.weekday()
        if not (0 <= day_of_week <= 3):
            logger.info('Today is not a Kirin day (Mon-Thu), rescheduling to next Kirin day')
            self.plan_next_kirin(now)
            raise TaskEnd('Hunt')

        logger.info('Today is the Kirin day')
        if now.time() < time(6, 0):
            self.custom_next_run(task='Hunt', custom_time=self.con_time.kirin_time, time_delta=0)
            raise TaskEnd('Hunt')
        elif now.time() > time(23, 0):
            self.plan_next_kirin(now)
            raise TaskEnd('Hunt')
        return True

    def plan_next_kirin(self, now: datetime = None):
        now = now or datetime.now()
        delta = self._days_until_next_kirin(now, include_today=False)
        logger.info(f'Next Kirin scheduled in {delta} day(s)')
        self.custom_next_run(task='Hunt', custom_time=self.con_time.kirin_time, time_delta=delta)

    def kirin(self):
        logger.hr('kirin', 2)
        while 1:
            self.screenshot()
            if self.appear(self.I_PREPARE_HIGHLIGHT):
                break
            if self.click_ui_confirm(interval=0.9):
                continue
            if self.appear_then_click(self.I_KIRIN_CHALLAGE, interval=1.5):
                continue
            if self.appear(self.I_KIRIN_END):
                logger.warning('Today have already challenged the Kirin')
                self.ui_click_until_disappear(self.I_UI_BACK_YELLOW)
                return
        logger.info('Start battle')
        self.run_general_battle(
            self.config.hunt.kirin_battle_config,
            battle_key="hunt_kirin",
            exit_matcher=page_hunt_kirin,
        )


if __name__ == '__main__':
    from module.config.config import Config
    from module.device.device import Device
    c = Config('oas1')
    d = Device(c)
    t = ScriptTask(c, d)
    t.screenshot()
