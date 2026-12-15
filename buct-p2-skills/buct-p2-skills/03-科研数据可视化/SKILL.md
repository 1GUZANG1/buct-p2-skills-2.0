---
name: publication-figure-builder
description: Turn research tables into publication-ready figures - pick a defensible chart type from the data shape, draw with a colour-blind-safe palette, label axes/units/legend/sample size/error-bar definition, write a self-contained caption, and export PNG (300 dpi) + PDF (vector) + SVG. Use whenever a case asks for charts, data visualisation, figure captions or journal-ready exports from research data.
---

# Publication Figure Builder

## Quick start (copy-paste)

> 以下命令在技能目录内执行（技能挂载在 `/skills/weekly-skill`）。若你的技能目录不同，把第一行 `cd` 换成实际路径。

```bash
cd /skills/weekly-skill
python3 scripts/case_probe.py --case /input/case.json --input-dir /input
python3 scripts/make_figures.py --case /input/case.json --out /app/output
python3 scripts/verify_contract.py --case /input/case.json --result /app/output/result.json
```

A figure is evidence, not decoration: every visual element must trace back to the source data and the caption must stand alone.

## Non-negotiable rules

1. **Read the data first.** Read `task.md`, `/input/case.json` and materials; run `python3 scripts/case_probe.py`.
2. **Chart follows data shape and question**, not habit: grouped comparison -> box/bar with stated error bars; two continuous variables -> scatter (+ fit only if justified); time -> line; one continuous -> histogram. Never pie for ordered comparisons; never a bar chart for a continuous relationship.
3. **Caption is mandatory and self-contained**: what is plotted, n per group, what the error bars are (SD/SE/CI), units, data source, and how to reproduce.
4. **No silent axis tricks**: no truncated baselines for bar charts, no dual axes unless explicitly planned, log axes only when the plan says so.
5. **Readable at single-column width**: font >= 7 pt at final size, colour-blind-safe palette, shapes/labels do not rely on colour alone.
6. **Real exports only**: write the actual PNG/PDF/SVG files and verify they exist and are non-empty; never claim a figure you did not render.
7. **Contract first**: `result.json` carries the exact `case_id` and every `output_contract` field.
8. **Budget**: <=64 model requests, 900 s; use the shipped script rather than long ad-hoc plotting sessions.

> `config/figure_plan.json` 只是模板：只有案例明确指定 x/y/图型时才复制到 `/app/work/figure_plan.json` 填写并传入；否则省略 `--plan`。引擎会自动丢弃案例中不存在的字段并重新推断。

## Procedure

### Step 1 - Probe (1 request)
```bash
python3 scripts/case_probe.py --case /input/case.json --input-dir /input
```
Read `task.md` for the scientific question and target format (journal column width, dpi, vector requirement).

### Step 2 - Encode the figure plan (optional but recommended)
Write `config/figure_plan.json`:
```json
{"table": "iris", "x": "species", "y": "petal_length", "chart": "box",
 "title": "Petal length by species", "y_unit": "cm", "dpi": 300, "width_in": 6.5, "height_in": 4.2}
```
If absent, the script infers x/y/chart from the column profiles and records the plan it used.

### Step 3 - Build the figure
```bash
python3 scripts/make_figures.py --case /input/case.json --out /app/output
```
Writes `figure_<y>_<x>.png/.pdf/.svg` + `figure_captions.md` + `result.json`. If matplotlib is missing the script renders an SVG/PNG from the same plan and says so in `result.json.evidence.verification.engine` - report that honestly.

### Step 4 - Verify the contract
```bash
python3 scripts/verify_contract.py --case /input/case.json --result /app/output/result.json
```
Add any missing declared field to `result.json` yourself and rerun.

### Step 5 - Visual check (1 request)
- open the PNG and confirm axis labels, units, legend and error bars are visible;
- confirm the caption's n and means match `data_summary`/`group_summary` in `result.json`;
- confirm no value is clipped at the axes limits.

### Step 6 - Final self-check
- figure files exist and are non-empty; caption file present;
- text files only in the deliverable; no credentials;
- `result.json` lists every figure with format, dpi and caption.

## Output shape

```json
{
  "case_id": "...",
  "status": "completed | partial | failed",
  "summary": "...",
  "artifacts": [{"path": "figure_y_x.png", "kind": "figure", "format": "png", "description": "caption"}],
  "figures": [{"path": "figure_y_x.png", "format": "png", "dpi": 300, "size_in": [6.5, 4.2], "caption": "..."}],
  "chart_plan": {"x": "...", "y": "...", "chart": "box", "title": "..."},
  "data_summary": {"n": 0, "mean": 0, "sd": 0},
  "group_summary": {"<level>": {"n": 0, "mean": 0, "sd": 0}},
  "evidence": {"verification": {"engine": "matplotlib", "checks": [], "ok": true}},
  "uncertainty": "...", "limitations": "...", "change_records": [],
  "contract_fields": {"<declared field>": "..."}
}
```

## Failure handling

| Situation | Action |
|---|---|
| No numeric column | Keep an honest `failed`/`partial` result; list columns found and what was expected. |
| matplotlib missing | Script falls back to SVG/PNG from the same plan; record engine and note in `uncertainty`. |
| Too many categories (>12) | Script switches to bar/ordered dot form; note the readability trade-off. |
| Missing values | Excluded from summaries with the count reported; never imputed into the figure. |
| Unknown units | Print "unit n/a" in the axis label and flag it in `uncertainty`; never invent a unit. |
| Export fails | Keep the formats that succeeded, set `status: "partial"`, report the error. |

## Files

- `scripts/make_figures.py` - plan-aware renderer + caption + export + verification (`--self-test`).
- `scripts/case_probe.py`, `scripts/verify_contract.py` - shared probe/contract tools.
- `config/figure_plan.json` - explicit figure plan template.
- `examples/minimal_example.md` - synthetic worked example (marked synthetic).
