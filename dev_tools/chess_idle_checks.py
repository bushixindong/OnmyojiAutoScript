"""Exercise the real round loop with a simulated screenshot clock."""
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from tasks.Chess.runtime.events import ChessEventMonitor
from tasks.Chess.runtime.state import ChessGameState
from tasks.Chess.runtime.state_loop import ChessStateLoopMixin


class IdleChecks(unittest.TestCase):
    def setUp(self):
        b = self.b = object.__new__(ChessStateLoopMixin)
        b.chess_state = ChessGameState()
        b.chess_events = ChessEventMonitor()
        b.SCREENSHOT_INTERVAL = .35
        b.ACTION_SETTLE_INTERVAL = .6
        b.SLOW_POLL_INTERVAL = 1.
        b.ROUND_CONFIRM_FRAMES = 2
        b.UNKNOWN_STATE_TIMEOUT = 30
        b.device = SimpleNamespace(image=object(), image_frame_id=0, stuck_record_clear=Mock())
        b.appear = Mock(return_value=False)
        b.I_SELECT_GRIGRI = object()

    def test_active_stages_and_countdown(self):
        b = self.b
        progress = b.chess_state.begin_round(5)
        for mode in ('备', '战', '鬼', None):
            self.assertEqual(b._idle_poll_interval(mode, progress, 15), 0)
        progress.battle_hand_cleanup_done = True
        self.assertEqual(b._idle_poll_interval('战', progress, 15), 0)
        progress.battle_economy_done = progress.preparation_done = True
        for mode in ('战', '备'):
            self.assertEqual(b._idle_poll_interval(mode, progress, 15), 1)
            self.assertEqual(b._idle_poll_interval(mode, progress, 3), .35)
            self.assertEqual(b._idle_poll_interval(mode, progress, None), .6)
        self.assertEqual(b._idle_poll_interval('待', progress, 15), .6)

    @patch('tasks.Chess.runtime.state_loop.time.monotonic', return_value=10)
    def test_throw_window(self, clock):
        b = self.b
        progress = b.chess_state.begin_round(5)
        turn = b._hyakki_turn = SimpleNamespace(
            key=(0, 5), throws=0, unlocked_at=None, wait_seconds=6)
        self.assertEqual(b._idle_poll_interval('鬼', progress, 13), .35)
        turn.unlocked_at = 4.1
        self.assertAlmostEqual(b._idle_poll_interval('鬼', progress, 13), .1)
        turn.unlocked_at = 3
        self.assertEqual(b._idle_poll_interval('鬼', progress, 13), 0)
        turn.throws = 2
        self.assertEqual(b._idle_poll_interval('鬼', progress, 13), 1)

    def test_marker_cache_is_frame_scoped(self):
        b = self.b
        b.appear.side_effect = [False, True]
        self.assertFalse(b._round_grigri_visible())
        self.assertFalse(b._round_grigri_visible())
        b.device.image_frame_id += 1
        self.assertTrue(b._round_grigri_visible())

    def test_battle_poll_count_and_round_confirmation(self):
        b = self.b
        clock = SimpleNamespace(now=0)
        frames = []

        def advance(seconds):
            clock.now += seconds

        def screenshot():
            frames.append(clock.now)
            b.device.image_frame_id += 1
            advance(.125)

        b.screenshot = screenshot
        b._finish_chess_game_after_markers_missing = lambda context: False
        b._shop_refresh_marker_visible = Mock()
        b._handle_battle_sell_stage = Mock(return_value=True)
        b._run_battle_economy_until_budget_limit = Mock()
        b._handle_passive_stage = Mock()

        def read_round():
            value = 5 if frames[-1] < 20 else 6
            b._record_observation(round_no=value, mode='战')
            return value

        b._read_round_number = read_round
        b._read_chess_mode = lambda: '战'
        b._read_remaining_time = lambda: 10
        with patch('tasks.Chess.runtime.state_loop.time') as timer:
            timer.monotonic.side_effect = lambda: clock.now
            timer.sleep.side_effect = advance
            self.assertEqual(b.run_one_round(5), 6)
        self.assertEqual(len(frames), 22)
        self.assertEqual(frames[-2:], [20, 20.125])
        b._shop_refresh_marker_visible.assert_not_called()
        b._handle_battle_sell_stage.assert_called_once()
        b._run_battle_economy_until_budget_limit.assert_called_once()
