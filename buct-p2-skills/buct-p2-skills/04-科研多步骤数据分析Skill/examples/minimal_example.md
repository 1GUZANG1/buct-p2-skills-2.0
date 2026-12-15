# Minimal example (synthetic, not a real case answer)

> 自造合成数据，仅演示调用方式与产物形态，不是平台隐藏案例答案。

## 合成输入

`/input/case.json`：

```json
{"case_id": "demo-pipeline-001",
 "output_contract": {"required": ["cleaned_data", "statistical_results", "figures", "report"]},
 "materials": [{"path": "exp.csv"}]}
```

`/input/exp.csv`（节选，24 行两组）：

```csv
group,value,noise
A,10,1.0
B,10,1.1
A,11,1.2
...
```

## 调用

```bash
python3 scripts/case_probe.py --case /input/case.json --input-dir /input
python3 scripts/pipeline.py --case /input/case.json --out /app/output
python3 scripts/verify_contract.py --case /input/case.json --result /app/output/result.json
```

## 示意输出（真实运行得到，缩略）

```text
status: completed
steps: import_and_inventory:completed, clean:completed, statistics:completed, figure:completed, report:completed
```

`result.json` 中 `steps` 记录每段的 inputs/rules/outputs/duration/error；`contract_fields` 把 `cleaned_data`、`statistical_results`、`figures`、`report` 分别映射到 `clean/`、`stats/`、图件列表与 `report.md`。
