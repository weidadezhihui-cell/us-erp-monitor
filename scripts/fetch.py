# -*- coding: utf-8 -*-
"""逐个来源更新 data/raw。任何一个来源失败都不影响其他来源，也不会清掉旧数据。"""
from __future__ import annotations

import logging
from datetime import date, datetime, timedelta, timezone

import model
import sources as S
from store import Series, load, load_json, load_rows, save, save_json, save_rows

log = logging.getLogger("erp")
START = "1988-12-01"


def _now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class Run:
    def __init__(self):
        self.status = load_json("_status", {})

    def step(self, key, fn):
        st = self.status.setdefault(key, {})
        try:
            note = fn()
            st.update(last_success=_now(), error=None, note=note or "")
            log.info("✓ %s %s", key, note or "")
        except Exception as e:  # 单一来源失败时保留旧数据并继续
            msg = str(e) if isinstance(e, S.SourceError) else f"{type(e).__name__}: {str(e)[:120]}"
            st.update(error=msg, last_error=_now())
            log.warning("✗ %s %s", key, msg)

    def done(self):
        save_json("_status", self.status)


def guard(old: Series, new: Series, jump, name):
    """最新值与上一个有效值相差过大时不采用，等人工核对。"""
    if old and new and abs(new.last - old.asof(new.last_date)) > jump:
        raise S.SourceError(f"{name} 新值 {new.last:g} 与上次 {old.asof(new.last_date):g} 相差过大，未采用")


def upd_spx():
    old = load("spx")
    full = not old or old.dates[0] > "1989-02-01" or len(old) < 9000
    start = START if full else (date.fromisoformat(old.last_date) - timedelta(days=20)).isoformat()
    alt = None
    try:
        alt = S.fred("SP500", start if not full else None)
    except S.SourceError:
        pass
    try:
        new, src = S.spx_yahoo(start), "Yahoo"
    except Exception:
        if not alt:
            raise
        new, src = alt, "FRED"
    if alt and src == "Yahoo":
        both = [d for d in new.dates if d in alt.d][-10:]
        bad = [d for d in both if abs(new.d[d] / alt.d[d] - 1) > 0.001]
        if bad:
            raise S.SourceError(f"Yahoo 与 FRED 收盘价不一致：{bad[-1]}")
        src = "Yahoo，与 FRED 核对一致" if both else src
    if any(v <= 0 for v in new.d.values()) or (old and abs(new.last / old.asof(new.last_date) - 1) > 0.25):
        raise S.SourceError("标普 500 新值异常，未采用")
    out = new if full and src != "FRED" else old.merged(new)
    end = S.last_closed_day()
    save("spx", Series((d, v) for d, v in out.items() if d <= end), 2)
    return src


_h15 = {}


def _official(tenor):
    if not _h15:
        _h15.update(S.h15())
    return _h15[tenor]


def _nominal(name, tenor, col, start):
    """历史与日常都用美联储 H.15；财政部当日公布，补上 H.15 尚未收录的最新一天。"""
    old, parts, errs = load(name), [], []
    for label, fn in (("美联储 H.15", lambda: _official(tenor).since(start)),
                      ("财政部", lambda: S.treasury("nominal", date.today().year, col))):
        try:
            parts.append((label, fn()))
        except S.SourceError as e:
            errs.append(str(e))
    if not parts:
        raise S.SourceError("；".join(errs))
    if len(parts) == 2:     # 两个官方来源互相核对
        a, b = parts[0][1], parts[1][1]
        bad = [d for d in b.dates if d in a.d and abs(a.d[d] - b.d[d]) > 0.02]
        if bad:
            raise S.SourceError(f"H.15 与财政部在 {bad[-1]} 不一致")
    new = Series()
    for _, p in parts:
        new = new.merged(p)
    guard(old, new, 1.0, name)
    save(name, Series((d, v) for d, v in old.merged(new).items() if d >= start), 2)
    return "、".join(l for l, _ in parts) + ("，互相核对一致" if len(parts) == 2 else "")


def upd_y10():
    return _nominal("y10", "10Y", "10 Yr", START)


def upd_y2():
    return _nominal("y2", "2Y", "2 Yr", (date.today() - timedelta(days=500)).isoformat())


def upd_tips():
    """财政部按年提供 10 年期 TIPS；历史不完整时逐年下载，平时只取当年。"""
    old, y = load("tips10"), date.today().year
    full = len(old) < 5500
    new = Series()
    for k in range(2003 if full else y, y + 1):
        try:
            t = S.treasury("real", k, "10 YR")
        except S.SourceError:
            if k == y and date.today().timetuple().tm_yday <= 7:
                continue        # 新年头几天，当年文件可能还是空的
            raise
        if k < y and len(t) < 240:
            raise S.SourceError(f"财政部 {k} 年 TIPS 数据不完整（{len(t)} 天）")
        new = new.merged(t)
    if len(new) < 5:        # 年初头几天，顺带核对上一年年末
        new = S.treasury("real", y - 1, "10 YR").merged(new)
    guard(old, new, 1.0, "tips10")
    save("tips10", old.merged(new), 2)
    return "财政部，2003 年起逐日" if full else "财政部"


def upd_gsw():
    if load("tips_gsw") and load("tips_gsw").dates[0] < "1999-02-01" and len(load("tips_gsw")) > 900:
        return "历史段已完整，不重复下载"
    s = S.gsw_tips()
    save("tips_gsw", Series((d, v) for d, v in s.items() if d < "2004-01-01"), 4)
    return "1999–2003"


def upd_fsr():
    rows = load_rows("fed_forward_pe")
    known = rows[-1]["edition"] if rows else None
    r = S.fsr_latest(known)
    if r is None:
        return "没有新一期"
    name, pe = r
    first = pe[0][0]
    old = {x["ym"]: float(x["pe"]) for x in rows}
    both = [(old[m], v) for m, v in pe if m in old]
    if both and sum(abs(a / b - 1) for a, b in both) / len(both) > 0.05:
        raise S.SourceError("新一期与上一期平均相差超过 5%，未采用")
    keep = [x for x in rows if x["ym"] < first]
    save_rows("fed_forward_pe", keep + [{"ym": m, "pe": f"{v:.4f}", "edition": name} for m, v in pe],
              ["ym", "pe", "edition"])
    return f"采用 {name}"


FS_FIELDS = ["price_date", "pe", "close", "date_matched", "cy", "cy_growth", "next_cy_growth", "url"]


def upd_factset():
    rows = load_rows("factset_forward_pe")
    have = {r["url"].split("_")[-1] for r in rows}
    fed = load_rows("fed_forward_pe")
    last_fed = model.ibes_date(fed[-1]["ym"]) if fed else "2026-10-15"
    spx, today = load("spx"), date.today()
    d = max(date.fromisoformat(last_fed), today - timedelta(days=100))
    added = 0
    while d <= today:
        if d.weekday() in (3, 4) and f"{d:%m%d%y}.pdf" not in have:
            r = S.factset_report(d)
            if r:
                pd_, ok = S.match_price_date(spx, d, r.get("close"))
                if not pd_:
                    raise S.SourceError("找不到市盈率对应的交易日")
                g = r.get("cy_growth", {})
                y = str(d.year)
                rows = [x for x in rows if x["price_date"] != pd_] + [{
                    "price_date": pd_, "pe": r["pe"], "close": r.get("close", ""), "date_matched": int(ok),
                    "cy": y, "cy_growth": g.get(y, ""), "next_cy_growth": g.get(str(d.year + 1), ""), "url": r["url"]}]
                added += 1
        d += timedelta(days=1)
    rows.sort(key=lambda x: x["price_date"])
    if not rows:
        raise S.SourceError("没有取到任何一期 FactSet 报告")
    for a, b in zip(rows, rows[1:]):
        if abs(float(b["pe"]) / float(a["pe"]) - 1) > 0.25:
            raise S.SourceError(f"{b['price_date']} 市盈率跳变过大，未采用")
    for a, b in zip(rows, rows[1:]):        # 同一目标年度的增长预测，一期之内不应大幅跳动
        for k in ("cy_growth", "next_cy_growth"):
            if a["cy"] == b["cy"] and a[k] != "" and b[k] != "" and abs(float(b[k]) - float(a[k])) > 10:
                raise S.SourceError(f"{b['price_date']} 盈利增长预测跳变过大，未采用")
    save_rows("factset_forward_pe", rows, FS_FIELDS)
    note = f"新增 {added} 期" if added else "没有新一期"
    return note + ("；最新一期没有读到盈利增长预测" if rows[-1]["cy_growth"] == "" and rows[-1]["next_cy_growth"] == "" else "")


def upd_shiller():
    """默认红线的过去盈利与股息。官方文件优先，公开镜像用来核对；官方不可用时才单独用镜像。"""
    old = {r["month"]: r for r in load_rows("shiller")}
    got, errs = {}, []
    for label, fn in (("官方", S.shiller_official), ("镜像", S.shiller_mirror)):
        try:
            got[label] = fn()
        except S.SourceError as e:
            errs.append(f"{label}：{e}")
        except Exception as e:
            errs.append(f"{label}：{type(e).__name__}")
    if not got:
        raise S.SourceError("；".join(errs))
    new = got.get("官方") or got["镜像"]
    last = lambda d: max(k for k, r in d.items() if r["earnings"])
    if len(got) == 2:
        a, b = got["官方"], got["镜像"]
        bad = [k for k in b if k in a and k < ym_shift(last(a), -24) and b[k]["earnings"] and abs(a[k]["earnings"] / b[k]["earnings"] - 1) > .03]
        if bad:
            raise S.SourceError(f"Shiller 官方与镜像在 {bad[-1]} 的盈利不一致，未采用")
    if old:
        prev = max(k for k, r in old.items() if r["earnings"])
        if last(new) < prev:
            raise S.SourceError(f"Shiller 盈利退回到 {last(new)}，未采用")
        bad = [k for k, r in old.items() if k < ym_shift(prev, -24) and abs(new[k]["earnings"] / float(r["earnings"]) - 1) > .05]
        if bad:
            raise S.SourceError(f"Shiller 在 {bad[-1]} 的历史盈利改动超过 5%，未采用")
    e = [new[k] for k in new if new[k]["earnings"]]
    if abs(e[-1]["earnings"] / e[-4]["earnings"] - 1) > .6 or abs(e[-1]["dividend"] / e[-4]["dividend"] - 1) > .25:
        raise S.SourceError("Shiller 最新一季变动过大，需人工核对")
    f = lambda x: "" if x is None else f"{x:.4f}".rstrip("0").rstrip(".")
    save_rows("shiller", [{"month": k, **{c: f(r[c]) for c in S.SHILLER_FIELDS}} for k, r in new.items()], ["month", *S.SHILLER_FIELDS])
    return "、".join(got) + ("，互相核对一致" if len(got) == 2 else "") + f"；盈利到 {last(new)}"


def ym_shift(ym, n):
    k = int(ym[:4]) * 12 + int(ym[5:7]) - 1 + n
    return f"{k // 12}-{k % 12 + 1:02d}"


def upd_cpi():
    old, new = load("cpi_u"), S.fred("CPIAUCNS", "1977-01-01")
    if old and (new.last_date < old.last_date or any(abs(new.d[d] / v - 1) > .005 for d, v in old.items() if d in new.d)):
        raise S.SourceError("CPI 比上次旧，或历史值有改动，未采用")
    k = new.dates
    if any(abs(new.d[b] / new.d[a] - 1) > .03 for a, b in zip(k[-24:], k[-23:])):
        raise S.SourceError("CPI 单月变动过大，未采用")
    save("cpi_u", new, 3)
    return f"到 {new.last_date[:7]}"


DDM_FIELDS = ["year", "dividends", "smoothed_growth", "analyst_growth", "published_ddm"]


def upd_dam_m():
    s = S.damodaran_monthly()
    save("erp_damodaran_monthly", s, 4)


def upd_dam_y():
    rows = S.damodaran_annual_rows()
    f, d = S.parse_damodaran_annual(rows)
    save("erp_damodaran_annual", f, 4)
    save("erp_damodaran_annual_ddm", d, 4)
    try:        # 红线替代模型的输入；读不到时沿用上一次的值，不影响现有红线
        save_rows("erp_ddm_inputs", S.parse_damodaran_inputs(rows), DDM_FIELDS)
    except (S.SourceError, ValueError) as e:
        return f"DDM 输入沿用上一次：{e}"


def upd_tum():
    old, new = load("erp_tum"), S.tum_us()
    if old and new.last_date < old.last_date:
        raise S.SourceError("TUM 数据比上一次旧，未采用")
    guard(old, new, 3.0, "TUM")
    save("erp_tum", new, 4)


def upd_fred_simple(name, sid, days):
    def f():
        start = (date.today() - timedelta(days=days)).isoformat()
        new = S.fred(sid, start)
        save(name, Series((k, v) for k, v in load(name).merged(new).items() if k >= start), 4)
    return f


def upd_sec():
    old = load_json("cloud_capex", {})
    if old.get("fetched") and (date.today() - date.fromisoformat(old["fetched"])).days < 6:
        return "每周检查一次，本次沿用"
    out = {n: S.sec_company(c) for n, c in S.COMPANIES.items()}
    for n, v in out.items():
        if any(len(v[k]) < 9 for k in S.TAGS):
            raise S.SourceError(f"{n} 财务数据不完整，未采用")
    save_json("cloud_capex", {"fetched": date.today().isoformat(), "companies": out})


def run():
    r = Run()
    r.step("spx", upd_spx)
    r.step("y10", upd_y10)
    r.step("tips", upd_tips)
    r.step("y2", upd_y2)
    r.step("gsw", upd_gsw)
    r.step("fsr", upd_fsr)
    r.step("factset", upd_factset)
    r.step("shiller", upd_shiller)
    r.step("cpi", upd_cpi)
    r.step("dam_m", upd_dam_m)
    r.step("dam_y", upd_dam_y)
    r.step("hy", upd_fred_simple("hy_oas", "BAMLH0A0HYM2", 400))
    r.step("nfci", upd_fred_simple("nfci", "NFCI", 800))
    r.step("icsa", upd_fred_simple("icsa", "ICSA", 800))
    r.step("ccsa", upd_fred_simple("ccsa", "CCSA", 800))
    r.step("sec", upd_sec)
    r.step("tum", upd_tum)
    r.done()
    return r.status

