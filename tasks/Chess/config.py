# This Python file uses the following encoding: utf-8

from pydantic import Field, field_validator, model_validator

from tasks.Component.config_base import ConfigBase, Time
from tasks.Component.config_scheduler import Scheduler
from tasks.Chess.strategy.lineup import LineupBond, oasx_lineup_choices, resolve_lineup_key


class ChessConfig(ConfigBase):
    """百鬼棋局循环与结束条件。"""

    @model_validator(mode='before')
    @classmethod
    def migrate_haiguo_to_huangchuan(cls, value):
        # 旧内置“海国”在公开版中已并入荒川；不要迁到 custom:haiguo，
        # 那是被 .gitignore 忽略的用户本地文件，公开用户没有，会直接报错。
        if isinstance(value, dict):
            selected = getattr(value.get('lineup_bond'), 'value', value.get('lineup_bond'))
            if (selected in ('海国', 'haiguo', 'arakawa')
                    or value.get('custom_lineup') in ('builtin:haiguo', 'custom:haiguo')):
                value = dict(value)
                value['lineup_bond'] = '自定义阵容'
                value['custom_lineup'] = 'builtin:huangchuan'
        return value

    sixrealms_selection_enabled: bool = Field(
        title='选择六道', default=True,
    )

    hyakki_draft_enabled: bool = Field(
        title='百鬼优先所需御魂', default=True,
    )

    hyakki_weighted_targets: bool = Field(
        title='百鬼按阵容缺口权重选目标', default=True,
        description='开启后被多名式神需要的御魂将优先作为投掷目标；关闭则退回随机选靶。',
    )

    prioritize_core_cards: bool = Field(
        title='商店优先购买核心卡', default=True,
        description='开启时按阵容权重先买核心卡（权重低者优先），金币不足时不再让工具人抢占预算；关闭则按商店槽位顺序购买。',
    )

    skip_maxed_shikigami: bool = Field(
        title='满星式神不再购买', default=True,
        description='同名式神在场上或手牌已达3星时，商店刷出该卡直接跳过，避免重复购买浪费金币。关闭则恢复原行为。',
    )

    prefer_undeployed_lineup: bool = Field(
        title='优先上阵未上场式神', default=True,
        description='手牌里同时有已上场式神的高星副本和未上场的阵容卡时，优先上未上场的卡以激活羁绊、补齐阵容；只有全是已上场副本时才升星。关闭则恢复按星级/权重优先。',
    )

    economy_reserve_healthy: int = Field(
        title='金币保留-血量健康', default=50, ge=0, le=200,
        description='本回合确认血量大于 50 时，先买免费商店的预设卡。余额高于保留值加 4 时，未满 8 人口买经验，满 8 人口刷新买卡。默认保留 50 金币。',
    )

    economy_reserve_low_health: int = Field(
        title='金币保留-血量偏低', default=40, ge=0, le=200,
        description='血量不高于 50 且未进入紧急或激进刷新时，未达阵容目标人口前保留的金币。默认 40。',
    )

    economy_emergency_health: int = Field(
        title='紧急血量阈值', default=20, ge=1, le=100,
        description='血量低于此值时停止常规升级，优先刷新商店。默认 20。',
    )

    low_health_rush_health: int = Field(
        title='残血激进刷新阈值', default=30, ge=0, le=100,
        description='血量低于此值时不保留金币，优先刷新买卡。七阶且第八名阵容式神已在手时，时间和金币充足可尝试升八阶。设为 0 关闭，仅保留紧急刷新。默认 30。',
    )

    early_experience_purchase: bool = Field(
        title='前期强制买经验', default=True,
        description='第3回合买1次经验、第4回合买2次，绕过金币保留门槛以快速升人口。关闭则恢复原有经济策略。',
    )

    no_recall_before_round: int = Field(
        title='第几回合前不回收棋子', default=4, ge=1, le=20,
        description='该回合之前不回收系统自动上阵的棋子，让它们填满棋盘撑前期战力；到该回合及之后，预设棋子无法上场时才回收。默认 4。',
    )

    keep_transition_shikigami: bool = Field(
        title='前期保留过渡式神', default=True,
        description='棋盘未满时限量保留系统送的非体系式神（数量见下项），避免备战席堆积；棋盘满员或手牌满时全部卖掉。注意：保留的卡只留在备战席，脚本不会主动把它们上场。关闭则一律卖非体系卡。',
    )

    transition_keep_limit: int = Field(
        title='过渡式神保留上限', default=2, ge=0, le=10,
        description='最多保留几张非体系式神在备战席，超出的自动卖掉。设 0 等于关闭保留。默认 2。',
    )

    lineup_bond: LineupBond = Field(
        title='选择阵容羁绊',
        default=LineupBond.QIJIAOSHAN,
    )

    custom_lineup: str = Field(title='自定义阵容标识', default='',
                               description='custom_lineup_help')

    @field_validator('lineup_bond', mode='before')
    @classmethod
    def migrate_removed_lineup(cls, value):
        raw = getattr(value, 'value', value)
        # “荒川”现在是内置 huangchuan 的显示名，不能再回退成七角山。
        if raw in {'流火', '冥府', '大江山', '狐妖',
                   'liuhuo', 'mingfu', 'dajiangshan', 'huyao'}:
            return LineupBond.QIJIAOSHAN
        return value

    rank_protection: bool = Field(
        title='保段位',
        default=False,
    )

    run_count: int = Field(
        title='执行次数',
        default=1,
        ge=-1,
    )
    matchmaking_timeout_seconds: int = Field(
        title='匹配限制时间（秒）',
        default=60,
        ge=10,
    )
    limit_time: Time = Field(
        title='运行时间限制',
        default=Time(minute=30),
    )
    coin_full_exit: bool = Field(
        title='刷满鼬乐币',
        default=False,
    )
    continue_grigri_refresh_below_nine: bool = Field(
        title='刷新非前40%符咒',
        default=True,
    )


class Chess(ConfigBase):
    scheduler: Scheduler = Field(default_factory=Scheduler)
    chess_config: ChessConfig = Field(default_factory=ChessConfig)

    def oasx_args(self, groups):
        choices = oasx_lineup_choices()
        selected = self.chess_config.lineup_bond
        if getattr(selected, 'value', selected) == '自定义阵容':
            identity = self.chess_config.custom_lineup
            if not identity.startswith(('builtin:', 'custom:')):
                identity = 'custom:' + identity
        else:
            identity = 'builtin:' + resolve_lineup_key(selected)
        current = next((label for label, key in choices.items() if key == identity), None)
        labels = list(choices)
        if current is None:
            current = f'阵容不存在 [{identity}]'
            labels.append(current)
        items = groups.get('chess_config', [])
        for item in items:
            if item['name'] == 'lineup_bond':
                item.update(type='enum', enumEnum=labels, value=current,
                            default=next((label for label, key in choices.items()
                                          if key == 'builtin:qijiaoshan'), current))
        groups['chess_config'] = [item for item in items if item['name'] != 'custom_lineup']
        return groups

    def select_oasx_lineup(self, value):
        """Handle dynamic choices while retaining the old enum/id storage contract."""
        import re
        choices = oasx_lineup_choices()
        identity = choices.get(str(value))
        if identity is None and str(value).startswith(('builtin:', 'custom:')):
            identity = str(value)
        if identity is None:
            match = re.fullmatch(r'(内置|自定义) · .* \[([a-z][a-z0-9_]{0,47})\]', str(value))
            if match:
                identity = ('builtin:' if match[1] == '内置' else 'custom:') + match[2]
        if identity is None:
            return None
        if identity not in choices.values():
            return False
        self.chess_config = ChessConfig.model_validate({
            **self.chess_config.model_dump(), 'lineup_bond': '自定义阵容',
            'custom_lineup': identity,
        })
        return True
