# This Python file uses the following encoding: utf-8
from pydantic import Field

from tasks.Component.SwitchSoul.switch_soul_config import SwitchSoulConfig
from tasks.Component.config_scheduler import Scheduler
from tasks.Component.config_base import ConfigBase, Time
from tasks.Hunt.config import NetherWorldBattleConfig


class NetherworldTime(ConfigBase):
    # 自定义运行时间
    netherworld_time: Time = Field(default=Time(hour=19, minute=0, second=0))


class Netherworld(ConfigBase):
    scheduler: Scheduler = Field(default_factory=Scheduler)
    netherworld_time: NetherworldTime = Field(default_factory=NetherworldTime)
    switch_soul_config: SwitchSoulConfig = Field(default_factory=SwitchSoulConfig)
    netherworld_battle_config: NetherWorldBattleConfig = Field(default_factory=NetherWorldBattleConfig)
