# Minimal example (synthetic, not a real case answer)

> 自造合成 outline，仅演示调用方式与产物形态，不是平台隐藏案例答案。

## 合成输入

`outline.json`（节选）：

```json
{"title": "Synthetic Study of Widget Stiffness", "subtitle": "Lab meeting · 10 min",
 "audience": "lab group", "duration_min": 10, "max_slides": 12,
 "slides": [
   {"role": "title", "title": "Synthetic Study of Widget Stiffness", "subtitle": "Lab meeting"},
   {"role": "question", "title": "Why does widget stiffness vary?",
    "bullets": ["Two suppliers", "Heat treatment differs"],
    "source": "Sec. 1, p.2", "notes": "Set up the question briefly."},
   {"role": "result", "title": "Stiffness drops at 180 C",
    "bullets": ["-18% vs baseline", "consistent across batches"],
    "source": "Fig. 2, Table 1", "notes": "Point at the curve."}
 ]}
```

## 调用

```bash
python3 scripts/case_probe.py --case /input/case.json --input-dir /input
python3 scripts/build_deck.py --outline outline.json --out /app/output --template /input/template.pptx
python3 scripts/verify_contract.py --case /input/case.json --result /app/output/result.json
```

## 示意输出（真实运行得到，缩略）

```json
{
  "status": "completed",
  "slides": 6,
  "previews": 6,
  "preview_kinds": ["approximate_layout_preview", "..."],
  "problems": []
}
```

产物：`presentation.pptx`（可编辑）、`slides_plan.json`（每页角色/版式/来源）、`evidence_map.json`（页级证据映射）、`speaker_notes.md`、逐页预览图。本机无 LibreOffice，因此预览被明确标注为近似版式预览（`preview_kind` 字段可查）。
