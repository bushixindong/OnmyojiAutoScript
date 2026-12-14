"""Offline checks for low-health shop decisions and OCR retries."""
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from tasks.Chess.runtime.cache import economy_action_allowed
from tasks.Chess.runtime.economy import ChessEconomyMixin
from tasks.Chess.runtime.state import ChessGameState
from tasks.Chess.runtime.state_loop import ChessStateLoopMixin


class RushChecks(unittest.TestCase):
    def setUp(self):
        b = self.b = ChessEconomyMixin()
        b.config = None
        b.chess_state = ChessGameState(current_health=9, health_read_round=25)
        b._economy_guard_round = 25
        b._read_round_number = lambda: 25
        b._read_chess_mode = lambda: '备'
        b._read_remaining_time = lambda: 7
        b.appear = lambda rule: False
        b.I_SELECT_GRIGRI = b.I_EXPERIENCE = object()
        b._read_level = lambda: 7
        b._lineup_final_level = lambda: 8
        b._read_shop_gold = lambda: 68
        b._economy_sequence_level = None
        b._economy_pending = True
        b._board_lineup_names = set('abcdefg')
        b._hand_capacity_count = lambda: 8
        b._ensure_shop_open = b._ensure_shop_closed = lambda: True
        b._click_shop_refresh_and_confirm_slots = Mock(return_value='success')
        b.purchase_lineup_cards_once = Mock(return_value=[])
        b.EXPERIENCE_COST = 4
        b.SHOP_REFRESH_COST = 2
        b.HAND_DEPLOY_TEMPLATE_THRESHOLD = .75
        b.shikigami_deploy_positions = dict.fromkeys('abcdefgh')
        b._frame_card_scan = lambda kind: [dict(name='h', score=.98)]

    def test_screenshot_case(self):
        b = self.b
        self.assertTrue(economy_action_allowed(b))
        self.assertEqual(b._economy_reserve_for_level(7), 0)
        self.assertEqual(b._run_economy_atomic_batch(), 'pending')
        b._click_shop_refresh_and_confirm_slots.assert_called_once()
        b.purchase_lineup_cards_once.assert_called_once()

    def test_thresholds(self):
        b = self.b
        for hp, seconds in [(None, 12), (60, 12), (30, 12), (29, 7), (20, 7),
                            (19, 5), (10, 5), (9, 4), (1, 4)]:
            with self.subTest(hp=hp):
                b.chess_state.current_health = hp
                b._read_remaining_time = lambda: seconds
                self.assertTrue(economy_action_allowed(b))
                b._read_remaining_time = lambda: seconds - 1
                self.assertFalse(economy_action_allowed(b))

    def test_disabled_rush_honors_existing_emergency(self):
        b = self.b
        b.config = SimpleNamespace(chess=SimpleNamespace(
            chess_config=SimpleNamespace(low_health_rush_health=0, economy_emergency_health=20)))
        b.chess_state.current_health = 21
        self.assertEqual(b._economy_min_seconds(), 12)
        self.assertEqual(b._economy_reserve_for_level(7), 40)
        b.chess_state.current_health = 9
        self.assertEqual(b._economy_min_seconds(), 4)

    def test_finish_in_flight_only(self):
        b = self.b
        b._read_remaining_time = lambda: 3
        self.assertFalse(economy_action_allowed(b))
        b._finishing_rush_refresh = True
        self.assertTrue(economy_action_allowed(b))
        b._read_remaining_time = lambda: 2
        self.assertFalse(economy_action_allowed(b))
        b._read_chess_mode = lambda: '战'
        self.assertFalse(b._battle_refresh_time_allowed())

    def test_cleanup_and_resume(self):
        b = self.b
        b._hand_capacity_count = Mock(side_effect=[9, 8, 8, 8])
        b._ensure_shop_closed = lambda **kw: True
        b.deploy_shikigami_from_hand = Mock()
        b.screenshot = Mock()
        self.assertEqual(b._run_economy_atomic_batch(), 'pending')
        b._click_shop_refresh_and_confirm_slots.assert_not_called()
        self.assertEqual(b._run_economy_atomic_batch(), 'pending')
        b._click_shop_refresh_and_confirm_slots.assert_called_once()

    def test_no_blind_refresh_when_still_full(self):
        b = self.b
        b._hand_capacity_count = lambda: 10
        b._ensure_shop_closed = lambda **kw: True
        b.deploy_shikigami_from_hand = b._relieve_hand_pressure = b.screenshot = Mock()
        self.assertEqual(b._run_economy_atomic_batch(), 'complete')
        b._click_shop_refresh_and_confirm_slots.assert_not_called()

    def test_upgrade_budget_and_progress(self):
        b = self.b
        b._click_economy_button_and_confirm_gold = Mock(return_value='success')
        b._read_seven_level_gap = Mock(return_value=16)
        b._try_rush_upgrade(25)
        b._click_economy_button_and_confirm_gold.assert_not_called()
        b._read_remaining_time = lambda: 15
        b._try_rush_upgrade(25)
        b._click_economy_button_and_confirm_gold.assert_called_once()
        b._try_rush_upgrade(25)
        b._click_economy_button_and_confirm_gold.assert_called_once()

    def test_upgrade_only_with_ready_card(self):
        b = self.b
        b._read_remaining_time = lambda: 16
        b._frame_card_scan = lambda kind: []
        b._click_economy_button_and_confirm_gold = Mock(return_value='success')
        b._try_rush_upgrade(25)
        b._click_economy_button_and_confirm_gold.assert_not_called()
        b._frame_card_scan = lambda kind: [dict(name='h', score=.98)]
        b._read_seven_level_gap = Mock(side_effect=[16, 12, 8, 4])
        b._read_level = Mock(side_effect=[7, 7, 7, 7, 8])
        b.deploy_shikigami_from_hand = Mock()
        b._try_rush_upgrade(25)
        self.assertEqual(b._click_economy_button_and_confirm_gold.call_count, 4)
        b.deploy_shikigami_from_hand.assert_called_once()

    def test_experience_progress_requires_full_fraction(self):
        b = self.b
        b._normalize_ocr_text = str
        for raw, expected in [('32/48', 16), ('44／48', 4), ('48/48', None),
                              ('32', None), ('32/46', None), ('', None)]:
            b._ocr_rule = Mock(return_value=raw)
            self.assertEqual(b._read_seven_level_gap(), expected)

    def test_no_second_click_on_unconfirmed_upgrade(self):
        b = self.b
        b._read_remaining_time = lambda: 15
        b.appear = lambda rule: rule is b.I_EXPERIENCE
        b.I_SELECT_GRIGRI = object()
        b._clear_economy_click_history = Mock()
        b.click = Mock()
        b.ACTION_ICON_WAIT_TIMEOUT = 0
        b.ECONOMY_CONFIRM_RETRIES = 2
        result = b._click_economy_button_and_confirm_gold(
            b.I_EXPERIENCE, 4, 'rush', allow_hidden=False, rush_upgrade=True)
        self.assertEqual(result, 'no_progress')
        b.click.assert_called_once()

    def test_health_retry_new_frame_only(self):
        b = self.b
        state = b.chess_state
        state.player_name = 'player'
        state.first_hyakki_round = 5
        state.health_read_round = 24
        state.current_health = 41
        b._shop_assumed_open = False
        b._shop_refresh_marker_visible = lambda: False
        b._record_observation = Mock()
        b.device = SimpleNamespace(image=SimpleNamespace(shape=(720,1280,3)), image_frame_id=1)
        b.O_NAME_RANGE = SimpleNamespace(roi=(1060,41,166,623), detect_and_ocr=lambda img:[
            SimpleNamespace(ocr_text='player', box=[(0,20),(150,45)])])
        b._normalize_ocr_text = str
        b._ocr_rule = Mock(side_effect=['', '0', '9'])
        for frame, expected in [(1,41), (1,41), (2,41), (3,9), (4,9)]:
            b.device.image_frame_id = frame
            self.assertEqual(ChessStateLoopMixin._read_current_health(b), expected)
        self.assertEqual(b._ocr_rule.call_count, 3)
        self.assertEqual(state.health_read_round, 25)
