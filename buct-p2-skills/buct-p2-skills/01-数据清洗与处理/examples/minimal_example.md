# Minimal example (synthetic, not a real case answer)

> 本示例使用**自造合成数据**，仅用于说明调用方式与产物形态；它不是平台隐藏案例的答案，也不代表任何评测分数。

## 合成输入

`/input/case.json`（节选）:

```json
{
  "case_id": "demo-001",
  "output_contract": {"required": ["cleaned_tables", "quality_report", "rules"]},
  "materials": [{"path": "measurements.csv"}]
}
```

`/input/measurements.csv`:

```csv
sample_id,concentration,note
S001,1.0 mg/L,ok
S002,  ,missing reading
S003,-999,invalid sentinel
S004,2.5 ug/mL,unit spelling
s001,1.0 mg/L,duplicate of first row
S006,ND,below lod
S007,8.0 mg/L,ok
```

## 调用

```bash
python3 scripts/case_probe.py --case /input/case.json --input-dir /input
python3 scripts/clean_tables.py --case /input/case.json --out /app/output
python3 scripts/verify_contract.py --case /input/case.json --result /app/output/result.json
```

## 示意输出（真实运行得到，缩略）

`/app/output/cleaned_measurements.csv`:

```csv
sample_id,concentration,note
S001,1,ok
S002,,missing reading
S003,,invalid sentinel
S004,2.5,unit spelling
S006,,
S007,8,ok
```

`/app/output/quality_report.json`（节选）:

```json
{
  "tables": [{"table": "measurements", "rows_in": 7, "rows_out": 6,
              "dropped_duplicates": 1, "missing_cells": 1,
              "below_lod_cells": 2, "invalid_cells": 1}],
  "consistency": {"ok": true, "problems": []}
}
```

`result.json` 的 `contract_fields` 会包含 `cleaned_tables`、`quality_report`、`rules` 三个声明字段，分别指向对应产物。
