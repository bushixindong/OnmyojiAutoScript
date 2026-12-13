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


def card_appearance(image, x, y):
    # Cancellation dims the card and adds an orange warning near its lower right.
    panel = image[y+12:y+85, x+100:x+293, :3]
    patch = panel[46:, 85:].astype('int16')
    orange = (patch[:, :, 0] > 145) & (patch[:, :, 0] - patch[:, :, 1] > 45)
    return (panel[:, :, 1] > 155).mean() > 0.6, orange.sum() > 35


@dataclass(frozen=True)
class Card:
    server: str
    name: str
    x: int
    y: int
    reason: str

    @property
    def key(self):
        return self.server, self.name


def cards(words, appearance):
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
            if '注销' in status or '销中' in status or warning:
                reason = '注销中或状态异常'
            elif any(s in server for s in ('体验', '抢先', '體驗', '搶先', '验服', '先体')):
                reason = '抢先体验服'
            elif not bright or len(server) < 2 or not name:
                reason = '角色卡片未确认'
            else:
                reason = ''
            result.append(Card(server, name, left + 151, top + 40, reason))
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
