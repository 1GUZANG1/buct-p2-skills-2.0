---
name: multistep-research-analysis-pipeline
description: Run an end-to-end research data analysis as one auditable pipeline - import and inventory tables (CSV/TSV/JSON/SQLite), clean with explicit rules and no imputation, run statistics with method-appropriate tests and effect sizes, build a labelled figure, and generate a report whose numbers are copied from the stage outputs. Use when a case asks for a multi-step analysis, a reproducible analysis workflow, or a result bundle where every step and number must be traceable.
---

# Multi-step Research Analysis Pipeline

## Quick start (copy-paste)

> 以下命令在技能目录内执行（技能挂载在 `/skills/weekly-skill`）。若你的技能目录不同，把第一行 `cd` 换成实际路径。

```bash
cd /skills/weekly-skill
python3 scripts/case_probe.py --case /input/case.json --input-dir /input
python3 scripts/pipeline.py --case /input/case.json --out /app/output
python3 scripts/verify_contract.py --case /input/case.json --result /app/output/result.json
```

One command runs five recorded stages. Every stage states its inputs, rules, outputs and failure status; the report is assembled from the stage artifacts, never from memory.

## Non-negotiable rules

1. **Read the case first.** `task.md`, `/input/case.json`, all materials; run `python3 scripts/case_probe.py`.
2. **Input formats.** Stage 1 discovers CSV/TSV/TXT/JSON tables, SQLite databases (`.db/.sqlite/.sqlite3`) and `.xlsx/.xlsm` (when openpyxl is installed); multi-table inputs are inventoried and cleaned table by table.

3. **Stage discipline.** Each stage reports `inputs`, `rules`, `outputs`, `status`, `duration_s` and `error` into `result.json.steps`. A failed stage must not erase the earlier artifacts.
3. **No imputation.** Missing / below-LOD / invalid values are classified, left empty and audited; never filled with means or zeros.
4. **Statistics follow the data.** Normality screen + sample size choose Welch t / ANOVA vs Mann-Whitney / Kruskal-Wallis; effect sizes and 95% CIs are mandatory; Holm correction for multiple comparisons.
5. **Report numbers come from artifacts.** The report builder reads `quality_report.json`, `stats_results.json` and the figure result; the model must not retype numbers.
6. **Contract first.** `result.json` carries the exact `case_id` and every `output_contract` field (map each declared field to the artifact that satisfies it).
7. **Budget**: <=64 model requests, 900 s. Run the pipeline once, read the JSON, fix inputs, rerun only if needed.
8. **Honesty**: partial stages stay `partial`/`failed`; never claim a figure, test or check you did not run.

> `config/pipeline_plan.json` 只是模板：只有案例明确给出分析/图表要求时才复制到 `/app/work/pipeline_plan.json` 填写并传入；否则省略 `--plan`。引擎会校验并忽略不适用于当前数据的字段。

## Procedure

### Step 1 - Probe (1 request)
```bash
python3 scripts/case_probe.py --case /input/case.json --input-dir /input
```
Read the contract fields, case id, table files/databases.

### Step 2 - Encode the plan (optional)
`config/pipeline_plan.json`:
```json
{"table": "iris", "group": "species", "outcomes": ["petal_length"],
 "figure": {"chart": "box", "x": "species", "y": "petal_length", "y_unit": "cm"}}
```
If omitted, every stage infers its own plan and records it.

### Step 3 - Run all stages
```bash
python3 scripts/pipeline.py --case /input/case.json --out /app/output
```
Writes `data_inventory.json`, `clean/`, `stats/`, `figures/`, `report.md`, `result.json`. Expected stdout lists every stage with its status.

### Step 4 - Verify the contract
```bash
python3 scripts/verify_contract.py --case /input/case.json --result /app/output/result.json
```
Add any missing declared field to `result.json` yourself and rerun.

### Step 5 - Reconcile (1 request)
- `result.json.steps` all `completed` (or explain each failed stage);
- `data_quality` totals match the cleaned CSV;
- report numbers match `stats/stats_results.json`;
- figure files exist and the caption's n matches the analysed rows.

### Step 6 - Final self-check
- case_id correct; all contract fields present;
- text files only; no credentials;
- `report.md` links each number to its stage.

## Output shape

`/app/output/result.json`:
```json
{
  "case_id": "...",
  "status": "completed | partial | failed",
  "summary": "...",
  "steps": [{"step": "clean", "status": "completed", "inputs": [], "rules": [], "outputs": [],
             "duration_s": 0.1, "error": null}],
  "artifacts": [{"path": "clean/quality_report.json", "kind": "clean_artifact"}],
  "report": "report.md",
  "data_quality": {"rows_in": 0, "rows_out": 0, "dropped_duplicates": 0},
  "statistics": {"n_tests": 0, "comparisons": []},
  "figures": [{"path": "figures/figure_y_x.png", "format": "png", "caption": "..."}],
  "evidence": {"recompute": "python3 scripts/pipeline.py ...", "stage_log": "result.json.steps"},
  "uncertainty": "...", "limitations": "...", "change_records": [],
  "contract_fields": {"<declared field>": "..."}
}
```

## Failure handling

| Situation | Action |
|---|---|
| No table found | Stage 1 completes with `n_tables: 0`; later stages fail honestly; status `partial`/`failed` with the discovered files listed. |
| SQLite multi-table | Engine analyses the largest table or the plan's `table`; inventory lists every table with row counts. |
| Clean stage collapsed rows unexpectedly | Inspect `clean/audit_trail.json`; set `key_columns` in the plan or accept exact-duplicate-only cleaning. |
| Stats stage has no group column | It reports correlations instead; note the design limitation in `uncertainty`. |
| Figure stage falls back to SVG | Recorded in `figures/result.json.evidence.verification.engine`; mention it. |
| One stage crashes | The pipeline records the traceback in `steps[i].error` and keeps going; fix and rerun. |

## Files

- `scripts/pipeline.py` - stage orchestrator with per-stage records (`--self-test`).
- `scripts/clean_tables.py` - cleaning engine (no imputation, audited).
- `scripts/stats_analysis.py`, `scripts/stats_core.py` - statistics and distribution functions.
- `scripts/make_figures.py` - figure builder + caption + export.
- `scripts/case_probe.py`, `scripts/verify_contract.py` - shared probe/contract tools.
- `config/pipeline_plan.json` - explicit plan template.
- `examples/minimal_example.md` - synthetic worked example (marked synthetic).
