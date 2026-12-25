from types import SimpleNamespace
from api.sample_charts import timeline, cloud


def test_dates():
    rows = [SimpleNamespace(published_at_text=t) for t in
            ['12-31广东', '昨天 09:19江西', '1小时前', '2026年1月2日', '02-30', '']]
    periods, unit, missing = timeline(rows, '2026-01-01T16:30:00+00:00')
    assert unit == '日' and missing == 2
    assert periods == {'2025-12-31': 1, '2026-01-01': 2, '2026-01-02': 1}


def test_weeks():
    rows = [SimpleNamespace(published_at_text=t) for t in ['10-20河南', '12-14湖北']]
    periods, unit, missing = timeline(rows, '2026-12-25T06:00:00+00:00')
    assert unit == '周' and missing == 0
    assert len(periods) == 9 and sum(periods.values()) == 2


def test_cloud():
    rows = [SimpleNamespace(content=t) for t in ['漂亮 漂亮 [捂脸R]', '漂亮 @昵称']]
    assert cloud(rows) == [dict(word='漂亮', count=2)]
