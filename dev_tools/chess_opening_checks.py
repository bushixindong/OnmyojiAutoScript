"""Opening shop economy checks with the actual purchase and click guards."""
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from tasks.Chess.runtime.economy import ChessEconomyMixin
from tasks.Chess.runtime.state import ChessGameState


class OpeningChecks(unittest.TestCase):
    def setUp(self):
        b = self.b = ChessEconomyMixin()
        b.config = None
        b.chess_state = ChessGameState(current_health=51, health_read_round=16)
        b.chess_state.begin_round(16)
        self.game = g = SimpleNamespace(gold=77, level=6, mode='备', seconds=19, round=16)
        b._economy_guard_round = 16
        b._read_round_number = lambda: g.round
        b._read_chess_mode = lambda: g.mode
        b._read_remaining_time = lambda: g.seconds
        b._read_level = lambda: g.level
        b._lineup_final_level = lambda: 8
        b._read_shop_gold = lambda: g.gold
        b.shikigami_deploy_positions = {'kappa': 1}
        b._board_frame_scan = lambda: []
        b._ensure_shop_open = lambda: True
        b._shop_slots = lambda: [(i, None) for i in range(1, 6)]
        self.cards = dict.fromkeys(range(1, 6), 'other')
        b._recognize_shop_slot = lambda i, rule: {'name': self.cards[i], 'source': 'test', 'score': 1} if i in self.cards else None
        b._shikigami_display_name = str
        b._is_shikigami_maxed = lambda *args: False
        b._order_shop_purchase_targets = lambda cards: cards
        b.I_EXPERIENCE = object()
        b.I_SELECT_GRIGRI = object()
        b.appear = lambda rule: rule is b.I_EXPERIENCE
        b.EXPERIENCE_COST = 4
        b.ACTION_ICON_WAIT_TIMEOUT = 1
        b._clear_economy_click_history = Mock()
        b.screenshot = Mock()
        b.click = Mock(side_effect=lambda button: setattr(g, 'gold', g.gold - 4))

        b.SHOP_REFRESH_COST = 2
        b._hand_capacity_count = lambda: 2
        b._board_lineup_names = {'kappa'}
        b._economy_sequence_level = None
        b._buy_shop_slot = Mock(side_effect=self.buy)
        b._click_shop_refresh_and_confirm_slots = Mock(side_effect=self.refresh)

    def buy(self, slot_index, **kwargs):
        self.game.gold -= 1
        self.cards.pop(slot_index)
        return True

    def refresh(self, **kwargs):
        self.game.gold -= 2
        self.cards[1] = 'kappa'
        return 'success'

    def spend(self):
        b = self.b
        b._schedule_economy_cycle()
        for _ in range(20):
            if b._run_economy_atomic_batch(battle_mode=self.game.mode == '战') == 'complete':
                return
        self.fail('Economy failed to stop')

    def test_opening_card_then_threshold(self):
        b = self.b
        for initial, expected in [(55, 54), (56, 51), (59, 50), (78, 53)]:
            with self.subTest(initial=initial):
                self.game.gold = initial
                b.chess_state.begin_round(16)
                self.cards[1] = 'kappa'
                self.assertTrue(b._purchase_for_preparation())
                self.assertEqual(self.game.gold, initial - 1)
                self.spend()
                self.assertEqual(self.game.gold, expected)
        b._click_shop_refresh_and_confirm_slots.assert_not_called()

    def test_refresh_after_level_eight(self):
        b = self.b
        self.game.level = 7
        self.game.gold = 60
        b.screenshot.side_effect = lambda: setattr(self.game, 'level', 8)
        self.spend()
        b.click.assert_called_once()
        self.assertEqual(b._click_shop_refresh_and_confirm_slots.call_count, 2)
        self.assertEqual(b._buy_shop_slot.call_count, 2)
        self.assertEqual(self.game.gold, 50)

    def test_start_at_eight_and_protect_each_purchase(self):
        b = self.b
        self.game.level = 8
        self.game.gold = 54
        self.spend()
        b._click_shop_refresh_and_confirm_slots.assert_not_called()
        self.game.gold = 55
        self.spend()
        b.click.assert_not_called()
        self.assertEqual(self.game.gold, 52)
        self.assertFalse(b._can_afford_shop_shikigami(1, 3))
        self.assertTrue(b._can_afford_shop_shikigami(1, 2))
        self.game.mode = '战'
        self.spend()
        self.assertEqual(self.game.gold, 52)

    def test_resume_in_battle_and_reset_in_new_round(self):
        b = self.b
        self.game.gold = 58
        b._schedule_economy_cycle()
        self.assertEqual(b._run_economy_atomic_batch(), 'pending')
        self.assertEqual(self.game.gold, 54)
        self.game.mode = '战'
        self.spend()
        self.assertEqual(self.game.gold, 50)
        b.chess_state.begin_round(17)
        b.chess_state.health_read_round = self.game.round = b._economy_guard_round = 17
        self.game.gold = 54
        self.spend()
        self.assertEqual(self.game.gold, 54)

    def test_health_and_ocr_boundaries(self):
        b = self.b
        for hp, read_round in [(50, 16), (None, 16), (51, 15)]:
            b.chess_state.current_health = hp
            b.chess_state.health_read_round = read_round
            self.assertFalse(b._healthy_economy())
        b.chess_state.health_read_round = 16
        self.assertTrue(b._healthy_economy())
        self.game.gold = None
        b._schedule_economy_cycle()
        self.assertEqual(b._run_economy_atomic_batch(), 'blocked')
        b.click.assert_not_called()

    def test_configured_reserve(self):
        b = self.b
        b.config = SimpleNamespace(chess=SimpleNamespace(
            chess_config=SimpleNamespace(economy_reserve_healthy=60)))
        self.game.gold = 68
        self.spend()
        self.assertEqual(self.game.gold, 60)
