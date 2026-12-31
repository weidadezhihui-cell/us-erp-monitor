# -*- coding: utf-8 -*-
"""规则生成的中文解读。每句话都由可复算的数字触发，不调用任何 AI 接口。"""
from __future__ import annotations

FLAT = 0.10          # 变化不足 0.10 个百分点视为持平
TARGET = 2.0         # 研究参考线


def sg(x, n=2):
    return f"{x:+.{n}f}".replace("-", "−")


def pc(x, n=2):
    return f"{x:.{n}f}%".replace("-", "−")


def word(x):
    return "基本持平" if abs(x) < FLAT else ("扩大" if x > 0 else "收窄")


def blue_zone(v):
    if v < 0:
        return "inverted", "零轴以下：股票当期盈利回报低于国债"
    if v < 1:
        return "low", "贴近零轴：股票当期盈利回报只比国债略高"
    if v < 3:
        return "mid", "中低区间：有补偿，但不厚"
    if v < 5:
        return "good", "补偿较厚的区间"
    return "high", "历史高位：通常出现在危机或刚过危机之后"


def red_zone(pct):
    """红线的读法沿用原报告：计入增长预期之后还剩多少补偿。"""
    if pct < 10:
        return "已压到历史极值附近，连对未来增长的乐观预期也基本打满"
    if pct < 35:
        return "计入增长预期后补偿仍然偏低，但没有到历史极值"
    if pct < 65:
        return "计入增长预期后，补偿处在中间水平"
    return "计入增长预期后，补偿仍然较厚"


def cross_check(R, refs):
    """参考模型只用来核对红线的结论，不改变结论。"""
    if not refs:
        return ""
    t = "交叉验证：" + "；".join(f"{r['name']}（{r['short']}）{pc(r['value'])}，{r['since']} 年以来第 {r['pct']:.0f} 百分位" for r in refs) + "。"
    low = [m["pct"] < 35 for m in [R] + refs]
    return t + ("几种算法都指向补偿偏低。" if all(low) else "几种算法都没有显示补偿偏低。" if not any(low) else "几种算法结论不一，红线的信号要打折扣。")


def paths_to(target, L):
    """蓝线回到 target，单靠一个变量各需要多大变化。"""
    ey, y10 = L["ey"], L["y10"]
    need = target + y10
    if L["blue"] >= target:
        return None
    return {"target": target, "eps_pct": 100 * (need / ey - 1), "price_pct": 100 * (ey / need - 1),
            "y10_to": ey - target, "y10_chg": ey - target - y10}


def driver_sentence(a):
    parts = [("盈利预期", a["eps"]), ("股价", a["price"]), ("实际利率", a["real"]), ("通胀补偿", a["be"])]
    return "，".join(f"{n} {sg(v)}" for n, v in parts)


def driver_reading(a, trig):
    """按贡献最大的一项解释经济含义，并给出另一种可能。"""
    b = a["blue"]
    parts = {"eps": a["eps"], "price": a["price"], "real": a["real"], "be": a["be"]}
    if abs(b) < FLAT:
        up = max(parts, key=parts.get)
        dn = min(parts, key=parts.get)
        name = {"eps": "盈利预期", "price": "股价变化", "real": "实际利率", "be": "通胀补偿"}
        if parts[up] - parts[dn] < 2 * FLAT:
            return "各项都没有明显变化，蓝线横盘是真的平静。", "平静不等于安全：缓冲厚度没有改变。"
        return (f"蓝线看似没动，其实是{name[up]}（{sg(parts[up])}）与{name[dn]}（{sg(parts[dn])}）互相抵消。",
                "只看蓝线会错过这类内部换挡，要同时看灰线和分项。")
    if b > 0:
        k = max(parts, key=parts.get)
        if k == "price":
            return ("风险溢价扩大主要是股价下跌换来的，补偿变厚的同时持有人已经承受了损失。",
                    "如果盈利预期随后下修，这部分补偿会缩回去；如果盈利守住，就是估值的真实修复。")
        if k == "eps":
            return ("风险溢价扩大主要来自盈利预期上调，这是代价最小的一条再平衡路径。",
                    "要核对盈利的含金量：靠大额资本开支换来的账面盈利，不一定变成可分配的现金。")
        bad = trig.get("credit") == "red" or trig.get("labor") == "red"
        t = "实际利率回落" if k == "real" else "通胀补偿回落带动名义利率下行"
        if bad:
            return (f"风险溢价扩大主要来自{t}，但信用或就业同时恶化，更接近衰退式下行。",
                    "这种情形下盈利往往跌得更快，溢价扩大不等于机会。")
        return (f"风险溢价扩大主要来自{t}，信用与就业没有同步恶化，偏向良性。",
                "若之后初请人数或信用利差明显上升，就要改按衰退式下行理解。")
    k = min(parts, key=parts.get)
    if k == "price":
        return ("风险溢价收窄主要因为股价涨得比盈利快，市场在预支未来。",
                "如果盈利增长随后兑现，溢价会重新拉开；1995 至 1999 年就曾长期如此。")
    if k == "eps":
        return ("风险溢价收窄主要因为盈利预期下调，这是最不利的组合：回报变薄，增长也在变弱。",
                "若只是季节性下修，几周内会稳住；若连续下修，就是杀盈利的开始。")
    if k == "real":
        return ("风险溢价收窄主要因为实际利率上升，资金的真实成本变高，同时压低蓝线和灰线。",
                "若由生产率和增长推动，盈利可以跟上；若只是通胀回落而政策不松，就是被动收紧。")
    return ("风险溢价收窄主要因为市场要求更高的通胀补偿，蓝线下降而灰线变化较小。",
            "企业若能转嫁成本，真实补偿并没有同步变差；若转嫁不了，利润率会先受损。")


def triggers(m):
    """四项触发器。阈值是研究参考，不是统计检验的结果。"""
    out = {}
    g, t3 = m["gray"], m["tips_3m"]
    out["real"] = "red" if g < 2 else "amber" if g < 3 or t3 >= .3 or m["tips"] >= m["tips_prior_high"] else "green"
    out["credit"] = ("red" if m["hy"] >= 4.2 or m["nfci"] >= 0 else
                     "amber" if m["hy"] >= 3 or m["hy"] - m["hy_low"] >= .5 else "green")
    k = max(m["icsa_vs_low"], m["ccsa_vs_low"])
    out["labor"] = "red" if k >= 20 else "amber" if k >= 10 else "green"
    out["tech"] = "red" if m["fcf_ttm"] < 0 else "amber" if m["fcf_q"] < 0 or m["fcf_ttm_yoy"] <= -25 else "green"
    return out


NAMES = {"real": "实际利率与灰线", "credit": "信用利差与金融条件", "labor": "就业", "tech": "科技巨头现金流"}


def state(cushion, trig):
    red = [NAMES[k] for k, v in trig.items() if v == "red"]
    if len(red) >= 2:
        return "red", "多项风险触发：" + "、".join(red)
    if red:
        return "red", f"出现一项风险触发：{red[0]}"
    amber = sum(v == "amber" for v in trig.values())
    if cushion < 35:
        return "amber", "缓冲偏薄，尚无实质触发" if amber < 4 else "缓冲偏薄，四项全部进入观察"
    if cushion < 65:
        return "amber" if amber >= 2 else "green", "缓冲中等，" + ("多项需要观察" if amber >= 2 else "触发因素平静")
    return "green", "缓冲较厚"


def daily(L, W, trig, m, R, refs):
    """五个问题：位置、方向、动因、风险、机会。"""
    z, ztext = blue_zone(L["blue"])
    m1, m3, y1 = W.get("1m"), W.get("3m"), W.get("12m")
    out = []

    # 1 位置
    gtxt = "已跌破 2% 研究参考线，最后一层缓冲在变薄" if L["gray"] < 2 else (
        "高于 2% 参考线，真实利率口径下仍有缓冲" if L["gray"] < 4 else "真实利率口径下补偿较厚")
    out.append({"key": "Position", "title": "位置",
                "headline": f"蓝线 {pc(L['blue'])}，灰线 {pc(L['gray'])}，红线 {pc(R['value'])}",
                "body": f"蓝线处在 {L['blue_since']} 年以来第 {L['blue_pct']:.0f} 百分位，{ztext}。"
                        f"灰线处在 {L['gray_since']} 年以来第 {L['gray_pct']:.0f} 百分位，{gtxt}。"
                        f"红线（{R['name']}）处在 {R['since']} 年以来第 {R['pct']:.0f} 百分位，{red_zone(R['pct'])}"
                        + (f"；数据从 {R['since']} 年开始，不能直接与 2000 年比较。" if R["v1999"] is None else
                           f"；{'高于' if R['value'] > R['v1999'] else '低于'} 1999 年底的 {pc(R['v1999'])}。"),
                "alt": cross_check(R, refs) + "原报告使用的 ASR 综合值 2026 年 12 月底为 1.62%。"})

    # 2 方向
    if m1:
        div = m1["gray"] - m1["blue"]
        if abs(m1["blue"]) < FLAT and abs(m1["gray"]) < FLAT:
            d = "两条线近一个月都在横盘，缓冲厚度没有改变。"
        elif abs(div) < FLAT:
            d = "蓝线与灰线同步，说明通胀补偿没有明显变化，动力来自盈利、股价或实际利率。"
        elif div < 0:
            d = "灰线弱于蓝线，说明通胀补偿在下降、实际利率相对上升：名义利率表面平静，真实资金成本在变贵。"
        else:
            d = "灰线强于蓝线，说明名义利率上行里有一部分是通胀补偿，真实资金成本的压力没有蓝线显示的那么大。"
        a, b = R["m3"], R["blue3"]
        rtxt = (f"红线每月更新：截至 {R['date']} 的三个月 {sg(a)}，同期蓝线 {sg(b)}，"
                + ("红线没有明显变化。" if abs(a) < FLAT else "蓝线没有明显变化。" if abs(b) < FLAT else "方向一致。" if a * b > 0 else
                   "两者背离，分歧在增长预期或现金回报。"))
        tail = f"近三个月蓝线 {sg(m3['blue'])}、灰线 {sg(m3['gray'])}。" if m3 else ""
        out.append({"key": "Direction", "title": "方向",
                    "headline": f"近一个月蓝线{word(m1['blue'])}（{sg(m1['blue'])}），灰线{word(m1['gray'])}（{sg(m1['gray'])}）",
                    "body": d + tail + rtxt,
                    "alt": (f"拉长到一年，蓝线 {sg(y1['blue'])}、灰线 {sg(y1['gray'])}，"
                            + (f"短期横盘，一年来看在{word(y1['blue'])}。" if abs(m1["blue"]) < FLAT <= abs(y1["blue"]) else
                               "短期与长期方向一致。" if y1["blue"] * m1["blue"] > 0 else "短期与长期方向不同，先看长期。")) if y1 else ""})
        # 3 动因
        r, alt = driver_reading(m1, trig)
        ytxt = ""
        if y1:
            ytxt = (f"过去一年：前瞻盈利 {sg(y1['eps_pct'], 1)}%，标普 500 {sg(y1['spx_pct'], 1)}%，"
                    f"市盈率从 {y1['pe0']:.1f} 倍到 {y1['pe1']:.1f} 倍；10 年期美债 {sg(y1['y10'])}，"
                    f"其中实际利率 {sg(y1['tips'])}。")
        out.append({"key": "Drivers", "title": "动因", "headline": "近一个月分项贡献：" + driver_sentence(m1),
                    "body": r + ytxt, "alt": alt})

    # 4 风险
    red = [NAMES[k] for k, v in trig.items() if v == "red"]
    amb = [NAMES[k] for k, v in trig.items() if v == "amber"]
    grn = [NAMES[k] for k, v in trig.items() if v == "green"]
    if red:
        h = "已出现实质性触发：" + "、".join(red)
        b = "估值缓冲不足时，触发因素比估值本身更能决定短期走势。"
    elif L["blue"] < 1:
        h = "目前是估值缓冲薄，还不是触发"
        b = "低溢价说明容错率低，并不说明马上下跌。"
    else:
        h = "没有实质性触发"
        b = ""
    if amb:
        b += "需要观察：" + "、".join(amb) + "。"
    if grn:
        b += "保持平静：" + "、".join(grn) + "。"
    out.append({"key": "Risk", "title": "风险", "headline": h, "body": b,
                "alt": f"高收益债利差 {pc(m['hy'])}，初请四周均值" + ("处在一年低点附近" if m['icsa_vs_low'] < 2 else f"比一年低点高 {m['icsa_vs_low']:.0f}%") + "，"
                       f"四家云巨头最近一季自由现金流合计 {sg(10 * m['fcf_q'], 0)} 亿美元。"})

    # 5 机会
    p = paths_to(TARGET, L)
    if p is None:
        h = "补偿已回到参考线以上"
        b = ("这种厚度在历史上多伴随坏消息，适合分批而不是一次投入。" if z == "high" else
             "可以按正常标准挑选公司，仍要核对盈利是否被下修。")
    else:
        h = "大盘层面的补偿还不够厚" if L["blue"] < 1 else "补偿有所改善，但还没到参考线"
        b = (f"蓝线要回到 2%，单靠一项需要：盈利再涨 {p['eps_pct']:.0f}%，或 10 年期美债降到 {pc(p['y10_to'])}，"
             f"或指数下跌 {-p['price_pct']:.0f}%。现实中多半是三者合成。")
        if y1 and y1["pe1"] < y1["pe0"] * .93:
            b += ("过去一年市盈率明显回落，" + ("主要靠盈利增长消化，属于较健康的路径。" if y1["spx_pct"] > -5
                                                 else "其中股价下跌占了相当部分。"))
    out.append({"key": "Opportunity", "title": "机会", "headline": h, "body": b,
                "alt": "指数缓冲薄时，机会更多来自个别被错杀的公司；用公司自己的现金流收益率与 10 年期美债比较，再要求安全边际。"})
    return out


def evidence(L, W, m, R, refs):
    """支持与反对原报告 2027 年推演的证据，由数据自动归类。"""
    sup, con = [], []

    def add(cond, a, b):
        (sup if cond else con).append(a if cond else b)

    hi, hd = m["tips_prior_high"], m["tips_prior_high_date"]
    add(m["tips"] > hi,
        f"10 年期实际利率 {pc(m['tips'])}，已高于上一轮高点（{hd[:7]} 的 {pc(hi)}）。原报告写作时按“2% 附近”描述，压力比报告假设的更大。",
        f"10 年期实际利率 {pc(m['tips'])}，仍低于上一轮高点（{hd[:7]} 的 {pc(hi)}）。")
    add(L["gray"] < 2, f"灰线 {pc(L['gray'])}，已跌破 2%。", f"灰线 {pc(L['gray'])}，仍在 2% 以上，报告的头号预警没有触发。")
    who = f"红线（{R['name']}）{pc(R['value'])}，处在 {R['since']} 年以来第 {R['pct']:.0f} 百分位"
    add(R["pct"] < 10, who + "，接近历史极值，与报告“增长预期基本打满”的警示一致。",
        who + ("，偏低但没有到历史极值，报告“红线逼近极值”的警示在这里没有得到完全确认。" if R["pct"] < 35 else "，没有显示报告所说的极值。"))
    if abs(R["y1"]) >= FLAT:
        add(R["y1"] < 0, f"红线一年来 {sg(R['y1'])}，仍在磨低。", f"红线一年来 {sg(R['y1'])}，在回升，与报告“一路磨低”的描述相反。")
    for cond, lst, tail in ((True, sup, "接近历史极值"), (False, con, "没有到历史极值")):
        x = [f"{r['name']} {pc(r['value'])}（第 {r['pct']:.0f} 百分位）" for r in refs if (r["pct"] < 10) == cond]
        if x:
            lst.append("交叉验证：" + "、".join(x) + tail + "。")
    add(m["hy"] >= 4.2 or m["hy"] - m["hy_low"] >= .5,
        f"高收益债利差 {pc(m['hy'])}，比一年低点 {pc(m['hy_low'])} 走阔 {100 * (m['hy'] - m['hy_low']):.0f} 个基点。",
        f"高收益债利差 {pc(m['hy'])}，接近一年低点。")
    add(m["nfci"] >= 0, f"芝加哥联储金融条件指数 {sg(m['nfci'])}，已比历史平均紧。",
        f"芝加哥联储金融条件指数 {sg(m['nfci'])}，仍比历史平均宽松，离“逼宫”还远。")
    add(max(m["icsa_vs_low"], m["ccsa_vs_low"]) >= 10,
        f"初请四周均值 {m['icsa4'] / 1e4:.1f} 万，比一年低点高 {m['icsa_vs_low']:.0f}%。",
        f"初请四周均值 {m['icsa4'] / 1e4:.1f} 万，续请 {m['ccsa'] / 1e4:.0f} 万，就业没有出现拐点。")
    add(m["fcf_q"] < 0 or m["fcf_ttm_yoy"] < -25,
        f"四家云巨头 {m['fcf_quarter']}自由现金流合计 {sg(10 * m['fcf_q'], 0)} 亿美元，{m['fcf_neg']} 家为负；资本开支已占经营现金流 {m['capex_share']:.0f}%。",
        f"四家云巨头 {m['fcf_quarter']}自由现金流合计 {sg(10 * m['fcf_q'], 0)} 亿美元。")
    y1, m3 = W.get("12m"), W.get("3m")
    if m3:
        add(m3["eps_pct"] < 0, f"前瞻盈利预期三个月下修 {pc(-m3['eps_pct'], 1)}，盈利开始松动。",
            f"前瞻盈利预期三个月仍上调 {pc(m3['eps_pct'], 1)}，没有出现报告所说的盈利松动。")
    if y1:
        add(not (y1["eps_pct"] > 10 and y1["pe1"] < y1["pe0"]),
            f"过去一年盈利预期 {sg(y1['eps_pct'], 1)}%，不足以消化估值。",
            f"过去一年盈利预期 {sg(y1['eps_pct'], 1)}%，市盈率从 {y1['pe0']:.1f} 倍降到 {y1['pe1']:.1f} 倍：市场正在走“涨盈利”这条被认为门槛最高的路径。")
        be = y1["y10"] - y1["tips"]
        if y1["tips"] > .3:
            add(be < -.3 and y1["y10"] < .3,
                "实际利率上升主要来自通胀补偿回落，与报告的“被动抬升”机制一致。",
                f"过去一年实际利率 {sg(y1['tips'])}，而通胀补偿只变动 {sg(be)}：上升来自名义利率走高，不是报告描述的“通胀回落、利率不动”。")
    add(m["y2_3m"] <= -.5, f"2 年期美债三个月回落 {-100 * m['y2_3m']:.0f} 个基点，债市开始抢跑。",
        f"2 年期美债 {pc(m['y2'])}，三个月变动 {sg(m['y2_3m'])}，债市没有抢跑降息。")
    return {"support": sup, "against": con}


def stages(L, W, m):
    m3 = W.get("3m") or {}

    def c(text, met, now):
        return {"text": text, "met": bool(met), "now": now}
    e3, p3 = m3.get("eps_pct", 0), m3.get("spx_pct", 0)
    return [
        [c("10 年期美债维持在 4.5% 以上", L["y10"] >= 4.5, pc(L["y10"])),
         c("前瞻盈利预期开始下修（三个月）", e3 < 0, sg(e3, 1) + "%"),
         c("蓝线与灰线三个月各回升 0.3 以上", m3.get("blue", 0) >= .3 and m3.get("gray", 0) >= .3,
           f"{sg(m3.get('blue', 0))} / {sg(m3.get('gray', 0))}")],
        [c("初请四周均值比一年低点高 20% 以上", m["icsa_vs_low"] >= 20, f"{sg(m['icsa_vs_low'], 0)}%"),
         c("高收益债利差达到 4.2%", m["hy"] >= 4.2, pc(m["hy"])),
         c("标普 500 从一年高点回撤 15% 以上", m["drawdown"] <= -15, f"{sg(m['drawdown'], 1)}%"),
         c("2 年期美债三个月回落 50 个基点以上", m["y2_3m"] <= -.5, sg(m["y2_3m"]))],
        [c("实际利率三个月回落 40 个基点以上", m["tips_3m"] <= -.4, sg(m["tips_3m"])),
         c("盈利预期止跌回升且指数同步上涨（三个月）", e3 > 0 and p3 > 5, f"{sg(e3, 1)}% / {sg(p3, 1)}%"),
         c("蓝线回到 2% 参考线以上", L["blue"] >= 2, pc(L["blue"]))],
    ]
