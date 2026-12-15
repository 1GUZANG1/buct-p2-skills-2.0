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

## 设计边界（重要）

- **不插补**：缺失/低于检出限/非法哨兵值只分类、留空、记录原值。
- **不静默修改**：越界值标记但保留原值，异常值判定说明理由。
- **报告由结果反算**：质量报告数字全部从最终 CSV 重新统计并校验。
- **单位换算可逆**：换算因子表写入 `rules.json`。

## 文件

```
SKILL.md
SUBMISSION.md
README.md
scripts/case_probe.py
scripts/clean_tables.py
scripts/verify_contract.py
config/cleaning_rules.json
examples/minimal_example.md
```

## 限制

- 单位识别覆盖 mg/L、μg/mL、ng/mL、ng/L、g/L、常见长度/时间/温度单位；非常见单位会保留原值并标记。
- 去重主键自动识别 id/sample/编号/时间戳等命名字段；若案例主键特殊，可在 `config/cleaning_rules.json` 的 `key_columns` 显式指定。
- 二进制表格（xlsx/parquet）需要运行环境提供解析库；缺失时在 `result.json` 中如实说明。
