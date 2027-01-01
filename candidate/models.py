# -*- coding: utf-8 -*-
"""ASR 2014 九个子模型。公式依据：Absolute Strategy Research，2014-03-04，第 4 页表 1。

只实现公式，不做平移、缩放、平滑或对齐任何图表。全部以小数计（0.05 = 5%）。
P 股价；D 过去 12 个月股息；E1..E5 未来各年每股盈利；y 10 年期美债名义收益率；g 增长率。
"""
from __future__ import annotations
import math
from statistics import median

SPREAD = 0.03   # 表 1：ROE − 股权成本 = 3%


def _solve(f, lo, hi):
    for _ in range(60):
        k = (lo + hi) / 2
        lo, hi = (k, hi) if f(k) > 0 else (lo, k)
    return (lo + hi) / 2


def gordon(P, d1):                     # d1/p
    return d1 / P


def damodaran(P, D, g, y):             # 5 年按 g 增长，之后按无风险利率永续；派现率不变
    def gap(r):
        pv = sum(D * (1 + g) ** k / (1 + r) ** k for k in range(1, 6))
        return pv + D * (1 + g) ** 5 * (1 + y) / ((r - y) * (1 + r) ** 5) - P
    return _solve(gap, y + 1e-6, y + 0.4) - y


def fed(P, E1, y):                     # e1/p − rf
    return E1 / P - y


def trend_gap(P, e_trend, real_y):     # et/p − rrf
    return e_trend / P - real_y


def residual_income(P, E0, roe, y):    # (ROE − rf) / (ROE × PE)
    return (roe - y) / (roe * P / E0)


def dcf1(P, E1, g, y):                 # P = E1(1 − g/ROE)/(re − g)，ROE = re + 3%
    return _solve(lambda r: E1 * (1 - g / (r + SPREAD)) / (r - g) - P, g + 1e-6, g + 0.4) - y


def dcf3(P, E, g, y):                  # 第 1 年、第 2–5 年、之后永续
    def gap(r):
        keep = 1 - g / (r + SPREAD)
        pv = sum(e * keep / (1 + r) ** (n + 1) for n, e in enumerate(E))
        return pv + E[-1] * (1 + g) * keep / ((r - g) * (1 + r) ** 5) - P
    return _solve(gap, g + 1e-6, g + 0.4) - y


def loglinear_end(values):
    """对数线性趋势的终点值（趋势盈利）。"""
    n = len(values); x = (n - 1) / 2
    ly = [math.log(v) for v in values]; my = sum(ly) / n
    b = sum((i - x) * (v - my) for i, v in enumerate(ly)) / sum((i - x) ** 2 for i in range(n))
    return math.exp(my + b * (n - 1 - x))


def composite(models: dict) -> float:  # 第 5–6 页：等权中位数
    return median(v for v in models.values() if v is not None)
