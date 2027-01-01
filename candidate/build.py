# -*- coding: utf-8 -*-
"""生成候选红线。只读生产仓库 data/raw，只写 candidate/data，不碰任何生产文件。

python candidate/build.py            用仓库内的输入计算
python candidate/build.py --refresh  先更新 Shiller 数据镜像，再计算
"""
from __future__ import annotations
import csv, json, sys, math, urllib.request
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(ROOT / "scripts"), str(HERE)]
import models as M            # noqa: E402
from store import Series      # noqa: E402

MIRROR = "https://raw.githubusercontent.com/datasets/s-and-p-500/main/data/data.csv"
ROE = 0.15                    # 替代输入：ASR 用 Worldscope 实际 ROE
LAG = 3                       # 过去盈利、股息公布滞后，月
NAMES = {
    "gordon": "Gordon 增长", "damodaran": "Damodaran 股息率", "modified": "修正 Damodaran",
    "fed": "美联储模型", "trend": "趋势盈利收益率差", "trend10": "10 年趋势收益率差",
    "residual": "剩余收益", "dcf1": "一阶段 DCF", "dcf3": "三阶段 DCF",
}


def rows(p):
    with open(p, encoding="utf-8") as f:
        return list(csv.DictReader(f))


def refresh():
    with urllib.request.urlopen(MIRROR, timeout=30) as r:
        src = list(csv.DictReader(r.read().decode("utf-8").splitlines()))
    g = lambda x, k: "" if x[k] in ("", "0", "0.0") else ("%.4f" % float(x[k])).rstrip("0").rstrip(".")
    new = [[x["Date"][:7], g(x, "SP500"), g(x, "Dividend"), g(x, "Earnings"), g(x, "Consumer Price Index"), g(x, "Long Interest Rate")]
           for x in src if x["Date"] >= "1973"]
    old = rows(HERE / "inputs/shiller.csv")
    if len(new) < len(old) or any(float(a[4]) <= 0 for a in new if a[4]):
        raise SystemExit("镜像数据比现有的短或有异常，保留上次有效数据")
    drift = [abs(float(a[3]) / float(b["earnings"]) - 1) for a, b in zip(new, old) if a[3] and b["earnings"] and a[0] < "2020"]
    if max(drift) > 0.05:
        raise SystemExit("镜像历史盈利改动超过 5%，需人工核对")
    le = [a[0] for a in new if a[3]][-1]; t = date.today()
    if (t.year - int(le[:4])) * 12 + t.month - int(le[5:]) > 7:
        raise SystemExit(f"镜像盈利停在 {le}，已停更，保留上次有效数据")
    with open(HERE / "inputs/shiller.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f, lineterminator="\n"); w.writerow(["month", "price_avg", "dividend", "earnings", "cpi", "gs10"]); w.writerows(new)
    return len(new), new[-1][0]


def raw(name):
    return Series((r["date"], float(r["value"])) for r in rows(ROOT / f"data/raw/{name}.csv") if r["value"])


def load():
    sh = rows(HERE / "inputs/shiller.csv")
    num = lambda s: float(s) if s else None
    def fill(k):                       # 未公布的月份沿用最近一次公布值
        out, last = [], None
        for r in sh:
            last = num(r[k]) if r[k] else last
            out.append(last)
        return out
    p = json.load(open(ROOT / "data/erp_data.json", encoding="utf-8"))["series"]
    iso = lambda d: f"{d//10000}-{d//100%100:02d}-{d%100:02d}"
    return dict(
        ix={r["month"]: i for i, r in enumerate(sh)}, D=fill("dividend"), E=fill("earnings"), C=fill("cpi"),
        avg={r["month"]: (num(r["price_avg"]), num(r["gs10"])) for r in sh},
        ibes={r["month"]: r for r in rows(HERE / "inputs/ibes_bgls.csv")},
        div={(int(r["year"]), int(r["quarter"])): float(r["log_growth_1y"]) for r in rows(HERE / "inputs/div_expect.csv")},
        ltg=[(date.fromisoformat(r["date"]).toordinal(), float(r["ltg_pct"])) for r in rows(HERE / "inputs/ltg_public.csv")],
        fact=rows(ROOT / "data/raw/factset_forward_pe.csv"),
        spx=raw("spx"), y10=raw("y10"), blue=Series((iso(d), v) for d, v in zip(p["d"], p["blue"]) if v is not None))


def long_growth(X, d):
    """IBES 长期增长率：2021-12 以前用复制数据集，之后用公开文字读数，读数之间按日线性内插。"""
    r = X["ibes"].get(d[:7])
    if r:
        return float(r["ltg"])
    pts = [(date(2021, 12, 16).toordinal(), 21.3)] + X["ltg"]
    t = date.fromisoformat(d).toordinal()
    for (a, u), (b, v) in zip(pts, pts[1:]):
        if a <= t <= b:
            return (u + (v - u) * (t - a) / (b - a)) / 100
    return pts[-1][1] / 100


def div_growth(X, d):
    """上一季度的分析师股息预测；2003 年以前 IBES 没有这项数据。超出末期时沿用最后一期。"""
    y, q = int(d[:4]), (int(d[5:7]) - 1) // 3
    if q == 0:
        y, q = y - 1, 4
    k = (y, q); last = max(X["div"])
    if k > last:
        k = last
    return math.exp(X["div"][k]) - 1 if k in X["div"] else None


def point(X, d, P, y, fwd_gap):
    m = d[:7]; i = X["ix"][m] - LAG; D, E0, C = X["D"][i], X["E"][i], X["C"]
    c = X["ix"][m] - 1
    infl = (C[c] / C[c - 120]) ** 0.1 - 1              # 10 年平均通胀
    L = long_growth(X, d); gd = div_growth(X, d); r = X["ibes"].get(m)
    E1 = (fwd_gap + y) * P if fwd_gap is not None else float(r["eps1"])
    if r:
        g2 = float(r["eps2"]) / float(r["eps1"]) - 1; g3 = float(r["eps3"]) / float(r["eps2"]) - 1 if r["eps3"] else L
    else:                                               # 2022 年起：FactSet 下一年增长；没有时用 12%
        f = [x for x in X["fact"] if x["price_date"] <= d and x["next_cy_growth"]]
        g2 = g3 = float(f[-1]["next_cy_growth"]) / 100 if f else 0.12
    E = [E1, E1 * (1 + g2)]; E += [E[1] * (1 + g3)]; E += [E[2] * (1 + L), E[2] * (1 + L) ** 2]
    a = X["ix"]["1973-01"]
    return {
        "gordon": M.gordon(P, D * (1 + (gd or 0))),
        "damodaran": M.damodaran(P, D, L, y),
        "modified": M.damodaran(P, D, gd, y) if gd is not None else None,
        "fed": M.fed(P, E1, y),
        "trend": M.trend_gap(P, M.loglinear_end(X["E"][a:i + 1]), y - infl),
        "trend10": M.trend_gap(P, M.loglinear_end(X["E"][i - 119:i + 1]), y - infl),
        "residual": M.residual_income(P, E0, ROE, y),
        "dcf1": M.dcf1(P, E1, y, y),
        "dcf3": M.dcf3(P, E, y, y),
    }


def build(X=None):
    X = X or load(); ends = {}
    for d in X["spx"].dates:
        ends[d[:7]] = d
    out = []
    for m in sorted(X["ix"]):
        if m < "1988-01":
            continue
        if m in ends and m >= "1988-12" and X["y10"].asof(ends[m], 6) is not None:
            d = ends[m]; P, y = X["spx"].d[d], X["y10"].asof(d, 6) / 100
            b = X["blue"].asof(d, 6); gap = b / 100 if b is not None else None
        elif m < "1988-12":                              # 没有日频数据：用 Shiller 月均价与月均利率
            P, y = X["avg"][m]; y /= 100; d, gap = m + "-28", None
        else:
            continue
        v = point(X, d, P, y, gap)
        out.append({"date": d, "value": round(100 * M.composite(v), 3),
                    "value8": round(100 * M.composite({k: x for k, x in v.items() if k != "modified"}), 3),
                    "models": {k: (None if x is None else round(100 * x, 3)) for k, x in v.items()}})
    return out


if __name__ == "__main__":
    if "--refresh" in sys.argv:
        print("Shiller 镜像：%d 个月，到 %s" % refresh())
    s = build(); last = s[-1]
    (HERE / "data").mkdir(exist_ok=True)
    json.dump({"note": "按 ASR 2014 年公开公式、用公开数据独立重算，不是 ASR 原值", "names": NAMES, "series": s},
              open(HERE / "data/candidate.json", "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
    print(len(s), s[0]["date"], "→", last["date"], "九模型", last["value"], "八模型", last["value8"], last["models"])
