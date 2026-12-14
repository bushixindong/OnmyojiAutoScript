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
        b.chess_state.placement_round = 22
        b._inspect_board_name = Mock(return_value='ashura')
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



class PlacementChecks(unittest.TestCase):
    def setUp(self):
        b = self.b = Board()
        b.config = None
        b.HAND_DEPLOY_CONFIRM_FRAMES = 1
        b.HAND_DEPLOY_TEMPLATE_THRESHOLD = .75
        b.HAND_DEPLOY_SAFETY_LIMIT = 20
        b.HAKUZOSU_NAME = 'yume_san_byakuzou'
        b.BOARD_RECALL_POSITIONS = (12, 6, 11, 5)
        b.HAND_AREA = (0, 0, 10, 10)
        b._is_shop_open = lambda: False
        b._ensure_shop_closed = lambda: True
        b._read_level = lambda: 6
        b._hand_capacity_count = lambda: len(b.cards)
        b._detect_pending_arakawa_goldfish = Mock()
        b._arakawa_goldfish_current_position = None
        b._goldfish_equip_positions = lambda: set()
        b._board_lineup_names.clear()
        b._board_actual_positions.clear()
        b._player_deployed_positions.clear()
        b.shikigami_deploy_positions.update(
            umibouzu=3, shouzu=4, kujira=8, kingyohime=10, arakawa_no_nushi=11)
        b.get_lineup_strategy = lambda: dict(key='huangchuan', shikigami={
            name: dict(position=pos) for name, pos in b.shikigami_deploy_positions.items()})
        self.grid = {}
        b._board_frame_scan = lambda: [dict(occupied=i in self.grid, star=1) for i in range(1, 13)]
        b._inspect_board_name = Mock(side_effect=self.grid.get)
        b._set_position = lambda pos: (pos, 0)
        b._rule_center = lambda rule: (0, 0)
        b._confirm_chess_drag = Mock()
        b._wait_chess_action_state = lambda fn: fn()
        self.recalled = []
        def drag(p1, p2, **kwargs):
            src, dst = p1[0], p2[0]
            unit = self.grid.pop(src)
            if not dst:
                self.recalled.append(unit)
                self.hand(unit)
                return
            if dst in self.grid:
                self.grid[src] = self.grid[dst]
            self.grid[dst] = unit
        b._drag_chess = Mock(side_effect=drag)
        def deploy(name, point):
            pos = b.shikigami_deploy_positions[name]
            self.assertNotIn(pos, self.grid)
            self.grid[pos] = name
            b.cards.remove(next(c for c in b.cards if c['name'] == name and c['position'] == point))
            return True
        b.deploy_shikigami_hand_card = Mock(side_effect=deploy)

    def hand(self, *names):
        for n in names:
            self.b.cards.append(dict(name=n, position=(100 * len(self.b.cards), 0), score=.99, star=1))

    def test_correct_occupant_is_registered_once(self):
        b = self.b
        self.grid[1] = 'zashiki_Warashi'
        self.hand('zashiki_Warashi')
        b.deploy_shikigami_from_hand()
        b.deploy_shikigami_from_hand()
        self.assertEqual(b._board_actual_positions, {'zashiki_Warashi': 1})
        b._inspect_board_name.assert_called_once_with(1)
        b.deploy_shikigami_hand_card.assert_not_called()

    def test_full_board_replace_two_units_with_nine_cards(self):
        b = self.b
        self.grid.update({2:'kaoru', 4:'shouzu', 8:'kujira', 9:'kappa', 12:'ashura', 6:'hakurou'})
        for pos in (2, 4, 8, 9):
            b._confirm_lineup_position(self.grid[pos], pos)
        self.hand('umibouzu', 'zashiki_Warashi', *['kappa']*7)
        self.assertEqual(set(b.deploy_shikigami_from_hand()), {'umibouzu', 'zashiki_Warashi'})
        self.assertEqual(self.recalled, ['ashura', 'hakurou'])
        self.assertEqual((self.grid[1], self.grid[3]), ('zashiki_Warashi', 'umibouzu'))
        self.assertEqual(b._inspect_board_name.call_count, 2)

    def test_only_recall_blocking_unit(self):
        self.grid.update({1:'hakurou', 12:'ashura'})
        self.hand('zashiki_Warashi')
        self.b.deploy_shikigami_from_hand()
        self.assertEqual(self.recalled, ['hakurou'])
        self.assertEqual(self.grid[1], 'zashiki_Warashi')

    def test_wrong_unit_moves_home(self):
        self.grid[1] = 'umibouzu'
        self.hand('zashiki_Warashi')
        self.b.deploy_shikigami_from_hand()
        self.assertEqual(self.grid, {1:'zashiki_Warashi', 3:'umibouzu'})
        self.assertEqual(self.b._board_actual_positions, {'umibouzu':3, 'zashiki_Warashi':1})

    def test_crossed_presets_swap_without_recall(self):
        self.grid.update({1:'umibouzu', 3:'zashiki_Warashi'})
        self.hand('zashiki_Warashi')
        self.b.deploy_shikigami_from_hand()
        self.assertEqual(self.grid, {1:'zashiki_Warashi', 3:'umibouzu'})
        self.assertFalse(self.recalled)
        self.b.deploy_shikigami_hand_card.assert_not_called()

    def test_unknown_occupant_never_displaced(self):
        b = self.b
        self.grid[1] = None
        self.hand('zashiki_Warashi', 'umibouzu')
        b.deploy_shikigami_from_hand()
        b.deploy_shikigami_from_hand()
        b._inspect_board_name.assert_called_once_with(1)
        self.assertEqual(self.grid, {1:None, 3:'umibouzu'})
        self.assertNotIn('zashiki_Warashi', b._board_lineup_names)

    def test_short_time_only_uses_empty_target(self):
        b = self.b
        self.grid[1] = 'ashura'
        self.hand('zashiki_Warashi', 'umibouzu')
        b._read_remaining_time = lambda: 4
        b.deploy_shikigami_from_hand()
        b._inspect_board_name.assert_not_called()
        self.assertEqual(self.grid, {1:'ashura', 3:'umibouzu'})

    def test_early_round_and_final_seconds(self):
        b = self.b
        self.grid[1] = 'ashura'
        self.hand('zashiki_Warashi')
        b._read_round_number = lambda: 3
        b.deploy_shikigami_from_hand()
        self.assertFalse(self.recalled)
        b._read_round_number = lambda: 4
        b._read_remaining_time = lambda: 2
        b.deploy_shikigami_from_hand()
        b._drag_chess.assert_not_called()

    def test_new_purchase_is_deployed_before_refresh(self):
        self.hand('umibouzu')
        self.b.purchase_lineup_cards_once = lambda: ['umibouzu']
        self.assertTrue(self.b._purchase_for_preparation())
        self.assertEqual(self.grid, {3:'umibouzu'})
        self.b._inspect_board_name.assert_not_called()

    def test_full_hand_direct_deploy_before_cleanup(self):
        b = self.b
        self.hand('umibouzu', *['ashura']*9)
        b._relieve_hand_pressure = Mock()
        self.assertEqual(b.deploy_shikigami_from_hand(), ['umibouzu'])
        b._relieve_hand_pressure.assert_not_called()

    def test_only_one_free_slot_needed(self):
        b = self.b
        self.grid[1] = 'hakurou'
        self.hand('zashiki_Warashi', *['ashura']*9)
        for c in b.cards:
            c['type'] = 'shikigami'
        def sell(card, **kwargs):
            self.assertEqual(card['name'], 'ashura')
            b.cards.remove(card)
            return 'success'
        b._sell_hand_card_confirmed = Mock(side_effect=sell)
        b._relieve_hand_pressure = Mock()
        b.deploy_shikigami_from_hand()
        self.assertEqual(self.grid[1], 'zashiki_Warashi')
        self.assertEqual(len(b.cards), 9)
        b._sell_hand_card_confirmed.assert_called_once()
        b._relieve_hand_pressure.assert_not_called()

    def test_time_spent_inspecting_prevents_late_recall(self):
        b = self.b
        self.grid[1] = 'ashura'
        self.hand('zashiki_Warashi')
        def inspect(pos):
            b._read_remaining_time = lambda: 3
            return 'ashura'
        b._inspect_board_name = inspect
        b.deploy_shikigami_from_hand()
        b._drag_chess.assert_not_called()

    def test_unknown_is_rechecked_next_round(self):
        b = self.b
        self.grid[1] = None
        self.hand('zashiki_Warashi')
        b.deploy_shikigami_from_hand()
        b._read_round_number = lambda: 23
        self.grid[1] = 'zashiki_Warashi'
        b.deploy_shikigami_from_hand()
        self.assertIn('zashiki_Warashi', b._board_lineup_names)
        b.deploy_shikigami_hand_card.assert_not_called()

    def test_free_slot_first_when_hand_full(self):
        b = self.b
        self.grid.update({1:'ashura', 9:'kappa'})
        b._confirm_lineup_position('kappa', 9)
        self.hand('zashiki_Warashi', 'kaoru', *['kappa']*8)
        b._make_recall_space = Mock(return_value=False)
        self.assertEqual(b.deploy_shikigami_from_hand(), ['kaoru', 'zashiki_Warashi'])
        b._make_recall_space.assert_not_called()

    def test_discovered_goldfish_does_not_cost_a_unit(self):
        b = self.b
        self.grid.update({12:'fish', 6:'ashura', 2:'kaoru', 4:'shouzu', 8:'kujira', 9:'kappa'})
        for pos in (2, 4, 8, 9):
            b._confirm_lineup_position(self.grid[pos], pos)
        def inspect(pos):
            if pos == 12:
                b._arakawa_goldfish_current_position = pos
                return None
            return self.grid[pos]
        b._inspect_board_name = inspect
        self.hand('zashiki_Warashi')
        b.deploy_shikigami_from_hand()
        self.assertEqual(self.grid[1], 'zashiki_Warashi')
        self.assertFalse(self.recalled)

    def test_no_routine_inspection_of_confirmed_positions(self):
        b = self.b
        self.grid[1] = 'zashiki_Warashi'
        b._confirm_lineup_position('zashiki_Warashi', 1)
        self.hand('zashiki_Warashi')
        b._prepare_before_shop()
        b._inspect_board_name.assert_not_called()
        b._detect_pending_arakawa_goldfish.assert_not_called()
