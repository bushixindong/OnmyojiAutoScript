"""手牌拥堵时先腾出换阵空间，所有拖动仍由原有确认流程执行。"""
import time
from collections import Counter

from module.atom.click import RuleClick
from module.atom.ocr import RuleOcr
from module.logger import logger
from tasks.Chess.strategy.shikigami_catalog import SHIKIGAMI_BY_CHINESE_NAME


class ChessRecoveryMixin:
    def _inspect_board_name(self, position):
        """只接受已打开的详情面板中唯一的完整式神名。"""
        if not self._is_preparation_mode() or not self._board_action_allowed():
            return None
        x, y = self._set_position(position)
        area = (x - 8, y - 8, 16, 16)
        click = RuleClick(roi_front=area, roi_back=area, name=f'chess_identity_{position}')
        try:
            with self._allow_chess_details():
                self.device.click_record_remove(click)
                self.click(click)
                for _ in range(3):
                    self.screenshot()
                    if not self.appear(self.I_SHIKIGAMI_SPECIFICS):
                        continue
                    if self.appear(self.I_CHECK_GOLDFISH):
                        self._record_arakawa_goldfish_position(position, identified=True)
                        return None
                    # 只读右侧详情标题，排除技能说明及左侧羁绊栏。
                    header = (994, 90, 212, 51)
                    rule = RuleOcr(roi=header, area=header, mode='Full', method='Default',
                                   keyword='', name='chess_board_name')
                    names = {''.join(str(row.ocr_text).split())
                             for row in rule.detect_and_ocr(self.device.image) if row.score >= .9}
                    matches = names.intersection(SHIKIGAMI_BY_CHINESE_NAME)
                    if len(matches) == 1:
                        return SHIKIGAMI_BY_CHINESE_NAME[matches.pop()].romaji
                    return None
        finally:
            self.close_shikigami_specifics_if_open()

    def _placement_time(self, minimum=3):
        """开详情和下阵都要给后续上阵留时间。"""
        if (not self._is_preparation_mode()
                or self._read_round_number() != self.chess_state.placement_round):
            return False
        remaining = self._read_remaining_time()
        cache = getattr(self, '_detail_frame_cache', None)
        age = max(0, time.monotonic() - cache[2]) if cache else 0
        return remaining is not None and remaining - age > minimum - 1

    def _confirm_lineup_position(self, name, pos):
        if self.shikigami_deploy_positions.get(name) != pos:
            return False
        self._board_lineup_names.add(name)
        self._record_actual_lineup_position(name, pos)
        self._player_deployed_positions.add(pos)
        self.chess_state.board_missing_once.discard(name)
        self.chess_state.inspected_positions[pos] = name
        logger.info(f'Chess confirmed preset: {name} at {pos}')
        return True

    def _occupant_for_placement(self, pos):
        """只查本次上阵涉及的格子。未知结果也缓存到本回合结束。"""
        known = self._shikigami_name_at_set(pos)
        if known and self.shikigami_deploy_positions.get(known) == pos:
            return known
        checked = self.chess_state.inspected_positions
        if pos not in checked:
            if not self._placement_time(5) or not self._board_set_has_shikigami(pos):
                return None
            name = self._inspect_board_name(pos)
            if not self._placement_time():
                return None
            checked[pos] = name
            if name:
                self._confirm_lineup_position(name, pos)
            logger.info(f'Chess placement inspect: set={pos}, name={name}')
        return checked[pos]

    def _restore_misplaced(self, name, pos):
        """已知错位者移到自己的预设格。交换后需再次确认身份。"""
        target = self.shikigami_deploy_positions[name]
        if (target == pos or target in self._goldfish_equip_positions()
                or not self._placement_time(5)):
            return False
        occupied = self._board_set_has_shikigami(target)
        if occupied is None:
            return False
        if occupied:
            other = self._occupant_for_placement(target)
            if not other or other == name or not self._placement_time(6):
                return False
        if not self._board_set_has_shikigami(pos) or not self._board_action_allowed():
            return False
        action = f'CHESS_RESTORE_{name}_{pos}_TO_{target}'
        self._drag_chess(p1=self._set_position(pos), p2=self._set_position(target),
                         point_random=(-2, -2, 2, 2), name=action)
        checked = self.chess_state.inspected_positions
        checked[pos] = checked[target] = None
        if occupied:
            self.screenshot()
            if not self._placement_time(4) or self._inspect_board_name(target) != name:
                return False
        elif not self._wait_chess_action_state(lambda: self._is_preparation_mode()
                and self._board_set_is_empty(pos) and self._board_set_has_shikigami(target)):
            return False
        if not self._placement_time():
            return False
        self._confirm_chess_drag(action)
        self._player_deployed_positions.discard(pos)
        self._confirm_lineup_position(name, target)
        checked.pop(pos, None)
        if occupied:
            self._occupant_for_placement(pos)
        return True

    def _surplus_lineup_card(self):
        cards = [card for card in self._frame_card_scan('card')
                 if card['type'] == 'shikigami'
                 and card['name'] in self.shikigami_deploy_positions
                 and card.get('star') in (1, 2, 3)]
        copies = Counter(card['name'] for card in cards)
        slots = self._board_frame_scan() if self._is_preparation_mode() else []
        maxed = {name for name, pos in self._board_actual_positions.items()
                 if name in self._board_lineup_names and name not in self.chess_state.board_missing_once
                 and 1 <= pos <= len(slots)
                 and slots[pos - 1]['star'] == 3}
        maxed.update(card['name'] for card in cards if card['star'] == 3)
        candidates = [card for card in cards
                      if (copies[card['name']] > 1 or
                          (card['name'] in maxed and card['star'] < 3))
                      and not self._sale_target_blocked(card)]
        return min(candidates, default=None, key=lambda card: (
            card['name'] not in maxed, card['star'], -card['position'][0]))

    def _make_recall_space(self):
        """先用一张确定的过渡卡腾位，不为一次下阵遍历装备与发现卡。"""
        while self._placement_time(5):
            count = self._hand_capacity_count()
            if count < 10:
                return True
            card = next((c for c in self._frame_card_scan('card')
                         if c.get('type') == 'shikigami' and c.get('name')
                         and c['name'] not in self.shikigami_deploy_positions
                         and not self._sale_target_blocked(c)), None)
            if card is None:
                self._relieve_hand_pressure()
                return self._placement_time(5) and self._hand_capacity_count() < 10
            if self._sell_hand_card_confirmed(card, allowed_modes=('备',), require_full=True) != 'success':
                return False
            self.screenshot()
            if self._hand_capacity_count() >= count:
                return False
        return False

    def _relieve_hand_pressure(self):
        """关店后执行。9 张起先尝试消耗，再清理额外卡。"""
        count = self._hand_capacity_count()
        if count < 9 or not self._is_preparation_mode() or not self._board_action_allowed():
            return
        round_no = self._read_round_number()
        if round_no is None:
            return
        self.equip_souls_from_hand(set(self._board_lineup_names))
        if (not self._is_preparation_mode() or self._read_round_number() != round_no
                or self._hand_capacity_count() <= 8 or not self._board_action_allowed()):
            return
        self.cleanup_non_lineup_hand_cards(allowed_modes=('备',), emergency=True)
        # 预留两个空位给回收和随后购买。每卖一张必须重新识别手牌。
        for _ in range(min(count - 8, 5)):
            self.screenshot()
            if (not self._is_preparation_mode() or self._read_round_number() != round_no
                    or not self._board_action_allowed()):
                return
            current = self._hand_capacity_count()
            if current <= 8:
                return
            verified = set(self._board_lineup_names)
            target = next((dict(card, type='soul') for card in self._soul_hand_cards()
                           if not self._is_lineup_preferred_soul(card['name'])
                           and not self._soul_targets(card['name'], card['category'], verified)
                           and not self._sale_target_blocked(card)), None)
            if target is None:
                target = self._surplus_lineup_card()
            if target is None:
                logger.warning(f'Chess hand pressure: {current}/10, no safe sale, try deployment')
                return
            if (not self._is_preparation_mode() or self._read_round_number() != round_no
                    or not self._board_action_allowed()
                    or self._sell_hand_card_confirmed(target, allowed_modes=('备',)) != 'success'):
                return
            logger.info(f'Chess hand relief: {current}/10, sold {target["name"]}')

    def _prepare_before_shop(self):
        """先处理积压的手牌和满员换阵，不让刷店耗尽备战时间。"""
        if not self._ensure_shop_closed() or not self._is_preparation_mode():
            return False
        state = self.chess_state
        # 首帧昵称被遮挡或血量为空时换帧重读，不在同一截图上重复 OCR。
        for _ in range(2):
            if (state.health_attempt_round is None or state.health_attempt_round != self._read_round_number()
                    or not state.health_attempts or state.health_attempts >= 3
                    or state.health_read_round == state.health_attempt_round
                    or (self._read_remaining_time() or 0) < 6):
                break
            self.screenshot()
            if not self._is_preparation_mode() or not self._ensure_shop_closed():
                return False
        if any(card['name'] in self.shikigami_deploy_positions
               and card['name'] not in self._board_lineup_names
               for card in self._frame_card_scan('card')):
            self.deploy_shikigami_from_hand(final_pass=False)
        if self._is_preparation_mode() and self._hand_capacity_count() >= 9:
            self._relieve_hand_pressure()
        return self._is_preparation_mode()
