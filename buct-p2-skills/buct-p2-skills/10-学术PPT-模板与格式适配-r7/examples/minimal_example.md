# Minimal example (synthetic, not a real case answer)

> 自造合成源 deck 与模板 deck，仅演示调用方式与产物形态，不是平台隐藏案例答案。

## 合成输入

- `source.pptx`：4:3，3 页（Source Title / Methods / Results），正文各一行，带备注；
- `template.pptx`：16:9，含 "Title Slide" 与 "Title and Content" 两个版式；
- `template_rules.json`：

```json
{"font_family": "Arial", "title_size": 28, "body_size": 16, "caption_size": 10, "min_size": 9,
 "colors": {"primary": "0072B2", "text": "1a1a1a", "footer": "808080"},
 "content_margin_in": 0.55, "footer_text": "Synthetic Lab Meeting", "page_numbers": true}
```

## 调用

```bash
python3 scripts/case_probe.py --case /input/case.json --input-dir /input
python3 scripts/adapt_template.py --deck source.pptx --template template.pptx \
  --rules config/template_rules.json --out /app/output
python3 scripts/verify_contract.py --case /input/case.json --result /app/output/result.json
```

## 示意输出（真实运行得到，缩略）

```json
{
  "status": "completed",
  "slides": 3,
  "layouts_used": ["Title Slide", "Title and Content"],
  "overflow": 0,
  "previews": 3,
  "problems": []
}
```

`result.json.template.size_in` 为 `[13.333, 7.5]`（继承模板尺寸），`adapt_report.json` 逐页记录使用的模板版式、文本适配与图片数量；R7 使用 PowerPoint 或 LibreOffice 时预览标记为 `real_render`，仅有近似预览时状态为 `partial`。
