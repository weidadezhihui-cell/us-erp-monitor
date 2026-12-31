# -*- coding: utf-8 -*-
"""离线测试：解析、计算、失败降级。运行：python -m unittest discover -s tests"""
import io
import json
import sys
import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import fetch
import insight
import model
import sources as S
import store
import update_erp
from store import Series


class Parsers(unittest.TestCase):
    def test_fred(self):
        s = S.parse_fred_csv("observation_date,DGS10\n2026-12-24,5.04\n2026-12-25,\n2026-12-28,.\n2026-12-29,5.07\n")
        self.assertEqual(s.dates, ["2026-12-24", "2026-12-29"])
        with self.assertRaises(S.SourceError):
            S.parse_fred_csv("<!DOCTYPE html><html>blocked</html>")

    def test_treasury(self):
        t = 'Date,"1 Mo","2 Yr","10 Yr"\n12/30/2026,4.33,4.83,5.06\n12/29/2026,4.3,4.85,5.07\n'
        self.assertEqual(S.parse_treasury_csv(t, "10 Yr").d, {"2026-12-29": 5.07, "2026-12-30": 5.06})
        self.assertEqual(S.parse_treasury_csv('Date,"5 YR","10 YR"\n12/30/2026,2.72,2.90\n', "10 YR").last, 2.90)
        with self.assertRaises(S.SourceError):
            S.parse_treasury_csv("oops", "10 Yr")

    def test_h15(self):
        t = ('"Series Description","a","b"\n"Time Period","RIFLGFCY02_N.B","RIFLGFCY10_N.B"\n'
             '1962-01-02,,4.06\n2026-12-25,ND,ND\n2026-12-29,4.85,5.07\n')
        o = S.parse_h15(t)
        self.assertEqual((o["2Y"].d, o["10Y"].d), ({"2026-12-29": 4.85}, {"1962-01-02": 4.06, "2026-12-29": 5.07}))

    def test_gsw(self):
        t = '"Note: ..."\nSeries,Compounding\n\nDate,BETA0,TIPSPY10,TIPSY10\n1999-01-04,1,3.80,3.77\n1999-01-05,1,NA,NA\n'
        self.assertEqual(S.parse_gsw_tips(t).d, {"1999-01-04": 3.80})

    def test_fsr(self):
        rows = "".join(f"<tr><td>{1990 + i // 12}-{i % 12 + 1:02d}-01</td><td>{15 + i % 3}.5</td></tr>" for i in range(420))
        html = f"<table><tr><th>Date</th><th>Other</th></tr></table><table><tr><th>Date</th><th>Forward Price-to-Earnings Ratio</th></tr>{rows}</table>"
        out = S.parse_fsr_forward_pe(html)
        self.assertEqual((len(out), out[0]), (420, ("1990-01", 15.5)))
        with self.assertRaises(S.SourceError):
            S.parse_fsr_forward_pe("<table></table>")
        idx = '<a href="/publications/2026-november-financial-stability-report-accessibility-tables.htm">x</a><a href="/publications/2026-may-financial-stability-report-accessibility-tables.htm">'
        self.assertTrue(S.parse_fsr_index(idx).startswith("2026-november"))

    def test_factset(self):
        t = ("The forward 12-month P/E ratio for the S&P 500 is 16.9. The bottom-up target price for the S&P 500 is 9006.76, "
             "which is 25.2% above the closing price of 7196.60. For CY 2026, S&P 500 companies are expected to report year-over-year "
             "growth in earnings of 34.3% and x. For CY 2027, analysts are projecting earnings growth of 16.4% and")
        self.assertEqual(S.parse_factset_text(t), {"pe": 16.9, "close": 7196.6, "cy_growth": {"2026": 34.3, "2027": 16.4}})
        spx = Series([("2026-12-16", 6974.08), ("2026-12-17", 7196.60), ("2026-12-18", 7301.33)])
        self.assertEqual(S.match_price_date(spx, date(2026, 12, 18), 7196.60), ("2026-12-17", True))
        self.assertEqual(S.match_price_date(spx, date(2026, 12, 18)), ("2026-12-17", False))
        self.assertEqual(S.match_price_date(spx, date(2026, 12, 18), 6974.08), ("2026-12-16", True))

    def test_intraday_is_not_a_close(self):
        f = lambda h, m: S.last_closed_day(datetime(2026, 12, 31, h, m))
        self.assertEqual((f(9, 55), f(16, 29), f(16, 30), f(18, 40)), ("2026-12-30", "2026-12-30", "2026-12-31", "2026-12-31"))

    def test_damodaran(self):
        from openpyxl import Workbook
        wb = Workbook(); ws = wb.active; ws.title = "Historical ERP"
        ws.append(["Start of month", "S&P 500", "ERP (T12 m with sustainable payout)", "ERP (T12m)"])
        for i in range(210):
            ws.append([datetime(2008 + (8 + i) // 12, (8 + i) % 12 + 1, 1), 1000, .05, .04 + i / 1e5])
        ws.append(["1-Sep-24", 5600, "4.05%", "4.06%"])   # 原表真实存在的文本单元格
        b = io.BytesIO(); wb.save(b)
        s = S.parse_damodaran_monthly(b.getvalue())
        self.assertAlmostEqual(s.d["2024-09-01"], 4.06)
        self.assertAlmostEqual(s.d["2008-09-01"], 4.0)
        f, d = S.parse_damodaran_annual([["x"], ["Year", "Implied Premium (DDM)", "Implied ERP (FCFE)"], [1960.0, "", ""], [1999.0, .012, .0205], ["note", "", ""]])
        self.assertEqual((f.d, d.d), ({"1999-12-31": 2.05}, {"1999-12-31": 1.2}))

    def test_sec_ytd_to_quarter(self):
        def f(*r):
            return {"units": {"USD": [dict(zip(("start", "end", "val"), x)) if len(x) == 3 else {"end": x[0], "val": x[1]} for x in r]}}
        ytd = f(("2026-01-01", "2026-03-31", 10e9), ("2026-01-01", "2026-06-30", 25e9), ("2026-01-01", "2026-09-30", 45e9))
        js = {"facts": {"us-gaap": {"NetCashProvidedByUsedInOperatingActivities": ytd, "PropertyPlantAndEquipmentNet": f(("2026-09-30", 99e9))}}}
        o = S.parse_companyfacts(js)
        self.assertEqual(o["cfo"], {"2026-03-31": 10.0, "2026-06-30": 15.0, "2026-09-30": 20.0})
        self.assertEqual(o["ppe"], {"2026-09-30": 99.0})


class Model(unittest.TestCase):
    def test_ibes_date(self):
        self.assertEqual(model.ibes_date("2026-10"), "2026-10-15")
        self.assertEqual(model.ibes_date("2020-03"), "2020-03-19")
        self.assertEqual(model.ibes_date("2021-01"), "2021-01-14")   # 1 日是星期五

    def test_known_answer(self):
        """报告对话中的例子：盈利收益率 5%，名义 4.5%，实际 2% → 蓝 0.5，灰 3.0。"""
        spx = Series([("2026-10-15", 5000), ("2026-10-16", 4000)])
        pe, eps = model.build_eps([{"ym": "2026-10", "pe": "20"}], [], spx)
        ey, b, g = model.build_lines(pe, eps, spx, Series([("2026-10-15", 4.5)]), Series([("2026-10-15", 2.0)]))
        self.assertAlmostEqual(b.d["2026-10-15"], .5); self.assertAlmostEqual(g.d["2026-10-15"], 3.0)
        self.assertAlmostEqual(b.d["2026-10-16"], 1.75)      # EPS 沿用 250，股价 4000

    def test_no_invented_values(self):
        spx = Series([("2026-10-15", 5000), ("2026-12-31", 5000)])
        pe, eps = model.build_eps([{"ym": "2026-10", "pe": "20"}], [], spx)
        y = Series([("2026-10-15", 4.5), ("2026-12-31", 4.5)])
        _, b, g = model.build_lines(pe, eps, spx, y, Series([("2027-01-01", 2.0)]))
        self.assertEqual(b.dates, ["2026-10-15"])            # 盈利预期过旧时不再外推
        self.assertEqual(len(g), 0)                          # 没有 TIPS 就没有灰线

    def test_factset_only_after_fed(self):
        spx = Series([("2026-10-08", 100), ("2026-10-15", 100), ("2026-10-22", 100)])
        fs = [{"price_date": "2026-10-08", "pe": "10"}, {"price_date": "2026-10-22", "pe": "25"}]
        pe, _ = model.build_eps([{"ym": "2026-10", "pe": "20"}], fs, spx)
        self.assertEqual(pe.d, {"2026-10-15": 20.0, "2026-10-22": 25.0})

    def test_attribution_adds_up(self):
        k = ("2026-01-15", "2026-02-15")
        s = lambda a, b: Series([(k[0], a), (k[1], b)])
        a = model.attribution(*k, s(5000, 4500), s(250, 260), s(4.5, 4.2), s(2.0, 2.3))
        self.assertAlmostEqual(a["blue"], (100 * 260 / 4500 - 4.2) - (100 * 250 / 5000 - 4.5))
        self.assertAlmostEqual(a["gray"], (100 * 260 / 4500 - 2.3) - (100 * 250 / 5000 - 2.0))
        self.assertGreater(a["price"], 0); self.assertLess(a["real"], 0); self.assertGreater(a["be"], 0)


class Insight(unittest.TestCase):
    base = dict(gray=3.5, tips=2, tips_3m=0, tips_prior_high=2.5, hy=2.8, hy_low=2.7, nfci=-.5, icsa_vs_low=1, ccsa_vs_low=1,
                fcf_q=10, fcf_ttm=100, fcf_ttm_yoy=0)

    def test_triggers(self):
        t = lambda **k: insight.triggers({**self.base, **k})
        self.assertEqual(set(t().values()), {"green"})
        self.assertEqual(t(gray=1.9)["real"], "red"); self.assertEqual(t(gray=2.5)["real"], "amber")
        self.assertEqual(t(hy=4.2)["credit"], "red"); self.assertEqual(t(nfci=.1)["credit"], "red")
        self.assertEqual(t(icsa_vs_low=25)["labor"], "red"); self.assertEqual(t(fcf_q=-1)["tech"], "amber")

    def test_driver_reading_picks_cause(self):
        w = lambda **k: {**dict(eps=0, price=0, real=0, be=0), **k, "blue": sum(k.values())}
        ok, bad = {"credit": "green", "labor": "green"}, {"credit": "red", "labor": "green"}
        self.assertIn("股价下跌", insight.driver_reading(w(price=.8), ok)[0])
        self.assertIn("盈利预期上调", insight.driver_reading(w(eps=.8), ok)[0])
        self.assertIn("良性", insight.driver_reading(w(real=.8), ok)[0])
        self.assertIn("衰退", insight.driver_reading(w(real=.8), bad)[0])
        self.assertIn("实际利率上升", insight.driver_reading(w(real=-.8), ok)[0])
        self.assertIn("盈利预期下调", insight.driver_reading(w(eps=-.8), ok)[0])
        self.assertIn("互相抵消", insight.driver_reading(w(eps=.5, real=-.5), ok)[0])

    def test_paths(self):
        p = insight.paths_to(2.5, {"ey": 5.0, "y10": 4.5, "blue": .5})
        self.assertAlmostEqual(p["eps_pct"], 40); self.assertAlmostEqual(p["price_pct"], -28.5714, 3); self.assertAlmostEqual(p["y10_to"], 2.5)
        self.assertIsNone(insight.paths_to(2, {"ey": 7, "y10": 4, "blue": 3}))


class Degrade(unittest.TestCase):
    """来源全部失败时，旧数据一个字节都不能变，页面状态要如实显示。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        import shutil
        shutil.copytree(store.RAW, Path(self.tmp.name) / "raw")
        self.p = mock.patch.object(store, "RAW", Path(self.tmp.name) / "raw"); self.p.start()

    def tearDown(self):
        self.p.stop(); self.tmp.cleanup()

    def files(self):
        return {f.name: f.read_bytes() for f in store.RAW.iterdir() if f.name != "_status.json"}

    def test_all_sources_down(self):
        before = self.files()
        fetch._h15.clear()
        boom = mock.Mock(side_effect=S.SourceError("example.com: ConnectionError"))
        with mock.patch.object(S, "get", boom), mock.patch.object(S, "spx_yahoo", boom):
            st = fetch.run()
        self.assertEqual(before, self.files())
        self.assertTrue(st["spx"]["error"] and st["y10"]["error"] and st["fsr"]["error"])
        p = update_erp.build(st)
        self.assertEqual({x["key"]: x["status"] for x in p["sources"]}["spx"] in ("retry", "stale"), True)

    def test_stale_flag(self):
        p = update_erp.build({}, datetime.fromisoformat("2028-01-01T00:00:00+00:00"))
        st = {x["key"]: x["status"] for x in p["sources"]}
        self.assertEqual(st["spx"], "stale"); self.assertEqual(st["dam_m"], "stale"); self.assertEqual(st["gsw"], "ok")

    def test_reject_jump(self):
        old = store.load("y10")
        with mock.patch.object(S, "h15", return_value={"10Y": Series([(old.last_date, 9.9)]), "2Y": Series()}), \
                mock.patch.object(S, "treasury", side_effect=S.SourceError("x")):
            with self.assertRaises(S.SourceError):
                fetch._h15.clear()
                fetch.upd_y10()
        self.assertEqual(store.load("y10").d, old.d)

    def test_official_sources_disagree(self):
        old = store.load("y10")
        fetch._h15.clear()
        with mock.patch.object(S, "h15", return_value={"10Y": Series([(old.last_date, 5.00)]), "2Y": Series()}), \
                mock.patch.object(S, "treasury", return_value=Series([(old.last_date, 5.06)])):
            with self.assertRaises(S.SourceError):
                fetch.upd_y10()
        self.assertEqual(store.load("y10").d, old.d)

    def test_each_indicator_shows_its_own_date(self):
        i = {x["key"]: x for x in update_erp.build({})["indicators"]}
        for key, names in (("credit", ("hy_oas", "nfci")), ("labor", ("icsa", "ccsa"))):
            for n in names:
                self.assertIn(store.load(n).last_date, i[key]["dates"])

    def test_payload_is_strict_json(self):
        p = update_erp.build({})
        json.dumps(p, allow_nan=False)
        self.assertTrue(all(q["ok"] for q in p["qa"]), p["qa"])
        n = len(p["series"]["d"])
        self.assertEqual((n, n), (len(p["series"]["blue"]), len(p["series"]["gray"])))
        self.assertEqual(p["series"]["d"], sorted(p["series"]["d"]))
        first = next(d for d, g in zip(p["series"]["d"], p["series"]["gray"]) if g is not None)
        self.assertGreaterEqual(first, 19990101)              # 1999 年以前灰线必须留空


class RedModels(unittest.TestCase):
    """红线的两个替代模型。"""
    ROW = {"year": 2025, "dividends": 78.51, "smoothed_growth": .0461, "analyst_growth": .105, "published_ddm": .0169}

    def test_implied_premium_solves_price(self):
        p, d, rf, g = 6845.5, 78.51, .0418, .105
        k = model.implied_premium(p, d, rf, g) + rf
        pv = sum(d * (1 + g) ** t / (1 + k) ** t for t in range(1, 6)) + d * (1 + g) ** 5 * (1 + rf) / ((k - rf) * (1 + k) ** 5)
        self.assertAlmostEqual(pv, p, places=3)
        self.assertAlmostEqual(100 * (k - rf), 1.59, places=2)
        # 增长率等于无风险利率时退化为戈登模型：溢价 = 下一年股息率
        self.assertAlmostEqual(model.implied_premium(100, 2, .04, .04), .0208, places=6)

    def test_growth_choice(self):
        self.assertEqual(model.ddm_growth({**self.ROW, "year": 1999}), .0461)
        self.assertEqual(model.ddm_growth({**self.ROW, "year": 2000}), .105)

    def test_no_look_ahead(self):
        rows = [{**self.ROW, "year": 2024, "dividends": 70}, self.ROW]
        spx = Series([("2025-11-28", 6800), ("2025-12-30", 6800), ("2025-12-31", 6800), ("2026-01-30", 6800)])
        y10 = Series([(d, 4.0) for d in spx.dates])
        s = model.build_ddm(rows, spx, y10)
        self.assertEqual(s.dates, ["2025-11-28", "2025-12-31", "2026-01-30"])       # 每月只取最后一个交易日
        self.assertLess(s.d["2025-11-28"], s.d["2025-12-31"])                       # 11 月只能用 2024 年末的股息
        self.assertEqual(s.d["2025-12-31"], s.d["2026-01-30"])

    def test_red_reading(self):
        """红线的读法与证据归类：极值算支持，回升算反面证据，参考模型只作交叉验证。"""
        self.assertIn("基本打满", insight.red_zone(5)); self.assertIn("没有到历史极值", insight.red_zone(20))
        a = {"name": "TUM", "short": "分析师预期", "value": 3.2, "since": "2002", "pct": 19}
        b = {"name": "DDM", "short": "只算股息", "value": 1.4, "since": "1988", "pct": 70}
        self.assertIn("都指向补偿偏低", insight.cross_check(a, [{**b, "pct": 7}]))
        self.assertIn("结论不一", insight.cross_check(a, [b]))

    def test_tum(self):
        head = "country,date,currency,ICOC_RIM,IMRP_RIM\n"
        rows = "".join(f"US,{2000 + i // 12}-{i % 12 + 1:02d}-15,USD,0.08,0.0323\n" for i in range(295))
        s = S.parse_tum(head + "DE,2026-11-30,EUR,0.09,0.07\n" + rows)
        self.assertEqual((len(s), s.last), (295, 3.23))
        with self.assertRaises(S.SourceError):
            S.parse_tum("<html></html>")

    def test_inputs_failure_keeps_default_red(self):
        """替代模型的输入读不到时，默认红线照常更新。"""
        saved = {}
        with mock.patch.object(S, "damodaran_annual_rows", return_value=[]), \
                mock.patch.object(S, "parse_damodaran_annual", return_value=(Series([("2025-12-31", 4.23)]), Series([("2025-12-31", 1.69)]))), \
                mock.patch.object(S, "parse_damodaran_inputs", side_effect=S.SourceError("x")), \
                mock.patch.object(fetch, "save", side_effect=lambda n, s, d: saved.update({n: s.last})), \
                mock.patch.object(fetch, "save_rows", side_effect=AssertionError):
            note = fetch.upd_dam_y()
        self.assertEqual(saved["erp_damodaran_annual"], 4.23)
        self.assertIn("沿用", note)

    def test_page_data(self):
        """默认红线是 TUM；每个模型各有一套解读；DDM 重算与公布值吻合；没有数据的时期留空。"""
        p = update_erp.build(store.load_json("_status", {}))
        m = {x["key"]: x for x in p["red_models"]}
        self.assertEqual(p["red_models"][0]["key"], "tum")
        self.assertEqual((m["tum"]["value"], m["tum"]["date"]), (p["latest"]["red"], p["latest"]["red_date"]))
        self.assertEqual(set(p["views"]), {"tum", "dam", "ddm"})
        L = p["latest"]
        for k, v in p["views"].items():
            self.assertIn(insight.pc(m[k]["value"]), v["insight"][0]["headline"])
            self.assertIn(f"红线（{m[k]['name']}）", v["insight"][0]["body"])
            self.assertEqual(v["summary"]["cushion"], round((L["blue_pct"] + L["gray_pct"] + m[k]["pct"]) / 3))
        self.assertIsNone(m["tum"]["periods"][0][1])
        self.assertTrue(next(q for q in p["qa"] if q["name"].startswith("DDM"))["ok"])


if __name__ == "__main__":
    unittest.main()
