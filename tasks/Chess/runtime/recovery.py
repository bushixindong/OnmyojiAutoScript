"""手牌拥堵时先腾出换阵空间，所有拖动仍由原有确认流程执行。"""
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
                    header = (916, 48, 355, 193)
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

    def _audit_board_positions(self):
        """每回合轮查至多两格。只有确认身份且目标为空时才自动归位。"""
        state = self.chess_state
        round_no = self._read_round_number()
        if round_no is None or state.board_audit_round == round_no:
            return
        snapshot = self._read_board_position_count()
        if not snapshot or not snapshot['occupied_positions']:
            return
        state.board_audit_round = round_no
        positions = snapshot['occupied_positions']
        start = state.board_audit_cursor % len(positions)
        for pos in (positions[start:] + positions[:start])[:2]:
            remaining = self._read_remaining_time()
            if remaining is None or remaining < 9 or self._read_round_number() != round_no:
                return
            state.board_audit_cursor += 1
            name = self._inspect_board_name(pos)
            if not self._is_preparation_mode() or self._read_round_number() != round_no:
                return
            if not name:
                continue
            previous = self._shikigami_name_at_set(pos)
            if previous and previous != name:
                state.board_missing_once.discard(previous)
                self._board_lineup_names.discard(previous)
                self._board_actual_positions.pop(previous, None)
                self._player_deployed_positions.discard(pos)
            target = self.shikigami_deploy_positions.get(name)
            if not target:
                continue
            old = self._board_actual_positions.get(name)
            if old and old != pos:
                self._player_deployed_positions.discard(old)
            self._board_lineup_names.add(name)
            self._record_actual_lineup_position(name, pos)
            self._player_deployed_positions.add(pos)
            state.board_missing_once.discard(name)
            if (target == pos or target in self._goldfish_equip_positions()
                    or target in self._player_deployed_positions
                    or not self._board_set_is_empty(target)
                    or not self._board_action_allowed()):
                continue
            action = f'CHESS_RESTORE_{name}_{pos}_TO_{target}'
            self._drag_chess(p1=self._set_position(pos), p2=self._set_position(target),
                             point_random=(-2, -2, 2, 2), name=action)
            if self._wait_chess_action_state(lambda: self._is_preparation_mode()
                    and self._board_set_is_empty(pos) and self._board_set_has_shikigami(target)):
                self._confirm_chess_drag(action)
                self._record_actual_lineup_position(name, target)
                self._player_deployed_positions.discard(pos)
                self._player_deployed_positions.add(target)
                logger.info(f'Chess restore {name}: {pos} -> {target}')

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
        count = self._hand_capacity_count()
        if count < 10:
            self._audit_board_positions()
        if not self._is_preparation_mode():
            return False
        if count >= 8 or any(
            card['name'] in self.shikigami_deploy_positions
            and card['name'] not in self._board_lineup_names
            for card in self._frame_card_scan('card')
        ):
            if not self._handle_preparation():
                return False
        return self._is_preparation_mode()
