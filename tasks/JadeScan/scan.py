"""Pure parsing and reporting for the mobile saved-account scan."""
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
import re
import unicodedata


def clean(text):
    return ''.join(unicodedata.normalize('NFKC', text).split())


def account_key(text):
    text = clean(text).lower().replace('★', '*').replace('•', '*')
    if any(t in text for t in ('上次登录', '添加', '删除', '常用', '注销', '登录', '账号', '分钟前', '小时前')):
        return ''
    if re.fullmatch(r'[\w.+*-]+@[\w.-]+\.[a-z]+|[0-9*]{7,15}|[a-z\u4e00-\u9fff][\w.-]{0,31}', text):
        return text
    return ''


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


def last_unseen(rows, visited):
    return next((key for key in reversed(rows) if key not in visited), None)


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
    for dx, dy in ((11, 8), (10, 7)):
        digits = 255 - strip[cy-dy:cy+dy+1, cx-dx:cx+dx+1]
        text, score = recognize(cv2.resize(digits, None, fx=3, fy=3, interpolation=cv2.INTER_CUBIC))
        if not score >= 0.8 or not re.fullmatch(r'[1-9][0-9]?', clean(text)):
            return None
        readings.append(int(clean(text)))
    return readings[0] if readings[0] == readings[1] else None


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
    return '静灵廷' if text in ('静灵廷', '瀞灵廷', '瀚灵廷') else text


def match_role(target, roster):
    """Never use a former screen position after the recent-login order changes."""
    if target.reason or target.level is None or target.level < 30:
        return None
    group = [c for c in roster if server_key(c.server) == server_key(target.server)]
    exact = [c for c in group if c.name == target.name]
    if exact:
        candidate = exact[0] if len(exact) == 1 else None
    else:
        # Only tolerate one substituted character in a longer name when the
        # server and level uniquely identify the role on this screen.
        same_level = [c for c in group if c.level == target.level]
        if len(same_level) != 1 or len(target.name) < 4:
            return None
        candidate = same_level[0]
        if (len(candidate.name) != len(target.name)
                or sum(a != b for a, b in zip(candidate.name, target.name)) != 1):
            return None
    if candidate and not candidate.reason and candidate.level == target.level:
        return candidate
    return None


def cards(words, appearance, read_level):
    """OCR boxes use screen coordinates. The game centers a fixed 16:9 panel."""
    result = []
    for row in range(4):
        top = 124 + 123 * row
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
            elif not bright or len(server) < 2 or not name:
                reason = '角色卡片未确认'
            elif (level := read_level(left, top)) is None:
                reason = '等级未确认，已跳过'
            elif level < 30:
                reason = f'{level} 级，低于 30 级'
            else:
                reason = ''
            result.append(Card(server, name, left + 151, top + 40, reason, level))
    return result


def jade_slots(matches):
    """A reward and an unused invite button must occur on the same card."""
    return tuple(i for i in range(1, 4) if matches(f'I_WQ_INVITE_{i}')
                 and matches(f'I_WQ_COOPERATION_TYPE_JADE_{i}'))


def report_path(preset):
    return Path('log') / 'jade-scan' / (Path(preset).name + '.txt')


class Report:
    def __init__(self, preset):
        self.path = report_path(preset)
        self.rows = {}
        self.warnings = []
        self.started = datetime.now().strftime('%Y-%m-%d %H:%M')

    def save(self, state):
        hits = [(key, count) for key, count in self.rows.items() if count]
        accounts = len({key[0] for key in self.rows})
        lines = [f'{self.started} · {state}',
                 f'已查 {accounts} 个账号、{len(self.rows)} 个角色',
                 f'{len(hits)} 个角色有勾协，共 {sum(n for _, n in hits)} 个']
        for (account, server, name), count in sorted(self.rows.items(), key=lambda v: -v[1]):
            lines.append(f'{count} 个  {masked(account)}  {server} · {name}')
        lines.extend(dict.fromkeys(self.warnings))
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix('.tmp')
        tmp.write_text('\n'.join(lines), encoding='utf-8')
        tmp.replace(self.path)
        return lines
