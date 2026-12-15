# Minimal example (synthetic, not a real case answer)

> 自造合成数据，仅演示调用方式与产物形态，不是平台隐藏案例答案。

## 合成输入

`/input/case.json`：

```json
{"case_id": "demo-viz-001",
 "output_contract": {"required": ["figures", "captions", "chart_plan"]},
 "materials": [{"path": "groups.csv"}]}
```

`/input/groups.csv`：

```csv
group,value
A,10.0
A,11.0
A,9.5
B,14.0
B,15.5
B,13.8
C,8.0
C,8.7
```

## 调用

```bash
python3 scripts/case_probe.py --case /input/case.json --input-dir /input
python3 scripts/make_figures.py --case /input/case.json --out /app/output
python3 scripts/verify_contract.py --case /input/case.json --result /app/output/result.json
```

## 示意输出（真实运行得到，缩略）

`figure_captions.md`：

```text
Figure: value by group. Data source: groups.csv (table 'groups'). A n=3, mean=10.17, SD=0.7638;
B n=3, mean=14.43, SD=0.9292; C n=2, mean=8.35, SD=0.495. error bars = 1 SD.
Chart choice: bar (group means) - category axes for grouped comparisons ...
```

`result.json` 的 `figures` 列出每个导出格式与 dpi，`captions` 为图注文本，`chart_plan` 为实际使用的 x/y/图型。
