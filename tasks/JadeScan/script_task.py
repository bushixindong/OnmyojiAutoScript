"""Read-only wanted quest inventory for saved mobile logins."""
from time import monotonic, sleep

from module.atom.ocr import RuleOcr
from module.logger import logger
from module.exception import RequestHumanTakeover
from tasks.Component.Login.courtyard import courtyard_header, login_notice
from tasks.Component.SwitchAccount.login_account import LoginAccount
from tasks.GameUi.assets import GameUiAssets
from tasks.Restart.assets import RestartAssets
from tasks.JadeScan.scan import (Report, ServerProgress, account_rows, badge_level, card_appearance,
                                 cards, jade_kind, jade_slots, login_server, login_text_frame,
                                 masked, match_role, merged_selection, merged_target,
                                 resource_bar, row_tops, selected_account_matches,
                                 server_key, wanted_state)
from tasks.WantedQuests.assets import WantedQuestsAssets


class ScanError(Exception):
    pass


class ObserveOnly:
    def _burst(self):
        # BaseTask.screenshot normally accepts/rejects incoming invitations.
        return False


class ScriptTask(ObserveOnly, LoginAccount, GameUiAssets, WantedQuestsAssets):
    account_ocr = RuleOcr(roi=(444, 270, 461, 350), area=(444, 270, 461, 350),
                          mode='Full', method='Default', keyword='', name='jade_saved_accounts')

    role_ocr = RuleOcr(roi=(418, 131, 641, 481), area=(418, 131, 641, 481),
                       mode='Full', method='Default', keyword='', name='jade_role_cards')
    role_ocr.score = 0.5
    merged_ocr = RuleOcr(roi=(90, 96, 246, 606), area=(90, 96, 246, 606),
                         mode='Full', method='Default', keyword='', name='jade_merged_roles')
    merged_ocr.score = 0.7
    login_ocr = RuleOcr(roi=(490, 498, 302, 137), area=(490, 498, 302, 137),
                        mode='Full', method='Default', keyword='', name='jade_login_server')

    def at_login(self):
        # On some phones the 16+ badge is on the right, outside the legacy ROI.
        return self.appear(self.I_CHECK_LOGIN_FORM) or self.appear(RestartAssets.O_LOGIN_ENTER_GAME)

    def login_dialog(self):
        if self.appear(self.I_SA_NETEASE_GAME_LOGO):
            return True
        title, score = self.account_ocr.model.ocr_single_line(self.device.image[177:230, 595:912])
        return score > 0.8 and title == '网易游戏'

    def login_button(self):
        if self.appear(self.I_SA_ACCOUNT_LOGIN_BTN):
            return True
        return any(400 <= y <= 490 and text.replace(' ', '') in ('登录', '立即登录')
                   for _, y, text in self.words(self.account_ocr))

    def frame(self, delay=0.35):
        sleep(delay)
        image = self.screenshot()
        if image.shape[:2] != (720, 1280):
            raise ScanError('需要 1280×720 游戏画面')
        self.notice = login_notice(image, self.login_ocr.model.ocr_single_line)
        if self.notice == 'privacy':
            message = '请手动选择个性化内容推荐设置后再启动'
            logger.warning(message)
            self.report.warnings.append(message)
            raise RequestHumanTakeover
        if self.appear(self.I_NG_ACCEPT):
            raise ScanError('有外部协作邀请，暂停扫描')
        return image

    def at_courtyard(self):
        if self.appear(self.I_CHECK_MAIN):
            return True
        # The folded courtyard has neither the balances nor the records button.
        for attempt in range(2):
            if attempt:
                self.frame(0.2)
            if not (courtyard_header(self) or (resource_bar(self.device.image)
                    and (self.appear(self.I_MAIN_GOTO_SHIKIGAMI_RECORDS)
                         or self.appear(self.I_WQ_SEAL) or self.appear(self.I_WQ_DONE)))):
                return False
        return True

    def wait_courtyard(self, message):
        for _ in range(20):
            self.frame()
            if self.at_courtyard():
                return
        raise ScanError(message)

    def picker_visible(self):
        # Do not treat the dimmed login screen behind the picker as actionable.
        close = self.device.image[93:128, 1086:1120]
        red, green, _ = close.mean(axis=(0, 1))
        return (red > 125 and red - green > 25
                and self.appear(self.O_SA_CHECK_SELECT_SVR))

    def close_picker(self):
        for _ in range(3):
            if not self.picker_visible():
                return
            logger.info('勾协统计 · 关闭已有角色，返回登录页')
            self.device.click(1103, 110)
            self.frame(0.8)
        if self.picker_visible():
            raise ScanError('已有角色弹窗仍未关闭，请检查右上角关闭按钮')

    def open_accounts(self, reuse=None):
        for _ in range(24):
            self.frame(0.8)
            self.close_picker()
            if self.login_dialog():
                if reuse and self.login_button() and self.selected_matches(reuse, False):
                    logger.info('勾协统计 · 已核实当前账号，直接重新登录')
                    return True
                if self.appear(self.I_SA_ACCOUNT_DROP_DOWN_CLOSED):
                    self.click(self.I_SA_ACCOUNT_DROP_DOWN_CLOSED)
                    self.frame(0.7)
                elif self.login_button():
                    self.device.click(862, 326)
                    self.frame(0.7)
                if not self.login_button() and not self.appear(self.I_SA_ACCOUNT_DROP_DOWN_CLOSED):
                    return False
            elif self.appear(self.I_SA_SWITCH_ACCOUNT_BTN):
                self.click(self.I_SA_SWITCH_ACCOUNT_BTN, interval=3)
                continue
            elif self.appear(self.I_SA_USER_CENTER_PROFILE):
                self.appear_then_click(self.I_SA_USER_CENTER, interval=3)
            elif self.at_login():
                self.click(self.C_SA_LOGIN_FORM_USER_CENTER, interval=3)
            elif self.at_courtyard():
                self.click(self.C_SA_EG_PROFILE_PHOTO, interval=3)
        raise ScanError('无法打开已保存账号列表，请从庭院或登录页启动')

    def words(self, rule, image=None):
        x, y = rule.roi[:2]
        for item in rule.detect_and_ocr(self.device.image if image is None else image, logDisplay=False):
            xs, ys = zip(*item.box)
            yield (int(x + (min(xs) + max(xs)) / 2),
                   int(y + (min(ys) + max(ys)) / 2), item.ocr_text)

    def account_page(self):
        if not self.login_dialog() or self.appear(self.I_SA_ACCOUNT_DROP_DOWN_CLOSED):
            raise ScanError('账号列表未展开')
        try:
            return account_rows(list(self.words(self.account_ocr)))
        except ValueError as error:
            raise ScanError(str(error)) from error

    def select_account(self, target=None):
        self.fresh_selection = False
        if self.open_accounts(target):
            return target
        # Each successful login moves to the front. Always go to the footer
        # for a new account. For another role keep the same verified account.
        previous = None
        stalled = 0
        for _ in range(48):
            rows, footer = self.account_page()
            key = target if target in rows else None
            if target is None and footer:
                key = next(reversed(rows), None)
            if key:
                self.frame(0.25)
                check, still_bottom = self.account_page()
                if (key not in check or abs(check[key][1] - rows[key][1]) > 5
                        or footer != still_bottom
                        or (target is None and key != next(reversed(check), None))):
                    # Inertia can carry the final row into view between frames.
                    previous = None
                    stalled = 0
                    continue
                if target is None:
                    if key == self.first_account and key in self.visited:
                        if check.keys() - self.visited:
                            raise ScanError('首个账号仍在底部，但还有未扫描账号，请检查登录排序')
                        self.click(self.C_SA_LOGIN_FORM_ACCOUNT_CLOSE_BTN)
                        logger.info(f'勾协统计 · 底部再次出现首个账号 {masked(key)}，本轮结束')
                        return None
                    if key in self.visited:
                        raise ScanError('底部重复出现非首个账号，无法确认遍历完成')
                    if len(self.visited) >= 64:
                        raise ScanError('账号数量超过保护上限')
                    if self.first_account is None:
                        self.first_account = key
                self.device.click(*check[key])
                self.fresh_selection = True
                return key
            positions = [(k, y) for k, (_, y) in rows.items()]
            if (not rows or previous == positions or (target is not None and footer)) and stalled < 2:
                # Re-read a moving list before swiping past a row or declaring it missing.
                stalled += 1
                previous = positions
                self.frame(0.25)
                continue
            stalled = 0
            if previous == positions or (footer and target is not None):
                raise ScanError('未能确认账号或列表底部')
            previous = positions
            if target is None:
                # Only accelerate when seeking the end. Control.swipe multiplies
                # ADB duration by 2.5, giving a 250 ms gesture on Android.
                self.device.swipe(p1=(634, 585), p2=(637, 290), duration=0.10,
                                  control_name='jade_account_to_bottom')
                self.frame(0.22)
            else:
                # A 500 ms Android gesture with overlapping rows for same-account lookup.
                self.device.swipe(p1=(644, 500), p2=(647, 360), duration=0.20,
                                  control_name='jade_account_lookup')
                self.frame(0.30)
        raise ScanError('账号列表超过扫描上限')

    def selected_matches(self, account, fresh):
        selected, score = self.account_ocr.model.ocr_single_line(self.device.image[280:330, 460:830])
        return score >= 0.8 and selected_account_matches(selected, account, fresh)

    def open_roles(self, account):
        mismatches = 0
        for _ in range(15):
            self.frame(0.5)
            if not self.login_dialog() and self.at_login():
                break  # Some saved provider accounts sign in on selection.
            if self.login_dialog() and self.login_button():
                if not self.selected_matches(account, self.fresh_selection):
                    mismatches += 1
                    if mismatches < 3:
                        continue
                    raise ScanError('连续三次未核实当前账号，未点击登录')
                if self.appear(self.I_SA_ACCOUNT_LOGIN_BTN):
                    self.click(self.I_SA_ACCOUNT_LOGIN_BTN)
                else:
                    self.device.click(640, 445)
                break
        else:
            raise ScanError('账号选择未确认')
        self.fresh_selection = False
        self.open_role_picker()

    def read_login_server(self):
        return login_server(self.words(self.login_ocr, login_text_frame(self.device.image)))

    def open_role_picker(self):
        ready = False
        taps = 0
        for attempt in range(12):
            self.frame(0.7)
            if self.appear(self.O_SA_CHECK_SELECT_SVR):
                self.frame(0.7)
                if self.appear(self.O_SA_CHECK_SELECT_SVR):
                    return
                ready = False
                continue
            if taps == 3:
                break
            if self.login_dialog() or not self.appear(RestartAssets.O_LOGIN_ENTER_GAME):
                ready = False
                if attempt in (2, 6):
                    logger.warning('勾协统计 · 等待登录页进入游戏按钮')
                continue
            if not ready:
                ready = True
                continue
            # Both controls open the same picker. Never depend on server OCR
            # until a specific role has actually been selected.
            x, label = (610, '区服名') if taps == 1 else (748, '切换')
            logger.info(f'勾协统计 · 点击「{label}」打开已有角色')
            self.device.click(x, 532)
            taps += 1
            ready = False
            sleep(1)
        raise ScanError('点击切换后未进入已有角色' if taps else '未确认游戏登录页')

    def role_page(self):
        if not self.appear(self.O_SA_CHECK_SELECT_SVR):
            raise ScanError('已离开角色列表')
        image = self.device.image
        # NetEase's welcome toast can cover both first-row server names.
        for _ in range(10):
            if image[78:120, 395:881].mean() < 190:
                break
            image = self.frame(0.45)
        else:
            raise ScanError('登录提示仍遮挡区服列表')
        if not self.appear(self.O_SA_CHECK_SELECT_SVR):
            raise ScanError('已离开角色列表')

        tops = row_tops(image)
        words = []
        for item in self.role_ocr.detect_and_ocr(image, logDisplay=False):
            x, y = item.box.mean(axis=0) + self.role_ocr.roi[:2]
            if item.score < 0.85 and any(10 <= y - top <= 42 for top in tops):
                self.report.warnings.append(f'区服名请核对：{item.ocr_text}')
            if item.score < 0.6:
                if not any(88 <= y - top <= 119 for top in tops):
                    continue
                self.report.warnings.append(f'角色名识别置信度低，请核对：{item.ocr_text}')
            words.append((int(x), int(y), item.ocr_text))
        return cards(words, lambda x, y: card_appearance(image, x, y),
                     lambda x, y: badge_level(image, x, y, self.role_ocr.model.ocr_single_line),
                     tops=tops)

    def role_pages(self, progress, reverse=False):
        previous = None
        for page in range(24):
            roster = self.role_page()
            if not roster or any(not c.server or '未确认' in c.reason for c in roster):
                if not progress.planned:
                    progress.observe(roster)
                self.frame(0.4)
                roster = self.role_page()
            if not roster:
                raise ScanError('没有识别到角色，无法确认遍历完成')
            yield roster
            signature = [(server_key(c.server), c.x, c.y) for c in roster]
            # At the end, a further upward swipe leaves the list unchanged.
            if any(not c.server and '未确认' in c.reason for c in roster):
                raise ScanError('有区服名称未识别，无法确认遍历完成')
            if signature == previous or (not reverse and page == 0 and len(roster) < 7
                                         and max(c.y for c in roster) < 520):
                return
            previous = signature
            start, end = (682, 523), (680, 305)
            if reverse:
                start, end = end, start
            self.device.swipe(p1=start, p2=end, duration=0.24,
                              control_name='jade_more_roles')
            self.frame(0.8)
        raise ScanError('未确认角色列表边界')

    def next_role(self, progress, preferred=None):
        first = not progress.planned
        if first:
            for roster in self.role_pages(progress):
                progress.observe(roster)
            progress.planned = True
            logger.info(f'勾协统计 · 待查区服 {progress.remaining()}，排除 {len(progress.excluded)} 个')
            # Start on the last visible page to avoid reopening the account.
            target = progress.pick(roster)
            if target or not progress.remaining():
                return target

        for roster in self.role_pages(progress, reverse=first):
            target = match_role(preferred, roster) if preferred else progress.pick(roster)
            if target:
                return target
        return None

    def confirm_merged_role(self, card):
        read = self.login_ocr.model.ocr_single_line
        mark = merged_selection(self.device.image, read)
        if mark is None:
            return False
        logger.info(f'勾协统计 · 合服选角，核对原区服 {card.server}')
        switched = False
        for attempt in range(5):
            if attempt:
                mark = merged_selection(self.frame(0.5), read)
                if mark is None:
                    continue
            y = merged_target(self.words(self.merged_ocr), card.server, mark)
            if y is None:
                continue
            if y == mark[1]:
                self.device.click(640, 623)
                return True
            if not switched:
                self.device.click(158, y)
                switched = True
        if mark is not None:
            self.device.click(45, 58)
            self.frame(0.8)
        raise ScanError(f'合服选角未确认原区服 {card.server}，未进入游戏')

    def enter_role(self, card):
        self.frame()
        verified = match_role(card, self.role_page())
        if not verified or (verified.x, verified.y) != (card.x, card.y):
            raise ScanError('角色位置或状态发生变化')
        self.device.click(card.x, card.y)
        for _ in range(20):
            self.frame()
            if self.confirm_merged_role(card):
                return self.wait_role_courtyard(card, merged=True)
            if self.at_login() and not self.appear(self.O_SA_CHECK_SELECT_SVR):
                break
        else:
            raise ScanError('未返回登录界面')
        for attempt in range(3):
            self.frame(0.8 if attempt == 0 else 0.4)
            server = self.read_login_server()
            if server and server_key(server[0]) == server_key(card.server):
                break
        else:
            actual = server[0] if server else '未识别'
            raise ScanError(f'区服复核失败，预期「{card.server}」，读到「{actual}」，未进入游戏')
        self.device.click(640, 595)
        self.wait_role_courtyard(card)

    def wait_role_courtyard(self, card, merged=False):
        deadline = monotonic() + 60
        next_click = monotonic() + 4
        taps = 1
        while monotonic() < deadline:
            self.frame(0.45)
            if not merged and self.confirm_merged_role(card):
                merged = True
                continue
            if self.dismiss_overlay():
                continue
            if self.at_courtyard():
                return
            if not merged and taps < 3 and monotonic() >= next_click and self.at_login():
                current = self.read_login_server()
                if current and server_key(current[0]) == server_key(card.server):
                    self.device.click(640, 595)
                    taps += 1
                    next_click = monotonic() + 4
        raise ScanError('登录后 60 秒未确认庭院，请检查弹窗')

    def dismiss_overlay(self):
        if self.notice == 'guide':
            self.device.click(640, 484)
            logger.info('勾协统计 · 关闭点击任意位置继续提示')
            return True
        for rule in (RestartAssets.I_LOGIN_RED_CLOSE, RestartAssets.I_LOGIN_YELLOW_CLOSE,
                     RestartAssets.I_WATCH_VIDEO_CANCEL, RestartAssets.I_LOGIN_LOGIN_ONMYOJI_GENIE):
            if self.appear_then_click(rule, interval=1):
                logger.info(f'勾协统计 · 关闭登录遮挡 {rule.name}')
                return True
        return False

    def panel_state(self):
        trace = self.appear(self.I_TRACE_ENABLE) or self.appear(self.I_TRACE_DISABLE)
        return wanted_state(self.device.image, self.login_ocr.model.ocr_single_line, trace)

    def close_panel(self):
        for _ in range(3):
            self.device.click(1213, 106)
            self.frame(0.8)
            if not self.panel_state():
                break
        self.wait_courtyard('未能关闭悬赏面板')

    def count_jade(self):
        previous = None
        blank_frames = 0
        for _ in range(30):
            self.frame(0.5)
            state = self.panel_state()
            if state == 'ready':
                slots = jade_slots(lambda name: self.appear(getattr(self, name)))
                items = tuple((slot, jade_kind(self.device.image, getattr(self, f'I_WQ_INVITE_{slot}').roi_front))
                              for slot in slots)
                if items == previous:
                    self.close_panel()
                    return items
                previous = items
            else:
                previous = None
            if state == 'blank':
                blank_frames += 1
                if blank_frames >= 10:
                    self.close_panel()
                    return None
            else:
                blank_frames = 0
            if state:
                continue
            if self.at_courtyard():
                if not self.appear_then_click(self.I_WQ_SEAL, interval=2):
                    self.appear_then_click(self.I_WQ_DONE, interval=2)
            elif not (self.appear(self.I_TRACE_ENABLE) or self.appear(self.I_TRACE_DISABLE)):
                self.dismiss_overlay()
        if self.panel_state():
            self.close_panel()
        raise ScanError('悬赏入口或任务卡片未确认，无法统计')

    def save_failure(self, stage):
        # Only retain the latest in-game failure of each kind. Never capture the SDK login form.
        if self.login_dialog() or self.at_login():
            return
        import cv2

        path = self.report.path.with_suffix(f'.{stage}.jpg')
        try:
            ok, data = cv2.imencode('.jpg', self.device.image[:, :, ::-1])
            if ok:
                path.write_bytes(data.tobytes())
                logger.info(f'勾协统计 · 已保存异常截图 {path}')
        except (OSError, cv2.error) as error:
            logger.warning(f'勾协统计 · 保存截图失败 {error}')

    def scan_account(self, account):
        progress = ServerProgress()
        label = masked(account)
        retries = 0
        preferred = None
        try:
            for turn in range(128):
                if progress.planned and not progress.remaining():
                    break
                try:
                    if turn:
                        self.select_account(account)
                    self.open_roles(account)
                    target = self.next_role(progress, preferred)
                    if preferred and not target:
                        missing = preferred
                        preferred = None
                        raise ScanError(f'未找到待重登区服 {missing.server}')
                except ScanError as error:
                    self.close_picker()
                    if retries >= 1 or not (self.login_dialog() or self.at_login() or self.at_courtyard()):
                        raise
                    retries += 1
                    logger.warning(f'勾协统计 {label} · {error}，重新核对本账号')
                    continue
                if target is None:
                    self.close_picker()
                    if progress.remaining() and retries < 1:
                        retries += 1
                        logger.info(f'勾协统计 {label} · 重新查找未完成区服：{progress.remaining()}')
                        continue
                    break
                retries = 0
                stage = 'courtyard'
                try:
                    self.enter_role(target)
                    stage = 'wanted'
                    items = self.count_jade()
                except ScanError as error:
                    self.save_failure(stage)
                    preferred = None
                    progress.fail(target, str(error))
                    logger.warning(f'勾协统计 {label} {target.server} · {error}')
                    self.close_picker()
                    if not (self.at_courtyard() or self.at_login()):
                        raise
                    continue
                preferred = None
                if items is None:
                    key = server_key(target.server)
                    retry = progress.blank_retry(target)
                    if retry:
                        preferred = target
                        logger.warning(f'勾协统计 {label} {key} · 悬赏空白，重登同角色 {retry}/3')
                        continue
                    items = ()
                    note = f'{label} {key} · 重登 3 次悬赏仍空白，跳过并按 0 个统计'
                    logger.warning(note)
                    self.report.warnings.append(note)
                # A zero count is a successful scan. Selecting a card or merely
                # entering the courtyard never completes a server.
                progress.finish(target)
                self.report.rows[account, server_key(target.server), target.name] = items
                logger.info(f'勾协统计 {label} {target.server} {target.name} · {len(items)} 个')
                self.report.save('扫描中，结果未完整')
            else:
                raise ScanError('本账号角色遍历达到保护上限')
        finally:
            summary = (f'{label} · 已查 {len(progress.done)} 个区服，'
                       f'排除 {len(progress.excluded)} 个，未完成 {len(progress.pending)} 个')
            logger.info(summary)
            self.report.warnings.append(summary)
            for server, reason in progress.pending.items():
                self.report.warnings.append(f'{label} {server} · 未完成：{reason}')
                logger.warning(self.report.warnings[-1])
            self.report.save('扫描中，结果未完整')
        return not progress.pending

    def run(self):
        self.report = Report(self.config.config_name)
        self.report.save('扫描中，结果未完整')
        complete = False
        incomplete = False
        try:
            self.visited = set()
            self.first_account = None
            while True:
                account = self.select_account()
                if account is None:
                    complete = True
                    break
                self.visited.add(account)
                logger.info(f'勾协统计 · 第 {len(self.visited)} 个账号 {masked(account)}')
                try:
                    if not self.scan_account(account):
                        incomplete = True
                except ScanError as error:
                    incomplete = True
                    self.report.warnings.append(f'{masked(account)} · {error}')
                    self.report.save('扫描中，结果未完整')
                    logger.warning(self.report.warnings[-1])
                    self.close_picker()
                    if not (self.login_dialog() or self.at_courtyard()
                            or self.at_login()):
                        break
        except ScanError as error:
            self.report.warnings.append(str(error))
        finally:
            state = '已中断，结果未完整'
            if complete:
                state = '扫描结束，部分未完成' if incomplete else '扫描结束'
            for line in self.report.save(state):
                logger.info(line)
        self.config.task_delay('JadeScan', success=complete, server=False)
        return complete
