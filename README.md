# US Equity Risk Premium Radar

美股股权风险溢价与估值周期雷达。网页：<https://weidadezhihui-cell.github.io/us-erp-monitor/>

**版本：V1.0.0，稳定生产版本（2026-12-31，代码提交 `5c16a6f`）。** 默认三线为蓝线、灰线与 TUM 红线。此后只修正数据错误和自动更新故障，不增加功能。

框架来自付鹏《高温蒸煮下的美股定价》（见知见识，2026 年 12 月）。本仓库不包含原报告与原图。

## 三条线

| 曲线 | 算法 | 数据 | 频率 |
|---|---|---|---|
| 蓝线 | 12 个月前瞻 EPS ÷ 标普 500 − 10 年期美债 | 美联储公布的 LSEG I/B/E/S 前瞻市盈率，最近几周由 FactSet 周报接续 | 股价与利率每日，盈利预期每周或每月 |
| 灰线 | 12 个月前瞻 EPS ÷ 标普 500 − 10 年期 TIPS | 同上；TIPS 用财政部官方数据，1999 至 2002 年用美联储 TIPS 曲线 | 同上 |
| 红线 | 慕尼黑工业大学（TUM）隐含市场风险溢价，2002 年起；Damodaran 与 DDM 为参考模型 | 公开指标中走势最接近原图的 ASR 综合模型，但不是同一个模型，见 [docs/RED_LINE.md](docs/RED_LINE.md) | 每月 |

口径、限制和与原图的差异见 [docs/DATA_SOURCES.md](docs/DATA_SOURCES.md)。

## 结构

```
index.html, assets/      网页（无构建步骤，不依赖外部 CDN）
scripts/sources.py       各来源的下载与解析
scripts/fetch.py         逐个来源更新 data/raw，失败时保留旧数据
scripts/model.py         三条线、红线替代模型、百分位、动因分解
scripts/insight.py       中文解读、触发器、支持与反面证据的规则
scripts/update_erp.py    入口，生成 data/erp_data.json
tests/                   离线测试
```

## 本地运行

```
pip install -r requirements.txt
python scripts/update_erp.py            # 抓取并重建
python scripts/update_erp.py --offline  # 只用已有数据重建
python -m unittest discover -s tests
python -m http.server                   # 然后打开 http://localhost:8000
```

`assets/tailwind.css` 是用 Tailwind 3.4 按 `index.html` 和 `assets/app.js` 里出现的类名生成的静态文件。增加新的样式类后要重新生成。

仅供个人研究参考，不构成投资建议。
