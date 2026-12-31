# -*- coding: utf-8 -*-
"""原始数据的读写。每个来源一个 CSV，抓取失败时继续使用上一次的有效数据。"""
from __future__ import annotations

import csv
import json
from bisect import bisect_right
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "data" / "raw"


class Series:
    """按日期升序的 (ISO 日期, 数值) 序列。"""

    def __init__(self, rows=()):
        d = {}
        for k, v in rows:
            if v is not None:
                d[k] = float(v)
        self.d = dict(sorted(d.items()))
        self.dates = list(self.d)

    def __len__(self):
        return len(self.dates)

    def __bool__(self):
        return bool(self.dates)

    def items(self):
        return self.d.items()

    @property
    def last_date(self):
        return self.dates[-1]

    @property
    def last(self):
        return self.d[self.dates[-1]]

    def asof(self, date, max_gap_days=None):
        """不晚于 date 的最近一个观测值；间隔超过 max_gap_days 时返回 None。"""
        i = bisect_right(self.dates, date) - 1
        if i < 0:
            return None
        k = self.dates[i]
        if max_gap_days is not None:
            from datetime import date as D
            if (D.fromisoformat(date) - D.fromisoformat(k)).days > max_gap_days:
                return None
        return self.d[k]

    def date_asof(self, date):
        i = bisect_right(self.dates, date) - 1
        return self.dates[i] if i >= 0 else None

    def since(self, date):
        return Series((k, v) for k, v in self.d.items() if k >= date)

    def merged(self, other):
        """other 覆盖同日期的旧值（官方修订）。"""
        d = dict(self.d)
        d.update(other.d)
        return Series(d.items())


def load(name) -> Series:
    p = RAW / f"{name}.csv"
    if not p.exists():
        return Series()
    with p.open(encoding="utf-8") as f:
        return Series((r["date"], float(r["value"])) for r in csv.DictReader(f))


def save(name, s: Series, digits=4):
    RAW.mkdir(parents=True, exist_ok=True)
    with (RAW / f"{name}.csv").open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["date", "value"])
        for k, v in s.items():
            w.writerow([k, f"{round(v, digits):g}" if abs(v) < 1e5 else f"{v:.0f}"])


def load_rows(name) -> list[dict]:
    p = RAW / f"{name}.csv"
    if not p.exists():
        return []
    with p.open(encoding="utf-8") as f:
        return list(csv.DictReader(f))


def save_rows(name, rows, fields):
    RAW.mkdir(parents=True, exist_ok=True)
    with (RAW / f"{name}.csv").open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fields, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def load_json(name, default):
    p = RAW / f"{name}.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else default


def save_json(name, obj):
    RAW.mkdir(parents=True, exist_ok=True)
    (RAW / f"{name}.json").write_text(
        json.dumps(obj, ensure_ascii=False, indent=1, sort_keys=True), encoding="utf-8")
