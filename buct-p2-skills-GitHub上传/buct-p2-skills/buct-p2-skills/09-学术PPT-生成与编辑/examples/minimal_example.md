# Minimal example (synthetic, not a real case answer)

> 自造合成 deck 与编辑指令，仅演示调用方式与产物形态，不是平台隐藏案例答案。

## 合成输入

`source.pptx`：3 页（Old Title 1 / Old Title 2 / Third），正文分别含 alpha、gamma、delta。

`edits.json`：

```json
{"operations": [
  {"type": "replace_text", "old": "alpha", "new": "ALPHA-REPLACED"},
  {"type": "set_title", "slide": 1, "text": "New Title 2"},
  {"type": "set_notes", "slide": 0, "text": "speaker note added"},
  {"type": "add_slide", "layout": 1, "title": "Added", "bullets": ["x", "y"]},
  {"type": "delete_slide", "slide": 2},
  {"type": "reorder", "order": [0, 2, 1]}
]}
```

## 调用

```bash
python3 scripts/case_probe.py --case /input/case.json --input-dir /input
python3 scripts/edit_deck.py --deck source.pptx --edits edits.json --out /app/output
python3 scripts/verify_contract.py --case /input/case.json --result /app/output/result.json
```

## 示意输出（真实运行得到，缩略）

```json
{"status": "completed", "applied": 6, "ops": 6, "slides": 3, "previews": 3, "problems": []}
```

产物：`edited.pptx`、`slide_diff.json`（逐页变化）、`versions/v00_original.pptx` 与 `versions/v01_edited.pptx`、逐页预览 PNG；operation 日志在 `result.json.operations` 中逐条可查。
