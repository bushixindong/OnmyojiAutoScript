# This Python file uses the following encoding: utf-8
from time import sleep
from datetime import datetime, time

from module.exception import TaskEnd
from module.logger import logger

from tasks.GameUi.game_ui import GameUi
from tasks.GameUi.page import page_hunt, page_shikigami_records
from tasks.Component.GeneralBattle.general_battle import GeneralBattle
from tasks.Component.GeneralInvite.general_invite import GeneralInvite
from tasks.Component.SwitchSoul.switch_soul import SwitchSoul
from tasks.Hunt.assets import HuntAssets


class ScriptTask(GameUi, GeneralBattle, GeneralInvite, SwitchSoul, HuntAssets):

    def run(self):
        self.con_time = self.config.netherworld.netherworld_time
        if not self.check_datetime():
            raise TaskEnd('Netherworld')

        switch_soul = self.config.netherworld.switch_soul_config
        if switch_soul.enable:
            self.goto_page(page_shikigami_records)
            self.run_switch_soul(switch_soul.switch_group_team)
        if switch_soul.enable_switch_by_name:
            self.goto_page(page_shikigami_records)
            self.run_switch_soul_by_name(switch_soul.group_name, switch_soul.team_name)

        self.goto_page(page_hunt)
        self.netherworld()
        sleep(1)

        self.plan_next_netherworld()
        raise TaskEnd('Netherworld')

    def _days_until_next_netherworld(self, now: datetime, include_today: bool = False) -> int:
        # 周五(4) ~ 周日(6) 为阴界之门日
        start = 0 if include_today else 1
        for delta in range(start, 8):
            wd = (now.weekday() + delta) % 7
            if 4 <= wd <= 6:
                return delta
        return 1

    def check_datetime(self) -> bool:
        """
        检查日期和时间：仅周五~周日 17:00-23:00 执行阴界之门
        """
        now = datetime.now()
        day_of_week = now.weekday()
        if not (4 <= day_of_week <= 6):
            logger.info('Today is not a Netherworld day (Fri-Sun), rescheduling to next Netherworld day')
            self.plan_next_netherworld(now)
            raise TaskEnd('Netherworld')

        logger.info('Today is the Netherworld day')
        if now.time() < time(17, 0):
            self.custom_next_run(task='Netherworld', custom_time=self.con_time.netherworld_time, time_delta=0)
            raise TaskEnd('Netherworld')
        elif now.time() > time(23, 0):
            self.plan_next_netherworld(now)
            raise TaskEnd('Netherworld')
        return True

    def plan_next_netherworld(self, now: datetime = None):
        now = now or datetime.now()
        delta = self._days_until_next_netherworld(now, include_today=False)
        logger.info(f'Next Netherworld scheduled in {delta} day(s)')
        self.custom_next_run(task='Netherworld', custom_time=self.con_time.netherworld_time, time_delta=delta)

    def netherworld(self):
        logger.hr('netherworld', 2)
        while 1:
            self.screenshot()
            if self.is_in_room(False):
                self.screenshot()
                if not self.appear(self.I_FIRE):
                    continue
                self.click_fire()
                break

            if self.appear_then_click(self.I_NW, interval=0.9):
                continue
            if self.click_ui_confirm(interval=0.9):
                continue
            if self.appear_then_click(self.I_NW_CHALLAGE, interval=1.5):
                continue
            if self.appear(self.I_NW_DONE):
                logger.warning('Today have already challenged the Netherworld')
                self.ui_click_until_disappear(self.I_UI_BACK_RED)
                return
        logger.info('Start battle')
        self.run_general_battle(
            self.config.netherworld.netherworld_battle_config,
            battle_key="hunt_netherworld",
            exit_matcher=page_hunt,
        )
