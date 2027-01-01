# -*- coding: utf-8 -*-
"""默认红线：按 Absolute Strategy Research 2014 年公开方法独立重建的九模型等权中位数。

公式依据见 docs/RED_LINE.md。这不是 LSEG Datastream 的 USASERP 原始数据，部分输入是公开替代数据。
没有任何平移、缩放、平滑或对齐图表的步骤。公式内全部以小数计（0.05 = 5%）。

Point-in-Time 规则：每个月末只使用当时已经公布的数据。
  过去盈利、股息  最近一个已结束满 3 个月的季度
  CPI            上一个月（每月中旬公布）
  增长预测       2021-12 以前为 I/B/E/S 长期增长率；之后为当时 FactSet 已公布的最远年度盈利增长预测
"""
from __future__ import annotations

import math
from datetime import date, timedelta
from statistics import median

from store import Series, load, load_rows, save

ROE = 0.15          # 替代输入：ASR 用 Worldscope 的实际 ROE
SPREAD = 0.03       # 原文：ROE − 股权成本 = 3%
TREND_START = "1973-01"
DIV_START = "2003-04"   # I/B/E/S 在此以前没有股息预测，第九个模型缺失
GROWTH_GAP = 45     # FactSet 报告最多沿用 45 天
TARGET_GAP = 130    # 下一年度的预测最多沿用 130 天
IBES_END = "2021-12"
NAMES = {"gordon": "Gordon 增长", "damodaran": "Damodaran 股息率", "modified": "修正 Damodaran", "fed": "美联储模型",
         "trend": "长期趋势盈利", "trend10": "10 年趋势盈利", "residual": "剩余收益", "dcf1": "一阶段 DCF", "dcf3": "三阶段 DCF"}


# ---------- 九个公式（ASR 2014-03-04，第 4 页表 1） ----------
def _solve(f, lo, hi):
    for _ in range(60):
        k = (lo + hi) / 2
        lo, hi = (k, hi) if f(k) > 0 else (lo, k)
    return (lo + hi) / 2


def gordon(P, d1):                      # d1/p
    return d1 / P


def damodaran(P, D, g, y):              # 5 年按 g 增长，之后按无风险利率永续；派现率不变
    def gap(r):
        pv = sum(D * (1 + g) ** k / (1 + r) ** k for k in range(1, 6))
        return pv + D * (1 + g) ** 5 * (1 + y) / ((r - y) * (1 + r) ** 5) - P
    return _solve(gap, y + 1e-6, y + 0.4) - y


def fed(P, E1, y):                      # e1/p − rf
    return E1 / P - y


def trend_gap(P, e_trend, real_y):      # et/p − 实际 rf
    return e_trend / P - real_y


def residual_income(P, E0, roe, y):     # (ROE − rf) / (ROE × PE)
    return (roe - y) / (roe * P / E0)


def dcf1(P, E1, g, y):                  # P = E1(1 − g/ROE)/(re − g)，ROE = re + 3%
    return _solve(lambda r: E1 * (1 - g / (r + SPREAD)) / (r - g) - P, g + 1e-6, g + 0.4) - y


def dcf3(P, E, g, y):                   # 第 1 年、第 2–5 年、之后永续
    def gap(r):
        keep = 1 - g / (r + SPREAD)
        pv = sum(e * keep / (1 + r) ** (n + 1) for n, e in enumerate(E))
        return pv + E[-1] * (1 + g) * keep / ((r - g) * (1 + r) ** 5) - P
    return _solve(gap, g + 1e-6, g + 0.4) - y


def loglinear_end(values):
    """对数线性趋势的终点值（趋势盈利）。"""
    n = len(values)
    x = (n - 1) / 2
    ly = [math.log(v) for v in values]
    my = sum(ly) / n
    b = sum((i - x) * (v - my) for i, v in enumerate(ly)) / sum((i - x) ** 2 for i in range(n))
    return math.exp(my + b * (n - 1 - x))


# ---------- 月份与季度 ----------
def idx(ym):
    return int(ym[:4]) * 12 + int(ym[5:7]) - 1


def ym(i):
    return f"{i // 12}-{i % 12 + 1:02d}"


def quarter_known(month):
    """month 月末时，最近一个已结束满 3 个月的季度末月份。"""
    i = idx(month) - 3
    while i % 3 != 2:
        i -= 1
    return ym(i)


def month_done(d):
    """d 是否为当月最后一个工作日。遇到月末休市，下一个交易日才会确认，不会提前。"""
    n = date.fromisoformat(d) + timedelta(days=1)
    while n.weekday() > 4:
        n += timedelta(days=1)
    return n.isoformat()[:7] != d[:7]


class Missing(Exception):
    """某项必要输入缺失或过期，本月不计算。"""


class Inputs:
    """shiller：月份 → {dividend, earnings, price_avg, gs10}；cpi：月份 → 值；ibes：月份 → {ltg, eps1..3}；
    growth：[(公布日, 增长率 %)]；spx、y10、blue：日频 Series（百分数）。"""

    def __init__(self, shiller, cpi, ibes, growth, spx, y10, blue):
        self.sh, self.cpi, self.ibes = shiller, cpi, ibes
        self.growth = Series(growth)
        self.spx, self.y10, self.blue = spx, y10, blue
        self.q = [m for m in shiller if m[5:] in ("03", "06", "09", "12") and shiller[m].get("earnings")]

    def quarter(self, month):
        """应当使用的季度；官方晚一个季度时退一季并注明，更久则不计算。"""
        want = quarter_known(month)
        if want in self.q:
            return want, None
        prev = ym(idx(want) - 3)
        if prev in self.q:
            return prev, f"{want} 的季度盈利尚未公布，用 {prev}"
        raise Missing(f"季度盈利停在 {max(self.q)}")

    def inflation(self, month):
        """10 年平均通胀。当月缺少 CPI 时最多退两个月。"""
        for k in (1, 2, 3):
            a, b = ym(idx(month) - k), ym(idx(month) - k - 120)
            if a in self.cpi and b in self.cpi:
                return (self.cpi[a] / self.cpi[b]) ** 0.1 - 1, (a, f"CPI 用 {a}" if k > 1 else None)
        raise Missing(f"CPI 停在 {max(self.cpi)}")

    def forecast(self, month, d):
        """返回 (长期增长率, 第 2 年增长, 第 3 年增长, 观测日, 来源)。"""
        r = self.ibes.get(month)
        if r:
            L, e1, e2, e3 = r["ltg"], r["eps1"], r["eps2"], r["eps3"]
            return L, e2 / e1 - 1, (e3 / e2 - 1 if e3 else L), month, "ibes"
        g = self.growth.asof(d, GROWTH_GAP)
        if g is None:
            raise Missing(f"增长预测停在 {self.growth.date_asof(d) or '—'}")
        return g / 100, g / 100, g / 100, self.growth.date_asof(d), "factset"


def models(P, y, E1, D, E0, earn, tr_i, gd, L, g2, g3, infl, roe=ROE):
    """earn：自 1973 年 1 月到最近已公布季度的月度盈利；tr_i 固定为 120 个月的短趋势窗口。"""
    E = [E1, E1 * (1 + g2)]
    E += [E[1] * (1 + g3)]
    E += [E[2] * (1 + L), E[2] * (1 + L) ** 2]
    return {
        "gordon": gordon(P, D * (1 + (gd or 0))),
        "damodaran": damodaran(P, D, L, y),
        "modified": damodaran(P, D, gd, y) if gd is not None else None,
        "fed": fed(P, E1, y),
        "trend": trend_gap(P, loglinear_end(earn), y - infl),
        "trend10": trend_gap(P, loglinear_end(earn[-tr_i:]), y - infl),
        "residual": residual_income(P, E0, roe, y),
        "dcf1": dcf1(P, E1, y, y),
        "dcf3": dcf3(P, E, y, y),
    }


def composite(v):                       # 第 5–6 页：等权中位数
    return median(x for x in v.values() if x is not None)


def middle(v):
    s = sorted((x, k) for k, x in v.items() if x is not None)
    return s[len(s) // 2][1]


def gather(X: Inputs, month, d):
    """取齐某个月末的全部输入；缺少必要输入时抛出 Missing。"""
    P = X.spx.d.get(d) if d in X.spx.d else None
    notes = []
    if P is not None:
        y = X.y10.asof(d, 6)
        b = X.blue.asof(d, 6)
        if y is None:
            raise Missing("10 年期美债收益率缺失")
        y /= 100
        if b is None and month in X.ibes:       # 1988-12：蓝线尚未开始
            E1 = X.ibes[month]["eps1"]
        elif b is None:
            raise Missing("前瞻盈利缺失")
        else:
            E1 = (b / 100 + y) * P
    else:                                       # 1988 年没有日频数据，用 Shiller 月均价与月均利率
        P, y, E1 = X.sh[month]["price_avg"], X.sh[month]["gs10"] / 100, X.ibes[month]["eps1"]
    q, n = X.quarter(month)
    notes.append(n)
    infl, (cm, n) = X.inflation(month)
    notes.append(n)
    L, g2, g3, gdate, gsrc = X.forecast(month, d)
    D = X.sh[q]["dividend"]
    gd = D / X.sh[ym(idx(q) - 12)]["dividend"] - 1 if month >= DIV_START else None
    earn = [X.sh[ym(i)]["earnings"] for i in range(idx(TREND_START), idx(q) + 1)]
    return dict(P=P, y=y, E1=E1, D=D, E0=X.sh[q]["earnings"], earn=earn, tr_i=120, gd=gd, L=L, g2=g2, g3=g3, infl=infl), \
        dict(quarter=q, cpi=cm, growth=gdate, growth_src=gsrc, notes=[n for n in notes if n])


def build(X: Inputs):
    """返回 (逐月结果, 未能计算的最近月份说明)。只在月份结束后给出当月值。"""
    ends = {}
    for d in X.spx.dates:
        ends[d[:7]] = d
    last = max(ends)
    if not month_done(ends[last]):
        del ends[last]
    out, err = [], None
    for i in range(idx("1988-01"), idx(max(ends)) + 1):
        m = ym(i)
        d = ends.get(m) if m >= "1988-12" else None
        try:
            a, info = gather(X, m, d or m + "-28")
        except Missing as e:
            err = f"{m} 没有计算：{e}"
            continue
        v = models(**a)
        out.append({"date": d or m + "-28", "value": 100 * composite(v), "mid": middle(v), "n": sum(x is not None for x in v.values()),
                    "models": {k: None if x is None else 100 * x for k, x in v.items()}, **info, "args": a})
        err = None
    return out, err


def sensitivity(r):
    """替代输入取不同的值时，当月结果会落在什么范围。"""
    f = lambda **k: 100 * composite(models(**{**r["args"], **k}))
    g = [f(L=x, g2=x, g3=x) for x in (.05, .10, .15, .20, .25, .30)]
    dv = [f(gd=x) for x in (0, .03, .06, .10)] if r["args"]["gd"] is not None else [r["value"]]
    ro = [f(roe=x) for x in (.12, .15, .18, .22)]
    return {"growth": (min(g), max(g)), "dividend": (min(dv), max(dv)), "roe": (min(ro), max(ro))}


# ---------- 读入、校验、回退 ----------
def report_day(url):
    """FactSet 报告的公布日（文件名里的日期），比它引用的收盘日晚一天。"""
    s = url.rsplit("_", 1)[-1][:6]
    return f"20{s[4:]}-{s[:2]}-{s[2:4]}"


def growth_rows():
    """FactSet 已公布的最远一个年度的盈利增长预测，按公布日排列：[(公布日, %)]。

    通常 6 月至 9 月才开始公布下一年，此前最远的就是当年。已经出现过下一年之后，即使某一期只提到当年，
    也继续用下一年最近一次的数值，避免目标年度来回切换；超过 130 天没有更新则改用当期公布的年度。
    """
    rep = {}
    for r in load_rows("factset_growth_history") + load_rows("factset_forward_pe"):
        g = {int(r["cy"]) + k: float(r[c]) for k, c in ((0, "cy_growth"), (1, "next_cy_growth")) if r[c]}
        if g:
            rep[r.get("date") or report_day(r["url"])] = g
    out, best = [], None
    for d, g in sorted(rep.items()):
        y = max(g)
        if best is None or y >= best[0] or (date.fromisoformat(d) - date.fromisoformat(best[2])).days > TARGET_GAP:
            best = (y, g[y], d)
        out.append((d, best[1]))
    return out


def load_inputs(spx, y10, blue):
    num = lambda r, *k: {c: float(r[c]) if r[c] else None for c in k}
    return Inputs({r["month"]: num(r, "price_avg", "dividend", "earnings", "gs10") for r in load_rows("shiller")},
                  {d[:7]: v for d, v in load("cpi_u").items()},
                  {r["month"]: num(r, "ltg", "eps1", "eps2", "eps3") for r in load_rows("ibes_ltg")},
                  growth_rows(), spx, y10, blue)


def line(spx, y10, blue):
    """返回 (序列, 说明)。任何异常都退回上一次通过校验的序列，不会用可疑数据覆盖。"""
    old = load("erp_asr")
    try:
        X = load_inputs(spx, y10, blue)
        rows, err = build(X)
        new = Series((r["date"], round(r["value"], 4)) for r in rows)
        if len(new) < 460:
            raise ValueError(f"只算出 {len(new)} 个月")
        if old:
            if new.last_date < old.last_date:
                raise ValueError(f"只能算到 {new.last_date}，早于已发布的 {old.last_date}" + (f"（{err}）" if err else ""))
            cut = ym(idx(old.last_date) - 24)
            bad = [d for d, v in old.items() if d < cut and (d not in new.d or abs(new.d[d] - v) > .3)]
            if bad:
                raise ValueError(f"{bad[-1]} 的历史值改动超过 0.3")
        v = list(new.d.values())
        if abs(v[-1] - v[-2]) > 2 or not -2 < v[-1] < 12:
            raise ValueError(f"最新值 {v[-1]:.2f} 与上月 {v[-2]:.2f} 相差过大")
    except Exception as e:      # noqa: BLE001  红线出错不能影响蓝线、灰线
        if not old:
            return Series(), {"ok": False, "error": f"{type(e).__name__}: {e}"}
        return old, {"ok": False, "error": f"沿用上一次通过校验的结果：{e}"}
    r = rows[-1]
    return new, {"ok": err is None, "error": err, "row": r, "sens": sensitivity(r), "inputs": X}


def store(s):
    save("erp_asr", s, 4)
