"""Run from the engine root with python -m dev_tools.check_jade_scan."""
import ast
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from tasks.JadeScan.scan import Report, account_key, account_rows, cards, jade_slots, last_unseen, login_server


class JadeScanTest(unittest.TestCase):
    def test_relogin_budget_per_server(self):
        from tasks.JadeScan.scan import Card, ServerProgress

        first = Card('全球国际区', '甲', 572, 287, '', 55)
        second = Card('天籁和音', '乙', 572, 410, '', 30)
        progress = ServerProgress()
        self.assertEqual([progress.blank_retry(first) for _ in range(3)], [1, 2, 3])
        self.assertFalse(progress.done)
        self.assertEqual(progress.blank_retry(second), 1)
        self.assertEqual(progress.blank_retry(first), 0)
        progress.finish(first)
        self.assertEqual(progress.observe([first, second]), second)
        self.assertEqual(ServerProgress().blank_retry(first), 1)

    def test_truncated_email_requires_fresh_selection(self):
        from tasks.JadeScan.scan import selected_account_matches

        account = 'example@163.com'
        self.assertTrue(selected_account_matches(account, account))
        self.assertFalse(selected_account_matches('example@163...', account))
        self.assertTrue(selected_account_matches('example@163…', account, True))
        for wrong in ('other@163...', 'example@126...', 'example@16...', 'example', ''):
            self.assertFalse(selected_account_matches(wrong, account, True))

    def test_blank_and_partial_wanted_panels(self):
        import numpy as np
        from tasks.JadeScan.scan import wanted_state

        image = np.full((720, 1280, 3), 100, dtype=np.uint8)
        def read(_):
            return '悬赏封印', 0.95
        self.assertIsNone(wanted_state(image, read))
        image[94:123, 1199:1227] = (184, 125, 134)
        self.assertIsNone(wanted_state(image, lambda _: ('其他界面', 1)))
        self.assertEqual(wanted_state(image, read, trace=True), 'blank')
        image[140:580:8, 121:360] = 255
        self.assertEqual(wanted_state(image, read), 'loading')
        image[140:580:8, 121:1168] = 255
        self.assertEqual(wanted_state(image, read), 'ready')

    def test_login_notices(self):
        import numpy as np
        from tasks.Component.Login.courtyard import login_notice

        image = np.full((720, 1280, 3), 240, dtype=np.uint8)
        self.assertEqual(login_notice(image, lambda _: ('个性化内容推荐', .9)), 'privacy')
        self.assertIsNone(login_notice(image, lambda _: ('普通公告', 1)))
        image[487:511] = 0
        self.assertEqual(login_notice(image, lambda _: ('点击任意位置继续', .8)), 'guide')

    def test_account_server_progress(self):
        from dataclasses import replace
        from tasks.JadeScan.scan import Card, ServerProgress

        first = Card('全球国际区', '甲', 572, 287, '', 55)
        second = Card('天籁和音', '乙', 572, 410, '', 30)
        progress = ServerProgress()
        self.assertEqual(progress.observe([first, second]), first)
        progress.finish(first)
        moved = replace(first, name='识别错字', x=906, y=164)
        self.assertEqual(progress.observe([second, moved]), second)
        progress.fail(second, '悬赏超时')
        self.assertEqual(progress.observe([moved, second]), second)
        progress.fail(second, '悬赏超时')
        self.assertIsNone(progress.observe([second, moved]))
        self.assertEqual(progress.pending, {'天籁和音': '悬赏超时'})
        self.assertEqual(ServerProgress().observe([moved]), moved)

    def test_uncertain_level_and_server_alias(self):
        from dataclasses import replace
        from tasks.JadeScan.scan import Card, ServerProgress

        progress = ServerProgress()
        card = Card('瀚灵廷', '甲', 572, 164, '', 30)
        low = replace(card, reason='低于 30 级', level=29)
        self.assertIsNone(progress.observe([replace(card, reason='等级未确认', level=None)]))
        self.assertIn('静灵廷', progress.pending)
        self.assertEqual(progress.observe([card]), card)
        self.assertIsNone(progress.observe([low]))
        self.assertIn('静灵廷', progress.pending)
        progress.finish(card)
        self.assertIsNone(progress.observe([replace(card, server='静灵廷')]))
        self.assertFalse(progress.pending)

    def test_folded_courtyard_and_open_menu(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        from tasks.Component.Login.courtyard import needs_scroll

        visible = set()
        task = SimpleNamespace(appear=visible.__contains__, I_CHECK_MAIN='main',
                               I_MAIN_GOTO_SHIKIGAMI_RECORDS='records',
                               I_MAIN_GOTO_FRIENDS='friends', I_MAIN_GOTO_DAILY='daily')
        with patch('tasks.Component.Login.courtyard.courtyard_header') as header:
            header.return_value = False
            self.assertFalse(needs_scroll(task))
            visible.add('main')
            self.assertTrue(needs_scroll(task))
            visible.clear()
            header.return_value = True
            self.assertTrue(needs_scroll(task))
            for icon in ('records', 'friends', 'daily'):
                visible.add(icon)
                self.assertFalse(needs_scroll(task))
                visible.clear()

    def test_reordered_role_with_ocr_changes(self):
        from dataclasses import replace
        from tasks.JadeScan.scan import Card, match_role

        old = Card('永远的平安京', '痒痒鼠建号', 572, 164, '', 36)
        new = replace(old, name='痒痒鼠肆号', x=906)
        other = Card('静灵廷', '闪闪支悟唔', 906, 164, '', 60)
        first = replace(other, server='瀚灵廷', name='闪闪支要唔', x=572)
        self.assertEqual(match_role(old, [first, new]), new)
        self.assertEqual(match_role(other, [first, new]), first)
        self.assertEqual(match_role(new, [old, other]), old)
        self.assertIsNone(match_role(old, [new, replace(new, name='另一个角色')]))
        for invalid in (replace(new, reason='注销中'), replace(new, level=29),
                        replace(new, level=None), replace(new, level=37),
                        replace(new, server='抢先体验服')):
            self.assertIsNone(match_role(old, [invalid]))
        self.assertEqual(match_role(replace(old, name='小号'), [new]), new)

    def test_login_ocr_excludes_switch_without_changing_source(self):
        import numpy as np
        from tasks.JadeScan.scan import login_text_frame

        image = np.ones((720, 1280, 3), dtype=np.uint8)
        frame = login_text_frame(image)
        self.assertFalse(frame[525, 680:792].any())
        self.assertTrue(frame[525, 560:670].all())
        self.assertTrue(frame[595, 560:730].all())
        self.assertTrue(image.all())
        for name, x, y in [('良夜之畔', 615, 525), ('永远的平安京', 586, 540)]:
            self.assertEqual(login_server([(x, y, name), (636, 595, '进入游戏')]), (name, x, y))

    def test_resource_icons(self):
        import numpy as np
        from tasks.JadeScan.scan import resource_bar

        image = np.zeros((720, 1280, 3), dtype=np.uint8)
        image[15:50, 491:524] = (232, 186, 76)
        self.assertFalse(resource_bar(image))
        image[15:43, 666:697] = (210, 34, 24)
        self.assertTrue(resource_bar(image))
        image[15:50, 491:524] = 0
        image[15:37, 845:877] = (234, 130, 52)
        self.assertTrue(resource_bar(image))
        image[38:50, 850:875] = 255
        self.assertFalse(resource_bar(image))
        self.assertFalse(resource_bar(image[:360]))

    def test_click_server_name_above_enter(self):
        words = [(586, 540, '永远的平安京'), (748, 538, '切换'), (638, 594, '进入游戏')]
        self.assertEqual(login_server(iter(words)), ('永远的平安京', 586, 540))
        self.assertIsNone(login_server(words[1:]))
        self.assertIsNone(login_server(words[:2]))
        self.assertIsNone(login_server(words + [(630, 534, '其他文字')]))
        self.assertIsNone(login_server([(284, 162, '已有角色')]))

    def test_existing_roles(self):
        # Relative positions from the user's 2800x1280 "已有角色" panel.
        words = []
        servers = ['永远的平安京', '万千刹那', '良夜之畔', '静灵庭', '刻世心界', '抢先体验服', '渡世之风']
        for i, server in enumerate(servers):
            x, y = (421, 755)[i % 2], 124 + 123 * (i // 2)
            words.extend([(x + 175, y + 28, server), (x + 136, y + 62, '1天前'),
                          (x + 155, y + 104, '60角色' + str(i))])

        def appearance(x, y):
            return y < 493, y == 493 and x == 421

        result = cards(words, appearance, lambda x, y: 60)
        self.assertEqual([c.key for c in result if not c.reason],
                         [(server, f'角色{i}') for i, server in enumerate(servers[:5])])
        self.assertIn('注销', result[-1].reason)
        self.assertIn('体验', result[-2].reason)

    def test_minimum_level(self):
        words = [(580, 151, '春之樱'), (580, 226, '60小号')]
        for level in (1, 22, 29, 30, 31, 60, None):
            with self.subTest(level=level):
                card = cards(words, lambda x, y: (True, False),
                             lambda x, y: level)[0]
                self.assertEqual(card.level, level)
                self.assertEqual(bool(card.reason), level is None or level < 30)

    def test_unsafe_cards(self):
        for label in ('注销中', '注 销', '销中'):
            words = [(580, 151, '春之樱'), (580, 226, '小号'), (680, 202, label)]
            self.assertTrue(cards(words, lambda x, y: (True, False), lambda x, y: 60)[0].reason)
        self.assertTrue(cards([(580, 226, '小号')], lambda x, y: (True, False), lambda x, y: 60)[0].reason)
        self.assertTrue(cards(words[:-1], lambda x, y: (False, False), lambda x, y: 60)[0].reason)

    def test_invite_and_reward_must_match_same_slot(self):
        visible = {'I_WQ_INVITE_2', 'I_WQ_COOPERATION_TYPE_JADE_1'}
        self.assertEqual(jade_slots(visible.__contains__), ())
        visible.update({'I_WQ_COOPERATION_TYPE_JADE_2', 'I_WQ_INVITE_3', 'I_WQ_COOPERATION_TYPE_JADE_3'})
        self.assertEqual(jade_slots(visible.__contains__), (2, 3))

    def test_account_key(self):
        self.assertEqual(account_key(' 138★***1234 '), '138****1234')
        self.assertEqual(account_key('Example@163.com'), 'example@163.com')
        self.assertFalse(account_key('添加账号'))
        self.assertFalse(account_key('注销中'))

    def test_reordering_after_every_login(self):
        order = [f'138****{i:04d}' for i in range(8)] + ['test', 'demo']
        expected = list(reversed(order))
        seen = []
        for _ in range(11):
            rows, bottom = account_rows([
                (487, 352, order[-2]), (550, 392, '上次登录 12-12'),
                (489, 471, order[-1]), (545, 514, '上次登录 12-12'),
                (520, 590, '添加新账号'), (787, 590, '画删除记录')])
            self.assertTrue(bottom)
            key = last_unseen(rows, seen)
            if key is None:
                break
            self.assertEqual(key, order[-1])
            seen.append(key)
            order.insert(0, order.pop())
        self.assertEqual(seen, expected)
        self.assertIsNone(key)

    def test_partial_rows_and_failed_login(self):
        rows, bottom = account_rows([(510, 272, 'clipped'), (540, 382, 'userA'),
                                     (540, 501, 'userB'), (590, 610, 'cropped')])
        self.assertFalse(bottom)
        self.assertEqual(last_unseen(rows, {'userb'}), 'usera')
        self.assertEqual(len(rows), 2)
        with self.assertRaises(ValueError):
            account_rows([(500, 310, 'abc'), (500, 430, 'abc')])

    def test_report(self):
        with TemporaryDirectory() as tmp:
            report = Report('test')
            report.path = Path(tmp) / 'result.txt'
            for i in range(10):
                for j in range(2):
                    report.rows[f'example{i}@163.com', '春之樱', f'角色{j}'] = j
            report.warnings.append('复核失败')
            report.save('扫描结束')
            output = report.path.read_text(encoding='utf-8')
            self.assertIn('已查 10 个账号、20 个角色', output)
            self.assertIn('10 个角色有勾协，共 10 个', output)
            self.assertNotIn('@163.com', output)
            self.assertIn('复核失败', output)

    def test_no_invite_or_platform_action(self):
        tree = ast.parse(Path('tasks/JadeScan/script_task.py').read_text(encoding='utf-8'))
        names = {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
        self.assertFalse(names & {'all_cooperation_invite', 'invite_five', 'cooperation_invite',
                                  'I_SA_LOGIN_FORM_APPLE', 'I_SA_LOGIN_FORM_ANDROID'})


if __name__ == '__main__':
    unittest.main()
