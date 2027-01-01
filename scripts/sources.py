# -*- coding: utf-8 -*-
"""公开数据来源：下载与解析。解析函数只接收文本或字节，方便离线测试。"""
from __future__ import annotations

import csv
import io
import os
import re
import time
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import requests

from store import Series

REPO_URL = "https://github.com/weidadezhihui-cell/us-erp-monitor"
UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/128.0 Safari/537.36"}


class SourceError(RuntimeError):
    pass


def get(url, headers=UA, timeout=40, tries=2, ok404=False):
    err = None
    for i in range(tries):
        try:
            r = requests.get(url, headers=headers, timeout=timeout)
            if ok404 and r.status_code in (403, 404):
                return None
            r.raise_for_status()
            return r
        except requests.RequestException as e:
            err = e
            if i + 1 < tries:
                time.sleep(3)
    host = url.split("/")[2]      # 错误信息只写主机名，避免把密钥写进日志
    code = getattr(getattr(err, "response", None), "status_code", "")
    raise SourceError(f"{host}: {type(err).__name__} {code}".strip())


# ---------- FRED 与美国财政部 ----------
def parse_fred_csv(text) -> Series:
    rows = list(csv.reader(io.StringIO(text)))
    if not rows or len(rows[0]) < 2 or "date" not in rows[0][0].lower():
        raise SourceError("FRED 返回的不是 CSV")
    out = []
    for r in rows[1:]:
        if len(r) >= 2 and r[1] not in ("", "."):
            out.append((r[0], float(r[1])))
    if not out:
        raise SourceError("FRED 返回空序列")
    return Series(out)


_fred_web_down = False


def fred(series_id, start=None) -> Series:
    """设置了 FRED_API_KEY 时用官方 API；否则试网页 CSV。

    网页 CSV 在 GitHub Actions 上经常超时，所以只试一次、12 秒为限，失败后本次运行不再重试。
    """
    global _fred_web_down
    key = os.environ.get("FRED_API_KEY", "").strip()
    if key:
        u = (f"https://api.stlouisfed.org/fred/series/observations?series_id={series_id}"
             f"&api_key={key}&file_type=json" + (f"&observation_start={start}" if start else ""))
        return Series((o["date"], float(o["value"])) for o in get(u).json()["observations"] if o["value"] not in ("", "."))
    if _fred_web_down:
        raise SourceError("FRED 网页下载不可用，需要设置 FRED_API_KEY")
    q = f"&cosd={start}" if start else ""
    try:
        return parse_fred_csv(get(f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={series_id}{q}", timeout=12, tries=1).text)
    except SourceError:
        _fred_web_down = True
        raise SourceError("FRED 网页下载不可用，需要设置 FRED_API_KEY")


H15 = ("https://www.federalreserve.gov/datadownload/Output.aspx?rel=H15&series=bf17364827e38702b42a58cf8eaa3f78"
       "&lastobs=&from=&to=&filetype=csv&label=include&layout=seriescolumn&type=package")


def parse_h15(text) -> dict:
    """美联储 H.15 固定期限国债收益率（FRED DGS 系列的原始来源）。返回 {'2Y':…, '10Y':…}。"""
    rows = list(csv.reader(io.StringIO(text)))
    h = next((i for i, r in enumerate(rows) if r and r[0] == "Time Period"), None)
    if h is None:
        raise SourceError("H.15 文件没有表头")
    out = {}
    for name, code in (("2Y", "RIFLGFCY02_N.B"), ("10Y", "RIFLGFCY10_N.B")):
        c = rows[h].index(code)
        out[name] = Series((r[0], float(r[c])) for r in rows[h + 1:] if len(r) > c and r[c] not in ("", "ND"))
    return out


def h15() -> dict:
    return parse_h15(get(H15, timeout=90).text)


def parse_treasury_csv(text, column) -> Series:
    rows = list(csv.reader(io.StringIO(text)))
    head = [h.strip().lower() for h in rows[0]] if rows else []
    if "date" not in head or column.lower() not in head:
        raise SourceError("财政部 CSV 缺少需要的列")
    i = head.index(column.lower())
    out = []
    for r in rows[1:]:
        if len(r) > i and r[i].strip():
            out.append((datetime.strptime(r[0], "%m/%d/%Y").date().isoformat(), float(r[i])))
    return Series(out)


def treasury(kind, year, column) -> Series:
    t = {"nominal": "daily_treasury_yield_curve", "real": "daily_treasury_real_yield_curve"}[kind]
    u = ("https://home.treasury.gov/resource-center/data-chart-center/interest-rates/"
         f"daily-treasury-rates.csv/{year}/all?type={t}&field_tdr_date_value={year}&page&_format=csv")
    return parse_treasury_csv(get(u).text, column)


def parse_gsw_tips(text) -> Series:
    """美联储 TIPS 收益率曲线（Gürkaynak-Sack-Wright），10 年期平价收益率 TIPSPY10。"""
    lines = text.splitlines()
    h = next((i for i, l in enumerate(lines) if l.replace('"', "").startswith("Date,")), None)
    if h is None:
        raise SourceError("GSW 文件没有表头")
    out = []
    for r in csv.DictReader(io.StringIO("\n".join(lines[h:]))):
        v = r.get("TIPSPY10", "")
        if v and v != "NA":
            out.append((r["Date"], float(v)))
    if not out:
        raise SourceError("GSW 文件没有 TIPSPY10")
    return Series(out)


def gsw_tips() -> Series:
    return parse_gsw_tips(get("https://www.federalreserve.gov/data/yield-curve-tables/feds200805.csv", timeout=90).text)


# ---------- 美联储《金融稳定报告》：I/B/E/S 前瞻市盈率 ----------
FSR = "https://www.federalreserve.gov/publications/"


def parse_fsr_index(html) -> str:
    """返回最新一期的图表数据页文件名。"""
    m = re.findall(r'href="(?:https?://www\.federalreserve\.gov)?/publications/([^"/]*accessib[^"/]*\.htm)"', html)
    if not m:
        raise SourceError("金融稳定报告目录页没有数据页链接")
    return m[0]


def parse_fsr_forward_pe(html) -> list[tuple[str, float]]:
    from bs4 import BeautifulSoup
    for t in BeautifulSoup(html, "html.parser").find_all("table"):
        rows = [[c.get_text(strip=True) for c in tr.find_all(["th", "td"])] for tr in t.find_all("tr")]
        if not rows or not any(re.search(r"forward price-to-earnings", c, re.I) for c in rows[0]):
            continue
        out = []
        for r in rows[1:]:
            m = re.match(r"(\d{4})-(\d{2})", r[0]) if r else None
            if m and len(r) > 1:
                out.append((f"{m[1]}-{m[2]}", float(r[1])))
        if len(out) >= 300 and all(4 < v < 40 for _, v in out):
            return out
    raise SourceError("金融稳定报告里没有找到前瞻市盈率表")


def fsr_latest(known_edition):
    """有新一期时返回 (文件名, [(年月, PE)])，否则返回 None。"""
    name = parse_fsr_index(get(FSR + "financial-stability-report.htm").text)
    if name == known_edition:
        return None
    return name, parse_fsr_forward_pe(get(FSR + name, timeout=90).text)


# ---------- FactSet Earnings Insight（每周公开 PDF） ----------
def parse_factset_text(text) -> dict:
    t = re.sub(r"\s+", " ", text)
    m = re.search(r"forward 12-month P/E ratio for the S&P 500 is (\d{1,2}\.\d)", t)
    if not m:
        raise SourceError("FactSet 报告里没有前瞻市盈率")
    out = {"pe": float(m[1])}
    m = re.search(r"above the closing price of ([\d,]+\.\d\d)", t)
    if m:
        out["close"] = float(m[1].replace(",", ""))
    g = {}
    for y, v in re.findall(r"For (?:CY |all of )(\d{4}),?(?: \([^)]{0,40}\),?)? [^.%]{0,160}?earnings(?: growth| decline)? of (-?\d+\.\d)%", t):
        g.setdefault(y, float(v))       # 同一年出现多次时取第一次，后面的可能是剔除某个行业的口径
    if g:
        out["cy_growth"] = g
    return out


def factset_urls(d: date):
    base = "Website/Resources%20Section/Research%20Desk/Earnings%20Insight/EarningsInsight_"
    for host in ("advantage", "insight"):
        yield f"https://{host}.factset.com/hubfs/{base}{d:%m%d%y}.pdf"


def factset_report(d: date):
    from pypdf import PdfReader
    for u in factset_urls(d):
        r = get(u, tries=1, ok404=True)
        if r is not None and r.content[:4] == b"%PDF":
            text = " ".join((p.extract_text() or "") for p in PdfReader(io.BytesIO(r.content)).pages)
            return {**parse_factset_text(text), "url": u}
    return None


def match_price_date(spx: Series, report: date, close=None):
    """报告给出收盘价时，用收盘价确认市盈率对应哪一天；否则取报告日前一个交易日。"""
    lo = (report - timedelta(days=7)).isoformat()
    cand = [(k, v) for k, v in spx.items() if lo <= k <= report.isoformat()]
    if close:
        for k, v in reversed(cand):
            if abs(v - close) < 0.06:
                return k, True
    prev = [k for k, _ in cand if k < report.isoformat()]
    return (prev[-1], False) if prev else (None, False)


# ---------- Damodaran 隐含 ERP ----------
def _num(v):
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, str) and v.strip():
        s = v.strip()
        try:
            return float(s[:-1]) / 100 if s.endswith("%") else float(s)
        except ValueError:
            return None
    return None


def _day(v):
    if isinstance(v, datetime):
        return v.date().isoformat()
    if isinstance(v, date):
        return v.isoformat()
    if isinstance(v, str):
        for f in ("%d-%b-%y", "%Y-%m-%d", "%m/%d/%Y", "%d-%b-%Y"):
            try:
                return datetime.strptime(v.strip(), f).date().isoformat()
            except ValueError:
                pass
    return None


def parse_damodaran_monthly(content) -> Series:
    from openpyxl import load_workbook
    ws = load_workbook(io.BytesIO(content), data_only=True, read_only=True)["Historical ERP"]
    rows = list(ws.iter_rows(values_only=True))
    h = next(i for i, r in enumerate(rows) if r and str(r[0]).strip().lower() == "start of month")
    c = [str(x).strip() if x else "" for x in rows[h]].index("ERP (T12m)")
    out = []
    for r in rows[h + 1:]:
        d, v = _day(r[0]), _num(r[c])
        if d and v is not None:
            out.append((d, round(v * 100, 4)))
    if len(out) < 200 or not all(1 < v < 12 for _, v in out):
        raise SourceError("Damodaran 月度表格式有变化")
    return Series(out)


def damodaran_monthly() -> Series:
    return parse_damodaran_monthly(get("https://pages.stern.nyu.edu/~adamodar/pc/implprem/ERPbymonth.xlsx").content)


def parse_damodaran_annual(rows):
    """rows：histimpl.xls 第一个工作表。返回 (FCFE 口径, DDM 口径)，日期记为年末。"""
    h = next(i for i, r in enumerate(rows) if str(r[0]).strip() == "Year")
    head = [str(x).strip() for x in rows[h]]
    cf, cd = head.index("Implied ERP (FCFE)"), head.index("Implied Premium (DDM)")
    f, d = [], []
    for r in rows[h + 1:]:
        y = _num(r[0])
        if not y or not 1960 <= y <= 2100:
            break
        for c, o in ((cf, f), (cd, d)):
            v = _num(r[c])
            if v:
                o.append((f"{int(y)}-12-31", round(v * 100, 4)))
    return Series(f), Series(d)


def damodaran_annual_rows():
    import xlrd
    s = xlrd.open_workbook(file_contents=get("https://pages.stern.nyu.edu/~adamodar/pc/datasets/histimpl.xls").content).sheet_by_index(0)
    return [s.row_values(i) for i in range(s.nrows)]


def parse_damodaran_inputs(rows):
    """只算股息的 DDM 所需输入：年末股息、增长率，以及他公布的 DDM 结果（用来核对重算）。"""
    h = next(i for i, r in enumerate(rows) if str(r[0]).strip() == "Year")
    head = [" ".join(str(x).split()) for x in rows[h]]
    c = {k: head.index(n) for k, n in (("dividends", "Dividends*"), ("smoothed_growth", "Smoothed Growth"),
                                       ("analyst_growth", "Analyst Growth Estimate"), ("published_ddm", "Implied Premium (DDM)"))}
    out = []
    for r in rows[h + 1:]:
        y = _num(r[0])
        if not y or not 1960 <= y <= 2100:
            break
        v = {k: _num(r[i]) for k, i in c.items()}
        if y >= 1988 and all(v.values()):
            out.append({"year": int(y), **{k: round(x, 6) for k, x in v.items()}})
    if len(out) < 37 or any(b["year"] - a["year"] != 1 for a, b in zip(out, out[1:])):
        raise SourceError("Damodaran 年度表的 DDM 输入不完整")
    return out


# ---------- 慕尼黑工业大学：由分析师预期反推的市场风险溢价 ----------
TUM_URL = "https://www.fa.mgt.tum.de/fileadmin/w00chf/fm/docs/icoc_time_series.csv"


def parse_tum(text) -> Series:
    """美国的 IMRP_RIM（隐含市场风险溢价），原值为小数，换算成百分数。"""
    out = [(r["date"], round(100 * float(r["IMRP_RIM"]), 4)) for r in csv.DictReader(io.StringIO(text))
           if r.get("country") == "US" and r.get("IMRP_RIM")]
    if len(out) < 290 or not all(0 < v < 12 for _, v in out):
        raise SourceError("TUM 数据格式有变化")
    return Series(out)


def tum_us() -> Series:
    return parse_tum(get(TUM_URL).content.decode("utf-8-sig"))


# ---------- Shiller 长期数据（默认红线：过去盈利、股息） ----------
SHILLER = "https://shillerdata.com/"
SHILLER_MIRROR = "https://raw.githubusercontent.com/datasets/s-and-p-500/main/data/data.csv"
SHILLER_FIELDS = ("price_avg", "dividend", "earnings", "gs10")


def parse_shiller_rows(rows) -> dict:
    """官方 ie_data.xls 的 Data 表。返回 {月份: {price_avg, dividend, earnings, cpi, gs10}}，空值为 None。"""
    out = {}
    for v in rows:
        t = _num(v[0])
        if t is None or not 1973 <= t < 2200:
            continue
        y, m = int(t), round((t - int(t)) * 100)
        if not 1 <= m <= 12:
            continue
        f = lambda x: x if isinstance(x, (int, float)) and x > 0 else None
        out[f"{y}-{m:02d}"] = {"price_avg": f(v[1]), "dividend": f(v[2]), "earnings": f(v[3]), "cpi": f(v[4]), "gs10": f(v[6])}
    return check_shiller(out)


def parse_shiller_mirror(text) -> dict:
    f = lambda x: float(x) if x and float(x) > 0 else None
    return check_shiller({r["Date"][:7]: {"price_avg": f(r["SP500"]), "dividend": f(r["Dividend"]), "earnings": f(r["Earnings"]),
                                          "cpi": f(r["Consumer Price Index"]), "gs10": f(r["Long Interest Rate"])}
                          for r in csv.DictReader(io.StringIO(text)) if r["Date"] >= "1973"})


def check_shiller(d) -> dict:
    """逐月连续、盈利与股息没有中断，否则视为格式变化。"""
    k = sorted(d)
    n = [int(x[:4]) * 12 + int(x[5:]) for x in k]
    e = [x for x in k if d[x]["earnings"] and d[x]["dividend"]]
    if len(k) < 640 or k[0] != "1973-01" or any(b - a != 1 for a, b in zip(n, n[1:])) or e != k[:len(e)]:
        raise SourceError("Shiller 数据格式有变化")
    return {x: d[x] for x in k}


def shiller_official() -> dict:
    import xlrd
    m = re.findall(r'(?:https?:)?//[^"\'\s]+ie_data[^"\'\s]*\.xls[^"\'\s]*', get(SHILLER).content.decode("utf-8", "ignore"))
    if not m:
        raise SourceError("shillerdata.com 没有找到数据文件链接")
    u = m[0].replace("&amp;", "&")
    s = xlrd.open_workbook(file_contents=get(u if u.startswith("http") else "https:" + u, timeout=90).content).sheet_by_name("Data")
    return parse_shiller_rows([s.row_values(i) for i in range(s.nrows)])


def shiller_mirror() -> dict:
    return parse_shiller_mirror(get(SHILLER_MIRROR).text)


# ---------- 标普 500 ----------
def last_closed_day(now=None) -> str:
    """纽约时间 16:30 以后才承认当天的收盘价，避免把盘中价格当成收盘价。"""
    ny = now or datetime.now(ZoneInfo("America/New_York"))
    d = ny.date() if (ny.hour, ny.minute) >= (16, 30) else ny.date() - timedelta(days=1)
    return d.isoformat()


def spx_yahoo(start) -> Series:
    import yfinance as yf
    df = yf.Ticker("^GSPC").history(start=start, auto_adjust=False)
    if df is None or df.empty:
        raise SourceError("Yahoo 没有返回标普 500 数据")
    end = last_closed_day()
    return Series((k, v) for k, v in ((i.strftime("%Y-%m-%d"), float(v)) for i, v in df["Close"].items() if v == v) if k <= end)


# ---------- SEC EDGAR：四家云巨头 ----------
COMPANIES = {"MSFT": "0000789019", "GOOGL": "0001652044", "AMZN": "0001018724", "META": "0001326801"}
TAGS = {
    "cfo": ["NetCashProvidedByUsedInOperatingActivities"],
    "capex": ["PaymentsToAcquirePropertyPlantAndEquipment", "PaymentsToAcquireProductiveAssets"],
    "dep": ["Depreciation"],
    "op": ["OperatingIncomeLoss"],
    "ppe": ["PropertyPlantAndEquipmentNet",
            "PropertyPlantAndEquipmentAndFinanceLeaseRightOfUseAssetAfterAccumulatedDepreciationAndAmortization"],
}


def _span(a, b):
    return (date.fromisoformat(b) - date.fromisoformat(a)).days


def parse_companyfacts(js, start="2023-01-01") -> dict:
    """把年初至今的累计数拆成单季。返回 {指标: {季末: 十亿美元}}。"""
    facts, out = js["facts"]["us-gaap"], {}
    for k, tags in TAGS.items():
        cum, inst = {}, {}
        for t in tags:
            for r in facts.get(t, {}).get("units", {}).get("USD", []):
                if r["end"] < start:
                    continue
                if r.get("start"):
                    cum[(r["start"], r["end"])] = r["val"]
                else:
                    inst[r["end"]] = r["val"]
        q = dict(inst)
        for (a, b), v in cum.items():
            if _span(a, b) < 100:
                q[b] = v
        for (a, b), v in cum.items():
            if _span(a, b) >= 100 and b not in q:
                prev = [e for (s, e) in cum if s == a and 80 < _span(e, b) < 100]
                if prev:
                    q[b] = v - cum[(a, prev[0])]
        out[k] = {b: round(v / 1e9, 2) for b, v in sorted(q.items())}
    return out


def sec_company(cik) -> dict:
    contact = os.environ.get("SEC_CONTACT_EMAIL", "").strip()
    ua = {"User-Agent": f"us-erp-monitor/1.0 ({contact or REPO_URL})"}
    return parse_companyfacts(get(f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json", headers=ua, timeout=60).json())
