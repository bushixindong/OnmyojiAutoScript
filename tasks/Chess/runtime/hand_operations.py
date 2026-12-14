"""Chess runtime: hand, deployment, soul, cleanup, and recall operations."""

# This Python file uses the following encoding: utf-8

import hashlib
import random
import time
from collections import Counter
from contextlib import contextmanager

import cv2
import numpy as np

from module.atom.click import RuleClick
from module.atom.image import RuleImage
from module.exception import GameStuckError
from module.logger import logger
from tasks.Chess.runtime.cache import same_frame, economy_action_allowed, timed_action
from tasks.Chess.strategy.arakawa import deployment_priorities
from tasks.Chess.strategy.grigri import (
    grigri_bond_name,
    lineup_bond_context,
)
from tasks.Chess.strategy.shikigami_catalog import (
    SHIKIGAMI_BONDS_BY_ROMAJI,
    resolve_shikigami,
)


class ChessHandOperationsMixin:
    """Internal mixin; use through ``ScriptTask`` only."""

    def _board_action_allowed(self, allowed_modes=('备',)) -> bool:
        if not economy_action_allowed(self) or self._read_chess_mode() not in allowed_modes:
            return False
        remaining = self._read_remaining_time()
        if remaining is not None and remaining <= 2:
            logger.debug('Skip Chess board action: final 2 seconds')
            return False
        return True

    def _is_soul_equipment_allowed(self) -> bool:
        return self._board_action_allowed(('备', '战'))

    @contextmanager
    def _allow_chess_details(self):
        """需要读取详情的动作显式豁免全局关页，异常时也恢复。"""
        depth = getattr(self, '_chess_details_depth', 0)
        self._chess_details_depth = depth + 1
        try:
            yield
        finally:
            self._chess_details_depth = depth

    def _shikigami_attributes(
        self,
        name: str,
    ) -> tuple[str | None, str | None, str | None]:
        """返回式神本局属性：(守护之印, 御魂1, 御魂2)。"""
        attributes = getattr(self, '_board_shikigami_attributes', {})
        return attributes.get(name, (None, None, None))

    def _set_shikigami_attributes(
        self,
        name: str,
        values: tuple[str | None, str | None, str | None],
    ) -> None:
        attributes = dict(
            getattr(self, '_board_shikigami_attributes', {})
        )
        attributes[name] = values
        self._board_shikigami_attributes = attributes
        logger.debug(f'Chess shikigami attributes: {name}={values}')

    def _shikigami_name_at_set(self, set_index: int) -> str | None:
        """按本局实际位置反查指定站位的目标式神。"""
        if (
            getattr(self, '_arakawa_goldfish_current_position', None)
            == set_index
        ):
            # 荒川金鱼属于特殊单位，不能成为任何装备的目标。
            return None
        deployed_names = set(getattr(self, '_board_lineup_names', set()))
        actual_positions = getattr(self, '_board_actual_positions', {})
        return next((
            name
            for name in deployed_names
            if actual_positions.get(
                name,
                self.shikigami_deploy_positions.get(name),
            ) == set_index
        ), None)

    def _record_actual_lineup_position(
        self,
        name: str,
        set_index: int,
    ) -> None:
        positions = dict(getattr(self, '_board_actual_positions', {}))
        positions[name] = int(set_index)
        self._board_actual_positions = positions

    def _record_shikigami_soul(self, name: str, soul_name: str) -> bool:
        """写入普通御魂槽；重复御魂或两槽已满时拒绝写入。"""
        protect, soul_1, soul_2 = self._shikigami_attributes(name)
        if soul_name in (soul_1, soul_2):
            return False
        if soul_1 is None:
            soul_1 = soul_name
        elif soul_2 is None:
            soul_2 = soul_name
        else:
            return False
        self._set_shikigami_attributes(
            name,
            (protect, soul_1, soul_2),
        )
        return True

    @staticmethod
    def _rule_center(rule: RuleImage | RuleClick) -> tuple[int, int]:
        x, y, width, height = rule.roi_back
        return x + width // 2, y + height // 2

    def _set_position(self, set_index: int) -> tuple[int, int]:
        """读取普通/首领 Frame 第 13-24 项的上阵落点。"""
        index = int(set_index)
        if not 1 <= index <= 12:
            raise ValueError(f'Chess board set position is not configured: {set_index}')
        frame = (self.F_BOSS_BOARD_OCCUPANCY if self._is_boss_challenge_round()
                 else self.F_BOARD_OCCUPANCY)
        if not self.appear(frame):
            raise GameStuckError('Chess deployment Frame anchor not found')
        x, y, w, h = frame.matched_ranges[12 + index - 1]
        return int(round(x + w / 2)), int(round(y + h / 2))

    def _drag_chess(self, **kwargs):
        """Pending means the previous gesture has not passed business confirmation."""
        name = kwargs['name']
        kwargs['retry'] = kwargs.get('retry', False) or name in self.chess_state.drag_pending
        self.chess_state.drag_pending.add(name)
        self.device.press_and_drag(**kwargs)

    def _confirm_chess_drag(self, name):
        self.chess_state.drag_pending.discard(name)
        self.device.click_record_remove(name)

    def _sale_action_allowed(self, round_no, allowed_modes):
        return (round_no is not None and self._read_round_number() == round_no
                and self._read_chess_mode() in allowed_modes
                and not self.appear(self.I_SELECT_GRIGRI)
                and economy_action_allowed(self))

    def _sale_failure_key(self, card):
        state = self.chess_state
        round_no = self._read_round_number()
        if state.sale_failure_round != round_no:
            state.sale_failure_round = round_no
            state.sale_failures.clear()
        # Unknown cards must not all share (unknown, None). Use card pixels
        # where available, otherwise its individual hand position.
        token = int(card['position'][0]) // 28
        roi = card.get('portrait_roi') or card.get('roi')
        if card.get('type') == 'unknown' and roi is not None:
            x, y, w, h = map(int, roi)
            crop = self.device.image[y:y+h, x:x+w]
            if crop.size:
                small = cv2.resize(crop, (8, 8), interpolation=cv2.INTER_AREA)
                token = (token, hashlib.blake2b((small // 32).tobytes(), digest_size=8).digest())
        return card.get('type'), card.get('name'), token

    def _sale_target_blocked(self, card):
        key = self._sale_failure_key(card)
        return self.chess_state.sale_failures.get(key, 0) >= 2

    def sell_hand_card(self, source, *, round_no=None, allowed_modes=('备', '战')) -> bool:
        """Validate phase immediately before the shared hold-and-drag gesture."""
        if round_no is None:
            round_no = self._read_round_number()
        if not self._sale_action_allowed(round_no, allowed_modes):
            return False
        self._drag_chess(
            p1=source, p2=self._rule_center(self.I_EXPERIENCE),
            point_random=(-3, -3, 3, 3),
            name='CHESS_SELL_UNKNOWN_HAND_CARD',
        )
        return True

    def _sell_hand_card_confirmed(self, card, allowed_modes=('备', '战'), require_full=False):
        """All sale entry points share guards, confirmation and round failure limits."""
        round_no = self._read_round_number()
        if not self._sale_action_allowed(round_no, allowed_modes):
            return 'interrupted'
        if require_full and self._hand_capacity_count() < 10:
            return 'space'
        key = self._sale_failure_key(card)
        failures = self.chess_state.sale_failures
        if failures.get(key, 0) >= 2:
            return 'blocked'
        count = lambda: self._hand_card_identity_count(card['type'], card.get('name'))
        before = count()
        if not self._sale_action_allowed(round_no, allowed_modes):
            return 'interrupted'
        if before > 0 and self.sell_hand_card(
                card['position'], round_no=round_no, allowed_modes=allowed_modes):
            deadline = time.monotonic() + self.ACTION_ICON_WAIT_TIMEOUT
            streak = 0
            while time.monotonic() < deadline:
                self.screenshot()
                if not self._sale_action_allowed(round_no, allowed_modes):
                    return 'interrupted'
                if self.close_shikigami_specifics_if_open():
                    streak = 0
                    continue
                streak = streak + 1 if count() < before else 0
                if streak >= 2:
                    failures.pop(key, None)
                    self._confirm_chess_drag('CHESS_SELL_UNKNOWN_HAND_CARD')
                    return 'success'
        failures[key] = failures.get(key, 0) + 1
        logger.warning(f'Chess hand sale not confirmed: type={card["type"]}, '
                       f'name={card.get("name")}, attempt={failures[key]}/2')
        return 'blocked'

    def _wait_hand_card_removed(self, count_before: int, count_cards) -> bool:
        """按新截图确认手牌数量减少，处理误开的详情页，不固定空等。"""
        def removed():
            if self.close_shikigami_specifics_if_open():
                return False
            return count_cards() < count_before

        return self._wait_chess_action_state(removed)

    def close_shikigami_specifics_if_open(self) -> bool:
        """卖卡/上卡误打开式神详情页时，点击安全区域直到关闭。"""
        if not hasattr(self, 'I_SHIKIGAMI_SPECIFICS'):
            return False
        if not self.appear(self.I_SHIKIGAMI_SPECIFICS):
            return False

        logger.warning(
            'Chess shikigami specifics opened unexpectedly, close it'
        )
        for attempt in range(1, self.ACTION_ICON_MAX_ATTEMPTS + 1):
            self.device.click_record_remove(self.C_CLICK_CLOSE_SPECIFICS_AREA)
            self.click(self.C_CLICK_CLOSE_SPECIFICS_AREA)
            if self._wait_chess_action_state(
                lambda: not self.appear(self.I_SHIKIGAMI_SPECIFICS)
            ):
                logger.debug(
                    'Chess shikigami specifics closed: '
                    f'attempt={attempt}/{self.ACTION_ICON_MAX_ATTEMPTS}'
                )
                return True
            logger.warning(
                'Chess shikigami specifics still visible after close click: '
                f'attempt={attempt}/{self.ACTION_ICON_MAX_ATTEMPTS}, '
                f'timeout={self.ACTION_ICON_WAIT_TIMEOUT:.0f}s'
            )
        raise GameStuckError(
            'Chess: failed to close shikigami specifics after 3 attempts'
        )

    def sell_one_lineup_hand_card(self) -> dict | None:
        """只出售已确认满星的多余卡或手牌中较低星的重复卡。"""
        identity = self._surplus_lineup_card()
        if identity is None:
            return None
        position = identity['position']
        outcome = self._sell_hand_card_confirmed(identity, require_full=True)
        if outcome == 'space':
            return {'type': 'space'}
        if outcome != 'success':
            return None
        return {
            'type': 'lineup',
            'name': identity['name'],
            'position': position,
        }

    def _hakuzosu_protect_target_position(
        self,
        verified_names: set[str] | None = None,
    ) -> int | None:
        """从阵容级配置读取守护之印目标位置。"""
        strategy = self.get_lineup_strategy()
        if self.HAKUZOSU_NAME not in strategy['shikigami']:
            return None
        position = strategy.get('hakuzosu_protect_position')
        if position is not None:
            position = int(position)
            target_name = next((
                name
                for name, config in strategy['shikigami'].items()
                if int(config['position']) == position
            ), None)
            if (
                target_name is not None
                and (
                    verified_names is None
                    or target_name in verified_names
                )
            ):
                return position

        # 兼容尚未迁移的第三方四元组阵容配置。
        for name, config in strategy['shikigami'].items():
            if verified_names is not None and name not in verified_names:
                continue
            if config.get('equip_hakuzosu_protect', False):
                return int(config['position'])
        return None

    def _arakawa_goldfish_target_position(self) -> int | None:
        """返回当前阵容配置的荒川金鱼目标格。"""
        position = self.get_lineup_strategy().get(
            'arakawa_goldfish_position'
        )
        return None if position is None else int(position)

    def _goldfish_equip_positions(self) -> set[int]:
        """任何已知的金鱼所在格都不可作为装备目标。

        金鱼是游戏召唤的特殊单位，不能穿御魂/纹章/守护之印。
        原实现只在 _shikigami_name_at_set 里对「当前格」做等值判断，
        _soul_targets 的专属分支和 _emblem_targets 完全不检查，
        导致反复向金鱼格投装备失败、装备卡在备战席。
        """
        positions = set()
        current = getattr(self, '_arakawa_goldfish_current_position', None)
        if current is not None:
            positions.add(int(current))
        unit = getattr(self, '_board_special_units', {}).get('arakawa_goldfish', {})
        unit_position = unit.get('position')
        if unit_position is not None:
            positions.add(int(unit_position))
        # 仅当阵容确实触发荒川召唤时才屏蔽配置预留格，避免误伤普通阵容。
        if len(self._active_arakawa_names()) >= 2:
            target = self._arakawa_goldfish_target_position()
            if target is not None:
                positions.add(int(target))
        if positions:
            logger.debug(f'Chess goldfish equip-excluded positions: {sorted(positions)}')
        return positions

    def _lineup_arakawa_names(self) -> set[str]:
        """返回当前阵容中带有荒川羁绊的式神。"""
        return {
            name
            for name in self.get_lineup_strategy()['shikigami']
            if self.ARAKAWA_BOND_NAME
            in SHIKIGAMI_BONDS_BY_ROMAJI.get(name, ())
        }

    def _record_arakawa_goldfish_position(self, set_index: int, identified=False) -> None:
        """登记本局金鱼状态；金鱼不占人口且不能佩戴任何装备。"""
        set_index = int(set_index)
        self._arakawa_goldfish_current_position = set_index
        units = dict(getattr(self, '_board_special_units', {}))
        previous = units.get('arakawa_goldfish', {})
        units['arakawa_goldfish'] = {
            **previous,
            'display_name': '金鱼',
            'position': set_index,
            'counts_toward_capacity': False,
            'can_equip_soul': False,
            'can_equip_emblem': False,
            'can_equip_hakuzosu_protect': False,
        }
        if identified:
            units['arakawa_goldfish'].update(identified=True, detected_position=set_index)
        self._board_special_units = units
        logger.debug(
            'Chess special board unit state: '
            f'arakawa_goldfish={units["arakawa_goldfish"]}'
        )

    def _move_arakawa_goldfish(self, source_position: int) -> bool:
        """将已确认的金鱼移动到阵容指定位置，并同步交换的式神位置。"""
        target_position = self._arakawa_goldfish_target_position()
        if target_position is None:
            return False
        if not self._is_preparation_mode():
            self._goldfish_relocation_pending = True
            return False
        source_position = int(source_position)
        protected_before = set(
            getattr(self, '_player_deployed_positions', set())
        )
        if source_position == target_position:
            protected_positions = set(protected_before)
            protected_positions.add(target_position)
            self._player_deployed_positions = protected_positions
            self._record_arakawa_goldfish_position(target_position)
            self._goldfish_relocation_pending = False
            logger.info(
                'Chess identified goldfish already at '
                f'assigned set {target_position}'
            )
            return True
        if not self._board_action_allowed():
            # 原实现直接 return，pending 未置位；而 detect 入口对已记录
            # 金鱼会早退，导致这次失败后永不重试。置 pending 保证下轮重试。
            self._goldfish_relocation_pending = True
            logger.debug(
                'Chess goldfish move deferred: board action not allowed '
                f'from set {source_position}'
            )
            return False
        self._drag_chess(
            p1=self._set_position(source_position),
            p2=self._set_position(target_position),
            point_random=(-2, -2, 2, 2),
            name=(
                f'CHESS_MOVE_ARAKAWA_GOLDFISH_SET_{source_position}'
                f'_TO_{target_position}'
            ),
        )
        self.screenshot()
        if not self._inspect_arakawa_goldfish(target_position, force=True):
            self._goldfish_relocation_pending = True
            logger.warning(
                f'Chess goldfish move not confirmed: {source_position} -> '
                f'{target_position}; keep source position and retry later'
            )
            return False
        self._confirm_chess_drag(
            f'CHESS_MOVE_ARAKAWA_GOLDFISH_SET_{source_position}_TO_{target_position}')
        swapped_names = [name for name in getattr(self, '_board_lineup_names', set())
                         if getattr(self, '_board_actual_positions', {}).get(
                             name, self.shikigami_deploy_positions.get(name)) == target_position]
        for name in swapped_names:
            self._record_actual_lineup_position(name, source_position)
        self._record_arakawa_goldfish_position(target_position)
        self._goldfish_relocation_pending = False
        protected_positions = set(protected_before)
        protected_positions.discard(source_position)
        protected_positions.add(target_position)
        # 若目标格原来是脚本上阵式神，拖动会交换双方位置；源格仍需保护。
        if target_position in protected_before:
            protected_positions.add(source_position)
        self._player_deployed_positions = protected_positions
        logger.info(
            'Move Chess identified Arakawa goldfish: '
            f'{source_position} -> {target_position}'
        )
        return True

    def _active_arakawa_names(self) -> set[str]:
        return {name for name in getattr(self, '_board_lineup_names', set())
                if self.ARAKAWA_BOND_NAME in SHIKIGAMI_BONDS_BY_ROMAJI.get(name, ())
                or '荒川纹章' in self._shikigami_attributes(name)[1:]}

    def _inspect_arakawa_goldfish(self, set_index: int, *, force=False) -> bool:
        """已确认非金鱼的位置当局跳过；仅在详情确实打开后记录。"""
        excluded = self.chess_state.goldfish_non_positions
        if (set_index in excluded and not force) or not self._is_preparation_mode():
            return False
        x, y = self._set_position(set_index)
        rule = RuleClick(roi_front=(x-8, y-8, 16, 16), roi_back=(x-8, y-8, 16, 16),
                         name=f'chess_inspect_arakawa_goldfish_set_{set_index}')
        try:
            with self._allow_chess_details():
                self.device.click_record_remove(rule)
                self.click(rule)
                deadline = time.monotonic() + self.GOLDFISH_INSPECT_TIMEOUT
                while time.monotonic() < deadline:
                    self.device.stuck_record_clear()
                    self.screenshot()
                    if not self.appear(self.I_SHIKIGAMI_SPECIFICS):
                        continue
                    # 详情确认打开后，同一帧只判定一次，不等待身份标志。
                    identified = bool(self.appear(self.I_CHECK_GOLDFISH))
                    if not identified:
                        # 详情刚打开时金鱼标志可能还没出现。改为连续两次
                        # 判定为非金鱼才排除，避免动画延迟造成永久误排除。
                        failures = getattr(self, '_goldfish_miss_counts', {})
                        failures[set_index] = failures.get(set_index, 0) + 1
                        self._goldfish_miss_counts = failures
                        if failures[set_index] >= 2:
                            excluded.add(set_index)
                    else:
                        excluded.discard(set_index)
                        misses = getattr(self, '_goldfish_miss_counts', {})
                        misses.pop(set_index, None)
                        self._goldfish_miss_counts = misses
                    logger.info(f'Chess Arakawa unit identified: set={set_index}, goldfish={identified}')
                    return identified
                logger.debug(f'Chess goldfish inspection inconclusive: set={set_index}')
                return False
        finally:
            self.close_shikigami_specifics_if_open()

    def _goldfish_scan_positions(self) -> list[int]:
        """金鱼扫描候选位：传统系统位 + 备阶段快照里的其它占位。

        系统召唤的金鱼未必只落在 12/6/11/5；patch8 的回收候选已扩展，
        金鱼扫描不能仍固定在四格，否则扩展位的金鱼永远不被识别。
        """
        positions = list(self.BOARD_RECALL_POSITIONS)
        snapshot = getattr(self.chess_state, 'board_position_snapshot', None)
        if snapshot and snapshot.get('occupied_positions'):
            for set_index in snapshot['occupied_positions']:
                if set_index not in positions:
                    positions.append(int(set_index))
        return positions

    def _detect_pending_arakawa_goldfish(self) -> bool:
        """按系统落位顺序查找金鱼，不依赖上阵前后人数差分。"""
        current = getattr(self, '_arakawa_goldfish_current_position', None)
        if current is not None:
            if getattr(self, '_goldfish_relocation_pending', False):
                return self._move_arakawa_goldfish(current)
            # 金鱼可能被游戏重新召唤到别的格。原实现 here 直接 return，
            # 导致旧坐标跨回合永久屏蔽新金鱼。每回合用 force 复核一次，
            # 若原格已不是金鱼则清空状态、继续正常扫描。
            check_round = self._read_round_number()
            last_round = getattr(self, '_goldfish_verified_round', None)
            if check_round is not None and check_round != last_round:
                self._goldfish_verified_round = check_round
                excluded_before = set(self.chess_state.goldfish_non_positions)
                self.chess_state.goldfish_non_positions.discard(current)
                still_goldfish = self._inspect_arakawa_goldfish(current, force=True)
                if still_goldfish:
                    return self._move_arakawa_goldfish(current)
                # 只有"明确判定为非金鱼"才清空；详情超时（inconclusive，
                # 未写入 excluded）时保守保留旧状态，避免误清真金鱼。
                if current in self.chess_state.goldfish_non_positions:
                    logger.info(
                        'Chess goldfish no longer at recorded position '
                        f'{current}; re-scanning for relocated goldfish'
                    )
                    self._arakawa_goldfish_current_position = None
                    self._goldfish_relocation_pending = False
                else:
                    self.chess_state.goldfish_non_positions = excluded_before
                    logger.debug(
                        'Chess goldfish re-check inconclusive at '
                        f'{current}; keep recorded state'
                    )
            else:
                return False
        if (len(self._active_arakawa_names()) < 2
                or self._arakawa_goldfish_target_position() is None
                or not self._is_preparation_mode()):
            return False
        slots = self._board_frame_scan()
        if not slots:
            return False
        protected = set(getattr(self, '_player_deployed_positions', set()))
        protected.update(getattr(self, '_board_actual_positions', {}).get(
            name, self.shikigami_deploy_positions.get(name))
            for name in getattr(self, '_board_lineup_names', set()))
        for position in self._goldfish_scan_positions():
            if position in self.chess_state.goldfish_non_positions:
                continue
            if position in protected:
                logger.debug(f'Skip Chess goldfish scan: set={position}, confirmed player position')
                continue
            # 金鱼占位图案可能未命中；不能因此漏掉11号等候选位置。
            logger.debug(f'Inspect Chess goldfish candidate: set={position}, '
                         f'occupancy={slots[position - 1]["occupied"]}')
            if not self._is_preparation_mode():
                return False
            if not self._inspect_arakawa_goldfish(position):
                continue
            self._record_arakawa_goldfish_position(position, identified=True)
            return self._move_arakawa_goldfish(position)
        return False

    def _handle_goldfish_after_board_action_failure(self, set_index, action):
        """系统位下阵失败时核实金鱼身份，确认后才移动。"""
        set_index = int(set_index)
        if not self._is_preparation_mode():
            return False
        current = getattr(self, '_arakawa_goldfish_current_position', None)
        if current is None:
            if (set_index not in self._goldfish_scan_positions()
                    or set_index in getattr(self, '_player_deployed_positions', set())
                    or len(self._active_arakawa_names()) < 2
                    or self._arakawa_goldfish_target_position() is None
                    or not self._inspect_arakawa_goldfish(set_index)):
                return False
            self._record_arakawa_goldfish_position(set_index, identified=True)
        elif current != set_index:
            return False
        return self._move_arakawa_goldfish(set_index)

    def _find_hakuzosu_protect_hand_card(self) -> dict | None:
        """定位手牌中的守护之印。"""
        if self._hakuzosu_protect_target_position() is None:
            return None
        matches = self.hakuzosu_protect_rule.match_all_any(
            self.device.image,
            roi=list(self.HAND_AREA),
            threshold=self.hakuzosu_protect_rule.threshold,
            nms_threshold=0.3,
            frame_id=self.device.image_frame_id,
        )
        if not matches:
            return None
        score, x, y, width, height = max(matches, key=lambda item: item[0])
        return {
            'name': self.HAKUZOSU_PROTECT_NAME,
            'display_name': self.HAKUZOSU_PROTECT_DISPLAY_NAME,
            'score': score,
            'position': (x + width // 2, y + height // 2),
        }

    def _hakuzosu_protect_hand_count(self) -> int:
        """统计完整手牌区中的守护之印数量。"""
        if self._hakuzosu_protect_target_position() is None:
            return 0
        return len(self.hakuzosu_protect_rule.match_all_any(
            self.device.image,
            roi=list(self.HAND_AREA),
            threshold=self.hakuzosu_protect_rule.threshold,
            nms_threshold=0.3,
            frame_id=self.device.image_frame_id,
        ))

    def _hakuzosu_protect_match_in_card(
        self,
        card_roi: tuple[int, int, int, int],
    ) -> dict | None:
        """确认指定手牌框是否为守护之印，用于卖卡保护。"""
        matches = self.hakuzosu_protect_rule.match_all_any(
            self.device.image,
            roi=list(card_roi),
            threshold=self.hakuzosu_protect_rule.threshold,
            nms_threshold=0.3,
            frame_id=self.device.image_frame_id,
        )
        if not matches:
            return None
        score, x, y, width, height = max(matches, key=lambda item: item[0])
        return {
            'name': self.HAKUZOSU_PROTECT_NAME,
            'text': self.HAKUZOSU_PROTECT_DISPLAY_NAME,
            'score': score,
            'position': (x + width // 2, y + height // 2),
        }

    def equip_hakuzosu_protect_after_deploy(
        self,
        verified_names: set[str] | None = None,
    ) -> bool:
        """按阵容专属御魂配置尝试装备守护之印。"""
        target_position = self._hakuzosu_protect_target_position(
            verified_names
        )
        if target_position is None:
            return False
        target_name = self._shikigami_name_at_set(target_position)
        if target_name is None:
            return False
        protect, soul_1, soul_2 = self._shikigami_attributes(target_name)
        if protect is not None:
            return False
        if not self._is_soul_equipment_allowed():
            return False
        card = self._find_hakuzosu_protect_hand_card()
        if card is None:
            logger.debug(
                'Chess Hakuzosu protect card is not in hand after '
                'Byakuzou deployment'
            )
            return False
        logger.info(
            f'检测到{card["display_name"]}(功能)，'
            f'移动到{target_position}号位'
        )
        protect_before = self._hakuzosu_protect_hand_count()
        if not self._equip_soul_card(
            source=card['position'],
            set_index=int(target_position),
            operation_name=self.HAKUZOSU_PROTECT_NAME.upper(),
        ):
            return False
        confirmed = self._wait_hand_card_removed(
            protect_before,
            self._hakuzosu_protect_hand_count,
        )
        protect_after = self._hakuzosu_protect_hand_count()
        if not confirmed:
            logger.warning(
                'Chess Hakuzosu protect equip not confirmed: '
                f'{target_name} at set {target_position}, '
                f'hand_count={protect_before}->{protect_after}'
            )
            return False
        self._confirm_chess_drag(f'CHESS_EQUIP_SOUL_{self.HAKUZOSU_PROTECT_NAME.upper()}_SET_{target_position}')
        self._set_shikigami_attributes(
            target_name,
            (self.HAKUZOSU_PROTECT_DISPLAY_NAME, soul_1, soul_2),
        )
        logger.info(
            'Chess Hakuzosu protect equip confirmed: '
            f'{target_name} at set {target_position}'
        )
        return True

    def _equip_soul_card(
        self,
        source: tuple[int, int],
        set_index: int,
        operation_name: str,
    ) -> bool:
        """御魂及阵容特殊手牌共用入口；拖动前必须关闭商店。"""
        if not self._ensure_shop_closed(allowed_modes=('备', '战')):
            logger.warning(
                f'Abort Chess soul equipment: shop could not be closed, '
                f'operation={operation_name}'
            )
            return False
        target = self._soul_target_position(set_index)
        logger.debug(
            f'Equip Chess soul-type card {operation_name} to set '
            f'{set_index}: source={source}, target={target}'
        )
        if not self._is_soul_equipment_allowed():
            return False
        self._drag_chess(
            p1=source,
            p2=target,
            point_random=(-3, -3, 3, 3),
            name=f'CHESS_EQUIP_SOUL_{operation_name}_SET_{set_index}',
        )
        return True

    def deploy_shikigami_hand_card(
        self,
        name: str,
        source: tuple[int, int],
    ) -> bool:
        """按当前策略站位拖动式神，并交叉确认是否上阵。"""
        set_index = self.shikigami_deploy_positions.get(name)
        if set_index is None:
            logger.warning(f'Chess shikigami has no deploy position: {name}')
            return False

        if not self._ensure_shop_closed():
            logger.warning(
                f'Abort Chess shikigami deployment: shop is not closed '
                f'before dragging {name}'
            )
            return False
        count_before = self._read_shikigami_count()
        hand_count_before = self._lineup_hand_card_match_count(name)
        hand_stars_before = self._lineup_hand_stars(name)
        actual_position = getattr(self, '_board_actual_positions', {}).get(name, set_index)
        same_board_unit = (name in getattr(self, '_board_lineup_names', set())
                           and actual_position == set_index)
        board_star_before = self._board_set_star(set_index) if same_board_unit else None
        target_occupied_before = self._board_set_has_shikigami(set_index)
        if target_occupied_before is None or (target_occupied_before and not same_board_unit):
            logger.warning('Abort Chess deployment: target occupied or not confirmed')
            return False
        target_position = self._set_position(set_index)
        logger.debug(
            f'Deploy Chess shikigami {name} to set {set_index}, '
            f'source={source}, target={target_position}'
        )
        if not self._board_action_allowed():
            return False
        self._drag_chess(
            p1=source,
            p2=target_position,
            point_random=(-3, -3, 3, 3),
            name=f'CHESS_DEPLOY_{name.upper()}_SET_{set_index}',
        )
        self.close_shikigami_specifics_if_open()
        star_confirmations = 0
        confirmed_stars = None
        success_reason = None

        def deployed():
            nonlocal star_confirmations, confirmed_stars, success_reason
            if self.close_shikigami_specifics_if_open():
                star_confirmations = 0
                return False
            if (self._lineup_hand_card_match_count(name) < hand_count_before
                    and self._board_set_has_shikigami(set_index)):
                success_reason = 'hand_count_decreased'
                return True
            if not same_board_unit:
                return False
            hand_stars = self._lineup_hand_stars(name)
            board_star = self._board_set_star(set_index) if same_board_unit else None
            hand_upgraded = (hand_stars_before is not None and hand_stars is not None
                             and len(hand_stars_before) == len(hand_stars)
                             and hand_stars > hand_stars_before)
            board_upgraded = (board_star_before is not None and board_star is not None
                              and board_star > board_star_before)
            if not (hand_upgraded or board_upgraded):
                star_confirmations = 0
                confirmed_stars = None
                return False
            current = (hand_stars, board_star)
            star_confirmations = star_confirmations + 1 if current == confirmed_stars else 1
            confirmed_stars = current
            success_reason = 'hand_star_increased' if hand_upgraded else 'board_star_increased'
            return star_confirmations >= 2

        succeeded = self._wait_chess_action_state(deployed)
        count_after = self._read_shikigami_count()
        hand_count_after = self._lineup_hand_card_match_count(name)
        target_occupied_after = self._board_set_has_shikigami(set_index)

        count_increased = False
        if count_before is not None and count_after is not None:
            count_increased = (
                count_after['current'] > count_before['current']
            )
        target_became_occupied = (
            not target_occupied_before and target_occupied_after
        )

        # 手牌减少或连续两帧确认星级提升，均视为本次上卡成功。
        if succeeded and target_occupied_after:
            self._confirm_chess_drag(f'CHESS_DEPLOY_{name.upper()}_SET_{set_index}')
            logger.info(
                f'Chess shikigami deploy confirmed: {name} -> set {set_index}, '
                f'reason={success_reason}, hand_stars={hand_stars_before}->{self._lineup_hand_stars(name)}, '
                f'board_star={board_star_before}->{confirmed_stars[1] if confirmed_stars else None}, '
                f'board_count={count_before["current"] if count_before else "?"}'
                f'->{count_after["current"] if count_after else "?"}, '
                f'hand_count={hand_count_before}->{hand_count_after}, '
                f'target_occupied={target_occupied_before}'
                f'->{target_occupied_after}'
            )
            return True

        logger.warning(
            f'Chess shikigami deploy not confirmed: {name} -> set {set_index}, '
            f'board_count={count_before["current"] if count_before else "?"}'
            f'->{count_after["current"] if count_after else "?"}, '
            f'hand_count={hand_count_before}->{hand_count_after}, '
            f'target_occupied={target_occupied_before}'
            f'->{target_occupied_after}'
        )
        return False

    def _lineup_hand_card_match_count(self, name: str) -> int:
        """Count identities from this screenshot's shared Frame scan."""
        return sum(card['name'] == name for card in self._frame_card_scan('card'))

    def _lineup_hand_stars(self, name: str) -> tuple | None:
        cards = [card for card in self._frame_card_scan('card') if card['name'] == name]
        if not cards or any(card.get('star') not in (1, 2, 3) for card in cards):
            return None
        return tuple(sorted(card['star'] for card in cards))

    def _board_set_star(self, set_index: int) -> int | None:
        """从普通或首领棋盘 Frame 读取星级；歧义结果不参与确认。"""
        index = int(set_index)
        if not 1 <= index <= 12:
            raise ValueError(f'Chess board set position is not configured: {set_index}')
        slots = self._board_frame_scan()
        return slots[index - 1]['star'] if slots else None

    def _is_shikigami_maxed(self, name: str, board_star_by_pos: dict) -> bool:
        """式神是否已满星（3星）：手牌或棋盘任一处出现 3 星即为真。

        用于买牌时跳过已满星的同名卡，避免打工卡升到 3 星后仍被购买。
        board_star_by_pos 必须在开商店前由 _board_frame_scan 采集——
        商店打开时读棋盘会触发关店。
        """
        hand_stars = self._lineup_hand_stars(name)
        if hand_stars and 3 in hand_stars:
            return True
        if name not in self._board_lineup_names:
            return False
        pos = getattr(self, '_board_actual_positions', {}).get(
            name, self.shikigami_deploy_positions.get(name)
        )
        return bool(pos is not None and board_star_by_pos.get(int(pos)) == 3)

    def _find_best_shikigami_hand_card(
        self,
        excluded_names: set[str] | None = None,
        active_names: set[str] | None = None,
        capacity: int | None = None,
    ) -> dict | None:
        """按阵容羁绊、部署权重和手牌位置选择上阵卡。"""
        excluded_names = excluded_names or set()
        frame_candidates = []
        for frame_index in range(1, self.HAND_DEPLOY_CONFIRM_FRAMES + 1):
            if frame_index > 1:
                self.screenshot()
            frame_candidates.append(
                self._scan_lineup_hand_card_candidates_once(excluded_names)
            )

        merged = {}
        for candidates in frame_candidates:
            for candidate in candidates:
                key = (
                    candidate['name'],
                    round(candidate['position'][0] / 12),
                )
                item = merged.setdefault(key, {
                    **candidate,
                    'scores': [],
                    'frames': 0,
                })
                item['scores'].append(candidate['score'])
                item['frames'] += 1

        candidates = []
        for item in merged.values():
            if item['frames'] < self.HAND_DEPLOY_CONFIRM_FRAMES:
                logger.debug(
                    'Skip Chess lineup hand card candidate: '
                    f'name={item["name"]}, frames={item["frames"]}/'
                    f'{self.HAND_DEPLOY_CONFIRM_FRAMES}'
                )
                continue
            avg_score = sum(item['scores']) / len(item['scores'])
            item['score'] = avg_score
            if avg_score < self.HAND_DEPLOY_TEMPLATE_THRESHOLD:
                logger.debug(
                    'Skip Chess lineup hand card candidate below threshold: '
                    f'name={item["name"]}, avg_score={avg_score:.3f}, '
                    f'threshold={self.HAND_DEPLOY_TEMPLATE_THRESHOLD}'
                )
                continue
            candidates.append(item)
            logger.debug(
                'Chess lineup hand card candidate confirmed: '
                f'name={item["name"]}, '
                f'avg_score={avg_score:.3f}, '
                f'position={item["position"]}'
            )

        if not candidates:
            logger.debug('No deployable Chess lineup hand card detected')
            return None

        # 未上场优先：手牌里同时有已在场式神的副本和未上场的阵容卡时，
        # 先上未上场的卡以补齐阵容/激活羁绊，避免反复上已上场的高星副本。
        # 只在存在未上场候选时收窄；若全是已上场副本（升星场景），保留全量。
        prefer_undeployed = getattr(
            getattr(getattr(self.config, 'chess', None), 'chess_config', None),
            'prefer_undeployed_lineup',
            True,
        )
        if prefer_undeployed and active_names:
            fresh = [c for c in candidates if c['name'] not in active_names]
            if fresh:
                skipped = sorted({c['name'] for c in candidates} -
                                 {c['name'] for c in fresh})
                if skipped:
                    logger.debug(
                        'Prefer undeployed Chess lineup cards: '
                        f'skip already-deployed={skipped}'
                    )
                candidates = fresh

        # 同名多张时优先保留高星（star 来自手牌勾玉边框识别），
        # 同星级再保留最左侧。原实现纯按位置取最左侧，导致手里有
        # 一星与二星同名式神时把一星上场、二星留在备战席。
        # star=None 的异常帧按最低星处理，避免与正常卡比较时报错。
        selected_by_name = {}
        for candidate in sorted(
            candidates,
            key=lambda item: (
                -(item.get('star') or 0),
                item['position'][0],
                -item['score'],
            ),
        ):
            selected_by_name.setdefault(candidate['name'], candidate)
        strategy = self.get_lineup_strategy()
        strategy_shikigami = strategy['shikigami']
        if strategy.get('key') == 'huangchuan' and capacity is not None:
            priorities = deployment_priorities(
                set(getattr(self, '_board_lineup_names', set())),
                selected_by_name, capacity, self._shikigami_attributes,
            )
            if not priorities:
                return None
            best = max(priorities.values())
            selected_by_name = {name: card for name, card in selected_by_name.items()
                                if priorities[name] == best}
            logger.debug(f'Chess Arakawa deployment priorities: {priorities}')
        selected = min(
            selected_by_name.values(),
            key=lambda item: (
                int(
                    strategy_shikigami[item['name']].get(
                        'deploy_weight', 1
                    )
                ),
                item['position'][0],
            ),
        )
        selected['deploy_weight'] = int(
            strategy_shikigami[selected['name']].get('deploy_weight', 1)
        )
        return selected

    def _scan_lineup_hand_card_candidates_once(
        self,
        excluded_names: set[str],
    ) -> list[dict]:
        """Return recognized Frame cards allowed by the active lineup."""
        allowed = self.get_lineup_strategy()['shikigami']
        return [dict(card) for card in self._frame_card_scan('card')
                if card['name'] in allowed and card['name'] not in excluded_names]

    def _soul_category(self, name: str) -> str | None:
        if name in self.ATTACK_SOUL_NAMES:
            return 'attack'
        if name in self.FUNCTIONAL_SOUL_NAMES:
            return 'functional'
        return None

    def _soul_target_position(self, set_index: int) -> tuple[int, int]:
        """返回御魂类卡牌的投放位置；前排 1-6 号位统一向北偏移 5 像素。"""
        x, y = self._set_position(set_index)
        if set_index <= 6:
            y += self.SOUL_FRONT_ROW_Y_OFFSET
        return x, y

    def _soul_targets(
        self,
        soul_name: str,
        category: str,
        verified_names: set[str],
    ) -> list[tuple[int, tuple[int, int]]]:
        """优先返回阵容专属御魂目标，否则按原类型规则选位。"""
        strategy = self.get_lineup_strategy()
        strategy_shikigami = strategy['shikigami']
        goldfish_positions = self._goldfish_equip_positions()

        def can_equip(name: str) -> bool:
            _, soul_1, soul_2 = self._shikigami_attributes(name)
            occupied = (soul_1, soul_2)
            reserved_emblems = sum(emblem not in occupied for emblem in
                                   strategy_shikigami[name].get('preferred_emblems', ()))
            # 内置荒川的薰、久次良各留一格给纹章。先穿纹章时，另一格仍可穿御魂。
            if (strategy.get('key') == 'huangchuan' and name in ('kaoru', 'kujira')
                    and not any(grigri_bond_name(item) for item in occupied)):
                reserved_emblems = max(1, reserved_emblems)
            return (
                soul_name not in occupied
                and sum(item is None for item in occupied) > reserved_emblems
            )

        preferred_names = {
            name
            for name, config in strategy_shikigami.items()
            if soul_name in config.get('preferred_souls', ())
        }
        active_preferred_names = preferred_names & verified_names
        actual = getattr(self, '_board_actual_positions', {})
        preferred_positions = sorted(
            int(actual.get(name, strategy_shikigami[name]['position']))
            for name in active_preferred_names
            if can_equip(name)
            and int(actual.get(name, strategy_shikigami[name]['position'])) not in goldfish_positions
        )
        if preferred_positions:
            return [
                (set_index, self._soul_target_position(set_index))
                for set_index in preferred_positions
            ]

        # 专属目标已上阵但因槽位被纹章预留 / 已有御魂占满而无法装备时，
        # 旧逻辑直接 return [] 让御魂留在手里。若该御魂是通用分类，
        # 应回退到普通分配，避免堆满手牌阻断买卡。
        # 这里用 _is_lineup_preferred_soul 判断：专属御魂仍保持硬约束，
        # 通用御魂则允许回退。
        if active_preferred_names and self._is_lineup_preferred_soul(soul_name):
            return []

        active_positions = sorted(
            actual.get(name, self.shikigami_deploy_positions[name])
            for name in verified_names
            if name in self.shikigami_deploy_positions
            # 声明过专属御魂的式神是硬约束目标，只能接受其列表中的
            # 御魂；通用输出/功能分类不得再把其他御魂塞给它。
            and (
                not strategy_shikigami[name].get('preferred_souls', ())
                # 若该御魂正是此式神的专属列表之一，即便专属目标因
                # 纹章预留暂时无法装备，也允许在此处回退投放。
                or soul_name in strategy_shikigami[name].get('preferred_souls', ())
            )
        )
        wanted_front = category != 'attack'
        targets = []
        for set_index in active_positions:
            target_name = self._shikigami_name_at_set(set_index)
            if (
                set_index in goldfish_positions
                or (set_index <= 6) != wanted_front
                or target_name is None
                or not can_equip(target_name)
            ):
                continue
            # 前排 1-6 号位统一使用向北偏移后的御魂投放位置。
            targets.append((set_index, self._soul_target_position(set_index)))
        return targets

    def _is_lineup_preferred_soul(self, soul_name: str) -> bool:
        """判断御魂是否被当前阵容任一式神列为专属御魂。"""
        return any(
            soul_name in config.get('preferred_souls', ())
            for config in self.get_lineup_strategy()['shikigami'].values()
        )

    @timed_action
    def _template_soul_hand_cards(self) -> list[dict]:
        """在手牌区对 soul 模板执行多尺度匹配。"""
        candidates = []
        roi_x, roi_y, roi_width, roi_height = self.HAND_AREA
        source = self.device.image[
            roi_y:roi_y + roi_height,
            roi_x:roi_x + roi_width,
        ]
        for name, rule in self.soul_hand_rules:
            category = self._soul_category(name)
            if category is None:
                continue
            matches = []
            template = rule.image
            for scale in self.SOUL_TEMPLATE_SCALES:
                width = max(1, int(template.shape[1] * scale))
                height = max(1, int(template.shape[0] * scale))
                if width > source.shape[1] or height > source.shape[0]:
                    continue
                templates = getattr(self, '_scaled_soul_templates', None)
                if templates is None:
                    templates = self._scaled_soul_templates = {}
                key = (name, scale)
                scaled = templates.get(key)
                if scaled is None:
                    scaled = cv2.resize(
                        template, (width, height),
                        interpolation=cv2.INTER_AREA if scale < 1 else cv2.INTER_LINEAR,
                    )
                    templates[key] = scaled
                result = cv2.matchTemplate(
                    source,
                    scaled,
                    cv2.TM_CCOEFF_NORMED,
                )
                locations = np.where(
                    result >= self.SOUL_TEMPLATE_THRESHOLD
                )
                for point_x, point_y in zip(*locations[::-1]):
                    matches.append((
                        float(result[point_y, point_x]),
                        roi_x + int(point_x),
                        roi_y + int(point_y),
                        width,
                        height,
                    ))
            if matches:
                boxes = [list(match[1:]) for match in matches]
                scores = [match[0] for match in matches]
                indices = cv2.dnn.NMSBoxes(
                    boxes,
                    scores,
                    score_threshold=self.SOUL_TEMPLATE_THRESHOLD,
                    nms_threshold=0.3,
                )
                matches = [
                    matches[int(index)]
                    for index in np.array(indices).reshape(-1).tolist()
                ] if len(indices) else []
            for score, x, y, width, height in matches:
                candidates.append({
                    'name': name,
                    'text': self.SOUL_DISPLAY_NAMES[name],
                    'position': (x + width // 2, y + height // 2),
                    'score': score,
                    'source': 'template',
                    'category': category,
                })
                logger.debug(
                    f'Chess soul image matched: {self.SOUL_DISPLAY_NAMES[name]}, '
                    f'score={score:.3f}, box={(x, y, width, height)}'
                )
        return candidates

    @same_frame
    def _soul_hand_cards(self) -> list[dict]:
        """仅使用 soul 文件夹图片识别御魂，并按手牌横坐标去重。"""
        merged = []
        candidates = self._template_soul_hand_cards()
        for candidate in sorted(
            candidates,
            key=lambda item: (
                item['position'][0],
                -item['score'],
            ),
        ):
            existing = next((
                item
                for item in merged
                if abs(item['position'][0] - candidate['position'][0]) <= 24
            ), None)
            if existing is None:
                merged.append(candidate)
            elif candidate['score'] > existing['score']:
                merged.remove(existing)
                merged.append(candidate)
        return sorted(merged, key=lambda item: item['position'][0])

    def _soul_match_in_card(
        self,
        card_roi: tuple[int, int, int, int],
        soul_cards: list[dict] | None = None,
    ) -> dict | None:
        """返回落在指定手牌框内的最佳御魂图片匹配。"""
        x, _, width, _ = card_roi
        soul_cards = (
            self._soul_hand_cards() if soul_cards is None else soul_cards
        )
        matches = [
            item
            for item in soul_cards
            if x - 8 <= item['position'][0] <= x + width + 8
        ]
        if not matches:
            return None
        return max(matches, key=lambda item: item['score'])

    def _discover_named_hand_cards(self, expected_text: str) -> list[dict]:
        """共用灰度 badge 定位；只接受 OCR 完整命中的发现卡名称。"""
        if any(self.appear(rule) for rule in
               (self.I_SELECT_SOUL_1, self.I_SELECT_SOUL_2, self.I_SELECT_SOUL_3)):
            return []  # 三选一弹窗后的手牌仍可能可见，不操作被遮挡的背景卡。
        return [dict(card) for card in self._frame_card_scan('emblem')
                if card['type'] == 'discovery' and card['kind'] == expected_text]

    def _discover_soul_hand_cards(self) -> list[dict]:
        return self._discover_named_hand_cards('发现御魂')

    def _discover_badge_hand_cards(self) -> list[dict]:
        return self._discover_named_hand_cards('发现纹章')

    def _wait_for_discover_soul_choices(self) -> list[RuleImage]:
        """等待发现御魂三选一界面，并返回本帧实际出现的选项。"""
        deadline = time.monotonic() + self.DISCOVER_SOUL_UI_TIMEOUT
        rules = (
            self.I_SELECT_SOUL_1,
            self.I_SELECT_SOUL_2,
            self.I_SELECT_SOUL_3,
        )
        while time.monotonic() < deadline:
            self.screenshot()
            options = [rule for rule in rules if self.appear(rule)]
            if options:
                return options
        return []

    def discover_souls_from_hand(self) -> int:
        """优先使用所有“发现御魂/发现纹章”卡并随机选择。"""
        used = 0
        for _ in range(self.DISCOVER_SOUL_SAFETY_LIMIT):
            if not self._is_preparation_mode():
                logger.debug(
                    'Stop using Chess discover-soul cards: preparation was '
                    'interrupted or has ended'
                )
                break
            cards = sorted(
                self._discover_badge_hand_cards()
                + self._discover_soul_hand_cards(),
                key=lambda item: item['position'][0],
            )
            if not cards:
                break

            card = cards[0]
            logger.debug(
                f'Use Chess {card["kind"]} hand card: '
                f'text={card["text"]}, '
                f'similarity={card["similarity"]:.3f}, '
                f'position={card["position"]}'
            )
            self.device.click(
                x=card['position'][0],
                y=card['position'][1],
                control_name='CHESS_DISCOVER_CARD',
            )

            use_deadline = time.monotonic() + self.DISCOVER_SOUL_UI_TIMEOUT
            while time.monotonic() < use_deadline:
                self.screenshot()
                if not self._is_preparation_mode():
                    logger.debug(
                        'Stop using Chess discover-soul card: preparation was '
                        'interrupted or has ended'
                    )
                    return used
                if self.appear_then_click(
                    self.I_USE_SOUL,
                    interval=self.ACTION_SETTLE_INTERVAL,
                ):
                    break
            else:
                logger.warning(
                    f'Chess {card["kind"]} card selected, but use button '
                    'did not appear; keep the card and stop this pass'
                )
                break

            options = self._wait_for_discover_soul_choices()
            if not options:
                logger.warning(
                    'Chess discover-soul selection did not appear; '
                    'stop this pass'
                )
                break

            selected = random.choice(options)
            logger.debug(
                f'Random Chess {card["kind"]} option: '
                f'{selected.name}, available={[rule.name for rule in options]}'
            )
            select_rules = (
                self.I_SELECT_SOUL_1,
                self.I_SELECT_SOUL_2,
                self.I_SELECT_SOUL_3,
            )
            for attempt in range(1, self.ACTION_ICON_MAX_ATTEMPTS + 1):
                self.device.click_record_remove(selected)
                self.click(selected)
                if self._wait_chess_action_state(
                    lambda: not any(
                        self.appear(rule) for rule in select_rules
                    )
                ):
                    used += 1
                    logger.debug(
                        'Chess discover-soul option confirmed: '
                        f'{selected.name}, '
                        f'attempt={attempt}/'
                        f'{self.ACTION_ICON_MAX_ATTEMPTS}'
                    )
                    break
                logger.warning(
                    'Chess discover-soul selection remained open after click: '
                    f'{selected.name}, '
                    f'attempt={attempt}/{self.ACTION_ICON_MAX_ATTEMPTS}, '
                    f'timeout={self.ACTION_ICON_WAIT_TIMEOUT:.0f}s'
                )
            else:
                raise GameStuckError(
                    'Chess: discover-soul option selection failed after '
                    '3 attempts'
                )
        else:
            logger.warning(
                'Stop using Chess discover-soul cards at safety limit '
                f'{self.DISCOVER_SOUL_SAFETY_LIMIT}'
            )

        logger.debug(f'Chess discover-soul handling complete, used={used}')
        return used

    def equip_souls_from_hand(
        self,
        verified_names: set[str] | None = None,
    ) -> list[str]:
        """给已确认式神装备御魂，并用完整手牌同名数量减少确认。"""
        if not self._is_soul_equipment_allowed():
            logger.debug(
                'Skip equipping Chess souls: preparation was interrupted or '
                'has ended'
            )
            return []
        # “发现御魂”会生成普通御魂，因此必须先全部处理，再扫描并装配
        # soul 文件夹中的御魂卡。
        self.discover_souls_from_hand()
        verified_names = set(verified_names or set())
        self.use_golden_copies_from_hand(verified_names)
        if not verified_names:
            logger.debug(
                'Keep Chess souls in hand: no shikigami position was '
                'confirmed on the board'
            )
            return []

        equipped = []
        equipped.extend(self.equip_emblems_from_hand(verified_names))
        # 守护之印与普通御魂共享阵容优先目标；它使用独立图片模板，
        # 因此在普通 soul 文件夹扫描前单独处理。每次备阶段都会重试，
        # 不再局限于梦山白藏主刚上阵的瞬间。
        if self.equip_hakuzosu_protect_after_deploy(verified_names):
            equipped.append(self.HAKUZOSU_PROTECT_NAME)
        repeated_attempts = {}
        target_failures = Counter()
        for _ in range(self.SOUL_EQUIP_SAFETY_LIMIT):
            if not self._is_soul_equipment_allowed():
                logger.debug(
                    'Stop equipping Chess souls: '
                    'mode is no longer preparation'
                )
                break

            selected = None
            selected_target = None
            soul_candidates = sorted(
                self._soul_hand_cards(),
                key=lambda candidate: (
                    not self._is_lineup_preferred_soul(candidate['name']),
                    candidate['position'][0],
                ),
            )
            for candidate in soul_candidates:
                for target in self._soul_targets(
                    candidate['name'],
                    candidate['category'],
                    verified_names,
                ):
                    attempt_key = (
                        candidate['name'],
                        candidate['position'][0] // 20,
                        target[0],
                    )
                    if repeated_attempts.get(attempt_key, 0) >= 2:
                        continue
                    selected = candidate
                    selected_target = target
                    repeated_attempts[attempt_key] = (
                        repeated_attempts.get(attempt_key, 0) + 1
                    )
                    break
                if selected is not None:
                    break

            if selected is None or selected_target is None:
                break

            set_index, _ = selected_target
            target_name = self._shikigami_name_at_set(set_index)
            if target_name is None:
                # 配置站位与实际站位可能不一致（系统自动上阵、金鱼换位、
                # reconcile 删记录）。单个目标反查失败不应终止整轮装备，
                # 否则后续所有御魂都留在手里。跳过该目标，继续下一组合。
                logger.warning(
                    'Chess soul target position not confirmed, skip this '
                    f'candidate: soul={selected["name"]}, set={set_index}, '
                    f'verified={sorted(verified_names)}'
                )
                continue
            hand_counts_before = Counter(
                card['name'] for card in self._soul_hand_cards()
            )
            logger.info(
                f'检测到{selected["text"]}'
                f'({self._soul_category_display(selected["category"])})，'
                f'移动到{set_index}号位'
            )
            if not self._equip_soul_card(
                source=selected['position'],
                set_index=set_index,
                operation_name=selected['name'].upper(),
            ):
                break
            confirmed = self._wait_hand_card_removed(
                hand_counts_before[selected['name']],
                lambda: sum(
                    card['name'] == selected['name']
                    for card in self._soul_hand_cards()
                ),
            )
            hand_counts_after = Counter(
                card['name'] for card in self._soul_hand_cards()
            )
            if not confirmed:
                attempts = repeated_attempts[
                    (
                        selected['name'],
                        selected['position'][0] // 20,
                        set_index,
                    )
                ]
                logger.warning(
                    f'Chess soul equip not confirmed: '
                    f'{selected["text"]} -> set {set_index}, '
                    f'hand_count={hand_counts_before[selected["name"]]}'
                    f'->{hand_counts_after[selected["name"]]}, '
                    f'attempt={attempts}/2'
                )
                target_failures[target_name] += 1
                # 旧逻辑在失败 2 次后把目标从 _board_lineup_names /
                # verified_names 中删除，且写回 chess_state 跨调用持久。
                # 但确认失败更可能是拖拽未生效或式神自带御魂未被识别，
                # 删除目标会让该式神的专属御魂本局永久无处可装，
                # 进而堆满手牌、阻断买卡。改为只跳过当前组合，
                # 保留目标，留待下一次备阶段/战阶段重试。
                if target_failures[target_name] >= 2:
                    logger.warning(
                        'Chess soul target kept after repeated failures; '
                        f'will retry next stage: name={target_name}, '
                        f'set={set_index}, failures={target_failures[target_name]}'
                    )
                continue

            self._confirm_chess_drag(f'CHESS_EQUIP_SOUL_{selected["name"].upper()}_SET_{set_index}')
            target_failures.pop(target_name, None)
            if not self._record_shikigami_soul(
                target_name,
                selected['name'],
            ):
                logger.warning(
                    'Chess soul disappeared from hand but target attributes '
                    f'rejected it: target={target_name}, '
                    f'soul={selected["text"]}'
                )
                continue
            equipped.append(selected['name'])
            logger.debug(
                f'Chess soul equip confirmed: '
                f'{selected["text"]} -> {target_name} at set {set_index}, '
                f'hand_count={hand_counts_before[selected["name"]]}'
                f'->{hand_counts_after[selected["name"]]}'
            )
        else:
            logger.warning(
                'Stop equipping Chess souls at safety limit '
                f'{self.SOUL_EQUIP_SAFETY_LIMIT}'
            )

        logger.debug(f'Chess soul equipment complete, equipped={equipped}')
        return equipped

    def deploy_shikigami_from_hand(self) -> list[str]:
        """关闭商店后上阵手牌式神，并以当前阶数限制场上人数。"""
        # 场上人数 OCR 只有在商店完全收起后才可见。把约束放在上卡
        # 方法内部，避免其他调用入口绕过外层准备流程后无效拖卡。
        if not self._is_preparation_mode():
            logger.debug(
                'Skip Chess shikigami deployment: preparation was interrupted '
                'or has ended'
            )
            return []
        if not self._ensure_shop_closed():
            logger.warning(
                'Skip Chess shikigami deployment: shop could not be closed'
            )
            return []
        if self._is_shop_open():
            logger.warning(
                'Skip Chess shikigami deployment: shop is still visible '
                'after close confirmation'
            )
            return []

        # 前四回合保留系统自动上阵的卡填满棋盘，不回收。
        # 回合数在此处只读一次（循环内截图会干扰详情 OCR），失败回退脚本侧值。
        round_no = self._read_round_number()
        if round_no is None:
            round_no = getattr(self, '_current_round_no', None)
        recall_cfg = getattr(getattr(self.config, 'chess', None), 'chess_config', None)
        no_recall_before = getattr(recall_cfg, 'no_recall_before_round', 4)
        early_round_no_recall = (
            no_recall_before > 0 and round_no is not None
            and round_no < no_recall_before
        )

        self._detect_pending_arakawa_goldfish()
        deployed = []
        deployed_names = set(getattr(self, '_board_lineup_names', set()))
        player_positions = set(
            getattr(self, '_player_deployed_positions', set())
        )

        # "已在场"基准取三份信号并集，供未上场优先使用：
        #   1) 运行时登记的名字；2) 已登记实际站位的名字；
        #   3) 配置站位当前被占用（棋盘 OCR 兜底，防名单漏登记）。
        # 部署循环每轮会刷新部署成功的名字，这里先建初始快照。
        active_names = set(deployed_names) | set(
            getattr(self, '_board_actual_positions', {})
        )
        prefer_undeployed = getattr(
            getattr(getattr(self.config, 'chess', None), 'chess_config', None),
            'prefer_undeployed_lineup',
            True,
        )
        # 荒川按已登记身份计算羁绊，预设格被占用不能证明对应式神在场。
        if prefer_undeployed and self.get_lineup_strategy().get('key') != 'huangchuan':
            board_slots = self._board_frame_scan(round_no=round_no)
            if board_slots:
                for name, set_index in self.shikigami_deploy_positions.items():
                    pos = int(set_index)
                    if (1 <= pos <= len(board_slots)
                            and board_slots[pos - 1]['occupied']):
                        active_names.add(name)

        # 已确认上阵的阵容式神在本局内保持登记。战斗动画、遮挡或勾玉
        # 模板单帧漏识别不能证明式神已经离场；若据此清除名称，会同时
        # 导致重复上阵和专属御魂失去目标。
        failed_attempts = {}
        for _ in range(self.HAND_DEPLOY_SAFETY_LIMIT):
            if not self._is_preparation_mode():
                logger.debug(
                    'Stop deploying Chess hand cards: '
                    'mode is no longer preparation'
                )
                break
            if not self._ensure_shop_closed():
                logger.warning(
                    'Stop deploying Chess hand cards: shop reopened or '
                    'could not be confirmed closed before capacity check'
                )
                break

            capacity = self._read_lineup_capacity_status()
            if capacity is None:
                logger.warning(
                    'Stop deploying Chess hand cards: lineup capacity '
                    'could not be confirmed'
                )
                break
            candidate = self._find_best_shikigami_hand_card(
                excluded_names=(
                    deployed_names
                    | {
                        name
                        for name, attempts in failed_attempts.items()
                        if attempts >= 2
                    }
                ),
                active_names=active_names,
                capacity=capacity['capacity'],
            )
            if candidate is None:
                logger.info(
                    'Stop deploying Chess hand cards: no deployable lineup '
                    'hand card candidate'
                )
                break

            logger.info(
                f'Chess deploy candidate: '
                f'{self._shikigami_display_name(candidate["name"])}, '
                f'weight={candidate.get("deploy_weight", 1)}, '
                f'score={candidate["score"]:.3f}, '
                f'position={candidate["position"]}'
            )
            set_index = self.shikigami_deploy_positions[candidate['name']]
            if (set_index in self._player_deployed_positions
                    or set_index in self._goldfish_equip_positions()):
                failed_attempts[candidate['name']] = 2
                logger.info(f'Chess skip protected deployment target: {set_index}')
                continue
            # 前期过渡：棋盘实际未满时，保留系统自动上阵的式神凑羁绊；
            # 棋盘实际已满时必须回收系统卡，让场下的预设卡能上场。
            # 注意 capacity['full'] 只统计预设阵容卡（不含系统卡），
            # 棋盘被系统卡占满时它仍是 False，不能用来判断真实满员。
            board_count = self._read_board_position_count()
            if board_count is None:
                break
            self.chess_state.board_position_snapshot = board_count
            board_full = board_count['current'] >= capacity['capacity']
            need_recall = True
            config = getattr(getattr(self.config, 'chess', None), 'chess_config', None)
            keep_transition = getattr(config, 'keep_transition_shikigami', True)
            if early_round_no_recall:
                # 前四回合：系统卡留在场上填满格子，不回收。
                # 即使棋盘已满也不腾位——这正是"用过渡卡撑前期"的意图；
                # 第4回合后门控自动失效，恢复正常回收。
                need_recall = False
                logger.debug(
                    'Keep Chess system-deployed cards before round 4: '
                    f'round={round_no}, board='
                    f'{board_count["current"] if board_count else "?"}/'
                    f'{capacity["capacity"]}, target_set={set_index}'
                )
            elif keep_transition and not board_full:
                occupied = self._board_set_has_shikigami(set_index)
                need_recall = occupied is not False
                if not need_recall:
                    logger.debug(
                        'Keep Chess system-deployed card for transition: '
                        f'target set {set_index} is free, board '
                        f'{board_count["current"] if board_count else "?"}/'
                        f'{capacity["capacity"]}'
                    )
            if need_recall and self._hand_capacity_count() >= 10:
                self._relieve_hand_pressure()
                if not self._is_preparation_mode() or self._hand_capacity_count() >= 10:
                    break
                # 清牌后原坐标无效，重新选择。
                continue
            recalled_set = (
                self._recall_one_system_board_card(preferred_set_index=set_index)
                if need_recall else None
            )
            if not self._is_preparation_mode():
                logger.info('Stop Chess deployment: preparation ended during system-card recall')
                break
            if recalled_set is not None:
                # 下阵卡进入手牌后会让整排手牌重新布局。下阵前保存的
                # candidate.position 已失效，必须基于新截图重新定位同名卡。
                self.screenshot()
                candidate_name = candidate['name']
                # 回收后可能发现系统棋子本身属于预设。重新比较所有空格
                # 对应的候选，避免为了上薰把可凑羁绊的座敷留在手里。
                allowed = {candidate_name}
                if self.get_lineup_strategy().get('key') == 'huangchuan':
                    after = self._read_board_position_count()
                    if after is None:
                        break
                    allowed = {
                        name for name, pos in self.shikigami_deploy_positions.items()
                        if name not in deployed_names and pos not in after['occupied_positions']
                        and pos not in self._goldfish_equip_positions()
                        and pos not in self._player_deployed_positions
                    }
                candidate = self._find_best_shikigami_hand_card(
                    excluded_names=set(self.shikigami_deploy_positions) - allowed,
                    capacity=capacity['capacity'],
                )
                if candidate is None:
                    logger.warning(
                        'Stop current Chess deployment after system recall: '
                        f'{self._shikigami_display_name(candidate_name)} '
                        'could not be relocated in the reflowed hand'
                    )
                    failed_attempts[candidate_name] = (
                        failed_attempts.get(candidate_name, 0) + 1
                    )
                    continue
                set_index = self.shikigami_deploy_positions[candidate['name']]
                logger.info(
                    f'Recall Chess system card at set {recalled_set}, then '
                    f'deploy {self._shikigami_display_name(candidate["name"])} '
                    f'to set {set_index}, refreshed_position='
                    f'{candidate["position"]}'
                )
            elif board_full:
                if early_round_no_recall:
                    # 棋盘满时上阵循环会提前 break，部署后的金鱼检测机会
                    # 随之丢失。这里补一次：金鱼检测只做详情识别 + 棋盘内
                    # 换位，不把系统卡拖回手牌，与"前四回合不回收"不冲突。
                    self._detect_pending_arakawa_goldfish()
                    logger.info(
                        'Stop deploying Chess hand cards: early round keeps '
                        f'system cards (round={round_no}), board full '
                        f'{board_count["current"] if board_count else "?"}/'
                        f'{capacity["capacity"]}'
                    )
                else:
                    logger.warning(
                        'Stop deploying Chess hand cards: board is full '
                        f'({board_count["current"] if board_count else "?"}/'
                        f'{capacity["capacity"]}) and no removable '
                        'system-deployed card was found at '
                        f'{self.BOARD_RECALL_POSITIONS}'
                    )
                break

            if not self._board_set_is_empty(set_index):
                failed_attempts[candidate['name']] = 2
                continue
            if not self.deploy_shikigami_hand_card(
                candidate['name'],
                candidate['position'],
            ):
                failed_attempts[candidate['name']] = (
                    failed_attempts.get(candidate['name'], 0) + 1
                )
                logger.warning(
                    f'Retry Chess shikigami deployment later: '
                    f'{candidate["name"]}, '
                    f'attempt={failed_attempts[candidate["name"]]}/2'
                )
                continue

            deployed.append(candidate['name'])
            deployed_names.add(candidate['name'])
            self.chess_state.board_missing_once.discard(candidate['name'])
            active_names.add(candidate['name'])
            self._board_lineup_names = deployed_names
            self._record_actual_lineup_position(
                candidate['name'],
                set_index,
            )
            if candidate['name'] not in getattr(
                self,
                '_board_shikigami_attributes',
                {},
            ):
                self._set_shikigami_attributes(
                    candidate['name'],
                    (None, None, None),
                )
            player_positions = set(
                getattr(self, '_player_deployed_positions', set())
            )
            player_positions.add(set_index)
            self._player_deployed_positions = player_positions
            logger.debug(
                'Mark Chess player-deployed position: '
                f'set={set_index}, name={candidate["name"]}'
            )
            self._detect_pending_arakawa_goldfish()
            if candidate['name'] == self.HAKUZOSU_NAME:
                self.equip_hakuzosu_protect_after_deploy(deployed_names)
        else:
            logger.warning(
                'Stop deploying Chess hand cards at safety limit '
                f'{self.HAND_DEPLOY_SAFETY_LIMIT}'
            )

        logger.debug(f'Chess hand deployment complete, deployed={deployed}')
        return deployed

    @same_frame
    def _hand_card_detections(self) -> list[dict]:
        """Frame locates shikigami/emblem cards; souls retain existing matching."""
        template_rules = [rule for _, rule in self.soul_hand_rules]
        template_rules.append(self.hakuzosu_protect_rule)
        candidates = [(card['badge_score'], *card['roi']) for card in self._frame_card_scan('card') + self._frame_card_scan('emblem')]
        for rule in template_rules:
            matches = rule.match_all_any(
                self.device.image,
                roi=list(self.HAND_AREA),
                threshold=rule.threshold,
                nms_threshold=0.3,
                frame_id=self.device.image_frame_id,
            )
            for score, x, y, width, height in matches:
                candidates.append((score, x, y, width, height))

        # 多个素材可能在同一张卡上产生近邻命中；每个实际卡位只保留
        # 最高分结果。这里保留素材自身矩形，拖动时使用其中心即可。
        card_matches = []
        for candidate in sorted(candidates, key=lambda item: item[0], reverse=True):
            _, x, y, width, height = candidate
            center_x = x + width // 2
            center_y = y + height // 2
            if any(
                abs(center_x - (kept[1] + kept[3] // 2)) <= 28
                and abs(center_y - (kept[2] + kept[4] // 2)) <= 40
                for kept in card_matches
            ):
                continue
            card_matches.append(candidate)

        detections = []
        for score, x, y, width, height in sorted(
            card_matches,
            key=lambda item: item[1],
        ):
            if width <= 0 or height <= 0:
                continue
            detection = {
                'roi': (x, y, width, height),
                'score': score,
            }
            detections.append(detection)
            logger.debug(
                f'Chess hand card template detected: score={score:.3f}, '
                f'roi={detection["roi"]}'
            )
        if not detections:
            logger.debug('Chess hand card templates found no cards')
        return detections

    @same_frame
    def _hand_capacity_count(self) -> int:
        """容量只扫描式神/特殊卡锚点与御魂图片，不识别式神身份。"""
        image = self.device.image
        candidates = []
        for frame, kind in ((self.F_HAND_CARD, 'card'), (self.F_FETTER_BADGE, 'emblem')):
            x, y, w, h = frame.roi_back
            # 只扫描手牌顶部及下方，排除棋盘上的星级标志。
            top = max(y, self.HAND_AREA[1])
            region = image[top:y+h, x:x+w]
            bx, _, _, _ = frame.badge_references[0]
            cx, _, cw, _ = frame.roi_ranges[-1 if kind == 'card' else 1]
            offset = cx + cw/2 - bx
            if frame.badge_grayscale:
                region = cv2.cvtColor(region, cv2.COLOR_RGB2GRAY)
            for front in self.frame_badges[kind]:
                if frame.badge_grayscale:
                    front = cv2.cvtColor(front, cv2.COLOR_RGB2GRAY)
                if region.shape[0] < front.shape[0] or region.shape[1] < front.shape[1]:
                    continue
                scores = cv2.matchTemplate(region, front, cv2.TM_CCOEFF_NORMED)
                ys, xs = np.where(scores >= frame.threshold)
                candidates.extend((float(scores[py, px]), x+int(px)+offset) for py, px in zip(ys, xs))
        candidates.extend((item['score'], item['position'][0]) for item in self._soul_hand_cards())
        # 守护之印不占容量；不依赖当前阵容是否配置守护之印。
        x, y, w, h = self.HAND_AREA
        protect = self.hakuzosu_protect_rule.image
        region = image[y:y+h, x:x+w]
        protect_x = []
        if region.shape[0] >= protect.shape[0] and region.shape[1] >= protect.shape[1]:
            scores = cv2.matchTemplate(region, protect, cv2.TM_CCOEFF_NORMED)
            _, xs = np.where(scores >= self.hakuzosu_protect_rule.threshold)
            protect_x = [x+int(px)+protect.shape[1]/2 for px in xs]
        positions = []
        for _, center in sorted(candidates, reverse=True):
            if any(abs(center-x) <= 28 for x in protect_x):
                continue
            if not any(abs(center-x) <= 28 for x in positions):
                positions.append(center)
        logger.debug(f'Chess hand capacity: count={len(positions)}/10, positions={sorted(positions)}')
        return len(positions)

    def _hand_card_rois(self) -> list[tuple[int, int, int, int]]:
        """兼容只需要卡框的分类流程。"""
        return [item['roi'] for item in self._hand_card_detections()]

    def _hand_card_identity_count(
        self,
        card_type: str,
        name: str | None,
    ) -> int:
        """统计手牌中指定素材的命中张数，用于确认出售确实生效。"""
        if card_type == 'shikigami' and name:
            return self._lineup_hand_card_match_count(name)
        if card_type == 'emblem' and name:
            return sum(card['name'] == name for card in self._frame_card_scan('emblem'))
        if card_type == 'soul' and name:
            return sum(card['name'] == name for card in self._soul_hand_cards())
        return len(self._hand_card_detections())

    def _transition_keep_quota(self) -> int:
        """返回本轮清牌最多可保留的非阵容式神数量。

        返回 0 表示全部卖掉；>0 表示最多保留该数量的过渡卡。
        棋盘真实满员时返回 0（卖掉全部过渡卡腾位）。
        棋盘人数用备阶段缓存的快照——棋盘识别只在备阶段可用。
        """
        config = getattr(getattr(self.config, 'chess', None), 'chess_config', None)
        if not getattr(config, 'keep_transition_shikigami', True):
            return 0
        capacity = self._read_lineup_capacity_status()
        if capacity is None:
            # 人口未知时保守保留（用默认上限），避免误卖过渡卡。
            return int(getattr(config, 'transition_keep_limit', 2))

        # 优先用备阶段缓存的棋盘占位；战阶段无法直接读棋盘。
        board_count = (
            getattr(self.chess_state, 'board_position_snapshot', None)
            or self._read_board_position_count()
        )
        board_full = (
            board_count is not None
            and board_count['current'] >= capacity['capacity']
        )
        if board_full:
            logger.debug(
                'Chess transition keep disabled: board full '
                f'{board_count["current"]}/{capacity["capacity"]}'
            )
            return 0
        return int(getattr(config, 'transition_keep_limit', 2))

    def cleanup_non_lineup_hand_cards(
        self,
        allowed_modes: tuple[str, ...] = ('战',),
        emergency: bool = False,
    ) -> list[tuple[int, int]]:
        """独立卖卡环节：循环出售纹章和非阵容卡，直到连续确认干净。"""
        self.chess_state.hand_cleanup_status = 'complete'
        if not emergency and self._is_early_round_layout():
            logger.debug(
                'Skip Chess hand cleanup: '
                'alternate layout means round 1-3'
            )
            return []

        sold = []
        round_no = self._read_round_number()
        # 过渡保留额度每轮清牌只算一次。emergency 时为 0（照卖过渡卡腾位）。
        transition_quota = 0 if emergency else self._transition_keep_quota()
        transition_kept = 0
        status = ('blocked' if self.chess_state.sale_failure_round == round_no
                  and self.chess_state.sale_failures else 'complete')
        clean_confirm_frames = 0
        strategy = self.get_lineup_strategy()
        logger.debug(
            'Chess hand cleanup lineup protection: '
            f'lineup={strategy["key"]}, '
            f'names={list(strategy["shikigami"].keys())}'
        )
        for cleanup_pass in range(1, self.HAND_CLEANUP_SAFETY_LIMIT + 1):
            self.close_shikigami_specifics_if_open()
            mode = self._read_chess_mode()
            if emergency and mode == '备' and (
                    self._hand_capacity_count() <= 8 or not self._board_action_allowed()):
                break
            if not self._sale_action_allowed(round_no, allowed_modes):
                status = 'interrupted'
                logger.debug(
                    'Stop cleaning Chess hand cards: '
                    f'mode={mode} is outside {allowed_modes}'
                )
                break

            # 先处理 Frame 已确认种类的纹章；图案未知的纹章留给下方保护。
            badge_target = self._find_badge_hand_card()
            if badge_target is not None:
                card = dict(badge_target, type='emblem')
                outcome = self._sell_hand_card_confirmed(card, allowed_modes)
                if outcome == 'interrupted':
                    status = 'interrupted'
                    break
                if outcome == 'success':
                    sold.append(card['position'])
                else:
                    status = 'blocked'
                clean_confirm_frames = 0
                continue

            # 御魂图片可能与星级卡框同时命中。先独立识别御魂，避免
            # classify_hand_card 的固定尺寸模板漏检后将它当作 unknown 出售。
            soul_cards = self._soul_hand_cards()
            discover_cards = (
                self._discover_soul_hand_cards()
                + self._discover_badge_hand_cards()
            )
            sell_target = None
            for card_roi in self._hand_card_rois():
                card_x, _, card_width, _ = card_roi
                discover_card = next((
                    item
                    for item in discover_cards
                    if (
                        card_x - 8
                        <= item['position'][0]
                        <= card_x + card_width + 8
                    )
                ), None)
                if discover_card is not None:
                    logger.debug(
                        'Keep unused Chess discover card during cleanup: '
                        f'text={discover_card["text"]}, '
                        f'position={discover_card["position"]}'
                    )
                    continue
                soul = self._soul_match_in_card(card_roi, soul_cards)
                if soul is not None:
                    logger.debug(
                        'Keep Chess soul hand card during cleanup: '
                        f'name={soul["text"]}, score={soul["score"]:.3f}, '
                        f'position={soul["position"]}'
                    )
                    continue
                protect = self._hakuzosu_protect_match_in_card(card_roi)
                if protect is not None:
                    logger.debug(
                        'Keep Chess Hakuzosu protect card during cleanup: '
                        f'score={protect["score"]:.3f}, '
                        f'position={protect["position"]}'
                    )
                    continue
                result = self.classify_hand_card(card_roi)
                keep = (
                    result['type'] in ('soul', 'discovery', 'duplicator', 'unknown')
                    or (result['type'] == 'emblem' and self._keep_lineup_emblem(result['name']))
                    or (
                        result['type'] == 'shikigami'
                        and result['name'] in self.shikigami_deploy_positions
                    )
                )
                if (not keep and transition_kept < transition_quota
                        and result['type'] == 'shikigami'):
                    # 前期过渡：限量保留非阵容式神（默认最多 2 张），
                    # 超出的卖掉，避免备战席堆积打工卡。
                    keep = True
                    transition_kept += 1
                    logger.debug(
                        f'Keep Chess transition shikigami '
                        f'{result["name"]} ({transition_kept}/{transition_quota})'
                    )
                if keep:
                    continue

                result = dict(result, roi=card_roi)
                if self._sale_target_blocked(result):
                    status = 'blocked'
                    continue
                sell_target = result
                break
            if sell_target is None:
                clean_confirm_frames += 1
                if (
                    clean_confirm_frames
                    >= self.HAND_CLEANUP_CLEAN_CONFIRM_FRAMES
                ):
                    logger.debug(
                        f'Chess hand cleanup scan finished ({status}): '
                        f'frames={clean_confirm_frames}'
                    )
                    break
                logger.debug(
                    'No sellable Chess hand card in current scan, '
                    'wait for layout and verify again: '
                    f'frame={clean_confirm_frames}/'
                    f'{self.HAND_CLEANUP_CLEAN_CONFIRM_FRAMES}'
                )
                self.screenshot()
                continue

            outcome = self._sell_hand_card_confirmed(sell_target, allowed_modes)
            if outcome == 'interrupted':
                status = 'interrupted'
                break
            if outcome == 'success':
                sold.append(sell_target['position'])
            else:
                status = 'blocked'
            clean_confirm_frames = 0
        else:
            logger.warning(
                'Stop cleaning Chess hand cards at safety limit '
                f'{self.HAND_CLEANUP_SAFETY_LIMIT}'
            )
            status = 'blocked'

        self.chess_state.hand_cleanup_status = status
        logger.debug(f'Chess hand cleanup: status={status}, sold={sold}')
        return sold

    def _is_hand_cleanup_allowed(
        self,
        allowed_modes: tuple[str, ...] = ('战',),
    ) -> bool:
        """卖卡只在调用方指定阶段执行，阶段变化后立刻停止。"""
        return economy_action_allowed(self) and self._read_chess_mode() in allowed_modes

    def emergency_cleanup_hand(self) -> dict | None:
        """手牌满时依次装配御魂、出售非阵容卡，然后交还原操作重试。"""
        mode = self._read_chess_mode()
        if mode not in ('备', '战'):
            logger.warning(
                f'Cannot run emergency Chess hand cleanup in mode={mode}'
            )
            return None
        if not self._ensure_shop_closed(allowed_modes=('备', '战')):
            logger.warning(
                'Cannot run emergency Chess hand cleanup: '
                'shop could not be closed'
            )
            return None

        self.screenshot()
        equipped = []
        soul_cards = self._soul_hand_cards()
        if soul_cards or (mode == '备' and self._frame_card_scan('emblem')):
            verified_board_names = {
                name
                for name in getattr(self, '_board_lineup_names', set())
                if name in self.shikigami_deploy_positions
            }
            logger.info(
                'Emergency Chess hand cleanup found souls; equip first: '
                f'count={len(soul_cards)}'
            )
            equipped = self.equip_souls_from_hand(verified_board_names)
            self.screenshot()

        sold = self.cleanup_non_lineup_hand_cards(
            allowed_modes=(mode,),
            emergency=True,
        )
        logger.info(
            'Emergency Chess hand cleanup complete: '
            f'equipped={equipped}, sold_non_lineup={sold}'
        )
        return {
            'type': 'emergency_cleanup',
            'equipped': equipped,
            'sold_non_lineup': sold,
        }

    def _sell_unassignable_soul_if_full(self):
        if self._hand_capacity_count() < 10:
            return None
        verified = set(getattr(self, '_board_lineup_names', set())) & set(self.shikigami_deploy_positions)
        cards = self._soul_hand_cards()
        for card in cards:
            if (self._is_lineup_preferred_soul(card['name'])
                    or self._soul_targets(card['name'], card['category'], verified)):
                continue
            identity = dict(card, type='soul')
            if self._sale_target_blocked(identity):
                continue
            outcome = self._sell_hand_card_confirmed(identity, require_full=True)
            if outcome == 'space':
                return {'type': 'space'}
            if outcome == 'success':
                return {'type': 'soul', 'name': card['name']}
            return {'type': 'blocked_soul'}
        return {'type': 'blocked_soul'} if cards else None

    def _free_one_hand_slot_for_purchase(
        self,
        sell_lineup: bool = False,
    ) -> dict | None:
        """购买受阻时仅清理非阵容卡、闲置普通御魂和确认多余的副本。"""
        if not economy_action_allowed(self):
            return None
        if sell_lineup:
            if not self._ensure_shop_closed(allowed_modes=('备', '战')):
                return None
            self.screenshot()
            result = ({'type': 'space'} if self._hand_capacity_count() < 10
                      else self._sell_unassignable_soul_if_full())
            if result is None:
                result = self.sell_one_lineup_hand_card()
            if result is None:
                return None
        else:
            result = self.emergency_cleanup_hand()
            if result is None:
                return None
            if not result.get('equipped') and not result.get('sold_non_lineup'):
                logger.info(
                    'Emergency Chess cleanup freed no hand space; '
                    'sell unassignable soul first, then consider lineup card'
                )
                if not self._is_hand_cleanup_allowed(('备', '战')):
                    return None
                self.screenshot()
                result = ({'type': 'space'} if self._hand_capacity_count() < 10
                          else self._sell_unassignable_soul_if_full())
                if result is None:
                    result = self.sell_one_lineup_hand_card()
                if result is None:
                    return None

        if result.get('type') == 'blocked_soul':
            return None

        # 本方法只会在购买失败的恢复路径调用；清理后必须恢复“商店开”
        # 这一购买前置状态，至于卖卡过程本身不主动切换商店。
        if not self._ensure_shop_open():
            logger.warning(
                'Emergency Chess hand cleanup succeeded, but shop could not '
                'be reopened'
            )
            return None
        self.screenshot()
        return result

    def _golden_copy_targets(self, verified_names: set[str]) -> list[tuple[str, int]]:
        """仅选择已确认在棋盘上的一费式神，使用本局实际站位。"""
        actual = getattr(self, '_board_actual_positions', {})
        targets = []
        for name in verified_names:
            entry = resolve_shikigami(name)
            position = actual.get(name, self.shikigami_deploy_positions.get(name))
            if entry is not None and entry.cost == 1 and position in range(1, 13):
                targets.append((name, int(position)))
        return sorted(targets, key=lambda item: (item[1], item[0]))

    def _golden_copy_hand_cards(self) -> list[dict]:
        return [card for card in self._frame_card_scan('emblem')
                if card['type'] == 'duplicator']

    def use_golden_copies_from_hand(self, verified_names: set[str]) -> int:
        """黄金复制术拖至已部署的一费式神；没有目标或未消耗则保留。"""
        used = 0
        for _ in range(self.SOUL_EQUIP_SAFETY_LIMIT):
            if not self._is_preparation_mode():
                break
            cards = self._golden_copy_hand_cards()
            if not cards:
                break
            targets = self._golden_copy_targets(verified_names)
            if not targets:
                logger.info('Keep 黄金复制术: no verified deployed one-cost shikigami')
                break
            if not self._ensure_shop_closed() or not self._is_preparation_mode():
                break
            # 关闭商店后重新读取卡牌位置，避免使用旧画面的坐标。
            cards = self._golden_copy_hand_cards()
            if not cards:
                break
            card = min(cards, key=lambda item: item['position'][0])
            name, position = targets[0]
            before = len(cards)
            if not self._equip_soul_card(card['position'], position, 'GOLDEN_COPY'):
                break
            if not self._wait_hand_card_removed(before, lambda: len(self._golden_copy_hand_cards())):
                logger.warning(f'黄金复制术 use not confirmed: target={name}, set={position}')
                break
            self._confirm_chess_drag(f'CHESS_EQUIP_SOUL_GOLDEN_COPY_SET_{position}')
            used += 1
            logger.info(f'黄金复制术 used: target={name}, set={position}')
        return used

    def _recognized_emblem_hand_cards(self) -> list[dict]:
        """纹章 Frame 定位卡牌，中心图案确认种类；Click 范围用于拖拽。"""
        return [dict(card) for card in self._frame_card_scan('emblem')
                if card['type'] == 'emblem']

    def _emblem_targets(
        self,
        emblem_name: str,
        verified_names: set[str],
    ) -> list[tuple[str, int]]:
        """按站位升序选择不具有目标羁绊、且允许佩戴该纹章的式神。"""
        bond = grigri_bond_name(emblem_name)
        strategy_shikigami = self.get_lineup_strategy()['shikigami']
        if not self._keep_lineup_emblem(emblem_name):
            return []
        goldfish_positions = self._goldfish_equip_positions()
        # 只给「不带该羁绊」的式神：游戏内不允许给已带该羁绊的式神
        # 装同名纹章，强行拖过去只会被游戏拒绝，属于无效操作。
        targets = []
        for name in verified_names:
            config = strategy_shikigami.get(name)
            if config is None:
                continue
            if bond in SHIKIGAMI_BONDS_BY_ROMAJI.get(name, ()):
                continue
            # 金鱼是召唤物，不能穿纹章；配置站位落在金鱼格时跳过。
            position = int(getattr(self, '_board_actual_positions', {}).get(name, config['position']))
            if position in goldfish_positions:
                continue
            preferred_souls = config.get('preferred_souls', ())
            preferred_emblems = config.get('preferred_emblems', ())
            # 声明了专属御魂的式神默认不接受纹章；只有显式白名单可放行。
            if (preferred_souls or preferred_emblems) and emblem_name not in preferred_emblems:
                continue
            _, soul_1, soul_2 = self._shikigami_attributes(name)
            if emblem_name in (soul_1, soul_2) or (soul_1 is not None and soul_2 is not None):
                continue
            targets.append((name, position))
        return sorted(targets, key=lambda item: item[1])

    def _keep_lineup_emblem(self, emblem_name: str) -> bool:
        """仅保留主要、次要羁绊纹章，专属配置不能放行其他羁绊。"""
        bond = grigri_bond_name(emblem_name)
        if bond is None:
            return False
        context = lineup_bond_context(self.get_lineup_strategy())
        return bond == context['primary'] or bond in context['secondary']

    def equip_emblems_from_hand(
        self,
        verified_names: set[str],
    ) -> list[str]:
        """识别并装备纹章；全部候选失败或无合法目标时出售。"""
        equipped = []
        round_no = self._read_round_number()
        for _ in range(self.SOUL_EQUIP_SAFETY_LIMIT):
            if not self._sale_action_allowed(round_no, ('备', '战')):
                break
            cards = [card for card in self._recognized_emblem_hand_cards()
                     if self._keep_lineup_emblem(card['name'])
                     or not self._sale_target_blocked(dict(card, type='emblem'))]
            if not cards:
                break
            card = next((item for item in cards
                         if self._emblem_targets(item['name'], verified_names)
                         or not self._keep_lineup_emblem(item['name'])), None)
            if card is None:
                # 体系纹章没有合法目标（全员已带该羁绊，或可装目标未上阵）
                # 时保留在手里，等后续回合目标上阵再装。游戏不允许给
                # 已带该羁绊的式神装同名纹章，因此不做回退投放。
                # 原实现静默 break 无任何日志，这里补上便于真机定位。
                logger.warning(
                    'Keep Chess lineup emblems in hand: no equip target; '
                    f'cards={[item["name"] for item in cards]}, '
                    f'verified={sorted(verified_names)}'
                )
                break
            targets = self._emblem_targets(card['name'], verified_names)
            succeeded = False
            for target_name, set_index in targets:
                before = sum(
                    item['name'] == card['name']
                    for item in self._recognized_emblem_hand_cards()
                )
                logger.info(
                    f'检测到{card["name"]}(纹章)，'
                    f'尝试移动到{set_index}号位({target_name})'
                )
                if not self._equip_soul_card(
                    source=card['position'],
                    set_index=set_index,
                    operation_name=f'EMBLEM_{card["name"]}',
                ):
                    continue
                confirmed = self._wait_hand_card_removed(
                    before,
                    lambda: self._hand_card_identity_count('emblem', card['name']),
                )
                after = sum(
                    item['name'] == card['name']
                    for item in self._recognized_emblem_hand_cards()
                )
                if not confirmed:
                    logger.warning(
                        f'Chess emblem equip not confirmed: '
                        f'{card["name"]} -> {target_name} at set {set_index}, '
                        f'hand_count={before}->{after}'
                    )
                    refreshed = next((
                        item for item in self._recognized_emblem_hand_cards()
                        if item['name'] == card['name']
                    ), None)
                    if refreshed is not None:
                        card = refreshed
                    continue
                self._confirm_chess_drag(f'CHESS_EQUIP_SOUL_EMBLEM_{card["name"]}_SET_{set_index}')
                if not self._record_shikigami_soul(
                    target_name,
                    card['name'],
                ):
                    logger.warning(
                        f'Chess emblem disappeared but state update failed: '
                        f'{card["name"]} -> {target_name}'
                    )
                    break
                if card['name'] == '荒川纹章':
                    self._detect_pending_arakawa_goldfish()
                equipped.append(card['name'])
                succeeded = True
                logger.info(
                    f'Chess emblem equip confirmed: '
                    f'{card["name"]} -> {target_name} at set {set_index}'
                )
                break

            if succeeded:
                continue
            if self._keep_lineup_emblem(card['name']):
                break
            latest = next((
                item for item in self._recognized_emblem_hand_cards()
                if item['name'] == card['name']
            ), None)
            if latest is not None:
                logger.info(
                    f'Sell Chess emblem after all targets failed: '
                    f'{card["name"]}, targets={targets}'
                )
                outcome = self._sell_hand_card_confirmed(dict(latest, type='emblem'))
                if outcome == 'interrupted':
                    break
        return equipped

    def _find_badge_hand_card(self) -> dict | None:
        """返回最左侧已确认种类的纹章，未识别的纹章保留。"""
        cards = self._recognized_emblem_hand_cards()
        return next((card for card in cards if not self._keep_lineup_emblem(card['name'])
                     and not self._sale_target_blocked(dict(card, type='emblem'))), None)

    def _recall_one_system_board_card(
        self,
        preferred_set_index: int | None = None,
    ) -> int | None:
        """满员上卡时只下阵一个系统卡位，成功则返回对应站位。"""
        if not self._is_preparation_mode():
            return None
        if not self._ensure_shop_closed():
            logger.warning(
                'Cannot free Chess lineup slot: shop could not be closed'
            )
            return None

        player_positions = set(
            getattr(self, '_player_deployed_positions', set())
        )
        # 优先回收传统系统位（12/6/11/5），再补充其它被占用但非脚本
        # 登记的位置。系统赠送的卡未必只落在那四个格，若只扫固定候选
        # 位，棋盘满时会出现「场上有非预设卡、场下有预设卡却上不去」。
        positions = list(self.BOARD_RECALL_POSITIONS)
        goldfish_positions = self._goldfish_equip_positions()
        # 已确认上阵的阵容式神所在格不能回收。
        lineup_positions = {
            int(pos)
            for name, pos in getattr(self, '_board_actual_positions', {}).items()
            if name in getattr(self, '_board_lineup_names', set())
        } | {
            self.shikigami_deploy_positions[name]
            for name in getattr(self, '_board_lineup_names', set())
            if name in self.shikigami_deploy_positions
        }
        snapshot = getattr(self.chess_state, 'board_position_snapshot', None)
        if snapshot and snapshot.get('occupied_positions'):
            for set_index in snapshot['occupied_positions']:
                if set_index in positions:
                    continue
                if set_index in player_positions:
                    # 脚本亲自部署的式神不能当系统卡回收。
                    continue
                if set_index in lineup_positions:
                    # 已上阵的预设式神不能回收。
                    continue
                if set_index in goldfish_positions:
                    # 金鱼召唤物不能回收（由专门的换位逻辑处理）。
                    continue
                positions.append(int(set_index))
            logger.debug(
                'Chess system-card recall positions expanded: '
                f'{positions} (snapshot={snapshot.get("occupied_positions")})'
            )
        if preferred_set_index in positions:
            positions.remove(preferred_set_index)
            positions.insert(0, preferred_set_index)

        hand_target = self._rule_center(
            RuleClick(
                roi_front=self.HAND_AREA,
                roi_back=self.HAND_AREA,
                name='chess_hand_area',
            )
        )
        self.screenshot()
        for set_index in positions:
            if (set_index in player_positions or set_index in lineup_positions
                    or set_index in goldfish_positions):
                continue
            if not self._board_set_has_shikigami(set_index):
                continue

            source = self._set_position(set_index)
            goldfish_kept_at_target = False
            for attempt in range(1, self.ACTION_ICON_MAX_ATTEMPTS + 1):
                if not self._is_preparation_mode():
                    logger.info('Stop Chess system-card recall: preparation has ended')
                    return None
                if self._hand_capacity_count() >= 10:
                    logger.info('Pause Chess system-card recall: hand is full, no room for recalled card')
                    return None
                drag_source = (
                    source
                    if attempt == 1
                    else (source[0], source[1] - 14)
                )
                if not self._board_action_allowed():
                    return None
                self._drag_chess(
                    p1=drag_source,
                    p2=hand_target,
                    retry=attempt > 1,
                    point_random=(-2, -2, 2, 2),
                    name=(
                        f'CHESS_FREE_SYSTEM_SET_{set_index}'
                        f'_ATTEMPT_{attempt}'
                    ),
                )
                recalled = self._wait_chess_action_state(
                    lambda: (
                        not self._is_preparation_mode()
                        or self._board_set_is_empty(set_index)
                    )
                )
                if not self._is_preparation_mode():
                    logger.info('Stop Chess system-card recall: preparation ended during drag confirmation')
                    return None
                if recalled:
                    self._confirm_chess_drag(f'CHESS_FREE_SYSTEM_SET_{set_index}_ATTEMPT_{attempt}')
                    tracked_names = set(
                        getattr(self, '_board_lineup_names', set())
                    )
                    self._board_lineup_names = {
                        name
                        for name in tracked_names
                        if getattr(
                            self,
                            '_board_actual_positions',
                            {},
                        ).get(
                            name,
                            self.shikigami_deploy_positions.get(name),
                        )
                        != set_index
                    }
                    logger.debug(
                        f'Chess system card recalled for deployment: '
                        f'set={set_index}, attempt={attempt}'
                    )
                    return set_index
                if self._handle_goldfish_after_board_action_failure(
                    set_index,
                    action='recall_for_deploy',
                ):
                    self.screenshot()
                    source_still_occupied = self._board_set_has_shikigami(
                        set_index
                    )
                    if source_still_occupied is False:
                        logger.info(
                            'Chess failed recall source cleared after moving '
                            f'goldfish: set={set_index}'
                        )
                        return set_index
                    if set_index == self._arakawa_goldfish_target_position():
                        goldfish_kept_at_target = True
                        logger.info(
                            'Keep Chess goldfish at assigned position during '
                            f'system recall: set={set_index}'
                        )
                        break
                    logger.info(
                        'Chess failed recall source remains occupied after '
                        'goldfish swap; continue original recall: '
                        f'set={set_index}'
                    )
                    continue
                logger.warning(
                    'Chess system card recall did not clear jade marker: '
                    f'set={set_index}, '
                    f'attempt={attempt}/{self.ACTION_ICON_MAX_ATTEMPTS}, '
                    f'timeout={self.ACTION_ICON_WAIT_TIMEOUT:.0f}s'
                )
            else:
                raise GameStuckError(
                    'Chess: failed to recall occupied system card at '
                    f'set {set_index} after 3 attempts'
                )
            if goldfish_kept_at_target:
                continue
        return None

    def recall_all_board_cards(self) -> bool:
        """按系统自动上阵顺序，快速回收棋盘右侧四个候选位置。"""
        if not self._ensure_shop_closed():
            logger.warning(
                'Abort Chess board recall: shop could not be closed'
            )
            return False
        hand_target = self._rule_center(
            RuleClick(
                roi_front=self.HAND_AREA,
                roi_back=self.HAND_AREA,
                name='chess_hand_area',
            )
        )

        count = self._read_shikigami_count()
        if count is not None and count['current'] == 0:
            logger.debug('Chess board is already empty; skip recall')
            self._board_lineup_names = set()
            self._player_deployed_positions = set()
            self._board_actual_positions = {}
            return True

        tracked_names = set(getattr(self, '_board_lineup_names', set()))
        player_positions = set(
            getattr(self, '_player_deployed_positions', set())
        )
        recall_positions = tuple(
            set_index
            for set_index in self.BOARD_RECALL_POSITIONS
            if set_index not in player_positions
        )
        protected_recall_positions = sorted(
            set(self.BOARD_RECALL_POSITIONS) & player_positions
        )
        if protected_recall_positions:
            logger.debug(
                'Keep Chess system-set positions during recall: '
                f'they were deployed by script, positions='
                f'{protected_recall_positions}'
            )
        logger.debug(
            f'Chess board recall order: {recall_positions}, '
            f'current_count={None if count is None else count["current"]}'
        )
        if not self._is_preparation_mode():
            logger.debug(
                'Stop recalling Chess board cards: '
                'mode is no longer preparation'
            )
            return False

        # 刷新棋盘状态；若商店收起动画吞掉首个手势，由下方勾玉确认
        # 和有界重试处理，不再无条件等待收起动画。
        self.screenshot()

        # 每个已占用候选格均以勾玉图标消失确认；单次最多等待3秒，
        # 超时后上移到模型主体重拖，连续三次失败则直接报错。
        for set_index in recall_positions:
            if not self._board_set_has_shikigami(set_index):
                logger.debug(
                    f'Skip Chess recall set {set_index}: '
                    'jade marker is not detected'
                )
                continue
            source = self._set_position(set_index)
            goldfish_handled = False
            for attempt in range(1, self.ACTION_ICON_MAX_ATTEMPTS + 1):
                if self._hand_capacity_count() >= 10:
                    logger.info('Pause Chess board recall: hand is full, no room for recalled card')
                    return False
                drag_source = (
                    source
                    if attempt == 1
                    else (source[0], source[1] - 14)
                )
                if not self._board_action_allowed():
                    return False
                self._drag_chess(
                    p1=drag_source,
                    p2=hand_target,
                    retry=attempt > 1,
                    point_random=(-3, -3, 3, 3),
                    name=(
                        f'CHESS_RECALL_SET_{set_index}'
                        f'_ATTEMPT_{attempt}'
                    ),
                )
                if self._wait_chess_action_state(
                    lambda: self._board_set_is_empty(set_index)
                ):
                    self._confirm_chess_drag(f'CHESS_RECALL_SET_{set_index}_ATTEMPT_{attempt}')
                    logger.debug(
                        'Chess board recall confirmed by jade marker: '
                        f'set={set_index}, '
                        f'attempt={attempt}/'
                        f'{self.ACTION_ICON_MAX_ATTEMPTS}'
                    )
                    count = self._read_shikigami_count()
                    break
                if self._handle_goldfish_after_board_action_failure(
                    set_index,
                    action='recall_all',
                ):
                    self.screenshot()
                    source_still_occupied = self._board_set_has_shikigami(
                        set_index
                    )
                    if (
                        source_still_occupied is False
                        or set_index
                        == self._arakawa_goldfish_target_position()
                    ):
                        goldfish_handled = True
                        logger.info(
                            'Continue Chess board recall after handling '
                            f'goldfish: set={set_index}, '
                            f'source_occupied={source_still_occupied}'
                        )
                        break
                    logger.info(
                        'Chess board recall source remains occupied after '
                        'goldfish swap; retry original recall: '
                        f'set={set_index}'
                    )
                    continue
                logger.warning(
                    'Chess board recall jade marker still visible: '
                    f'set={set_index}, '
                    f'attempt={attempt}/{self.ACTION_ICON_MAX_ATTEMPTS}, '
                    f'timeout={self.ACTION_ICON_WAIT_TIMEOUT:.0f}s'
                )
            else:
                raise GameStuckError(
                    'Chess: board recall failed at '
                    f'set {set_index} after 3 attempts'
                )
            if goldfish_handled:
                count = self._read_shikigami_count()

        self.screenshot()
        count = self._read_shikigami_count()
        # 只清除脚本记录中确实位于本次回收区域的式神。若 5 号位是脚本
        # 上阵的卡，或场上仍有其他站位的式神，则保留对应记录。
        self._board_lineup_names = {
            name
            for name in tracked_names
            if getattr(self, '_board_actual_positions', {}).get(
                name,
                self.shikigami_deploy_positions.get(name),
            )
            not in recall_positions
        }
        self._board_actual_positions = {
            name: set_index
            for name, set_index in getattr(
                self,
                '_board_actual_positions',
                {},
            ).items()
            if set_index not in recall_positions
        }
        special_positions = {
            int(unit['position'])
            for unit in getattr(self, '_board_special_units', {}).values()
            if unit.get('position') is not None
        }
        self._player_deployed_positions = (
            (player_positions - set(recall_positions))
            | special_positions
        )
        if count is not None and count['current'] == 0:
            self._board_lineup_names = set()
            self._board_actual_positions = {}
            self._player_deployed_positions = special_positions
        if count is None:
            logger.debug('Chess board recall completed; count is unavailable')
        else:
            logger.debug(
                'Chess board recall completed at positions '
                f'{self.BOARD_RECALL_POSITIONS}: '
                f'{count["current"]}/{count["total"]}'
            )
        return True
