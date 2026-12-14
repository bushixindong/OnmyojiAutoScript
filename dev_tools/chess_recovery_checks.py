"""Offline Chess recovery checks. Run from the repository root with unittest."""
import unittest
from unittest.mock import Mock

from tasks.Chess.runtime.economy import ChessEconomyMixin
from tasks.Chess.runtime.hand_operations import ChessHandOperationsMixin
from tasks.Chess.runtime.recovery import ChessRecoveryMixin
from tasks.Chess.runtime.round_state import ChessRoundStateMixin
from tasks.Chess.runtime.state import ChessGameState


class Board(ChessRecoveryMixin, ChessHandOperationsMixin, ChessRoundStateMixin, ChessEconomyMixin):
    def __init__(self):
        self.chess_state = ChessGameState()
        self._board_lineup_names = {'zashiki_Warashi'}
        self._board_actual_positions = {'zashiki_Warashi': 1}
        self.shikigami_deploy_positions = {'zashiki_Warashi': 1, 'kaoru': 2, 'kappa': 9}
        self._player_deployed_positions = {1}
        self._arakawa_goldfish_current_position = 7
        self._board_action_allowed = self._is_preparation_mode = lambda: True
        self._read_round_number = lambda: 22
        self._read_remaining_time = lambda: 18
        self.screenshot = Mock()
        self._sale_target_blocked = lambda card: False
        self.slots = [dict(occupied=i in (1, 3, 4, 5, 6, 7, 8, 10, 12), star=1)
                      for i in range(1, 13)]
        self._board_frame_scan = lambda: self.slots
        self.cards = []
        self._frame_card_scan = lambda kind: self.cards
        self._goldfish_equip_positions = lambda: {7}


class RecoveryChecks(unittest.TestCase):
    def setUp(self):
        self.b = Board()

    def test_overflow_then_full_board_recall(self):
        b = self.b
        souls = [dict(name=n, category='functional') for n in
                 ('wangliangzhixia', 'mumei', 'jingji', 'zhaocaimao')]
        b._soul_hand_cards = lambda: souls
        b._hand_capacity_count = lambda: 7 + len(souls)
        b._is_lineup_preferred_soul = lambda name: name == 'wangliangzhixia'
        b._soul_targets = lambda *args: []
        b.equip_souls_from_hand = b.cleanup_non_lineup_hand_cards = Mock()
        def sell(card, **kwargs):
            souls.remove(next(s for s in souls if s['name'] == card['name']))
            return 'success'
        b._sell_hand_card_confirmed = sell
        b._relieve_hand_pressure()
        self.assertEqual(b._hand_capacity_count(), 8)
        self.assertEqual(souls[0]['name'], 'wangliangzhixia')
        b.chess_state.board_position_snapshot = b._read_board_position_count()
        self.assertEqual(b.chess_state.board_position_snapshot['current'], 8)
        b.BOARD_RECALL_POSITIONS = (1, 7, 12)
        b.HAND_AREA = (0, 0, 10, 10)
        b.ACTION_ICON_MAX_ATTEMPTS = 1
        b._ensure_shop_closed = lambda: True
        b._set_position = lambda pos: (pos, 0)
        b._rule_center = lambda rule: (0, 0)
        b._drag_chess = Mock()
        b._confirm_chess_drag = Mock()
        b._wait_chess_action_state = lambda fn: True
        self.assertEqual(b._recall_one_system_board_card(2), 12)
        self.assertEqual(b._drag_chess.call_args.kwargs['p1'], (12, 0))

    def test_protect_unique_and_higher_star(self):
        b = self.b
        b.cards = [dict(type='shikigami', name='kappa', star=2, position=(100, 0))]
        self.assertIsNone(b._surplus_lineup_card())
        b.cards.append(dict(type='shikigami', name='kappa', star=1, position=(20, 0)))
        self.assertEqual(b._surplus_lineup_card()['star'], 1)

    def test_reselect_after_recalling_untracked_zashiki(self):
        b = self.b
        b.config = None
        b.HAND_DEPLOY_CONFIRM_FRAMES = 1
        b.HAND_DEPLOY_TEMPLATE_THRESHOLD = .75
        b.HAKUZOSU_NAME = 'yume_san_byakuzou'
        b._is_shop_open = lambda: False
        b._ensure_shop_closed = lambda: True
        b._read_level = lambda: 8
        b._hand_capacity_count = lambda: len(b.cards)
        b._detect_pending_arakawa_goldfish = Mock()
        b._shikigami_display_name = str
        b.shikigami_deploy_positions.update(
            umibouzu=3, shouzu=4, kujira=8, kingyohime=10, arakawa_no_nushi=11)
        b._board_actual_positions = {n: p for n, p in b.shikigami_deploy_positions.items()
                                     if p not in (1, 2)}
        b._board_lineup_names = set(b._board_actual_positions)
        b._player_deployed_positions = set(b._board_actual_positions.values())
        b.get_lineup_strategy = lambda: dict(key='huangchuan', shikigami={
            name: dict(position=pos) for name, pos in b.shikigami_deploy_positions.items()})
        for i, slot in enumerate(b.slots, 1):
            slot['occupied'] = i in b._player_deployed_positions or i in (1, 7, 12)
        b.cards = [dict(name='kaoru', star=2, score=.99, position=(100, 0))]
        def recall(preferred_set_index):
            b.slots[0]['occupied'] = False
            b.cards.append(dict(name='zashiki_Warashi', star=1, score=.99, position=(200, 0)))
            return 1
        b._recall_one_system_board_card = recall
        b.deploy_shikigami_hand_card = Mock(return_value=True)
        b.HAND_DEPLOY_SAFETY_LIMIT = 1
        self.assertEqual(b.deploy_shikigami_from_hand(), ['zashiki_Warashi'])
        b.deploy_shikigami_hand_card.assert_called_once_with('zashiki_Warashi', (200, 0))

    def test_pressure_stops_after_failed_sale(self):
        b = self.b
        b._hand_capacity_count = lambda: 11
        b.equip_souls_from_hand = b.cleanup_non_lineup_hand_cards = Mock()
        b._soul_hand_cards = lambda: [dict(name='mumei', category='functional')]
        b._is_lineup_preferred_soul = lambda name: False
        b._soul_targets = lambda *args: []
        b._sell_hand_card_confirmed = Mock(return_value='blocked')
        b._relieve_hand_pressure()
        b._sell_hand_card_confirmed.assert_called_once()

    def test_missing_once_then_reappears(self):
        b = self.b
        b.slots[0]['occupied'] = False
        self.assertEqual(b._reconcile_preparation_lineup(b.slots), [])
        b.slots[0]['occupied'] = True
        b._reconcile_preparation_lineup(b.slots)
        self.assertFalse(b.chess_state.board_missing_once)
        self.assertIn(1, b._player_deployed_positions)

    def test_stop_on_phase_change(self):
        b = self.b
        b._hand_capacity_count = lambda: 11
        b.equip_souls_from_hand = Mock()
        b.cleanup_non_lineup_hand_cards = Mock()
        b._is_preparation_mode = Mock(side_effect=[True, False])
        b._sell_hand_card_confirmed = Mock()
        b._relieve_hand_pressure()
        b.cleanup_non_lineup_hand_cards.assert_not_called()
        b._sell_hand_card_confirmed.assert_not_called()

    def test_audit_skips_occupied_target(self):
        b = self.b
        b._inspect_board_name = lambda pos: 'kaoru' if pos == 3 else None
        b.slots[1]['occupied'] = True
        b.chess_state.board_audit_cursor = 2
        b._drag_chess = Mock()
        b._audit_board_positions()
        b._drag_chess.assert_not_called()
        self.assertEqual(b._board_actual_positions['kaoru'], 3)

    def test_no_refresh_when_congested(self):
        b = self.b
        b._economy_pending = True
        b._is_purchase_allowed = lambda: True
        b._read_level = lambda: 8
        b._read_shop_gold = lambda: 138
        b._next_economy_operation = lambda level: 'refresh'
        b._hand_capacity_count = lambda: 9
        b._finish_economy_cycle = Mock()
        b._click_shop_refresh_and_confirm_slots = Mock()
        self.assertEqual(b._run_economy_atomic_batch(), 'complete')
        b._click_shop_refresh_and_confirm_slots.assert_not_called()

    def test_restore_only_confirmed_unit(self):
        b = self.b
        b._inspect_board_name = lambda pos: 'kaoru' if pos == 3 else None
        b._drag_chess = Mock()
        b._confirm_chess_drag = Mock()
        b._wait_chess_action_state = lambda fn: True
        b._set_position = lambda pos: (pos, 0)
        b._audit_board_positions()
        b._audit_board_positions()
        b._drag_chess.assert_called_once()
        self.assertEqual(b._board_actual_positions['kaoru'], 2)
        self.assertEqual(b._player_deployed_positions, {1, 2})
