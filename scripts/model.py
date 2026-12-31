# -*- coding: utf-8 -*-
"""三条 ERP 曲线的计算。只有加减乘除，不做平滑、缩放或对齐原图的调整。

蓝线 = 12 个月前瞻 EPS ÷ 标普 500 − 10 年期美债收益率
灰线 = 12 个月前瞻 EPS ÷ 标普 500 − 10 年期 TIPS 实际收益率
红线 = Damodaran 隐含 ERP（另行读取，不在这里计算）
"""
from __future__ import annotations

import calendar
import statistics
from datetime import date, timedelta
from math import log

from store import Series

YIELD_GAP = 6      # 利率最多向前沿用 6 天（长周末），更久视为缺失
EPS_GAP = 45       # 盈利预期最多沿用 45 天


def ibes_date(ym: str) -> str:
    """I/B/E/S 月度统计日：当月第三个星期五之前的星期四。"""
    y, m = map(int, ym.split("-"))
    first = date(y, m, 1)
    third_fri = first + timedelta(days=(4 - first.weekday()) % 7 + 14)
    return (third_fri - timedelta(days=1)).isoformat()


def month_end(ym: str) -> str:
    y, m = map(int, ym.split("-"))
    return date(y, m, calendar.monthrange(y, m)[1]).isoformat()


def add_months(iso: str, n: int) -> str:
    d = date.fromisoformat(iso)
    k = d.year * 12 + d.month - 1 + n
    y, m = divmod(k, 12)
    return date(y, m + 1, min(d.day, calendar.monthrange(y, m + 1)[1])).isoformat()


def build_eps(fed_pe: list, factset: list, spx: Series) -> tuple[Series, Series]:
    """返回 (观测日市盈率, 观测日前瞻 EPS)。美联储数据优先，之后的日期由 FactSet 周报接续。"""
    pe, eps, last = {}, {}, ""
    for r in fed_pe:
        d = ibes_date(r["ym"])
        pe[d] = float(r["pe"])
        last = max(last, d)
    for r in factset:
        if r["price_date"] > last:
            pe[r["price_date"]] = float(r["pe"])
    for d, v in pe.items():
        p = spx.asof(d, 5)
        if p:
            eps[d] = p / v
    return Series(pe.items()), Series(eps.items())


def build_lines(pe: Series, eps: Series, spx: Series, y10: Series, tips: Series):
    """有每日股价时逐日计算；只有月度市盈率时只给出观测日，不插值。"""
    ey = {d: 100.0 / v for d, v in pe.items()}
    first = pe.dates[0]
    for d, p in spx.items():
        if d < first:
            continue
        e = eps.asof(d, EPS_GAP)
        if e:
            ey[d] = 100.0 * e / p
    blue, gray = {}, {}
    for d in sorted(ey):
        n, r = y10.asof(d, YIELD_GAP), tips.asof(d, YIELD_GAP)
        if n is not None:
            blue[d] = ey[d] - n
        if r is not None:
            gray[d] = ey[d] - r
    return Series(ey.items()), Series(blue.items()), Series(gray.items())


def monthly_last(s: Series) -> list[float]:
    m = {}
    for d, v in s.items():
        m[d[:7]] = v
    return list(m.values())


def percentile(s: Series) -> float:
    """当前值在历史月末值中的百分位：每月只取一个值，避免日频段占比过大。"""
    v = monthly_last(s)
    return 100.0 * sum(x <= v[-1] for x in v) / len(v)


def attribution(d0, d1, spx, eps, y10, tips) -> dict | None:
    """把蓝线与灰线的变化拆成盈利、股价、实际利率、通胀补偿四项，各项相加严格等于总变化。"""
    P0, P1 = spx.asof(d0, 5), spx.asof(d1, 5)
    E0, E1 = eps.asof(d0, EPS_GAP), eps.asof(d1, EPS_GAP)
    n0, n1 = y10.asof(d0, YIELD_GAP), y10.asof(d1, YIELD_GAP)
    r0, r1 = tips.asof(d0, YIELD_GAP), tips.asof(d1, YIELD_GAP)
    if None in (P0, P1, E0, E1, n0, n1, r0, r1):
        return None
    e = 100 * (E1 - E0) * (1 / P0 + 1 / P1) / 2
    p = 100 * (1 / P1 - 1 / P0) * (E0 + E1) / 2
    real, be = -(r1 - r0), -((n1 - r1) - (n0 - r0))
    return {"from": d0, "to": d1, "eps": e, "price": p, "real": real, "be": be,
            "blue": e + p + real + be, "gray": e + p + real,
            "eps_pct": 100 * (E1 / E0 - 1), "spx_pct": 100 * (P1 / P0 - 1),
            "y10": n1 - n0, "tips": r1 - r0, "pe0": P0 / E0, "pe1": P1 / E1}


def timing_check(fed_pe: list, spx: Series, months=None) -> dict | None:
    """市盈率到底对应哪一天？选隐含 EPS 逐月变化更平滑的那个日期。"""
    rows = fed_pe[-months:] if months else fed_pe
    out = {}
    for name, fn in (("ibes", ibes_date), ("month_end", month_end)):
        e = [log(p / float(r["pe"])) for r in rows if (p := spx.asof(fn(r["ym"]), 5))]
        if len(e) < 18:
            return None
        out[name] = 100 * statistics.pstdev(b - a for a, b in zip(e, e[1:]))
    return out
