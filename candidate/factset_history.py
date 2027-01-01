# -*- coding: utf-8 -*-
"""一次性回填：逐月读取当时公开的 FactSet Earnings Insight，只取年度盈利增长预测这一类数字。

每个月取月末以前最后一期报告，所以结果本身就是当时可得的（Point-in-Time）。结果打印为 CSV，核对后再入库。
"""
import io, re, sys, time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
import requests
from pypdf import PdfReader

UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0 Safari/537.36"}
DIRS = ("Website/Resources%20Section/Research%20Desk/Earnings%20Insight/", "Resources%20Section/Research%20Desk/Earnings%20Insight/")
HOSTS = ("advantage", "insight", "www")
CODES = {}
SENT = re.compile(r"For (?:CY |all of |calendar year )?(20\d\d),? [^.]{0,200}?-?\d+\.\d%[^.]{0,120}\.?")


def pdf(d):
    for p in DIRS:
        for h in HOSTS:
            for suf in ("",):
                u = f"https://{h}.factset.com/hubfs/{p}EarningsInsight_{d:%m%d%y}{suf}.pdf"
                try:
                    r = requests.get(u, headers=UA, timeout=40)
                except requests.RequestException as e:
                    CODES[type(e).__name__] = CODES.get(type(e).__name__, 0) + 1
                    continue
                CODES[r.status_code] = CODES.get(r.status_code, 0) + 1
                time.sleep(.15)
                if r.ok and r.content[:4] == b"%PDF":
                    return u, r.content
    return None


def month(ym):
    y, m = ym
    nxt = date(y + m // 12, m % 12 + 1, 1)
    for k in range(1, 29):
        d = nxt - timedelta(days=k)
        if d.weekday() not in (3, 4) or d > date.today():
            continue
        r = pdf(d)
        if r:
            try:
                t = re.sub(r"\s+", " ", " ".join((p.extract_text() or "") for p in PdfReader(io.BytesIO(r[1])).pages[:12]))
            except Exception as e:
                print(f"MISS {y}-{m:02d} {d} {type(e).__name__}"); continue
            s = [x.group(0) for x in SENT.finditer(t) if "earnings" in x.group(0).lower()]
            pe = re.search(r"forward 12-month P/E ratio (?:for the S&P 500 )?is (\d\d\.\d)", t)
            return f"{y}-{m:02d}", d, r[0], s, pe and pe[1]
    return f"{y}-{m:02d}", None, None, [], None


k = pdf(date(2026, 12, 18)); print("PROBE", bool(k), CODES)      # 已知存在的一期
if not k:
    raise SystemExit("已知存在的报告也取不到，停止")
a, b = int(sys.argv[1]), int(sys.argv[2])
with ThreadPoolExecutor(3) as ex:
    for ym, d, u, s, pe in ex.map(month, [(y, m) for y in range(a, b + 1) for m in range(1, 13) if (y, m) <= (2026, 12)]):
        print("ROW", ym, d, pe, (u or "")[8:16], "|", " || ".join(x[:260] for x in s[:5]))
print("CODES", CODES)
