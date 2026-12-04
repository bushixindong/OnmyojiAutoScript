from tasks.GameUi.default_pages import (
    random_click,
    page_battle,
    page_battle_prepare,
    page_battle_result,
    page_reward,
)
from tasks.GameUi.matcher import any_of, all_of
from tasks.GameUi.page_definition import Page
from tasks.GlobalGame.assets import GlobalGameAssets
from tasks.SixRealms.assets import SixRealmsAssets
from tasks.SixRealms.page import page_pure_buddha_realm, page_sr_prepare_exit, page_sr_open_store

# 净佛刹准备界面（选试炼式神确认 / 确认阵容开启 / 选法器 / 选初始技能）
# priority=60 高于无 category 的全局 page_ms_prepare / page_pk_prepare (默认 50)，防止命中 I_MFIRST_SKILL 时被月之海/孔雀国抢占导致误点返回退出
page_pbr_prepare = Page(
    any_of(
        SixRealmsAssets.I_PBR_START_CONFIRM,
        SixRealmsAssets.I_PBR_START_CONFIRM2,
        SixRealmsAssets.I_PBR_WEAPON_TITLE,
        SixRealmsAssets.I_MFIRST_SKILL,
    ),
    category="pure_buddha_realm",
    priority=60,
)

# 净佛刹主界面（选岛界面：左上「净佛刹」+ 右下「唤息」，避免与入口页冲突）
page_pbr_main = Page(
    all_of(SixRealmsAssets.I_PBR_CHECK_MAIN, SixRealmsAssets.I_M_STORE_ACTIVITY),
    category="pure_buddha_realm",
    priority=55,
)

# 破魔伏诛 BOSS 挑战页
page_pbr_boss = Page(
    any_of(SixRealmsAssets.I_PBR_BOSS_TITLE, all_of(SixRealmsAssets.I_PBR_BOSS_FIRE, SixRealmsAssets.I_PK_BOSS_LOCK)),
    category="pure_buddha_realm",
    priority=60,
)

# 小怪/精英挑战准备页（出现「挑战」按钮）
page_pbr_challenge = Page(
    SixRealmsAssets.I_PBR_BATTLE_FIRE,
    category="pure_buddha_realm",
    priority=58,
)

# 宁息之屿（商店）
page_pbr_shop_land = Page(
    any_of(SixRealmsAssets.I_PBR_SHOP_TITLE, SixRealmsAssets.I_PK_STORE_EXIT),
    category="pure_buddha_realm",
    priority=55,
)
page_pbr_shop_land.connect(page_pbr_main, SixRealmsAssets.I_PK_STORE_EXIT, key="page_pbr_shop_land->page_pbr_main")

# 神秘之屿
page_pbr_mistery_land = Page(
    any_of(SixRealmsAssets.I_PBR_MYSTERY_TITLE, SixRealmsAssets.I_PK_MYSTERY_IMITATE),
    category="pure_buddha_realm",
    priority=55,
)
page_pbr_mistery_land.connect(page_pbr_main, GlobalGameAssets.I_UI_BACK_BLUE, key="page_pbr_mistery_land->page_pbr_main")

# 淬炼之屿（特色岛）
page_pbr_temper_land = Page(
    any_of(SixRealmsAssets.I_PBR_TEMPER_TITLE, SixRealmsAssets.I_PBR_TEMPER_EXIT),
    category="pure_buddha_realm",
    priority=55,
)
page_pbr_temper_land.connect(page_pbr_main, SixRealmsAssets.I_PBR_TEMPER_EXIT, key="page_pbr_temper_land->page_pbr_main")

# 混沌之屿（宝箱/精英）
page_pbr_chaos_land = Page(
    any_of(SixRealmsAssets.I_PBR_CHAOS_TITLE, SixRealmsAssets.I_PBR_CHAOS_ELITE, SixRealmsAssets.I_PK_CHAOS_EXIT),
    category="pure_buddha_realm",
    priority=55,
)
page_pbr_chaos_land.connect(page_pbr_main, SixRealmsAssets.I_PK_CHAOS_EXIT, key="page_pbr_chaos_land->page_pbr_main")
page_pbr_chaos_land.connect(page_pbr_challenge, SixRealmsAssets.C_NPC_FIRE_CENTER, key="page_pbr_chaos_land->page_pbr_challenge")

# 鏖战之屿（普通/精英怪）
page_pbr_battle_land = Page(
    any_of(SixRealmsAssets.I_PBR_BATTLE_TITLE, SixRealmsAssets.I_BATTLE_COMMON),
    category="pure_buddha_realm",
    priority=54,
)
page_pbr_battle_land.connect(page_pbr_challenge, SixRealmsAssets.C_NPC_FIRE_RIGHT, key="page_pbr_battle_land->page_pbr_challenge")

# 净佛刹地图
page_pbr_map = Page(SixRealmsAssets.I_MS_CHECK_MAP, category="pure_buddha_realm")
page_pbr_map.connect(page_pbr_main, GlobalGameAssets.I_UI_BACK_BLUE, key="page_pbr_map->page_pbr_main")

# 退出弹窗
page_pbr_exit = Page(SixRealmsAssets.I_EXIT_SIXREALMS, category="pure_buddha_realm", priority=88)
page_pbr_exit.connect(page_pure_buddha_realm, SixRealmsAssets.I_EXIT_SIXREALMS, key="page_pbr_exit->page_pure_buddha_realm")
page_pbr_exit.connect(page_pbr_main, random_click(ltrb=(True, True, True, True)), key="page_pbr_exit->page_pbr_main")
page_pbr_main.connect(page_pbr_exit, GlobalGameAssets.I_UI_BACK_BLUE, key="page_pbr_main->page_pbr_exit")
