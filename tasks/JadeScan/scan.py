"""Pure parsing and reporting for the mobile saved-account scan."""
from dataclasses import dataclass
from datetime import datetime
from hashlib import sha256
from pathlib import Path
import re
import unicodedata
from uuid import uuid4


def clean(text):
    return ''.join(unicodedata.normalize('NFKC', text).split())


def account_key(text):
    text = clean(text).lower().replace('★', '*').replace('•', '*')
    if any(t in text for t in ('上次登录', '添加', '删除', '常用', '注销', '登录', '账号', '分钟前', '小时前')):
        return ''
    if re.fullmatch(r'[\w.+*-]+@[\w.-]+\.[a-z]+|[0-9*]{7,15}|[a-z\u4e00-\u9fff][\w.-]{0,31}', text):
        return text
    return ''


def selected_account_matches(text, account, freshly_selected=False):
    if account and account_key(text) == account:
        return True
    # Accept the SDK's ellipsis only immediately after selecting the full row.
    if not freshly_selected or '@' not in account:
        return False
    local, domain = account.split('@', 1)
    prefix = local + '@' + domain.rsplit('.', 1)[0]
    return clean(text).lower().rstrip('.') == prefix


def wanted_state(image, read_line, trace=False):
    """None = not confirmed, loading = partial, blank = no cards, ready = populated."""
    import cv2

    red, green, _ = image[94:123, 1199:1227].mean(axis=(0, 1))
    if red < 125 or red - green < 32:
        return None
    if not trace:
        title, score = read_line(image[45:89, 572:710])
        if not (score >= 0.6 and title.startswith('悬') and title.endswith('封印')):
            return None
    # The empty parchment is low contrast even when the tracker is visible.
    edges = cv2.Canny(image[135:591, 121:1168], 55, 120)
    bands = [edges[:, x:x + 238].mean() for x in (0, 269, 539, 809)]
    if max(bands) < 2:
        return 'blank'
    if min(bands) >= 5:
        return 'ready'
    return 'loading'


def masked(account):
    if '@' in account:
        return account[:2] + '***' + account.split('@')[0][-3:]
    if account.isdigit():
        return account[:3] + '****' + account[-4:]
    return account


def account_rows(words):
    # The footer must never be a click target. Ignore cropped rows and timestamps.
    footer = any('添加新账号' in t for _, _, t in words) and any('删除记录' in t for _, _, t in words)
    rows = {}
    for x, y, text in sorted(words, key=lambda word: word[1]):
        key = account_key(text)
        if not key or not 286 <= y <= (524 if footer else 589) or x > 840:
            continue
        if any(abs(y - cy) < 30 and '注销' in t for _, cy, t in words):
            continue
        if key in rows:
            raise ValueError('账号显示名称重复，无法区分')
        rows[key] = (x, y)
    return rows, footer


def merged_selection(image, read_line):
    """Locate the gold check on the separate post-merge character screen."""
    import cv2

    strip = image[95:700, 250:410]
    r, g, b = strip.transpose(2, 0, 1)
    gold = ((r > 242) & (g > 224) & (b > 151) & (b < 224)).astype('uint8')
    if gold.sum() < 120:
        return None
    marks = [(250 + x + w // 2, 95 + y + h // 2)
             for x, y, w, h, area in cv2.connectedComponentsWithStats(gold)[2][1:]
             if 25 <= w <= 54 and 18 <= h <= 40 and 120 <= area <= 750]
    if len(marks) != 1:
        return None
    prompt, score = read_line(image[604:644, 515:765])
    if score >= 0.7 and '点击屏幕进入游戏' in clean(prompt):
        return marks[0]
    return None


def merged_target(words, server, mark):
    """Match the second line of a row only. The first line is a nickname."""
    mx, my = mark
    rows = {}
    for x, y, text in sorted(words):
        if not 0.31 * mx < x < 0.94 * mx:
            continue
        row = round((y - my - 10) / 124)
        if abs(y - (my + 10 + row * 124)) <= 13:
            rows[row] = rows.get(row, '') + text
    matches = [row for row, text in rows.items() if server_key(text) == server_key(server)]
    if len(matches) == 1:
        return int(my + 124 * matches[0])
    return None


def resource_bar(image):
    """Count icon colors in the fixed 720p HUD, excluding the changing balances."""
    import cv2

    if image.shape[:2] != (720, 1280):
        return False
    hsv = cv2.cvtColor(image[:52], cv2.COLOR_RGB2HSV)

    def pixels(area, lower, upper):
        return cv2.countNonZero(cv2.inRange(area, lower, upper))

    coin = pixels(hsv[15:50, 491:524], (14, 75, 165), (32, 255, 255)) >= 460
    jade = pixels(hsv[15:43, 666:697], (0, 130, 155), (9, 255, 255)) >= 215
    # Sushi has an orange topping and a dark seaweed base.
    sushi = (pixels(hsv[15:37, 845:877], (6, 110, 170), (22, 255, 255)) >= 270
             and pixels(hsv[38:50, 850:875], (0, 0, 0), (179, 255, 65)) >= 100)
    return sum((coin, jade, sushi)) >= 2


def login_text_frame(image):
    # Keep the complete Enter button, but exclude the emblem and 切换 on
    # the row above. OCR otherwise joins them to short server names.
    frame = image.copy()
    frame[498:563, 680:792] = 0
    return frame


def login_server(words):
    """Require the login controls, then target only the server label above Enter."""
    words = [(x, y, clean(t)) for x, y, t in words]
    if not any(560 <= x <= 720 and 570 <= y <= 620 and '进入' in t for x, y, t in words):
        return None
    labels = [(t, x, y) for x, y, t in words
              if 510 <= x <= 675 and 518 <= y <= 553 and len(t) >= 2
              and '切换' not in t and '进入' not in t]
    return labels[0] if len(labels) == 1 else None


def card_appearance(image, x, y):
    # Cancellation dims the card and adds an orange warning near its lower right.
    panel = image[y+12:y+85, x+100:x+293, :3]
    patch = panel[46:, 85:].astype('int16')
    orange = (patch[:, :, 0] > 145) & (patch[:, :, 0] - patch[:, :, 1] > 45)
    return (panel[:, :, 1] > 155).mean() > 0.6, orange.sum() > 35


def badge_level(image, x, y, recognize):
    """The dark level diamond shifts horizontally with the name length."""
    import cv2

    strip = image[y+83:y+125, x+30:x+175, :3]
    mask = (strip.max(axis=2) < 90).astype('uint8')
    stats = cv2.connectedComponentsWithStats(mask)[2]
    badges = [(a + w // 2, b + h // 2) for a, b, w, h, area in stats[1:]
              if 22 <= w <= 31 and 22 <= h <= 31 and 155 <= area <= 480]
    if len(badges) != 1:
        return None
    cx, cy = badges[0]
    readings = []
    for dx, dy in ((11, 8), (10, 7), (9, 7)):
        digits = 255 - strip[cy-dy:cy+dy+1, cx-dx:cx+dx+1]
        text, score = recognize(cv2.resize(digits, None, fx=3, fy=3, interpolation=cv2.INTER_CUBIC))
        if not score >= 0.8 or not re.fullmatch(r'[1-9][0-9]?', clean(text)):
            continue
        readings.append(int(clean(text)))
        if len(readings) == 2:
            return readings[0] if readings[0] == readings[1] else None
    return None


@dataclass(frozen=True)
class Card:
    server: str
    name: str
    x: int
    y: int
    reason: str
    level: int | None

    @property
    def key(self):
        return self.server, self.name


def server_key(text):
    # Observed OCR variants of the same server on the picker and login page.
    text = clean(text).replace('—', '-').replace('–', '-')
    return '静灵廷' if text in ('静灵廷', '瀞灵廷', '瀚灵廷') else text


def match_role(target, roster):
    """Never use a former screen position after the recent-login order changes."""
    if target.reason or target.level is None or target.level < 30:
        return None
    group = [c for c in roster if server_key(c.server) == server_key(target.server)]
    if len(group) != 1:
        return None
    candidate = group[0]
    if not candidate.reason and candidate.level == target.level:
        return candidate
    return None


class ServerProgress:
    """One character per server. A new checklist is created for each account/run."""
    def __init__(self):
        self.done = set()
        self.pending = {}
        self.eligible = {}
        self.planned = False
        self.blanks = {}
        self.failures = {}
        self.excluded = {}

    def observe(self, roster):
        if self.planned:
            return self.pick(roster)
        for card in roster:
            key = server_key(card.server)
            if not key or key in self.done:
                continue
            if card.reason:
                if card.reason.startswith(('抢先体验服', '注销中')) or (
                        card.level is not None and card.level < 30):
                    # An inconsistent reading must not erase an eligible sighting.
                    if key not in self.eligible:
                        self.excluded[key] = card.reason
                        self.pending.pop(key, None)
                elif key not in self.excluded:
                    self.pending.setdefault(key, card.reason)
                continue
            self.excluded.pop(key, None)
            self.eligible[key] = card
            self.pending.setdefault(key, '未完成悬赏检查')
        return self.pick(roster)

    def remaining(self):
        return [key for key in self.eligible
                if key not in self.done and self.failures.get(key, 0) < 2]

    def pick(self, roster):
        # Only the server and level survive a reorder. Always click a live card.
        for key in sorted(self.remaining(), key=lambda k: self.failures.get(k, 0)):
            candidate = match_role(self.eligible[key], roster)
            if candidate:
                return candidate
        return None

    def blank_retry(self, card):
        """Return the next relogin number, or zero after three blank relogins."""
        key = server_key(card.server)
        self.blanks[key] = self.blanks.get(key, 0) + 1
        if self.blanks[key] > 3:
            return 0
        self.pending[key] = '悬赏空白，等待重新登录'
        return self.blanks[key]

    def fail(self, card, reason):
        key = server_key(card.server)
        self.failures[key] = self.failures.get(key, 0) + 1
        self.pending[key] = reason

    def finish(self, card):
        key = server_key(card.server)
        self.done.add(key)
        self.pending.pop(key, None)


def row_tops(image):
    """Find the vertical phase of the two-column grid after a partial swipe."""
    import numpy as np

    offsets = []
    for x in (421, 755):
        bright = np.median(image[130:615, x+101:x+287, 1], axis=1) > 150
        edges = np.flatnonzero(np.diff(np.r_[False, bright, False]))
        for start, end in edges.reshape(-1, 2):
            if 72 <= end - start <= 96 and end < len(bright):
                offsets.append((int(end) - 89 + 62) % 124 - 62)
    offset = int(np.median(offsets)) if offsets else 0
    if abs(offset) <= 8:
        return (124, 247, 370, 493)
    # Disregard clipped cards. Consecutive views overlap by about two rows.
    return tuple(y for y in range(125 + offset, 502, 124) if y >= 120)


def cards(words, appearance, read_level, tops=(124, 247, 370, 493)):
    """OCR boxes use screen coordinates. The game centers a fixed 16:9 panel."""
    result = []
    for top in tops:
        for left in (421, 755):
            lines = sorted((x, y - top, clean(t)) for x, y, t in words
                           if left <= x < left + 309 and top <= y < top + 121)
            bright, warning = appearance(left, top)
            if not lines and not bright and not warning:
                continue
            server = ''.join(t for x, y, t in lines if 10 <= y <= 42 and x > left + 91)
            name = ''.join(t for x, y, t in lines if 88 <= y <= 119)
            name = re.sub(r'^[【(\[<]?\d{1,2}[】)\]>]?', '', name)
            status = ''.join(t for _, _, t in lines)
            level = None
            if '注销' in status or '销中' in status or warning:
                reason = '注销中或状态异常'
            elif any(s in server for s in ('体验', '抢先', '體驗', '搶先', '验服', '先体')):
                reason = '抢先体验服'
            elif not bright or len(server) < 2:
                reason = '角色卡片未确认'
            elif (level := read_level(left, top)) is None:
                reason = '等级未确认，已跳过'
            elif level < 30:
                reason = f'{level} 级，低于 30 级'
            else:
                reason = ''
            result.append(Card(server, name or '角色名未识别', left + 151, top + 40, reason, level))
    return result


def jade_slots(matches):
    """A reward and an unused invite button must occur on the same card."""
    return tuple(i for i in range(1, 4) if matches(f'I_WQ_INVITE_{i}')
                 and matches(f'I_WQ_COOPERATION_TYPE_JADE_{i}'))


def jade_kind(image, invite_roi):
    """Read the badge and invitation ribbon relative to the matched plus icon."""
    x, y, _, _ = invite_roi
    if y < 91 or x < 0 or x + 100 > image.shape[1] or y + 25 > image.shape[0]:
        return 'unknown'

    def color_fractions(patch):
        red, green, blue = patch[:, :, :3].astype('int16').transpose(2, 0, 1)
        warm = (red - blue > 38) & (red - green > 16)
        cool = (blue - red > 20) & (blue - green > 12)
        return warm.mean(), cool.mean()

    red_badge, blue_badge = color_fractions(image[y-91:y-62, x+15:x+45])
    red_ribbon, purple_ribbon = color_fractions(image[y+5:y+25, x+68:x+100])
    if blue_badge >= .55 and purple_ribbon >= .35:
        return 'realworld'
    if red_badge >= .55 and red_ribbon >= .55:
        return 'normal'
    return 'unknown'


def report_path(preset):
    return Path('log') / 'jade-scan' / (Path(preset).name + '.txt')


class Report:
    def __init__(self, preset):
        self.path = report_path(preset)
        self.rows = {}
        self.warnings = []
        self.scan_id = uuid4().hex
        self.started = datetime.now().strftime('%Y-%m-%d %H:%M')

    def save(self, state):
        hits = sorted(((key, items) for key, items in self.rows.items() if items),
                      key=lambda row: -len(row[1]))
        accounts = len({key[0] for key in self.rows})
        lines = [f'{self.started} · {state}',
                 f'已查 {accounts} 个账号、{len(self.rows)} 个角色',
                 f'{len(hits)} 个角色有勾协，共 {sum(len(items) for _, items in hits)} 个']
        details = [f'@jade-v1 {self.scan_id}']
        for index, ((account, server, name), items) in enumerate(hits):
            lines.append(f'{len(items)} 个  {masked(account)}  {server} · {name}')
            identity = sha256(f'{self.scan_id}\0{account}\0{server}'.encode()).hexdigest()
            entries = ','.join(f'{slot}:{kind}' for slot, kind in items)
            details.append(f'@jade-row {index} {identity} {entries}')
        lines.extend(dict.fromkeys(self.warnings))
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix('.tmp')
        tmp.write_text('\n'.join(lines[:3+len(hits)] + details + lines[3+len(hits):]), encoding='utf-8')
        tmp.replace(self.path)
        return lines
