# -*- coding: utf-8 -*-
"""默认红线（ASR 2014 方法重建）的离线测试：公式、无前视、过期、异常与回退。"""
import copy
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import fetch
import model
import redline as R
import sources as S
import store
import update_erp
from store import Series


class Formulas(unittest.TestCase):
    """每个公式都用反代或解析解核对。"""
    def test_damodaran_reprices(self):
        P, D, g, y = 1000, 20, .12, .04
        r = R.damodaran(P, D, g, y) + y
        pv = sum(D * (1 + g) ** k / (1 + r) ** k for k in range(1, 6)) + D * (1 + g) ** 5 * (1 + y) / (r - y) / (1 + r) ** 5
        self.assertAlmostEqual(pv, P, places=4)
        self.assertAlmostEqual(R.damodaran(1000, 20, .04, .04), 20 * 1.04 / 1000, places=8)

    def test_dcf(self):
        P, E, g, y = 1000, 60, .04, .04
        r = R.dcf1(P, E, g, y) + y
        self.assertAlmostEqual(E * (1 - g / (r + .03)) / (r - g), P, places=4)
        self.assertAlmostEqual(R.dcf3(1000, [60 * 1.04 ** n for n in range(5)], .04, .04), R.dcf1(1000, 60, .04, .04), places=6)

    def test_residual_trend_median(self):
        self.assertAlmostEqual(R.residual_income(1000, 50, .15, .05), .05 * (1 - .05 / .15), places=10)
        self.assertAlmostEqual(R.loglinear_end([2 * 1.01 ** i for i in range(120)]), 2 * 1.01 ** 119, places=8)
        self.assertEqual(R.composite({"a": 1, "b": None, "c": 3, "d": 2}), 2)


class Calendar(unittest.TestCase):
    def test_quarter_known(self):
        f = R.quarter_known
        self.assertEqual([f("2026-12"), f("2026-11"), f("2026-10"), f("2026-09"), f("2027-03")],
                         ["2026-09", "2026-06", "2026-06", "2026-06", "2026-12"])

    def test_month_done(self):
        self.assertTrue(R.month_done("2026-12-31")); self.assertFalse(R.month_done("2026-12-30"))
        self.assertTrue(R.month_done("2027-01-29"))          # 星期五，之后是 2 月
        self.assertFalse(R.month_done("2024-03-28"))         # 耶稣受难日休市：等 4 月 1 日再确认

    def test_report_day(self):
        self.assertEqual(R.report_day("https://x/EarningsInsight_121826.pdf"), "2026-12-18")


def real():
    """仓库里的真实输入。"""
    spx, y10 = store.load("spx"), store.load("y10")
    dfii, gsw = store.load("tips10"), store.load("tips_gsw")
    pe, eps = model.build_eps(store.load_rows("fed_forward_pe"), store.load_rows("factset_forward_pe"), spx)
    _, blue, _ = model.build_lines(pe, eps, spx, y10, dfii)
    return R.load_inputs(spx, y10, blue)


class RealData(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.X = real(); cls.rows, cls.err = R.build(cls.X)

    def cut(self, day, lag_month):
        """只留下 day 当天已经公布的数据。"""
        X = copy.copy(self.X)
        q = R.quarter_known(day[:7])
        X.sh = {m: r if m <= q else {**r, "earnings": None, "dividend": None} for m, r in self.X.sh.items()}
        X.q = [m for m in self.X.q if m <= q]
        X.cpi = {m: v for m, v in self.X.cpi.items() if m <= lag_month}
        X.ibes = {m: r for m, r in self.X.ibes.items() if m <= day[:7]}
        for k in ("growth", "spx", "y10", "blue"):
            setattr(X, k, Series((d, v) for d, v in getattr(self.X, k).items() if d <= day))
        return X

    def test_complete_months(self):
        m = [r["date"][:7] for r in self.rows]
        self.assertEqual(m[0], "1988-01")
        self.assertTrue(all(R.idx(b) - R.idx(a) == 1 for a, b in zip(m, m[1:])))
        for r in self.rows:
            self.assertEqual(r["n"], 8 if r["date"] < "2003-04" else 9)

    def test_point_in_time(self):
        """删掉当时还没公布的全部数据后，当月结果必须完全相同。"""
        by = {r["date"][:7]: r for r in self.rows}
        for m in ("1995-06", "2003-05", "2008-11", "2020-04", "2022-08", "2023-05", "2024-07", "2025-10", self.rows[-1]["date"][:7]):
            r = by[m]
            X = self.cut(r["date"], R.ym(R.idx(m) - 1))
            a, _ = R.gather(X, m, r["date"])
            self.assertAlmostEqual(100 * R.composite(R.models(**a)), r["value"], places=9, msg=m)

    def test_fed_equals_blue(self):
        r = self.rows[-1]
        self.assertAlmostEqual(r["models"]["fed"], self.X.blue.asof(r["date"]), places=9)

    def test_growth_expires(self):
        X = copy.copy(self.X); last = self.rows[-1]["date"]
        X.growth = Series((d, v) for d, v in self.X.growth.items() if d < model.add_months(last, -2))
        rows, err = R.build(X)
        self.assertLess(rows[-1]["date"], last); self.assertIn("增长预测停在", err)

    def test_earnings_one_quarter_late_then_stop(self):
        X = copy.copy(self.X); m = self.rows[-1]["date"][:7]; q = R.quarter_known(m)
        X.q = [k for k in self.X.q if k < q]
        _, info = R.gather(X, m, self.rows[-1]["date"]); self.assertIn("尚未公布", info["notes"][0])
        X.q = X.q[:-1]
        with self.assertRaises(R.Missing):
            R.gather(X, m, self.rows[-1]["date"])

    def test_cpi_late(self):
        X = copy.copy(self.X); m = "2026-06"; f = lambda k: {a: v for a, v in self.X.cpi.items() if R.idx(a) <= R.idx(m) - k}
        X.cpi = f(2); self.assertEqual(X.inflation(m)[1], ("2026-04", "CPI 用 2026-04"))
        X.cpi = f(4)
        with self.assertRaises(R.Missing):
            X.inflation(m)

    def test_line_falls_back(self):
        old = Series((r["date"], r["value"]) for r in self.rows)
        load = store.load
        X = self.X
        def run(build, saved=old):
            with mock.patch.object(R, "load", lambda n: saved if n == "erp_asr" else load(n)), mock.patch.object(R, "build", build):
                return R.line(X.spx, X.y10, X.blue)
        s, i = run(lambda _: (self.rows, None)); self.assertTrue(i["ok"])
        bad = [dict(r) for r in self.rows]; bad[100]["value"] += 1                    # 历史被改动
        s, i = run(lambda _: (bad, None)); self.assertFalse(i["ok"]); self.assertEqual(s.last, old.last); self.assertIn("历史值改动", i["error"])
        bad = [dict(r) for r in self.rows]; bad[-1]["value"] += 5                     # 最新值跳变
        s, i = run(lambda _: (bad, None)); self.assertIn("相差过大", i["error"]); self.assertEqual(s.last, old.last)
        s, i = run(lambda _: (self.rows[:-1], "缺数据")); self.assertFalse(i["ok"]); self.assertEqual(s.last_date, old.last_date)
        s, i = run(mock.Mock(side_effect=KeyError("x"))); self.assertFalse(i["ok"]); self.assertEqual(s.last, old.last)
        s, i = run(mock.Mock(side_effect=KeyError("x")), Series()); self.assertFalse(s)

    def test_no_licensed_dataset_in_repo(self):
        names = {p.name for p in store.ROOT.rglob("*.csv")}
        self.assertFalse([n for n in names if "div_expect" in n.lower() or "dividend_growth" in n.lower()])


class Payload(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.p = update_erp.build(store.load_json("_status", {}))

    def test_default_is_asr(self):
        p = self.p
        self.assertEqual([m["key"] for m in p["red_models"]], ["asr", "tum", "dam", "ddm"])
        self.assertEqual(p["latest"]["red_model"], "asr"); self.assertEqual(set(p["views"]), {"asr", "tum", "dam", "ddm"})
        self.assertEqual(p["latest"]["red_date"], p["red_models"][0]["date"])
        self.assertIn("ASR 重建", p["views"]["asr"]["insight"][0]["body"]); self.assertIn("TUM", p["views"]["asr"]["insight"][0]["alt"])
        c = p["views"]["asr"]["summary"]["cushion"]; L = p["latest"]
        self.assertEqual(c, round((L["blue_pct"] + L["gray_pct"] + p["red_models"][0]["pct"]) / 3))

    def test_sources_listed(self):
        k = {s["key"]: s for s in self.p["sources"]}
        for n in ("asr", "shiller", "cpi", "growth", "ibes"):
            self.assertTrue(k[n]["as_of"])
        self.assertIn("不是同一指标", k["growth"]["use"])

    def test_stale_is_flagged(self):
        from datetime import datetime, timezone
        d = update_erp.build({}, datetime(2027, 9, 1, tzinfo=timezone.utc))
        k = {s["key"]: s["status"] for s in d["sources"]}
        self.assertEqual({k[n] for n in ("asr", "shiller", "cpi", "growth")}, {"stale"})


class Shiller(unittest.TestCase):
    def rows(self, n=648, last_e=645):
        return [[1973 + i // 12 + (i % 12 + 1) / 100, 100 + i, 3 + i / 99 if i < last_e else "", 6 + i / 50 if i < last_e else "", 42 + i / 3, 0, 5.0] for i in range(n)]

    def test_parse(self):
        d = S.parse_shiller_rows([["Date", "P"]] + self.rows())
        self.assertEqual((len(d), d["1973-10"]["price_avg"], d["2026-12"]["earnings"]), (648, 109, None))
        with self.assertRaises(S.SourceError):
            S.parse_shiller_rows(self.rows()[:100])

    def test_rejects(self):
        good = S.parse_shiller_rows(self.rows()); saved = {}
        old = [{"month": k, **{c: "" if r[c] is None else str(r[c]) for c in S.SHILLER_FIELDS}} for k, r in good.items()]
        def run(a, b):
            with mock.patch.object(S, "shiller_official", a), mock.patch.object(S, "shiller_mirror", b), \
                    mock.patch.object(fetch, "load_rows", lambda n: old), mock.patch.object(fetch, "save_rows", lambda n, r, f: saved.update({n: r})):
                return fetch.upd_shiller()
        down = mock.Mock(side_effect=S.SourceError("x"))
        self.assertIn("核对一致", run(lambda: good, lambda: good)); self.assertIn("镜像", run(down, lambda: good))
        saved.clear()
        for f in (lambda: S.parse_shiller_rows(self.rows(648, 600)), lambda: {k: {**r, "earnings": r["earnings"] and r["earnings"] * 1.2} for k, r in good.items()}):
            with self.assertRaises(S.SourceError):
                run(f, down)
        with self.assertRaises(S.SourceError):
            run(down, down)
        self.assertFalse(saved)


if __name__ == "__main__":
    unittest.main()
