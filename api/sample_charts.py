"""Build charts from saved comments, without another model request."""
import re
from collections import Counter
from datetime import date, datetime, timedelta, timezone

import jieba

STOP = set("这个 那个 感觉 觉得 就是 但是 还是 可以 真的 也是 一个 自己 确实 我用 他们 现在 什么 怎么 因为 所以 这样 然后 有点 一下 已经 回复 哈哈 哈哈哈 我也 你们 我们 这么 那么".split())


def cloud(comments):
    counts = Counter()
    for comment in comments:
        text = re.sub(r'https?://\S+|@\S+|\[[^\]]{1,30}\]', ' ', comment.content)
        words = {word.lower() for word in jieba.cut(text)
                 if re.fullmatch(r'[\u4e00-\u9fffA-Za-z0-9]{2,14}', word)
                 and not word.isdigit() and word not in STOP}
        counts.update(sorted(words))
    return [{'word': word, 'count': n} for word, n in counts.most_common(30)
            if n > 1 or re.search(r'[\u4e00-\u9fff]', word) or any(c.isdigit() for c in word)]


STAMP = re.compile(
    r'^(?P<date>(?:(?:\d{4}[-/.年])?\d{1,2}[-/.月]\d{1,2}(?!\d)日?|'
    r'刚刚|今天|昨天|前天|\d{1,5}\s*(?:秒|分钟|小时|天|周)前))'
    r'(?:[T\s]*(?P<clock>\d{1,2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d\d:\d\d)?))?'
    r'[\s·|,，]*(?:IP属地[:：]?\s*)?(?P<region>.*)$', re.I)


def split_stamp(raw):
    text = (raw or '').strip()
    match = STAMP.match(text)
    if not match:
        return text, ''
    clock = match['clock']
    return match['date'] + (' ' + clock if clock else ''), match['region'].strip()


def published(text, anchor):
    text = (text or '').strip()
    try:
        match = re.match(r'(?:(\d{4})[-/.年])?(\d{1,2})[-/.月](\d{1,2})(?!\d)', text)
        if match:
            y, m, d = match.groups()
            year = int(y) if y else anchor.year - int((int(m), int(d)) > (anchor.month, anchor.day))
            return date(year, int(m), int(d))
        for label, days in [('刚刚', 0), ('今天', 0), ('昨天', 1), ('前天', 2)]:
            if text.startswith(label):
                return anchor.date() - timedelta(days=days)
        match = re.match(r'(\d{1,5})\s*(秒|分钟|小时|天|周)前', text)
        if match:
            unit = {'秒':'seconds', '分钟':'minutes', '小时':'hours', '天':'days', '周':'weeks'}[match[2]]
            return (anchor - timedelta(**{unit: int(match[1])})).date()
    except (ValueError, OverflowError):
        pass
    return None


def timeline(comments, timestamp):
    anchor = datetime.fromisoformat(timestamp).astimezone(timezone(timedelta(hours=8)))
    days = Counter(published(c.published_at_text, anchor) for c in comments)
    unknown = days.pop(None, 0)
    if not days:
        return {}, '日', unknown
    span = (max(days) - min(days)).days
    unit = '日' if span < 21 else '周' if span < 140 else '月' if span < 730 else '年'

    def start(day):
        if unit == '周':
            return day - timedelta(days=day.weekday())
        if unit == '月':
            return day.replace(day=1)
        if unit == '年':
            return day.replace(month=1, day=1)
        return day

    buckets = Counter()
    for day, count in days.items():
        buckets[start(day)] += count
    cursor, end = min(buckets), max(buckets)
    if unit != '年':
        while cursor < end:
            buckets.setdefault(cursor, 0)
            cursor = start(cursor + timedelta(days={'日': 1, '周': 7, '月': 32}[unit]))
    length = {'日':10, '周':10, '月':7, '年':4}[unit]
    return {d.isoformat()[:length]: buckets[d] for d in sorted(buckets)}, unit, unknown
