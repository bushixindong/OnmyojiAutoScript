"""Run from the engine root with python -m dev_tools.check_jade_scan."""
import ast
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from tasks.JadeScan.scan import Report, account_key, account_rows, cards, jade_kind, jade_slots, login_server


class JadeScanTest(unittest.TestCase):
    def simulated_task(self, pages=(), *, real_open=False):
        """Run the real account loop without importing the Android UI stack."""
        from unittest.mock import MagicMock
        from tasks.JadeScan import scan

        source = Path('tasks/JadeScan/script_task.py')
        tree = ast.parse(source.read_text(encoding='utf-8'))
        methods = {'scan_account', 'next_role', 'role_pages', 'select_account',
                   'confirm_merged_role', 'wait_role_courtyard'}
        if real_open:
            methods.add('open_accounts')
        tree.body = [node for node in ast.walk(tree)
                     if isinstance(node, ast.FunctionDef) and node.name in methods]
        from time import monotonic
        namespace = dict(vars(scan), logger=MagicMock(), ScanError=RuntimeError, monotonic=monotonic)
        exec(compile(tree, str(source), 'exec'), namespace)
        task = MagicMock()
        task.open_accounts.return_value = bool(pages)
        task.first_account = None
        task.visited = set()
        for name in methods:
            setattr(task, name, namespace[name].__get__(task))
        task.role_page.side_effect = pages
        task.count_jade.return_value = ()
        return task

    def test_plan_before_login_and_stop_after_last_server(self):
        from dataclasses import replace
        from tasks.JadeScan.scan import Card

        first = Card('网易-同心一意', '甲', 572, 164, '', 60)
        second = Card('永远的平安京', '乙', 906, 164, '', 31)
        low = Card('网易-相知相依', '丙', 572, 287, '4 级，低于 30 级', 4)
        moved = replace(second, x=572, name='错字')
        extra = replace(first, server='误读区服', x=906)
        for third in (low, replace(low, level=None, reason='等级未确认')):
            page = [first, second, third]
            pages = [page, [extra, moved, low]]
            if third.level is None:
                pages.insert(0, page)
            task = self.simulated_task(pages)
            self.assertEqual(task.scan_account('test'), third.level is not None)
            self.assertEqual(task.open_roles.call_count, 2)
            self.assertEqual([c.args[0] for c in task.enter_role.call_args_list], [first, moved])

    def test_plan_overlapping_pages_before_first_entry(self):
        from tasks.JadeScan.scan import Card

        first = Card('一区', '甲', 572, 164, '', 60)
        last = Card('二区', '乙', 906, 164, '', 31)
        low = Card('三区', '丙', 572, 533, '低于 30 级', 4)
        bottom = [low, last]
        task = self.simulated_task([[first, low], bottom, bottom, [first]])
        self.assertTrue(task.scan_account('test'))
        self.assertEqual([c.args[0] for c in task.enter_role.call_args_list], [last, first])
        self.assertEqual(task.open_roles.call_count, 2)

    def test_plan_scroll_back_and_retry_blank_only(self):
        from tasks.JadeScan.scan import Card

        first = Card('一区', '甲', 572, 164, '', 60)
        low = Card('二区', '乙', 572, 533, '低于 30 级', 4)
        top, bottom = [first, low], [low]
        task = self.simulated_task([top, bottom, bottom, bottom, top, top])
        task.count_jade.side_effect = [None, ()]
        self.assertTrue(task.scan_account('test'))
        self.assertEqual(task.device.swipe.call_args.kwargs['p1'], (680, 305))
        self.assertEqual(task.open_roles.call_count, 2)
        self.assertEqual([c.args[0] for c in task.enter_role.call_args_list], [first, first])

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

    def test_verified_account_skips_list(self):
        task = self.simulated_task(real_open=True)
        task.login_dialog.return_value = task.login_button.return_value = True
        task.selected_matches.return_value = True
        self.assertEqual(task.select_account('same'), 'same')
        task.selected_matches.assert_called_once_with('same', False)
        task.account_page.assert_not_called()
        task.device.swipe.assert_not_called()
        task.device.click.assert_not_called()

    def test_fast_bottom_waits_for_stable_last_row(self):
        task = self.simulated_task()
        stable = ({'b': (520, 460)}, True)
        task.account_page.side_effect = [
            ({'a': (520, 380)}, False), ({'a': (520, 460)}, True), stable, stable, stable]
        self.assertEqual(task.select_account(), 'b')
        task.device.swipe.assert_called_once_with(p1=(634, 585), p2=(637, 290),
                                                  duration=0.10, control_name='jade_account_to_bottom')
        task.device.click.assert_called_once_with(520, 460)
        self.assertEqual(task.first_account, 'b')

    def test_medium_lookup_recovers_from_missing_ocr(self):
        from unittest.mock import call

        task = self.simulated_task()
        stable = ({'same': (521, 398)}, True)
        task.account_page.side_effect = [
            ({'other': (520, 380)}, False), ({}, True), stable, stable]
        self.assertEqual(task.select_account('same'), 'same')
        task.device.swipe.assert_called_once_with(p1=(644, 500), p2=(647, 360),
                                                  duration=0.20, control_name='jade_account_lookup')
        self.assertEqual(task.frame.call_args_list, [call(0.30), call(0.25), call(0.25)])
        task.device.click.assert_called_once_with(521, 398)
        self.assertIsNone(task.first_account)

    def test_reordering_after_every_login(self):
        task = self.simulated_task()
        order = [f'138****{i:04d}' for i in range(8)] + ['test', 'demo']
        expected = list(reversed(order))
        seen = []
        for _ in range(11):
            rows, bottom = account_rows([
                (487, 352, order[-2]), (550, 392, '上次登录 12-12'),
                (489, 471, order[-1]), (545, 514, '上次登录 12-12'),
                (520, 590, '添加新账号'), (787, 590, '画删除记录')])
            self.assertTrue(bottom)
            task.account_page.return_value = rows, bottom
            key = task.select_account()
            if key is None:
                break
            self.assertEqual(key, order[-1])
            seen.append(key)
            task.visited.add(key)
            order.insert(0, order.pop())
        self.assertEqual(seen, expected)
        self.assertIsNone(key)
        self.assertEqual(task.device.click.call_count, len(order))
        task._drag_account_list.assert_not_called()

    def test_first_account_reuse_and_stalled_order(self):
        task = self.simulated_task()
        task.account_page.return_value = ({'a': (500, 320), 'b': (500, 450)}, True)
        task.visited.add(task.select_account())
        self.assertEqual(task.select_account('b'), 'b')
        with self.assertRaisesRegex(RuntimeError, '未扫描账号'):
            task.select_account()
        task.account_page.return_value = ({'b': (500, 450)}, True)
        self.assertIsNone(task.select_account())
        task.visited.add('a')
        task.account_page.return_value = ({'a': (500, 450)}, True)
        with self.assertRaisesRegex(RuntimeError, '非首个账号'):
            task.select_account()

    def test_merged_role_selection(self):
        import numpy as np
        from unittest.mock import call
        from tasks.JadeScan.scan import Card

        task = self.simulated_task()
        card = Card('网易-相知相依', '甲', 572, 164, '', 60)
        top = np.zeros((720, 1280, 3), dtype=np.uint8)
        top[161:186, 270:298] = (252, 240, 194)
        task.device.image = top
        task.frame.return_value = np.roll(top, 124, axis=0)
        task.login_ocr.model.ocr_single_line.return_value = ('点击屏幕进入游戏', .96)
        task.words.return_value = [(150, 146, card.server), (160, 183, '网易-同心一意'),
                                   (160, 308, '网易—相知相依')]
        self.assertTrue(task.confirm_merged_role(card))
        self.assertEqual(task.device.click.call_args_list, [call(158, 297), call(640, 623)])
        task.device.click.reset_mock()
        task.frame.return_value = top
        with self.assertRaisesRegex(RuntimeError, '未确认原区服'):
            task.confirm_merged_role(card)
        self.assertNotIn(call(640, 623), task.device.click.call_args_list)
        task.login_ocr.model.ocr_single_line.return_value = ('进入游戏', .99)
        self.assertFalse(task.confirm_merged_role(card))

    def test_wait_for_courtyard_after_merged_default(self):
        import numpy as np
        from tasks.JadeScan.scan import Card

        task = self.simulated_task()
        image = np.zeros((720, 1280, 3), dtype=np.uint8)
        image[161:186, 270:298] = (252, 240, 194)
        task.device.image = image
        task.login_ocr.model.ocr_single_line.return_value = ('点击屏幕进入游戏', .96)
        task.words.return_value = [(160, 183, '网易-同心一意'), (160, 308, '网易-相知相依')]
        task.dismiss_overlay.return_value = False
        task.at_courtyard.side_effect = [False, True]
        task.wait_role_courtyard(Card('网易-同心一意', '甲', 572, 164, '', 60))
        task.device.click.assert_called_once_with(640, 623)
        self.assertEqual(task.frame.call_count, 3)

    def test_partial_rows_and_failed_login(self):
        rows, bottom = account_rows([(510, 272, 'clipped'), (540, 382, 'userA'),
                                     (540, 501, 'userB'), (590, 610, 'cropped')])
        self.assertFalse(bottom)
        self.assertEqual(list(rows), ['usera', 'userb'])
        self.assertEqual(len(rows), 2)
        with self.assertRaises(ValueError):
            account_rows([(500, 310, 'abc'), (500, 430, 'abc')])

    def test_report(self):
        with TemporaryDirectory() as tmp:
            report = Report('test')
            report.path = Path(tmp) / 'result.txt'
            for i in range(10):
                for j in range(2):
                    report.rows[f'example{i}@163.com', '春之樱', f'角色{j}'] = ((1, 'normal'),) if j else ()
            report.warnings.append('复核失败')
            report.save('扫描结束')
            output = report.path.read_text(encoding='utf-8')
            self.assertIn('已查 10 个账号、20 个角色', output)
            self.assertIn('10 个角色有勾协，共 10 个', output)
            self.assertNotIn('@163.com', output)
            self.assertIn('复核失败', output)
            self.assertIn(f'@jade-v1 {report.scan_id}', output)
            self.assertEqual(output.count('1:normal'), 10)
            first_id = next(line.split()[2] for line in output.splitlines() if line.startswith('@jade-row '))
            report.rows['more@163.com', '天籁和音', '角色'] = ((1, 'realworld'), (3, 'unknown'))
            report.save('扫描中，结果未完整')
            self.assertIn(f'@jade-row 1 {first_id} 1:normal', report.path.read_text(encoding='utf-8'))
            self.assertNotEqual(report.scan_id, Report('test').scan_id)

    def test_jade_type_follows_invite_position_and_requires_both_colors(self):
        import numpy as np

        image = np.zeros((720, 1280, 3), dtype=np.uint8)
        for x, badge, ribbon, expected in (
            (117, (170, 70, 30), (170, 70, 30), 'normal'),
            (399, (40, 80, 155), (101, 60, 162), 'realworld'),
            (681, (40, 80, 155), (170, 70, 30), 'unknown'),
        ):
            image[308:337, x+15:x+45] = badge
            image[404:424, x+68:x+100] = ribbon
            self.assertEqual(jade_kind(image, (x, 399, 37, 34)), expected)

    def test_no_invite_or_platform_action(self):
        tree = ast.parse(Path('tasks/JadeScan/script_task.py').read_text(encoding='utf-8'))
        names = {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
        self.assertFalse(names & {'all_cooperation_invite', 'invite_five', 'cooperation_invite',
                                  'I_SA_LOGIN_FORM_APPLE', 'I_SA_LOGIN_FORM_ANDROID'})


if __name__ == '__main__':
    unittest.main()
