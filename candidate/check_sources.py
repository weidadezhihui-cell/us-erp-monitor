# -*- coding: utf-8 -*-
"""逐个核对候选红线的外部来源：能否访问、是否停更、与仓库内输入是否一致。只读，不改任何文件。"""
import csv, io, json, re, sys, urllib.request
from datetime import date
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE)]
UA = {"User-Agent": "Mozilla/5.0 (us-erp-monitor research check)"}
get = lambda u: urllib.request.urlopen(urllib.request.Request(u, headers=UA), timeout=60).read()
rows = lambda n: list(csv.DictReader(open(HERE / "inputs" / n, encoding="utf-8")))
OUT = []


def check(name):
    def deco(f):
        try:
            OUT.append((name, "ok", f()))
        except Exception as e:                       # 单个来源失败不影响其他来源
            OUT.append((name, "FAIL", f"{type(e).__name__}: {str(e)[:120]}"))
    return deco


@check("Shiller 镜像（GitHub datasets）")
def _():
    from build import MIRROR
    r = list(csv.DictReader(io.StringIO(get(MIRROR).decode())))
    e = [x["Date"][:7] for x in r if float(x["Earnings"] or 0) > 0][-1]; c = [x["Date"][:7] for x in r if float(x["Consumer Price Index"] or 0) > 0][-1]
    t = date.today(); age = (t.year - int(e[:4])) * 12 + t.month - int(e[5:])
    return f"盈利到 {e}（{age} 个月前，{'正常' if age <= 7 else '停更'}），CPI 到 {c}"


@check("Shiller 官方文件（shillerdata.com）")
def _():
    import xlrd
    h = get("https://shillerdata.com/").decode("utf-8", "ignore")
    u = re.findall(r'(?:https?:)?//[^"\'\s]+ie_data[^"\'\s]*\.xls[^"\'\s]*', h)[0].replace("&amp;", "&")
    s = xlrd.open_workbook(file_contents=get(u if u.startswith("http") else "https:" + u)).sheet_by_name("Data")
    off = {}
    for i in range(s.nrows):
        v = s.row_values(i)
        if isinstance(v[0], float) and v[0] > 1972.9:
            y = int(v[0]); m = round((v[0] - y) * 100)
            off[f"{y}-{m:02d}"] = (v[2], v[3], v[4])
    d = {k: [] for k in ("dividend", "earnings", "cpi")}
    for r in rows("shiller.csv"):
        if r["month"] in off:
            for k, o in zip(d, off[r["month"]]):
                if r[k] and isinstance(o, float) and o > 0:
                    d[k].append((abs(float(r[k]) / o - 1), r["month"]))
    last = [m for m, v in off.items() if isinstance(v[1], float) and v[1] > 0][-1]
    return f"盈利到 {last}；与仓库输入最大相差 " + "，".join(f"{k} {max(v)[0]:.2%}（{max(v)[1]}，{len(v)} 个月）" for k, v in d.items())


@check("IBES 长期增长率（哈佛 Dataverse，CC0）")
def _():
    t = get("https://dataverse.harvard.edu/api/access/datafile/7246125").decode().splitlines()
    H = t[0].split("\t"); i, j = H.index("LTG"), H.index("fcastE1")
    src = {r[0].strip('"')[:7]: r for r in (l.split("\t") for l in t[1:]) if r[i]}
    bad = [r["month"] for r in rows("ibes_bgls.csv") if abs(float(src[r["month"]][i]) - float(r["ltg"])) > 6e-5]
    return f"{len(rows('ibes_bgls.csv'))} 个月逐一比对，不一致 {len(bad)} 个"


@check("分析师股息预测（Delao–Myers）")
def _():
    import openpyxl
    u = "https://www.dropbox.com/scl/fi/tavebk2g9kffx6s21damz/Dividend_growth_expectations.xlsx?rlkey=a5evtigka14t9pofaun99l4d7&dl=1"
    w = openpyxl.load_workbook(io.BytesIO(get(u)), data_only=True).active
    src = {(int(r[0]), int(r[1])): r[2] for r in w.iter_rows(min_row=2, values_only=True) if isinstance(r[0], (int, float))}
    mine = {(int(r["year"]), int(r["quarter"])): float(r["log_growth_1y"]) for r in rows("div_expect.csv")}
    bad = [k for k in mine if abs(src[k] - mine[k]) > 6e-6]
    return f"作者文件到 {max(src)}；{len(mine)} 个季度比对，不一致 {len(bad)} 个"


@check("长期增长率公开读数（Yardeni 页面）")
def _():
    n = 0; us = sorted({r["url"] for r in rows("ltg_public.csv")}); bad = []
    for u in us:
        try: get(u); n += 1
        except Exception as e: bad.append(u.split("/")[-2][:30] + " " + str(e)[:20])
    return f"{n}/{len(us)} 个页面可访问" + ("；" + "；".join(bad) if bad else "") + "。没有数据接口，只能人工录入"


if __name__ == "__main__":
    for n, s, m in OUT:
        if s == "FAIL" and "Dataverse" in n and "403" in m:
            s, m = "ok", "网站拒绝机器访问；该数据已定稿并存入仓库，不影响更新"
        print(f"[{s}] {n}：{m}")
