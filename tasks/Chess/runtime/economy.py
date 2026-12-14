"""Chess runtime: shop access, purchasing, and atomic economy operations."""

# This Python file uses the following encoding: utf-8

import re
import time

import cv2
import numpy as np

from module.atom.click import RuleClick
from module.atom.image import RuleImage
from module.logger import logger
from tasks.Chess.runtime.cache import economy_action_allowed, economy_scope, timed_action
from tasks.Chess.strategy.shikigami_catalog import SHIKIGAMI_BY_ROMAJI


class ChessEconomyMixin:
    """Internal mixin; use through ``ScriptTask`` only."""

    def _economy_action_allowed(self) -> bool:
        """Check fresh state and elapsed countdown before another economy action."""
        return economy_action_allowed(self)

    def _shop_slots(self) -> list[tuple[int, RuleClick]]:
        """返回商店 Frame range6 点击区；编号从右向左。"""
        return self._frame_shop_slots()

    def _is_shop_open(self) -> bool:
        """使用刷新按钮判断商店是否展开；禁止在此读取价格 OCR。

        ``check_market`` 是开店确认的辅助标志，不能用于“商店仍展开”
        的通用判断，否则商店关闭后仍可能命中该图标，导致上卡阶段被
        误判为商店未关闭。
        """
        visible = self._shop_refresh_marker_visible()
        if visible:
            self._shop_assumed_open = True
            return True
        # 战斗技能会遮住右侧刷新按钮。经济续跑期间以脚本自己记录的
        # 商店状态为准，避免因“看不见刷新”而反复开关商店。
        return bool(
            getattr(self, '_economy_battle_mode', False)
            and getattr(self, '_shop_assumed_open', False)
        )

    def _shop_refresh_marker_visible(self) -> bool:
        """刷新/金币不足刷新任一出现，表示商店明确展开。"""
        return self.appear(self.I_REFRESH) or self.appear(self.I_REFRESH_NOT_GOLD)

    def _shop_open_confirm_marker_visible(self) -> bool:
        """开店确认：非战阶段只看 refresh；战阶段追加 check_market。"""
        if self._shop_refresh_marker_visible():
            return True
        return self._read_chess_mode() == '战' and self.appear(
            self.I_CHECK_MARKET
        )

    def _shop_closed_in_image(self) -> bool:
        """Confirm closure independently of the old assumed-open flag."""
        if self._shop_refresh_marker_visible():
            return False
        # Battle effects may hide refresh while the card panel is still open.
        return self._read_chess_mode() != '战' or not self._frame_card_scan('store')

    def _is_preparation_mode(self) -> bool:
        """只有无符咒弹窗的“备”可继续操作；弹窗出现立即中断。"""
        if self._read_chess_mode() != '备':
            return False
        if self.appear(self.I_SELECT_GRIGRI):
            logger.debug(
                'Interrupt Chess preparation immediately: grigri selection '
                'panel detected'
            )
            return False
        return True

    def _is_purchase_allowed(self) -> bool:
        """商店动作遇到“鬼”必停；其余阶段由外层状态机调度。"""
        mode = self._read_chess_mode()
        if mode == '鬼':
            return False
        return True

    def _read_shop_gold(self) -> int | None:
        """读取当前金币；OCR 异常时返回 None，避免误停购买流程。"""
        value = self._ocr_rule(self.O_GOLD)
        if not isinstance(value, int) or value < 0:
            logger.warning(f'Chess gold OCR invalid: [{value}]')
            return None
        return value

    @staticmethod
    def _parse_coin_text(raw_text: str) -> dict | None:
        """解析鼬乐币 m/600，并恢复斜杠丢失或误识别为 1/I 的结果。"""
        raw = ''.join(str(raw_text or '').split())
        if not raw:
            return None

        # 标准斜杠以及被识别为 I/l/竖线的分隔符。
        explicit = re.search(r'(\d{1,3})[/／Iil|](600)$', raw)
        recovered = False
        if explicit is not None:
            current = int(explicit.group(1))
            recovered = '/' not in raw and '／' not in raw
        else:
            digits = ''.join(re.findall(r'\d', raw))
            if not digits.endswith('600'):
                return None
            prefix = digits[:-3]
            # 3441600 表示 344/600，其中额外的 1 是斜杠误识别。
            if len(prefix) == 4 and prefix.endswith('1'):
                prefix = prefix[:-1]
                recovered = True
            elif prefix:
                recovered = True
            if not prefix:
                return None
            current = int(prefix)

        if not 0 <= current <= 600:
            return None
        return {
            'current': current,
            'remaining': 600 - current,
            'total': 600,
            'raw': raw,
            'recovered': recovered,
        }

    def _read_coin(self) -> dict | None:
        """读取棋局大厅鼬乐币，优先消费 DigitCounter 三元组。"""
        result = self._ocr_rule(self.O_COIN)
        coin = None
        if isinstance(result, (tuple, list)) and len(result) == 3:
            current, remaining, total = result
            if (
                all(isinstance(value, int) for value in result)
                and current >= 0
                and remaining >= 0
                and total == 600
                and current + remaining == total
            ):
                coin = {
                    'current': current,
                    'remaining': remaining,
                    'total': total,
                    'raw': f'{current}/{total}',
                    'recovered': False,
                }
        else:
            # 兼容尚未重新生成资源、仍返回文本的旧版 OCR 配置。
            raw = self._normalize_ocr_text(result)
            coin = self._parse_coin_text(raw)

        if coin is None:
            logger.warning(f'Chess coin OCR invalid: [{result}]')
            return None
        if coin['recovered']:
            logger.debug(
                f'Chess coin OCR recovered: [{coin["raw"]}] -> '
                f'{coin["current"]}/{coin["total"]}'
            )
        else:
            logger.debug(
                f'Chess coin: {coin["current"]}/{coin["total"]}'
            )
        return coin

    def _coin_is_full(self) -> bool:
        """最多复查三帧，仅 600/600 才视为鼬乐币已满。"""
        for attempt in range(1, 4):
            coin = self._read_coin()
            if coin is not None:
                full = coin['current'] == coin['total'] == 600
                if full:
                    logger.info('Chess coin is full: 600/600')
                return full
            if attempt < 3:
                time.sleep(self.SCREENSHOT_INTERVAL)
                self.screenshot()
        return False

    def _can_afford_shop_shikigami(
        self,
        slot_index: int,
        known_price: int,
    ) -> bool:
        """判断购买能力；身份已确定时优先使用目录费用。"""
        if slot_index not in range(1, 6):
            logger.warning(f'Invalid Chess shop slot index: {slot_index}')
            return False

        gold = self._read_shop_gold()
        raw_price = ''
        price = known_price
        if gold is None or price is None:
            logger.warning(
                'Skip Chess shop purchase because affordability OCR is '
                f'unavailable: slot={slot_index}, gold={gold}, '
                f'price_raw=[{raw_price}]'
            )
            return False

        # 免费商店先买预设卡，付费刷新后的每一张卡都要重新核算余额。
        reserve = (self._healthy_reserve() if self._healthy_economy()
                   and self.chess_state.round.healthy_spending_started else 0)
        affordable = gold - price >= reserve
        logger.debug(
            'Chess shop affordability: '
            f'slot={slot_index}, gold={gold}, price={price}, '
            f'affordable={affordable}'
        )
        return affordable


    @timed_action
    def _ensure_shop_open(self) -> bool:
        """必要时点击商店图标，并等待刷新按钮确认商店已经展开。"""
        if not self._is_purchase_allowed():
            logger.debug('Stop opening Chess shop: Hyakki mode detected')
            return False
        if getattr(self, '_economy_battle_mode', False):
            return self._ensure_battle_economy_shop_open()
        if self._is_shop_open():
            logger.debug('Chess shop is already open')
            self._shop_assumed_open = True
            return True

        logger.debug('Chess shop is closed, click market to open it')
        # C_MARKET 是跨回合反复使用的合法开关；每次新状态转换单独计数。
        self.device.click_record_remove(self.I_MARKET)
        deadline = time.monotonic() + self.SHOP_OPEN_TIMEOUT
        attempts = 0
        while time.monotonic() < deadline:
            if not self._is_purchase_allowed():
                logger.debug('Stop opening Chess shop: Hyakki mode detected')
                return False
            attempts += 1
            if not self._economy_action_allowed():
                return False
            self.click(self.I_MARKET)
            attempt_deadline = min(
                deadline,
                time.monotonic() + 2 * self.SLOW_POLL_INTERVAL,
            )
            while time.monotonic() < attempt_deadline:
                self.screenshot()
                if not self._is_purchase_allowed():
                    logger.debug('Stop opening Chess shop: Hyakki mode detected')
                    return False
                if self._shop_open_confirm_marker_visible():
                    logger.debug(
                        f'Chess shop opened successfully, attempts={attempts}'
                    )
                    self._shop_assumed_open = True
                    return True

        logger.warning('Chess shop failed to open before timeout')
        return False

    def _ensure_battle_economy_shop_open(self) -> bool:
        """战斗中只开一次商店，不以可能被技能遮挡的刷新图标反复切换。"""
        if self._read_chess_mode() != '战':
            logger.debug('Stop battle economy shop open: mode is no longer 战')
            return False
        if getattr(self, '_shop_assumed_open', False):
            logger.debug('Chess battle economy shop is assumed open')
            return True
        if self._shop_open_confirm_marker_visible():
            self._shop_assumed_open = True
            logger.debug('Chess battle economy shop is visibly open')
            return True

        logger.debug(
            'Open Chess shop once for battle economy; subsequent state is '
            'tracked internally'
        )
        self.device.click_record_remove(self.I_MARKET)
        if not self._economy_action_allowed():
            return False
        self.click(self.I_MARKET)
        deadline = time.monotonic() + 2 * self.SLOW_POLL_INTERVAL
        while time.monotonic() < deadline:
            self.screenshot()
            if self._read_chess_mode() != '战':
                return False
            if self._shop_open_confirm_marker_visible():
                break
        self._shop_assumed_open = True
        return True

    @timed_action
    def _ensure_shop_closed(
        self,
        allowed_modes: tuple[str, ...] = ('备',),
    ) -> bool:
        """在指定模式内关闭商店；上卡默认仅允许“备”。"""
        if self._read_chess_mode() not in allowed_modes:
            logger.debug(
                'Stop closing Chess shop: mode is outside '
                f'{allowed_modes}'
            )
            return False
        shop_visible = self._shop_refresh_marker_visible()
        shop_assumed_open = getattr(self, '_shop_assumed_open', False)
        if not shop_visible and not shop_assumed_open:
            logger.debug('Chess shop is already closed')
            return True
        if self._read_chess_mode() != '战' and not shop_visible:
            # 非战斗画面刷新按钮不会被技能遮挡；看不到即以实际画面为准，
            # 清除跨阶段遗留的内部状态，禁止误点后把商店反而打开。
            self._shop_assumed_open = False
            logger.debug('Chess shop is visibly closed; clear stale state')
            return True
        if (
            self._read_chess_mode() in ('鬼', '待')
            and not shop_visible
        ):
            # 进入鬼/待后游戏会自行收起商店；内部状态可能仍停留在上一帧。
            # 此时不能点击不可用的商店位置，只清除脚本侧状态。
            self._shop_assumed_open = False
            logger.debug('Clear stale Chess shop state in passive mode')
            return True

        logger.debug('Chess shop is open, click safe details-close area to close it')
        self.device.click_record_remove(self.C_CLICK_CLOSE_SPECIFICS_AREA)
        # 战斗中刷新按钮可能完全被技能遮挡。若商店仅由内部状态确认，
        # 固定点击一次即可关闭，禁止进入“看不见 -> 再点一次”的抖动。
        if (
            self._read_chess_mode() == '战'
            and shop_assumed_open
            and not shop_visible
        ):
            self.click(self.C_CLICK_CLOSE_SPECIFICS_AREA)
            # The safe close click cannot reopen the shop. Confirm card-panel
            # disappearance as well as the possibly obscured refresh marker.
            deadline = time.monotonic() + 2 * self.SLOW_POLL_INTERVAL
            while time.monotonic() < deadline:
                self.screenshot()
                if self._shop_closed_in_image():
                    self._shop_assumed_open = False
                    return True
            logger.warning('Chess battle shop close remains unconfirmed')
            return False

        deadline = time.monotonic() + self.SHOP_CLOSE_TIMEOUT
        while time.monotonic() < deadline:
            if self._read_chess_mode() not in allowed_modes:
                logger.debug(
                    'Stop closing Chess shop: mode changed outside '
                    f'{allowed_modes}'
                )
                return False
            self.click(self.C_CLICK_CLOSE_SPECIFICS_AREA)
            attempt_deadline = min(
                deadline,
                time.monotonic() + 2 * self.SLOW_POLL_INTERVAL,
            )
            while time.monotonic() < attempt_deadline:
                self.screenshot()
                if self._read_chess_mode() not in allowed_modes:
                    logger.debug(
                        'Stop closing Chess shop: mode changed outside '
                        f'{allowed_modes}'
                    )
                    return False
                if self._shop_closed_in_image():
                    logger.debug('Chess shop closed successfully')
                    self._shop_assumed_open = False
                    return True

        logger.warning('Chess shop failed to close before timeout')
        return False

    def _clear_economy_click_history(self) -> None:
        """豁免合法的经验/刷新循环，保留其他按钮的全局防重复点击保护。"""
        removed_experience = self.device.click_record_remove(self.I_EXPERIENCE)
        removed_refresh = self.device.click_record_remove(self.I_REFRESH)
        if removed_experience or removed_refresh:
            logger.debug(
                'Clear Chess economy click history before legal loop: '
                f'experience={removed_experience}, refresh={removed_refresh}'
            )


    def _recognize_shop_slot(
        self,
        slot_index: int,
        click_rule: RuleClick,
        expected_name: str | None = None,
    ) -> dict | None:
        """商店统一识别入口：金币定位，Frame 读取名字、特质及头像。"""
        return self._frame_shop_in_slot(click_rule, expected_name=expected_name)

    @staticmethod
    def _template_gray(image: np.ndarray) -> np.ndarray:
        if image.ndim == 2:
            return image
        if image.shape[2] == 4:
            return cv2.cvtColor(image, cv2.COLOR_BGRA2GRAY)
        return cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)


    def _shop_purchase_badge(self, click_rule):
        """以该卡牌 Frame 的点击框还原金币 badge 的局部搜索区。"""
        frame = self.F_STORE_CARD
        bx, by, bw, bh = frame.badge_references[0]
        rx, ry, _, _ = frame.roi_ranges[5]
        x, y, _, _ = click_rule.roi_back
        area = (int(x + bx - rx - 3), int(y + by - ry - 3), bw + 6, bh + 6)
        return RuleImage(roi_front=(0, 0, bw, bh), roi_back=area,
                         method=frame.method, threshold=frame.threshold,
                         file=frame.files[0], profile=frame.profile)

    def _confirm_shop_purchase(self, slot_index, click_rule, matched_name, badge):
        """点击前已确认金币 badge；点击后以同一位置 badge 消失确认。"""
        deadline = time.monotonic() + self.ACTION_ICON_WAIT_TIMEOUT
        while time.monotonic() < deadline:
            self.screenshot()
            if (not self._is_purchase_allowed() or self.appear(self.I_SELECT_GRIGRI)
                    or not self._is_shop_open()):
                return False
            if not self.appear(badge):
                logger.info(f'Chess purchase confirmed by gold badge disappearance: '
                            f'slot={slot_index}, name={matched_name}')
                return True
        return False

    def _buy_shop_slot(
        self,
        slot_index: int,
        click_rule: RuleClick,
        matched_name: str,
    ) -> bool:
        """购买前确认金币 badge，购买后以该 badge 消失确认。"""
        known_price = SHIKIGAMI_BY_ROMAJI[matched_name].cost
        deadline = time.monotonic() + self.SHOP_BUY_TIMEOUT
        current_match = self._recognize_shop_slot(
            slot_index,
            click_rule,
            expected_name=matched_name,
        )
        # A target missing before any click is not a confirmed purchase.
        if current_match is None:
            return False
        attempts = 0
        emergency_cleanup_done = False
        lineup_sale_done = False

        while current_match is not None and time.monotonic() < deadline:
            if not self._economy_action_allowed():
                return False
            if not self._is_purchase_allowed():
                logger.debug(
                    f'Stop buying {matched_name}: Hyakki mode detected'
                )
                return False
            if not self._can_afford_shop_shikigami(
                slot_index,
                known_price=known_price,
            ):
                logger.debug(
                    f'Skip buying {matched_name}: insufficient gold for '
                    f'shop slot {slot_index}'
                )
                return False
            hand_count = self._hand_capacity_count()
            if hand_count >= 10:
                logger.info(f'Chess hand full before purchase: count={hand_count}/10; clear space first')
                if emergency_cleanup_done and lineup_sale_done:
                    logger.warning(f'Cancel Chess purchase {matched_name}: hand still full after cleanup')
                    return False
                sell_lineup = emergency_cleanup_done
                recovery = self._free_one_hand_slot_for_purchase(sell_lineup=sell_lineup)
                if recovery is None:
                    return False
                emergency_cleanup_done = True
                if recovery.get('type') == 'lineup':
                    lineup_sale_done = True
                continue
            badge = self._shop_purchase_badge(click_rule)
            if not self.appear(badge):
                return False
            attempts += 1
            logger.info(
                f'Buy Chess card: '
                f'{self._shikigami_display_name(matched_name)} '
                f'(slot={slot_index}, '
                f'attempt={attempts}, source={current_match["source"]}, '
                f'identity_score={current_match["score"]:.3f})'
            )
            self.device.click_record_remove(click_rule)
            if not self._economy_action_allowed():
                return False
            self.click(click_rule)
            if self._confirm_shop_purchase(slot_index, click_rule, matched_name, badge):
                self.device.click_record_remove(click_rule)
                return True
            if not self._is_purchase_allowed() or self.appear(self.I_SELECT_GRIGRI):
                return False
            current_match = self._recognize_shop_slot(
                slot_index,
                click_rule,
                expected_name=matched_name,
            )
            if current_match is None:
                # 未通过金币 badge 消失确认，不把身份识别丢失算作购买成功。
                return False
            if attempts >= 3:
                logger.warning(
                    f'Cancel Chess purchase {matched_name}: cumulative click limit '
                    f'reached ({attempts}/3), slot={slot_index}'
                )
                return False
            if current_match is not None:
                if not self._is_purchase_allowed():
                    logger.debug(
                        f'Stop buying {matched_name}: Hyakki mode detected'
                    )
                    return False
                if not self._can_afford_shop_shikigami(
                    slot_index,
                    known_price=known_price,
                ):
                    logger.debug(
                        f'Stop retrying {matched_name}: insufficient gold '
                        f'for shop slot {slot_index}'
                    )
                    return False
                if not self._is_shop_open():
                    return False
                if self._hand_capacity_count() < 10:
                    # Portrait and badge are still present: retry this target
                    # without disturbing a hand that already has free space.
                    continue
                if not self._economy_action_allowed():
                    return False
                logger.debug(f'Chess purchase blocked by full hand: {matched_name}')
                if emergency_cleanup_done and lineup_sale_done:
                    logger.warning(
                        f'Chess buy {matched_name} remains blocked after '
                        'emergency cleanup and one lineup-card sale; cancel current purchase'
                    )
                    return False
                sell_lineup = emergency_cleanup_done
                recovery = self._free_one_hand_slot_for_purchase(
                    sell_lineup=sell_lineup,
                )
                if recovery is None:
                    logger.warning(
                        f'Chess buy {matched_name} is still unconfirmed and '
                        'no safe hand card can be cleared; block shop refresh'
                    )
                    return False
                if recovery.get('type') == 'lineup':
                    emergency_cleanup_done = True
                    lineup_sale_done = True
                    logger.debug(
                        f'Retry Chess buy {matched_name} after selling one '
                        'lineup card'
                    )
                else:
                    emergency_cleanup_done = True
                    logger.debug(
                        f'Retry Chess buy {matched_name} after emergency '
                        'hand cleanup'
                    )

        if current_match is None:
            return False

        logger.warning(
            f'Chess shop purchase timed out: slot={slot_index}, '
            f'name={matched_name}, identity remains in slot'
        )
        return False

    def _order_shop_purchase_targets(self, targets: list[dict]) -> list[dict]:
        """按阵容部署权重排序购买目标：核心卡（低权重）优先。

        原实现按商店槽位顺序购买，导致核心输出与工具人同优先级；
        金币不足时可能先买工具人而错过核心卡。此排序只改变购买顺序，
        不改变识别、 affordability 校验或点击确认逻辑。
        """
        config = getattr(getattr(self.config, 'chess', None), 'chess_config', None)
        if not getattr(config, 'prioritize_core_cards', True):
            return targets
        positions = self.get_lineup_strategy().get('shikigami', {})

        def key(item):
            unit = positions.get(item['matched_name'], {})
            weight = unit.get('deploy_weight', 1)
            try:
                weight = int(weight)
            except (TypeError, ValueError):
                weight = 1
            # 同权重保持商店槽位顺序（稳定排序）。
            return (weight, item['slot_index'])

        ordered = sorted(targets, key=key)
        if ordered != targets:
            logger.info(
                'Chess shop purchase ordered by lineup weight: '
                f'{[item["matched_name"] for item in ordered]}'
            )
        return ordered

    def buy_lineup_shikigami_from_shop(self) -> list[str] | None:
        """整页识别一次记录目标，再逐格复核头像并购买。"""
        if not self._is_purchase_allowed():
            logger.debug('Stop Chess shop purchase: Hyakki mode detected')
            return None
        # 棋盘星级快照必须在开商店前采集：_board_frame_scan 在商店打开时
        # 会强制关店。用于跳过已满星（3星）的同名卡。
        maxed_cfg = getattr(getattr(self.config, 'chess', None), 'chess_config', None)
        skip_maxed = getattr(maxed_cfg, 'skip_maxed_shikigami', True)
        board_star_by_pos = {}
        if skip_maxed:
            slots = self._board_frame_scan()
            board_star_by_pos = (
                {i + 1: slot['star'] for i, slot in enumerate(slots)}
                if slots else {}
            )
        if not self._ensure_shop_open():
            return None

        logger.debug('Scan all Chess shop slots before purchasing')
        targets = []
        recognized_slots = {}

        for slot_index, click_rule in self._shop_slots():
            if not self._is_purchase_allowed():
                logger.debug('Stop Chess shop purchase: Hyakki mode detected')
                return None
            matched = self._recognize_shop_slot(
                slot_index,
                click_rule,
            )
            if matched is None:
                recognized_slots[slot_index] = '未识别'
                logger.debug(
                    f'Chess shop slot {slot_index}: identity not recognized'
                )
                continue

            recognized_slots[slot_index] = self._shikigami_display_name(
                matched['name']
            )

            if matched['name'] not in self.shikigami_deploy_positions:
                logger.debug(
                    f'Chess shop slot {slot_index}: recognized non-lineup '
                    f'card {matched["name"]}'
                )
                continue

            if (skip_maxed
                    and self._is_shikigami_maxed(matched['name'], board_star_by_pos)):
                logger.info(
                    f'Chess shop slot {slot_index}: skip maxed shikigami '
                    f'{matched["name"]} (already 3-star)'
                )
                continue

            logger.debug(
                f'Chess shop slot {slot_index}: {matched["source"]} -> '
                f'{matched["name"]}, score={matched["score"]:.3f}'
            )
            targets.append({
                'slot_index': slot_index,
                'click_rule': click_rule,
                'matched_name': matched['name'],
                'known_price': SHIKIGAMI_BY_ROMAJI[matched['name']].cost,
            })

        # 资源编号从右向左为 1→5；日志按玩家看到的左→右输出 5→1。
        logger.info(
            'Chess shop recognized (left->right): '
            + ' | '.join(
                recognized_slots.get(slot_index, '未识别')
                for slot_index in range(5, 0, -1)
            )
        )
        logger.debug(
            'Chess shop target scan complete: '
            f'{[(item["slot_index"], item["matched_name"]) for item in targets]}'
        )
        targets = self._order_shop_purchase_targets(targets)
        purchased = []
        for target in targets:
            if not self._is_purchase_allowed():
                logger.debug('Stop Chess shop purchase: Hyakki mode detected')
                return None
            if not self._can_afford_shop_shikigami(
                target['slot_index'],
                known_price=target['known_price'],
            ):
                logger.debug(
                    'Skip unaffordable Chess shop target: '
                    f'slot={target["slot_index"]}, '
                    f'name={target["matched_name"]}'
                )
                continue
            if self._buy_shop_slot(
                slot_index=target['slot_index'],
                click_rule=target['click_rule'],
                matched_name=target['matched_name'],
            ):
                purchased.append(target['matched_name'])
                # Reuse the two-frame disappearance confirmation screenshot;
                # the next target rechecks only its own portrait before clicking.
            elif not self._is_purchase_allowed():
                return None
            elif not self._can_afford_shop_shikigami(
                target['slot_index'],
                known_price=target['known_price'],
            ):
                logger.debug(
                    'Chess target became unaffordable; skip it and continue: '
                    f'slot={target["slot_index"]}, '
                    f'name={target["matched_name"]}'
                )
                continue
            else:
                logger.warning(
                    'Chess target purchase was not confirmed by gold badge '
                    'disappearance; '
                    f'slot={target["slot_index"]}, '
                    f'name={target["matched_name"]}; '
                    'stop this shop cycle before any refresh'
                )
                return None

        logger.debug(f'Chess shop check complete, purchased={purchased}')
        return purchased

    @timed_action
    def purchase_lineup_cards_once(self) -> list[str] | None:
        """确保商店打开后扫描并购买，不负责关闭商店。

        首次买卡不套 @economy_scope，避免受升级和刷新的时间限制，
        该闸门只应约束升级/刷新循环。否则备阶段末段连一次买卡都做不了，
        金币持续堆积。模式/回目校验由 _is_purchase_allowed() 负责。
        """
        return self.buy_lineup_shikigami_from_shop()

    def _purchase_for_preparation(self):
        """新买到缺员时先上阵，再判断是否还有时间升级或刷新。"""
        purchased = self.purchase_lineup_cards_once()
        if purchased is None or not self._is_preparation_mode():
            return False
        if set(purchased) - self._board_lineup_names:
            self.deploy_shikigami_from_hand(final_pass=False)
        return self._is_preparation_mode()

    def _healthy_economy(self):
        """只用本回合已确认的健康血量，紧急策略仍优先。"""
        state = self.chess_state
        return (state.round is not None and state.health_read_round == state.round.round_no
                and (state.current_health or 0) > 50 and not self._economy_emergency())

    def _healthy_reserve(self):
        cfg = getattr(getattr(self.config, 'chess', None), 'chess_config', None)
        return int(getattr(cfg, 'economy_reserve_healthy', 50))

    def _reset_economy_state(self) -> None:
        """重置单局可暂停的回目结束任务和商店状态。"""
        self._economy_pending = False
        self._economy_step_state = 'idle'
        self._economy_sequence_level = None
        self._economy_sequence_index = 0
        self._economy_battle_mode = False
        self._shop_assumed_open = False

    def _schedule_economy_cycle(self) -> None:
        """登记一次经济任务；已有未完成原子动作时保持其精确进度。"""
        if getattr(self, '_economy_pending', False):
            logger.debug(
                'Chess economy is already pending: '
                f'state={self._economy_step_state}'
            )
            return
        self._economy_pending = True
        self._economy_step_state = 'ready'
        logger.debug('Schedule Chess economy upgrade/refresh cycle')


    def _finish_economy_cycle(self, reason: str) -> None:
        self._economy_pending = False
        self._economy_step_state = 'idle'
        logger.debug(f'Chess economy cycle complete: {reason}')

    @timed_action
    def _click_economy_button_and_confirm_gold(
        self,
        button: RuleImage,
        expected_cost: int,
        label: str,
        allow_hidden: bool,
        ignore_reserve: bool = False,
        rush_upgrade: bool = False,
    ) -> str:
        """点击经济按钮，以金币下降确认；返回 success/no_progress/unknown。"""
        gold_before = self._read_shop_gold()
        if gold_before is None:
            logger.warning(f'Cannot confirm Chess {label}: gold OCR unavailable')
            return 'no_progress'
        if not allow_hidden and not self.appear(button):
            logger.warning(f'Cannot execute Chess {label}: button is missing')
            return 'no_progress'

        # 专项升阶扣款不明时禁止重复点击。
        attempts = 1 if rush_upgrade or self._healthy_economy() else self.ECONOMY_CONFIRM_RETRIES
        for attempt in range(1, attempts + 1):
            logger.debug(
                f'Chess {label}: fixed click attempt={attempt}, '
                f'gold_before={gold_before}'
            )
            level = self._read_level()
            gold = self._read_shop_gold()
            if (level is None or gold is None
                    or not self._can_execute_economy_operation(
                        level, gold, 'experience', ignore_reserve=ignore_reserve,
                        rush_upgrade=rush_upgrade)):
                return 'no_progress'
            self._clear_economy_click_history()
            if not self._economy_action_allowed():
                return 'no_progress'
            self.click(button)
            # Poll gold immediately; stop as soon as the change is observed.
            deadline = time.monotonic() + self.ACTION_ICON_WAIT_TIMEOUT
            gold_after = gold_before
            while time.monotonic() < deadline:
                self.screenshot()
                gold_after = self._read_shop_gold()
                if gold_after is None or gold_after <= gold_before - expected_cost:
                    break
                if not self._economy_action_allowed():
                    return 'no_progress'

            if gold_after is None:
                logger.warning(
                    f'Chess {label} was clicked but confirmation OCR is '
                    'unavailable; preserve forward progress'
                )
                return 'unknown'
            if gold_after <= gold_before - expected_cost:
                logger.debug(
                    f'Chess {label} confirmed by gold: '
                    f'{gold_before} -> {gold_after}'
                )
                return 'success'
            logger.warning(
                f'Chess {label} click made no confirmed progress: '
                f'{gold_before} -> {gold_after}'
            )

        return 'no_progress'

    def _run_early_experience_purchase(self, round_no: int, target: int) -> None:
        """前期强制买经验：第3回合1次、第4回合2次，绕过 reserve 门槛。

        仅用于增强前期战力；仍然要求买得起、非紧急血量、未到最终阶、
        按钮可见、回目/阶段守卫通过。按回目计数保证幂等，宁可少买不多买。
        """
        counts = self.chess_state.economy_experience_counts
        used = counts.get(round_no, 0)
        if used >= target:
            return
        while used < target:
            self.screenshot()  # same_frame 与详情缓存都依赖新截图失效
            level = self._read_level()
            gold = self._read_shop_gold()
            if (level is None or gold is None
                    or self._read_round_number() != round_no
                    or not self._is_preparation_mode()):
                return
            result = self._click_economy_button_and_confirm_gold(
                self.I_EXPERIENCE,
                self.EXPERIENCE_COST,
                'early experience',
                allow_hidden=False,
                ignore_reserve=True,
            )
            if result == 'no_progress':
                return
            # success 与 unknown 都计数：已点击但无法确认时宁可少买。
            counts[round_no] = used + 1
            used += 1
            logger.info(
                f'Chess early experience: round={round_no}, '
                f'bought={used}/{target}, level={level}, gold={gold}, '
                f'result={result}'
            )

    def _shop_slot_refresh_snapshot(self, *, slots=None, recognize=True) -> dict[int, dict]:
        """保存五个商店槽位的身份和低分辨率图像，用于确认刷新。"""
        snapshot = {}
        image_height, image_width = self.device.image.shape[:2]
        for slot_index, click_rule in (self._shop_slots() if slots is None else slots):
            matched = self._recognize_shop_slot(
                slot_index,
                click_rule,
            ) if recognize else None
            x, y, width, height = click_rule.roi_back
            x = max(0, int(x))
            y = max(0, int(y))
            width = min(int(width), image_width - x)
            height = min(int(height), image_height - y)
            crop = self.device.image[y:y + height, x:x + width]
            if crop.size:
                gray = self._template_gray(crop)
                signature = cv2.resize(
                    gray,
                    (32, 32),
                    interpolation=cv2.INTER_AREA,
                )
            else:
                signature = None
            snapshot[slot_index] = {
                'name': None if matched is None else matched['name'],
                'image': signature,
            }
        return snapshot

    def _shop_refresh_changed_slots(
        self,
        before: dict[int, dict],
        after: dict[int, dict],
    ) -> tuple[list[int], dict[int, float]]:
        """比较对应槽位；身份可用时比较身份，否则以卡面图像差异兜底。"""
        changed = []
        image_differences = {}
        for slot_index in range(1, 6):
            previous = before[slot_index]
            current = after[slot_index]
            previous_name = previous['name']
            current_name = current['name']
            previous_image = previous['image']
            current_image = current['image']
            difference = 0.0
            if previous_image is not None and current_image is not None:
                difference = float(np.mean(cv2.absdiff(
                    previous_image,
                    current_image,
                )))
            image_differences[slot_index] = difference
            if previous_name is not None and current_name is not None:
                slot_changed = previous_name != current_name
            else:
                slot_changed = (
                    difference
                    >= self.SHOP_REFRESH_SLOT_IMAGE_DIFF_THRESHOLD
                )
            if slot_changed:
                changed.append(slot_index)
        return changed, image_differences

    @timed_action
    def _click_shop_refresh_and_confirm_slots(
        self,
        allow_hidden: bool,
    ) -> str:
        """点击刷新，以至少三个对应商店槽位变化确认成功。"""
        if not self._battle_refresh_time_allowed():
            return 'no_progress'
        if not allow_hidden and not self.appear(self.I_REFRESH):
            logger.warning('Cannot refresh Chess shop: button is missing')
            return 'no_progress'

        slots = self._shop_slots()
        before = self._shop_slot_refresh_snapshot(slots=slots)
        for attempt in range(1, self.ECONOMY_CONFIRM_RETRIES + 1):
            self._finishing_rush_refresh = False
            level = self._read_level()
            gold = self._read_shop_gold()
            round_no = self._read_round_number()
            if (level is None or gold is None or round_no is None
                    or not self._can_execute_economy_operation(level, gold, 'refresh')):
                return 'no_progress'
            self._clear_economy_click_history()
            if not self._economy_action_allowed():
                return 'no_progress'
            gold_before = gold
            if not self._battle_refresh_time_allowed():
                return 'no_progress'
            self.click(self.I_REFRESH)
            if not allow_hidden and self._economy_emergency():
                self._finishing_rush_refresh = True
            # 按实际点击计数；确认失败也计入额度，避免重试超限。
            counts = self.chess_state.economy_refresh_counts
            counts[round_no] = counts.get(round_no, 0) + 1
            deadline = time.monotonic() + self.ACTION_ICON_WAIT_TIMEOUT
            previous = None
            previous_identities = None
            changed = []
            while time.monotonic() < deadline:
                self.screenshot()
                if not self._economy_action_allowed():
                    return 'no_progress'
                after = self._shop_slot_refresh_snapshot(slots=slots, recognize=False)
                changed, differences = self._shop_refresh_changed_slots(before, after)
                stable = previous is not None and all(
                    after[i]['image'] is not None and previous[i]['image'] is not None
                    and float(np.mean(cv2.absdiff(after[i]['image'], previous[i]['image']))) < 2.5
                    for i in range(1, 6)
                )
                if stable and len(changed) >= self.SHOP_REFRESH_CHANGED_SLOT_MINIMUM:
                    break
                if len(changed) >= self.SHOP_REFRESH_CHANGED_SLOT_MINIMUM:
                    # Gold borders and active-card effects can keep animating
                    # after the shop is ready. Two matching identity scans are
                    # stronger evidence than requiring every pixel to settle.
                    identities = self._shop_page_identities()
                    identity_changes = (sum(
                        before[i]['name'] is not None and before[i]['name'] != identities[i-1]
                        for i in range(1, 6)
                    ) if identities is not None else 0)
                    if (identities is not None and identities == previous_identities
                            and identity_changes >= self.SHOP_REFRESH_CHANGED_SLOT_MINIMUM):
                        logger.info('Chess refresh confirmed by stable card identities despite animation')
                        break
                    previous_identities = identities
                else:
                    previous_identities = None
                previous = after
            else:
                # Spending gold or a partially changed page is ambiguous progress.
                # Do not spend another refresh to recover a confirmation failure.
                gold_after = self._read_shop_gold()
                if changed or gold_after is None or gold_after < gold_before:
                    logger.warning('Chess refresh confirmation timed out; scan current targets before pausing refresh')
                    return 'no_progress'
                continue
            logger.info(
                'Chess shop refresh slot comparison: '
                f'attempt={attempt}, changed={changed}, '
                f'changed_count={len(changed)}/5, '
                f'before_names='
                f'{[before[index]["name"] for index in range(5, 0, -1)]}, '
                f'after_names='
                f'{[after[index]["name"] for index in range(5, 0, -1)]}, '
                f'image_diff='
                f'{[round(differences[index], 2) for index in range(5, 0, -1)]}'
            )
            if len(changed) >= self.SHOP_REFRESH_CHANGED_SLOT_MINIMUM:
                for slot_index, click_rule in self._shop_slots():
                    if slot_index in changed:
                        self.device.click_record_remove(click_rule)
                return 'success'
            before = after
        logger.warning(
            'Chess shop refresh was not confirmed: fewer than '
            f'{self.SHOP_REFRESH_CHANGED_SLOT_MINIMUM} slots changed'
        )
        return 'no_progress'

    def _battle_refresh_time_allowed(self) -> bool:
        """战阶段最后五秒独立禁止刷新，覆盖经济循环外的调用和重试。"""
        if self._read_chess_mode() != '战':
            return True
        remaining = self._read_remaining_time()
        cache = getattr(self, '_detail_frame_cache', None)
        age = max(0, time.monotonic() - cache[2]) if cache and len(cache) > 2 else 0
        if remaining is not None and remaining - age <= 5:
            logger.info('Skip Chess shop refresh: battle has at most 5 seconds remaining')
            return False
        return True

    def _shop_page_identities(self):
        """Return five unambiguous names in slot order, or no usable page."""
        slots = {}
        for card in self._frame_card_scan('store'):
            if not card.get('name'):
                continue
            index = 5 - self._frame_shop_column(card['position'][0])
            previous = slots.get(index)
            if previous is None or card['badge_score'] > previous['badge_score']:
                slots[index] = card
        return tuple(slots[i]['name'] for i in range(1, 6)) if len(slots) == 5 else None

    def _economy_emergency(self) -> bool:
        health = self.chess_state.current_health
        if health is None:
            return False
        chess_config = getattr(
            getattr(self.config, 'chess', None), 'chess_config', None
        )
        emergency = getattr(chess_config, 'economy_emergency_health', 20)
        # 血量低于任一阈值即停止常规升级，优先刷新买卡。
        # 取两者中更高的阈值，任一触发即进入激进模式。0 表示关闭该项。
        rush = getattr(chess_config, 'low_health_rush_health', 30)
        threshold = max(
            int(emergency) if emergency is not None else 20,
            int(rush) if rush else 0,
        )
        return health < threshold

    def _economy_min_seconds(self):
        """保留现有残血开关与阈值，分档缩短备战预留时间。"""
        if not self._economy_emergency():
            return 12
        health = self.chess_state.current_health
        return 4 if health < 10 else 5 if health < 20 else 7

    def _read_seven_level_gap(self):
        from module.atom.ocr import RuleOcr
        # 1280×720 经验按钮上方。只接受七阶完整进度，误读时继续刷卡。
        roi = (51, 548, 84, 34)
        rule = RuleOcr(name='chess_seven_experience', roi=roi, area=roi,
                       mode='Single', method='Default', keyword='')
        text = self._normalize_ocr_text(self._ocr_rule(rule))
        match = re.fullmatch(r'([0-9]{1,2})[/／]48', text)
        if match and 0 <= int(match[1]) < 48:
            return 48 - int(match[1])
        return None

    def _try_rush_upgrade(self, round_no):
        """仅在能立即补第八人时尝试升阶，留足刷新预算和上阵时间。"""
        state = self.chess_state
        cfg = getattr(getattr(self.config, 'chess', None), 'chess_config', None)
        rush = getattr(cfg, 'low_health_rush_health', 30) or 0
        if (round_no is None or state.rush_upgrade_round == round_no
                or state.current_health is None or state.current_health >= rush
                or state.health_read_round != round_no
                or self._lineup_final_level() != 8 or len(self._board_lineup_names) != 7
                or self._read_level() != 7 or (self._read_remaining_time() or 0) < 12):
            return
        if not self._ensure_shop_closed() or not self._is_preparation_mode():
            return
        missing = set(self.shikigami_deploy_positions) - self._board_lineup_names
        if not any(c['name'] in missing and c['score'] >= self.HAND_DEPLOY_TEMPLATE_THRESHOLD
                   for c in self._frame_card_scan('card')):
            return
        state.rush_upgrade_round = round_no
        budget = min(16, (self._read_shop_gold() or 0) // 4)
        previous = 49
        while budget >= self.EXPERIENCE_COST and self._is_preparation_mode():
            if self._read_round_number() != round_no or (self._read_remaining_time() or 0) < 12:
                return
            gap = self._read_seven_level_gap()
            if gap is None or gap >= previous or gap > budget:
                return
            previous = gap
            result = self._click_economy_button_and_confirm_gold(
                self.I_EXPERIENCE, self.EXPERIENCE_COST, 'rush level eight',
                allow_hidden=False, rush_upgrade=True)
            if result != 'success':
                return
            budget -= self.EXPERIENCE_COST
            level = self._read_level()
            if level == 8:
                self.deploy_shikigami_from_hand(final_pass=False)
                return
            if level != 7:
                return

    def _clear_rush_hand(self, battle_mode):
        """只在残血时尝试清一次，不反复刷新满手棋盘。"""
        mode = '战' if battle_mode else '备'
        if not self._economy_action_allowed() or not self._ensure_shop_closed(allowed_modes=(mode,)):
            return False
        if battle_mode:
            if not self._battle_refresh_time_allowed():
                return False
            self.cleanup_non_lineup_hand_cards(allowed_modes=('战',), emergency=True)
        else:
            self.deploy_shikigami_from_hand(final_pass=False)
            if self._is_preparation_mode() and self._hand_capacity_count() >= 9:
                self._relieve_hand_pressure()
        self.screenshot()
        if self._read_chess_mode() != mode or not self._economy_action_allowed():
            return False
        count = self._hand_capacity_count()
        logger.info(f'Chess rush cleanup: mode={mode}, hand={count}/10')
        return count < 9

    def _economy_refresh_quota_available(self, level: int) -> bool:
        if self._economy_emergency() or level >= self._lineup_final_level():
            return True
        round_no = self._read_round_number()
        if round_no is None:
            return False
        used = self.chess_state.economy_refresh_counts.get(round_no, 0)
        return used < max(0, level - 5)

    def _economy_sequence_for_level(self, level: int) -> tuple[str, ...]:
        """保留原升级/刷新顺序；本回合无刷新额度时仅升级。"""
        if self._healthy_economy():
            return ('experience',) if level < 8 else ('refresh',)
        if self._economy_emergency() or level >= self._lineup_final_level():
            return ('refresh',)
        if level <= 5 or not self._economy_refresh_quota_available(level):
            return ('experience',)
        if level <= 7:
            return ('experience', 'refresh')
        return ('experience', 'refresh', 'refresh')

    def _economy_reserve_for_level(self, level: int) -> int:
        if self._healthy_economy():
            return self._healthy_reserve()
        if self._economy_emergency() or level >= self._lineup_final_level():
            return 0
        config = getattr(self.config, 'chess', None)
        config = getattr(config, 'chess_config', None)
        health = self.chess_state.current_health
        if health is not None and health < 60:
            return int(getattr(config, 'economy_reserve_low_health', 40))
        return int(getattr(config, 'economy_reserve_healthy', 50))

    def _reset_economy_sequence_if_level_changed(self, level: int) -> None:
        if self._economy_sequence_level == level:
            return
        logger.debug(
            'Reset Chess economy operation counter: '
            f'{self._economy_sequence_level} -> {level}'
        )
        self._economy_sequence_level = level
        self._economy_sequence_index = 0

    def _next_economy_operation(self, level: int) -> str:
        self._reset_economy_sequence_if_level_changed(level)
        sequence = self._economy_sequence_for_level(level)
        index = self._economy_sequence_index % len(sequence)
        operation = sequence[index]
        logger.debug(
            'Chess economy next operation: '
            f'level={level}, sequence={sequence}, index={index}, '
            f'operation={operation}'
        )
        return operation

    def _advance_economy_operation_counter(self, level: int) -> None:
        self._reset_economy_sequence_if_level_changed(level)
        sequence = self._economy_sequence_for_level(level)
        self._economy_sequence_index = (
            self._economy_sequence_index + 1
        ) % len(sequence)
        logger.debug(
            'Advance Chess economy operation counter: '
            f'level={level}, next_index={self._economy_sequence_index}'
        )

    def _can_execute_economy_operation(
        self,
        level: int,
        gold: int,
        operation: str,
        ignore_reserve: bool = False,
        rush_upgrade: bool = False,
    ) -> bool:
        reserve = self._economy_reserve_for_level(level)
        if self._healthy_economy():
            if not self.chess_state.round.healthy_spending_started:
                return False
            if level < 8:
                return operation == 'experience' and gold - self.EXPERIENCE_COST >= reserve
            # 刷完至少还能买一张 1 费卡。
            return operation == 'refresh' and gold - self.SHOP_REFRESH_COST > reserve
        if operation == 'experience':
            if rush_upgrade:
                return (level == 7 and gold >= self.EXPERIENCE_COST and self._economy_emergency()
                        and self._is_preparation_mode() and (self._read_remaining_time() or 0) >= 12)
            # 前期强制买经验只绕过 reserve 金币门槛，仍保留安全条件：
            # 非紧急血量、未到最终阶、买得起。
            if ignore_reserve:
                return (not self._economy_emergency()
                        and level < self._lineup_final_level()
                        and gold >= self.EXPERIENCE_COST)
            return (not self._economy_emergency()
                    and level < self._lineup_final_level()
                    and gold > reserve + self.EXPERIENCE_COST)
        if operation != 'refresh':
            return False
        if reserve == 0:
            return gold >= self.SHOP_REFRESH_COST
        return gold > reserve + 6 and self._economy_refresh_quota_available(level)

    def _run_economy_atomic_batch(self, battle_mode: bool = False) -> str:
        """执行一个由计数器决定的升级/刷新原子动作。"""
        if not getattr(self, '_economy_pending', False):
            return 'complete'
        if not self._is_purchase_allowed():
            logger.debug('Pause Chess economy: Hyakki mode detected')
            return 'blocked'

        previous_battle_mode = getattr(self, '_economy_battle_mode', False)
        previous_finishing = getattr(self, '_finishing_rush_refresh', False)
        self._economy_battle_mode = battle_mode
        try:
            level = self._read_level()
            gold = self._read_shop_gold()
            if level is None or gold is None:
                logger.warning(
                    'Pause Chess economy: level or gold OCR unavailable'
                )
                return 'blocked'

            # 首次买卡后才判断启动门槛。已启动时允许 54 → 50，跨阶段保持同一预算。
            if self._healthy_economy() and gold > self._healthy_reserve() + self.EXPERIENCE_COST:
                self.chess_state.round.healthy_spending_started = True
            operation = self._next_economy_operation(level)
            if operation == 'refresh':
                hand = self._hand_capacity_count()
                if hand >= 9 and self._economy_emergency() and gold >= self.SHOP_REFRESH_COST:
                    if self._clear_rush_hand(battle_mode):
                        return 'pending'  # 重新读取金币、等级和阶段后再刷。
                if hand >= 9:
                    logger.warning(f'Pause Chess refresh: hand={hand}/10, gold={gold}, '
                                   f'level={level}, deployed={sorted(self._board_lineup_names)}')
                    self._finish_economy_cycle('reserve hand space for deployment')
                    return 'complete'
            if not self._can_execute_economy_operation(level, gold, operation):
                self._finish_economy_cycle(
                    f'budget limit reached, level={level}, gold={gold}, '
                    f'operation={operation}, '
                    f'reserve={self._economy_reserve_for_level(level)}, '
                    f'final_level={self._lineup_final_level()}'
                )
                return 'complete'

            if operation == 'experience':
                result = self._click_economy_button_and_confirm_gold(
                    self.I_EXPERIENCE,
                    self.EXPERIENCE_COST,
                    'buy experience',
                    allow_hidden=battle_mode,
                )
                if result == 'no_progress' or (self._healthy_economy() and result != 'success'):
                    return 'blocked'
                self._advance_economy_operation_counter(level)
                # 升级不会更换商店，健康策略只在实际刷新后重新扫描。
                purchased = [] if self._healthy_economy() else self.purchase_lineup_cards_once()
                if purchased is None:
                    return 'blocked'
            else:
                # 只有刷新动作要求商店打开；购买经验不改变商店状态。
                if not self._ensure_shop_open():
                    return 'blocked'
                result = self._click_shop_refresh_and_confirm_slots(
                    allow_hidden=battle_mode,
                )
                if result == 'no_progress':
                    # Do not refresh twice after ambiguous progress. Buying the
                    # now visible targets is still safe: each card rechecks its
                    # portrait, cost and gold badge before clicking.
                    if self._economy_action_allowed() and self._is_shop_open():
                        logger.info('Chess refresh unconfirmed: purchase current shop targets once')
                        self.purchase_lineup_cards_once()
                    return 'blocked'
                logger.info('Refresh Chess shop completed')
                self._advance_economy_operation_counter(level)
                # Refresh confirmation already returned a stable card panel.
                purchased = self.purchase_lineup_cards_once()
                if purchased is None:
                    logger.warning(
                        'Pause Chess economy after refresh: purchase not '
                        'confirmed'
                    )
                    return 'blocked'
            if (not battle_mode and len(self._board_lineup_names) < level
                    and set(purchased) - self._board_lineup_names):
                if self._economy_emergency() and self._is_preparation_mode():
                    self.deploy_shikigami_from_hand(final_pass=False)
                    if self._is_preparation_mode() and self._board_lineup_names.issuperset(purchased):
                        return 'pending'
                self._finish_economy_cycle('deploy newly purchased lineup members')
                return 'complete'
            self._economy_step_state = 'ready'

            logger.debug(
                'Chess economy atomic batch finished: '
                f'operation={operation}, battle_mode={battle_mode}'
            )

            # 只判断是否还有下一批；真正执行留到外层重新截图、检查回目
            # 后，确保新回目的备阶段能够抢占长时间经济循环。
            level = self._read_level()
            gold = self._read_shop_gold()
            if level is None or gold is None:
                return 'pending'
            next_operation = self._next_economy_operation(level)
            if self._can_execute_economy_operation(
                level,
                gold,
                next_operation,
            ):
                return 'pending'
            self._finish_economy_cycle(
                f'budget limit reached after batch, level={level}, '
                f'gold={gold}, next_operation={next_operation}, '
                f'reserve={self._economy_reserve_for_level(level)}, '
                f'final_level={self._lineup_final_level()}'
            )
            return 'complete'
        finally:
            self._finishing_rush_refresh = previous_finishing
            self._economy_battle_mode = previous_battle_mode
