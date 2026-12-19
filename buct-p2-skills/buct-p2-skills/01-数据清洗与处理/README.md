# scientific-data-cleaning

一个面向科研数据清洗的 Agent Skill：给混乱的实验宽表做**可复核、可复跑**的清洗，并交付与结果表一致的质量报告。

## 适用

- 数据清洗与标准化（缺失值、异常哨兵、重复记录、格式/单位转换）
- 需要字段级规则、审计轨迹、质量报告的研究数据交付
- 需要"不插补、不凭空补数"的合规清洗

不适用：统计建模与假设检验、图表美化、数据库运维、实验方案设计。

## 依赖

- Python 3.8+，仅标准库（`csv/json/re/hashlib/os`）。
- SQLite 用内置 `sqlite3`；`.xlsx/.xlsm` 需要 openpyxl（可选，缺失时该表会被跳过并如实记录）。

## 快速开始

```bash
python3 scripts/case_probe.py --case /input/case.json --input-dir /input
python3 scripts/clean_tables.py --case /input/case.json --out /app/output
python3 scripts/verify_contract.py --case /input/case.json --result /app/output/result.json
```

自测（不需要平台案例）：

```bash
python3 scripts/clean_tables.py --self-test
```

## 产物

| 文件 | 内容 |
|---|---|
| `cleaned_<table>.csv` | 清洗后的表，UTF-8，规范单位 |
| `flags_<table>.jsonl` | 逐单元格审计（原值/分类/动作/源行号） |
| `rules.json` | 字段规则、token 分类表、单位换算因子 |
| `quality_report.json` | 字段级缺失率/异常数/重复组/转换数/越界数 + 一致性校验 |
| `audit_trail.json` | 重复组明细与 flag 文件索引 |
| `result.json` | 契约输出（case_id + output_contract 字段 + 证据/不确定性/变更记录） |

## R8

Run python3 -B auto.py --in INPUT --out OUTPUT for automatic cleaning and verification.
Use separate directories. See SKILL.md for manual review and REPORT.md for validation.
Measurement rules load from rules.json or the workorder. Invalid and out-of-range
values are blank in the CSV. Ledger files retain source values and conversions.
A partial result requires review even when its contract passes.
