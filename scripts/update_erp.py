#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""更新入口：抓取 → 计算 → 自检 → 写出 data/erp_data.json。

  python scripts/update_erp.py            抓取并重建
  python scripts/update_erp.py --offline  只用已保存的原始数据重建
"""
from __future__ import annotations

import json
import logging
import sys
from datetime import date, datetime, timedelta, timezone

import insight
import model
import redline
from model import add_months, ibes_date
from store import ROOT, Series, load, load_json, load_rows

logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(message)s")
log = logging.getLogger("erp")
OUT = ROOT / "data" / "erp_data.json"

# (键, 名称, 用途, 频率, 允许的最大滞后天数, 链接)
SOURCES = [
    ("fsr", "美联储《金融稳定报告》图表数据（LSEG I/B/E/S）", "蓝线、灰线：12 个月前瞻市盈率", "月度，每半年公布", 240,
     "https://www.federalreserve.gov/publications/financial-stability-report.htm"),
    ("factset", "FactSet Earnings Insight", "蓝线、灰线：接续美联储数据之后的前瞻市盈率", "每周", 26,
     "https://insight.factset.com/topic/earnings"),
    ("spx", "标普 500 收盘价（Yahoo）", "把前瞻市盈率换算到每个交易日", "每日", 5,
     "https://finance.yahoo.com/quote/%5EGSPC/"),
    ("y10", "10 年期美债收益率（美联储 H.15、财政部）", "蓝线", "每日", 5,
     "https://www.federalreserve.gov/releases/h15/"),
    ("tips", "10 年期 TIPS 收益率（财政部）", "灰线，2003 年起", "每日", 5,
     "https://home.treasury.gov/resource-center/data-chart-center/interest-rates/TextView?type=daily_treasury_real_yield_curve"),
    ("gsw", "美联储 TIPS 收益率曲线（GSW）", "灰线，1999 至 2002 年", "历史段", None,
     "https://www.federalreserve.gov/data/tips-yield-curve-and-inflation-compensation.htm"),
    ("asr", "ASR 2014 方法重建（本站计算）", "红线（默认），1988 年起", "每月末", 35,
     "https://github.com/weidadezhihui-cell/us-erp-monitor/blob/main/docs/RED_LINE.md"),
    ("shiller", "Shiller 标普 500 盈利与股息", "默认红线：过去盈利、趋势盈利、股息", "每季，约晚三个月", 200,
     "https://shillerdata.com/"),
    ("cpi", "美国 CPI（劳工统计局，经 FRED）", "默认红线：10 年平均通胀", "每月", 80, "https://fred.stlouisfed.org/series/CPIAUCNS"),
    ("growth", "FactSet 年度盈利增长预测", "默认红线：2022 年起代替 I/B/E/S 长期增长率，两者不是同一指标", "每周", 45,
     "https://insight.factset.com/topic/earnings"),
    ("ibes", "I/B/E/S 长期增长率（Bordalo 等，哈佛 Dataverse，CC0）", "默认红线：2021 年以前的增长预测", "历史段", None,
     "https://doi.org/10.7910/DVN/WN1FE1"),
    ("tum", "慕尼黑工业大学（TUM）隐含市场风险溢价", "红线参考模型，2002 年起", "每月", 75,
     "https://www.fa.mgt.tum.de/fm/research/data/"),
    ("dam_m", "Damodaran 隐含 ERP（月度）", "红线参考模型，2008 年 9 月起", "每月", 45,
     "https://pages.stern.nyu.edu/~adamodar/New_Home_Page/home.htm"),
    ("dam_y", "Damodaran 隐含 ERP（年度）", "红线参考模型，2008 年以前；DDM 的输入", "每年", 400,
     "https://pages.stern.nyu.edu/~adamodar/New_Home_Page/datafile/histimpl.html"),
    ("hy", "ICE BofA 美国高收益债利差（FRED）", "信用利差", "每日", 6, "https://fred.stlouisfed.org/series/BAMLH0A0HYM2"),
    ("nfci", "芝加哥联储金融条件指数（FRED）", "金融条件", "每周", 14, "https://fred.stlouisfed.org/series/NFCI"),
    ("icsa", "初请失业金人数（FRED）", "就业", "每周", 14, "https://fred.stlouisfed.org/series/ICSA"),
    ("ccsa", "续请失业金人数（FRED）", "就业", "每周", 21, "https://fred.stlouisfed.org/series/CCSA"),
    ("y2", "2 年期美债收益率（美联储 H.15、财政部）", "债市是否抢跑", "每日", 6,
     "https://www.federalreserve.gov/releases/h15/"),
    ("sec", "SEC EDGAR 财务数据", "微软、谷歌、亚马逊、Meta 的资本开支与现金流", "每季", 150,
     "https://www.sec.gov/edgar/search/"),
]

RED_PERIODS = [("1999–2000", "1999-01-01", "2000-12-31"), ("2008–2009", "2008-01-01", "2009-12-31"), ("2011–2012", "2011-01-01", "2012-12-31"),
               ("2020", "2020-01-01", "2020-12-31"), ("2022 至今", "2022-01-01", "9999-12-31")]


def red_models(asr, dm, dy, tum, ddm, blue):
    """红线的四种算法。排在第一的是默认红线（ASR 方法重建）；其余是参考模型。"""
    out = []
    for key, name, short, how, s, full in (
            ("asr", "ASR 重建", "九模型中位数", "按 ASR 2014 年公开方法独立重建，不是原始数据", asr, asr),
            ("tum", "TUM", "分析师预期", "由 I/B/E/S 盈利与股息预期反推，已计入增长", tum, tum),
            ("dam", "Damodaran", "股息加回购", "由股息、回购与增长预期反推", dm, Series(list(dy.items()) + list(dm.items()))),
            ("ddm", "DDM", "只算股息", "由股息与增长预期反推，不计回购", ddm, ddm)):
        if not s:
            continue
        rng = []
        for label, a, b in RED_PERIODS:
            v = [x for d, x in full.items() if a <= d <= b]
            rng.append([label, r2(min(v)), r2(max(v))] if v else [label, None, None])
        d3 = s.dates[-4]        # 与蓝线比较时用同一段时间
        out.append({"m3": s.last - s.d[d3], "blue3": blue.asof(s.last_date) - blue.asof(d3), "y1": s.last - s.d[s.dates[-13]],
                    "v1999": full.asof("1999-12-31"), "key": key, "name": name, "short": short, "how": how, "value": round(s.last, 4), "date": s.last_date, "since": s.dates[0][:4],
                    "pct": model.percentile(s), "pct_2008": model.percentile(s.since("2008-09-01")), "m1": s.last - s.d[s.dates[-2]], "periods": rng})
    return out


def ma4(s: Series) -> Series:
    k = s.dates
    return Series((k[i], sum(s.d[x] for x in k[i - 3:i + 1]) / 4) for i in range(3, len(k)))


def r2(x):
    return None if x is None else round(x, 2)


def cloud(js):
    """四家公司合计：单季与最近四季（TTM）。只使用四家都已公布的季度。"""
    co = js["companies"]
    keys = ("cfo", "capex", "dep", "op", "ppe")
    qs = sorted(set.intersection(*(set(v[k]) for v in co.values() for k in keys)))
    tot = {k: [sum(v[k][q] for v in co.values()) for q in qs] for k in keys}
    ttm = lambda k, i: sum(tot[k][i - 3:i + 1])
    n = len(qs) - 1
    q = qs[-1]
    fcf_ttm, fcf_prev = ttm("cfo", n) - ttm("capex", n), ttm("cfo", n - 4) - ttm("capex", n - 4)
    each = []
    for name, v in co.items():
        lq = max(v["capex"])
        kk = sorted(v["capex"])
        yago = kk[kk.index(lq) - 4]
        each.append({"name": name, "q": lq[:7], "capex": v["capex"][lq], "capex_yoy": 100 * (v["capex"][lq] / v["capex"][yago] - 1),
                     "fcf": v["cfo"][lq] - v["capex"][lq], "dep_yoy": 100 * (v["dep"][lq] / v["dep"][yago] - 1),
                     "op_yoy": 100 * (v["op"][lq] / v["op"][yago] - 1)})
    d_op = ttm("op", n) - ttm("op", n - 4)
    d_ppe = tot["ppe"][n] - tot["ppe"][n - 4]
    return {"quarter": f"{q[:4]} 年 {int(q[5:7])} 月止的单季", "end": q, "fcf_q": tot["cfo"][n] - tot["capex"][n],
            "capex_q": tot["capex"][n], "capex_yoy": 100 * (tot["capex"][n] / tot["capex"][n - 4] - 1),
            "capex_share": 100 * tot["capex"][n] / tot["cfo"][n], "fcf_ttm": fcf_ttm,
            "fcf_ttm_yoy": 100 * (fcf_ttm / fcf_prev - 1) if fcf_prev > 0 else -100.0,
            "dep_yoy": 100 * (tot["dep"][n] / tot["dep"][n - 4] - 1), "op_yoy": 100 * (tot["op"][n] / tot["op"][n - 4] - 1),
            "roi_now": 100 * d_op / d_ppe,
            "roi_prev": 100 * (ttm("op", n - 1) - ttm("op", n - 5)) / (tot["ppe"][n - 1] - tot["ppe"][n - 5]) if n >= 8 else None,
            "neg": sum(e["fcf"] < 0 for e in each), "each": each,
            "spark": [[qs[i], round(tot["cfo"][i] - tot["capex"][i], 1)] for i in range(max(0, n - 9), n + 1)]}


def spark(s: Series, n=60, start=None):
    k = [d for d in s.dates if not start or d >= start]
    step = max(1, len(k) // n)
    pick = k[::-1][::step][::-1]
    return [[d, round(s.d[d], 3)] for d in pick]


CASES = [("1994-12", "1994–1995"), ("2000-03", "2000"), ("2008-11", "2008–2009"), ("2011-09", "2011–2012"),
         ("2018-12", "2018 Q4"), ("2020-03", "2020"), ("2021-12", "2022")]


def cases(blue, gray, spx, pe):
    out = []
    for ym, label in CASES:
        d = ibes_date(ym)
        p0 = spx.asof(d, 5)
        after = {}
        for k in (1, 3):
            d1 = add_months(d, 12 * k)
            p1 = spx.asof(d1, 5) if spx and d1 <= spx.last_date else None
            after[k] = r2(100 * (p1 / p0 - 1)) if p0 and p1 else None
        out.append({"label": label, "date": d, "blue": r2(blue.asof(d, 6)), "gray": r2(gray.asof(d, 6)),
                    "pe": r2(pe.asof(d, 6)), "y1": after[1], "y3": after[3]})
    return out


def build(status, now=None):
    now = now or datetime.now(timezone.utc)
    today = now.date().isoformat()
    spx, y10, y2 = load("spx"), load("y10"), load("y2")
    dfii, gsw = load("tips10"), load("tips_gsw")
    fed, fs = load_rows("fed_forward_pe"), load_rows("factset_forward_pe")
    # 2003 年起用财政部 / FRED 的官方 TIPS；此前用美联储 GSW 曲线；1999 年以前留空
    first = dfii.dates[0]
    tips = Series([(d, v) for d, v in gsw.items() if d < first] + list(dfii.items()))
    pe, eps = model.build_eps(fed, fs, spx)
    ey, blue, gray = model.build_lines(pe, eps, spx, y10, tips)

    dm, dy, ddm = load("erp_damodaran_monthly"), load("erp_damodaran_annual"), load("erp_damodaran_annual_ddm")
    dy = Series((d, v) for d, v in dy.items() if "1988-12-31" <= d < dm.dates[0])
    ddm = ddm.since("1988-12-31")

    tum, ddm_in = load("erp_tum"), load_rows("erp_ddm_inputs")
    ddm_m = model.build_ddm(ddm_in, spx, y10) if ddm_in else Series()
    asr, asr_info = redline.line(spx, y10, blue)
    reds = red_models(asr, dm, dy, tum, ddm_m, blue)
    R = reds[0]

    t = blue.last_date
    L = {"date": t, "blue": blue.last, "gray": gray.last, "red": R["value"], "red_date": R["date"], "red_model": R["key"], "ey": ey.last,
         "y10": y10.asof(t), "tips": tips.asof(t), "pe": 100 / ey.last, "eps": spx.asof(t) * ey.last / 100, "spx": spx.asof(t),
         "blue_pct": model.percentile(blue), "gray_pct": model.percentile(gray), "red_pct": R["pct"],
         "blue_since": blue.dates[0][:4], "gray_since": gray.dates[0][:4],
         "eps_date": pe.last_date}
    L["be"] = L["y10"] - L["tips"]
    W = {k: model.attribution(blue.date_asof(add_months(t, -n)), t, spx, eps, y10, tips)
         for k, n in (("1m", 1), ("3m", 3), ("12m", 12))}
    W = {k: v for k, v in W.items() if v}
    L["blue_1m"], L["gray_1m"] = (W["1m"]["blue"], W["1m"]["gray"]) if "1m" in W else (None, None)
    L["red_1m"] = R["m1"]

    hy, nfci, icsa, ccsa = load("hy_oas"), load("nfci"), load("icsa"), load("ccsa")
    i4, c4 = ma4(icsa), ma4(ccsa)
    yr = lambda s: s.since(add_months(s.last_date, -12))
    low = lambda s: min(yr(s).d.values())
    C = cloud(load_json("cloud_capex", {}))
    prior = Series((d, v) for d, v in dfii.items() if "2009-07-01" <= d <= add_months(t, -12))
    hi = max(prior.d, key=prior.d.get)
    M = {"gray": L["gray"], "tips": L["tips"], "tips_3m": L["tips"] - tips.asof(add_months(t, -3)),
         "tips_prior_high": prior.d[hi], "tips_prior_high_date": hi,
         "hy": hy.last, "hy_low": low(hy), "nfci": nfci.last, "icsa4": i4.last, "ccsa": ccsa.last,
         "icsa_vs_low": 100 * (i4.last / low(i4) - 1), "ccsa_vs_low": 100 * (c4.last / low(c4) - 1),
         "fcf_q": C["fcf_q"], "fcf_ttm": C["fcf_ttm"], "fcf_ttm_yoy": C["fcf_ttm_yoy"], "fcf_neg": C["neg"],
         "fcf_quarter": C["quarter"], "capex_share": C["capex_share"],
         "y2": y2.last, "y2_3m": y2.last - y2.asof(add_months(y2.last_date, -3)),
         "drawdown": 100 * (spx.last / max(yr(spx).d.values()) - 1)}
    trig = insight.triggers(M)
    # 每个红线模型各有一套判定与解读；网页默认用第一套（ASR 重建），切换模型时整套更换
    views = {}
    for x in reds:
        refs = [r for r in reds if r is not x]
        cushion = (L["blue_pct"] + L["gray_pct"] + x["pct"]) / 3
        tone, text = insight.state(cushion, trig)
        views[x["key"]] = {"summary": {"cushion": round(cushion), "tone": tone, "state": text},
                           "insight": insight.daily(L, W, trig, M, x, refs), "evidence": insight.evidence(L, W, M, x, refs)}

    sg, pc = insight.sg, insight.pc
    hy3 = hy.last - hy.asof(add_months(hy.last_date, -3))
    e3 = W.get("3m", {}).get("eps_pct")
    fsl = fs[-1] if fs else {}
    vs = lambda x: "接近一年低点" if x < 1 else f"比一年低点高 {x:.0f}%"
    ind = [
        {"key": "real", "title": "10Y 实际利率与灰线", "level": trig["real"], "freq": "每日", "date": t, "src": ["tips", "y10"],
         "metrics": [["10Y TIPS", pc(L["tips"]), f"三个月 {sg(M['tips_3m'])}"], ["灰线", pc(L["gray"]), f"三个月 {sg(W['3m']['gray'])}" if "3m" in W else ""],
                     ["通胀补偿", pc(L["be"]), f"一年 {sg(W['12m']['y10'] - W['12m']['tips'])}" if "12m" in W else ""]],
         "spark": spark(tips, 60, add_months(t, -36)), "spark_label": "10Y TIPS，近三年",
         "text": (f"实际利率高于 {hi[:7]} 的 {pc(prior.d[hi])}，处在 2009 年以来最高区域。" if L["tips"] > prior.d[hi] else "实际利率低于上一轮高点。")
                 + ("灰线已跌破 2%。" if L["gray"] < 2 else f"灰线离 2% 还有 {L['gray'] - 2:.2f} 个百分点。")},
        {"key": "credit", "title": "信用利差与金融条件", "level": trig["credit"], "freq": "每日 / 每周", "date": hy.last_date, "dates": f"利差 {hy.last_date}，NFCI {nfci.last_date}", "src": ["hy", "nfci"],
         "metrics": [["高收益债利差", pc(hy.last), f"三个月 {sg(hy3)}"], ["一年低点", pc(M["hy_low"]), ""],
                     ["NFCI", sg(nfci.last), "0 为历史平均，负值偏松"]],
         "spark": spark(hy, 60), "spark_label": "高收益债利差，近一年",
         "text": ("利差已到破位水平。" if hy.last >= 4.2 else "利差已离开低点，但还不是破位水平。" if hy.last - M["hy_low"] >= .5 else "信用市场没有压力迹象。")
                 + ("整体金融条件已经收紧。" if nfci.last >= 0 else "整体金融条件仍然宽松，逼政策转向的压力不足。")},
        {"key": "labor", "title": "就业与盈利预期", "level": trig["labor"], "freq": "每周", "date": icsa.last_date, "dates": f"初请 {icsa.last_date}，续请 {ccsa.last_date}，盈利预期 {L['eps_date']}", "src": ["icsa", "ccsa", "factset"],
         "metrics": [["初请四周均值", f"{i4.last / 1e4:.1f} 万", vs(M["icsa_vs_low"])],
                     ["续请", f"{ccsa.last / 1e4:.0f} 万", vs(M["ccsa_vs_low"])],
                     ["前瞻盈利预期", f"{sg(e3, 1)}%" if e3 is not None else "—", "三个月变动"]],
         "spark": spark(i4, 60, add_months(icsa.last_date, -12)), "spark_label": "初请四周均值，近一年",
         "text": ("就业已出现拐点迹象。" if trig["labor"] == "red" else "申请人数开始离开低点。" if trig["labor"] == "amber" else "就业没有出现拐点。")
                 + (f"FactSet 汇总的 {int(fsl['cy']) + 1} 年盈利增速预期为 {fsl['next_cy_growth']}%。" if fsl.get("next_cy_growth") else "")},
        {"key": "tech", "title": "云巨头资本开支与现金流", "level": trig["tech"], "freq": "每季", "date": C["end"], "src": ["sec"],
         "metrics": [["单季资本开支", f"{10 * C['capex_q']:.0f} 亿美元", f"同比 {sg(C['capex_yoy'], 0)}%"],
                     ["单季自由现金流", f"{sg(10 * C['fcf_q'], 0)} 亿美元", f"四季合计 {sg(10 * C['fcf_ttm'], 0)} 亿"],
                     ["折旧同比", f"{sg(C['dep_yoy'], 0)}%", f"营业利润同比 {sg(C['op_yoy'], 0)}%"],
                     ["增量税前回报", pc(C["roi_now"], 0), f"上一季 {pc(C['roi_prev'], 0)}" if C["roi_prev"] is not None else ""]],
         "spark": C["spark"], "spark_label": "四家合计单季自由现金流（十亿美元）", "each": C["each"],
         "text": (f"资本开支占经营现金流 {C['capex_share']:.0f}%，" + ("自由现金流已经转负。" if C["fcf_q"] < 0 else "自由现金流仍为正。")
                  + ("折旧增速快于营业利润，对利润率不利。" if C["dep_yoy"] > C["op_yoy"] else "营业利润增速仍快于折旧。"))},
    ]

    asof = {"fsr": ibes_date(fed[-1]["ym"]), "factset": fs[-1]["price_date"] if fs else None, "spx": spx.last_date, "y10": y10.last_date,
            "tips": dfii.last_date, "gsw": gsw.dates[-1] if gsw else None, "dam_m": dm.last_date, "dam_y": ddm.last_date,
            "hy": hy.last_date, "nfci": nfci.last_date, "icsa": icsa.last_date, "ccsa": ccsa.last_date, "y2": y2.last_date, "sec": C["end"],
            "tum": tum.last_date if tum else None, **red_asof(asr)}
    status = {**status, "asr": {"last_success": now.strftime("%Y-%m-%dT%H:%M:%SZ"), "error": asr_info["error"], "note": red_note(asr_info)},
              "growth": status.get("factset", {})}
    src = []
    for key, name, use, freq, lag, url in SOURCES:
        st = status.get(key, {})
        old = lag is not None and asof[key] and (date.fromisoformat(today) - date.fromisoformat(asof[key])).days > lag
        src.append({"key": key, "name": name, "use": use, "freq": freq, "url": url, "as_of": asof[key],
                    "checked": st.get("last_success"), "status": "stale" if old else "retry" if st.get("error") else "ok",
                    "error": st.get("error"), "note": st.get("note", "")})

    qa = checks(fed, fs, spx, pe, eps, blue, gray, y10, tips, dfii, gsw, W)
    qa += check_ddm(ddm_in, ddm_m) + check_asr(asr_info, blue)
    daily = blue.since(first_daily(blue))
    payload = {
        "meta": {"updated_at_utc": now.strftime("%Y-%m-%dT%H:%M:%SZ"), "trading_date": t, "blue_start": blue.dates[0],
                 "gray_start": gray.dates[0], "daily_from": daily.dates[0], "tips_official_from": first, "red_monthly_from": dm.dates[0]},
        "latest": {k: (round(v, 4) if isinstance(v, float) else v) for k, v in L.items()},
        "windows": {k: {a: (round(b, 4) if isinstance(b, float) else b) for a, b in v.items()} for k, v in W.items()},
        "paths": insight.paths_to(insight.TARGET, L),
        "views": views,
        "indicators": ind, "triggers": trig, "stages": insight.stages(L, W, M),
        "cases": cases(blue, gray, spx, pe), "red_models": reds, "red_info": red_info(asr, asr_info, today), "sources": src, "qa": qa,
        "series": {"d": [int(d.replace("-", "")) for d in blue.dates], "blue": [round(v, 3) for v in blue.d.values()],
                   "gray": [r2(gray.d.get(d)) if d in gray.d else None for d in blue.dates],
                   "red_m": [[int(d.replace("-", "")), round(v, 2)] for d, v in dm.items()],
                   "red_y": [[int(d.replace("-", "")), round(v, 2)] for d, v in dy.items()],
                   "red_asr": [[int(d.replace("-", "")), round(v, 2)] for d, v in asr.items()],
                   "red_tum": [[int(d.replace("-", "")), round(v, 2)] for d, v in tum.items()],
                   "red_ddm": [[int(d.replace("-", "")), round(v, 2)] for d, v in ddm_m.items()]},
    }
    payload["_asr"] = [(int(d.replace("-", "")), v) for d, v in asr.items()]     # 未取舍的值，只用来存档
    return payload


def first_daily(s: Series):
    """从哪一天起是连续的逐日数据（相邻间隔都不超过 8 天，容纳 2001 年 9 月休市）。"""
    k = s.dates
    i = len(k) - 1
    while i > 0 and (date.fromisoformat(k[i]) - date.fromisoformat(k[i - 1])).days <= 8:
        i -= 1
    return k[i]


def checks(fed, fs, spx, pe, eps, blue, gray, y10, tips, dfii, gsw, W):
    out = []

    def add(name, ok, detail):
        out.append({"name": name, "ok": bool(ok), "detail": detail})
    t = blue.last_date
    ey = 100 * eps.asof(t, model.EPS_GAP) / spx.asof(t)
    add("蓝线复算", abs(ey - y10.asof(t) - blue.last) < 1e-9, f"{ey:.3f} − {y10.asof(t):.2f} = {blue.last:.3f}")
    add("灰线减蓝线等于通胀补偿", abs((gray.last - blue.last) - (y10.asof(t) - tips.asof(t))) < 1e-9,
        f"{gray.last - blue.last:.2f}")
    add("动因分解相加等于总变化", all(abs(w["blue"] - (blue.asof(w["to"]) - blue.asof(w["from"]))) < 1e-6 for w in W.values()), "1、3、12 个月")
    tc = model.timing_check(fed, spx, 36)
    if tc:
        add("美联储市盈率的日期口径", tc["ibes"] < tc["month_end"],
            f"按 I/B/E/S 统计日波动 {tc['ibes']:.1f}%，按月末 {tc['month_end']:.1f}%")
    d = ibes_date(fed[-1]["ym"])
    near = [r for r in fs if abs((date.fromisoformat(r["price_date"]) - date.fromisoformat(d)).days) <= 3]
    if near and spx.asof(d, 5):
        a, b = spx.asof(d, 5) / float(fed[-1]["pe"]), spx.asof(near[0]["price_date"]) / float(near[0]["pe"])
        add("I/B/E/S 与 FactSet 接续处", abs(b / a - 1) < .03, f"前瞻 EPS {a:.1f} 与 {b:.1f}，相差 {100 * (b / a - 1):+.1f}%")
    both = [(gsw.asof(d), v) for d, v in dfii.items() if d < "2004-01-01" and gsw and d <= gsw.last_date and gsw.asof(d)]
    if len(both) > 20:
        m = sum(a - b for a, b in both) / len(both)
        add("GSW 与官方 TIPS 重叠期", abs(m) < .2, f"2003 年平均相差 {m:+.2f} 个百分点")
    return out


def check_ddm(rows, ddm):
    """重算的 DDM 与 Damodaran 公布的年末值逐年核对。"""
    ends = {d[:4]: v for d, v in ddm.items() if d[5:7] == "12"}
    e = [abs(ends[str(r["year"])] - 100 * float(r["published_ddm"])) for r in rows if str(r["year"]) in ends]
    if len(e) < 30:
        return []
    m = sum(e) / len(e)
    return [{"name": "DDM 重算与 Damodaran 公布值", "ok": m < .25, "detail": f"{len(e)} 个年末平均相差 {m:.2f} 个百分点"}]


def red_asof(asr):
    """默认红线各项输入的最新观测日。"""
    sh, cpi, g, ib = load_rows("shiller"), load("cpi_u"), redline.growth_rows(), load_rows("ibes_ltg")
    e = [r["month"] for r in sh if r["earnings"]]
    return {"asr": asr.last_date if asr else None, "shiller": model.month_end(e[-1]) if e else None,
            "cpi": model.month_end(cpi.last_date[:7]) if cpi else None, "growth": max(g)[0] if g else None,
            "ibes": model.month_end(ib[-1]["month"]) if ib else None}


def red_note(info):
    r = info.get("row")
    return "；".join(r["notes"]) if r else ""


def red_info(asr, info, today):
    """网页上要说明的事：当月中位数来自哪个子模型、用了哪一期输入、有没有延迟或回退。"""
    if not asr:
        return {"ok": False, "error": info["error"]}
    out = {"ok": info["ok"], "error": info["error"], "date": asr.last_date}
    r = info.get("row")
    if r:
        g = info["sens"]["growth"]
        out.update(mid=redline.NAMES[r["mid"]], n=r["n"], quarter=r["quarter"], cpi=r["cpi"], growth=round(100 * r["args"]["L"], 1),
                   growth_date=r["growth"], notes=r["notes"], growth_range=[r2(g[0]), r2(g[1])])
    return out


def check_asr(info, blue):
    r = info.get("row")
    if not r:
        return [{"name": "默认红线重算", "ok": False, "detail": info["error"] or "没有结果"}]
    a, m, out = r["args"], r["models"], []
    b = blue.asof(r["date"], 6)
    out.append({"name": "默认红线：美联储模型等于蓝线", "ok": abs(m["fed"] - b) < 1e-9, "detail": f"{r['date']}，{m['fed']:.3f}"})
    k = m["damodaran"] / 100 + a["y"]
    pv = sum(a["D"] * (1 + a["L"]) ** t / (1 + k) ** t for t in range(1, 6)) + a["D"] * (1 + a["L"]) ** 5 * (1 + a["y"]) / ((k - a["y"]) * (1 + k) ** 5)
    out.append({"name": "默认红线：贴现模型反推股价", "ok": abs(pv / a["P"] - 1) < 1e-6, "detail": f"{pv:,.1f} 对 {a['P']:,.1f}"})
    s = info["sens"]
    t = lambda x: f"{x[0]:.2f} 至 {x[1]:.2f}"
    out.append({"name": "默认红线：替代输入的影响范围", "ok": True,
                "detail": f"增长预测取 5% 至 30%，结果 {t(s['growth'])}；股息增长取 0 至 10%，{t(s['dividend'])}；ROE 取 12% 至 22%，{t(s['roe'])}"})
    return out


def main():
    status = load_json("_status", {})
    if "--offline" not in sys.argv:
        import fetch
        status = fetch.run()
    p = build(status)
    bad = [q for q in p["qa"] if not q["ok"]]
    for q in p["qa"]:
        log.info("%s %s：%s", "✓" if q["ok"] else "✗", q["name"], q["detail"])
    if any(q["name"] in ("蓝线复算", "灰线减蓝线等于通胀补偿", "动因分解相加等于总变化") for q in bad):
        raise SystemExit("计算自检失败，保留上一次发布的数据")
    if p["red_info"]["ok"]:
        redline.store(Series((f"{d // 10000}-{d // 100 % 100:02d}-{d % 100:02d}", v) for d, v in p.pop("_asr")))
    p.pop("_asr", None)
    OUT.write_text(json.dumps(p, ensure_ascii=False, separators=(",", ":"), allow_nan=False), encoding="utf-8")
    x = p["latest"]
    log.info("完成 %s | 蓝 %.2f 灰 %.2f 红 %.2f(%s) | PE %.1f 10Y %.2f TIPS %.2f", x["date"], x["blue"], x["gray"], x["red"],
             x["red_date"], x["pe"], x["y10"], x["tips"])


if __name__ == "__main__":
    main()
