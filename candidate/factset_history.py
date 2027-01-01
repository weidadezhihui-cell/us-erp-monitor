# -*- coding: utf-8 -*-
"""一次性回填：读取当时公开的 FactSet Earnings Insight，只取年度盈利增长预测这一类数字。

逐个请求并主动放慢；收到 429（请求过多）时等待，不换地址绕过。结果打印后人工核对再入库。
每个月从月末往前找第一份写明增长预测的报告，所以结果都是当时已公开的。
"""
import io, re, sys, time
from datetime import date, timedelta
import requests
from pypdf import PdfReader

UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0 Safari/537.36"}
DIRS = ("Website/Resources%20Section/Research%20Desk/Earnings%20Insight/", "Resources%20Section/Research%20Desk/Earnings%20Insight/")
SENT = re.compile(r"For (?:CY |all of |calendar year )?(20\d\d),? .{0,200}?-?\d+\.\d%")
codes = {}


def pdf(d, p):
    u = f"https://advantage.factset.com/hubfs/{p}EarningsInsight_{d:%m%d%y}.pdf"
    for wait in (20, 60, 0):
        time.sleep(1.5)
        r = requests.get(u, headers=UA, timeout=60)
        codes[r.status_code] = codes.get(r.status_code, 0) + 1
        if r.status_code != 429:
            return u if r.ok and r.content[:4] == b"%PDF" else None, r.content
        if not wait:
            raise SystemExit(f"仍然 429，停止。{codes}")
        time.sleep(wait)


def month(y, m):
    nxt = date(y + m // 12, m % 12 + 1, 1)
    for wd in (4, 3):                                # 多数在星期五；节假日前提早到星期四
        for k in range(1, 32):
            d = nxt - timedelta(days=k)
            if d.weekday() != wd or d > date.today():
                continue
            u, c = pdf(d, DIRS[0] if d.year > 2021 or wd == 4 else DIRS[0])
            if not u and d.year < 2021:
                u, c = pdf(d, DIRS[1])
            if not u:
                continue
            t = re.sub(r"\s+", " ", " ".join((p.extract_text() or "") for p in PdfReader(io.BytesIO(c)).pages[:12]))
            s = [x.group(0) for x in SENT.finditer(t) if "earnings" in x.group(0).lower()]
            if s:
                return d, s
            print("NOTEXT", d, flush=True)
    return None, []


for w in sys.argv[1:]:
    a, b = w.split(":")
    i, j = (int(x[:4]) * 12 + int(x[5:]) - 1 for x in (a, b))
    for k in range(j, i - 1, -1):                    # 从近到远，越近越重要
        d, s = month(k // 12, k % 12 + 1)
        print("ROW", f"{k // 12}-{k % 12 + 1:02d}", d, "|", " || ".join(x[-170:] if len(x) > 170 else x for x in s[:5]), flush=True)
print("CODES", codes)
