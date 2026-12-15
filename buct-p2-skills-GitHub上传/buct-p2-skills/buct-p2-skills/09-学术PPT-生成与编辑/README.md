# academic-deck-editor

按指令编辑学术 PPT、并保留版本与差异记录的 Agent Skill。

## 适用

- 已有 deck 的文本修正、标题/备注更新、要点替换
- 图片原位替换、插页/删页/复制页/重排
- 需要逐条操作记录、前后版本快照、逐页 diff 的迭代场景

不适用：从零生成演示稿（见论文转 PPT Skill）、版式重设计/模板适配（见模板适配 Skill）。

## 依赖

- Python 3.8+，`python-pptx`（必需）。
- 可选：LibreOffice/soffice（真实 PDF 预览）；Pillow（近似预览）。

## 快速开始

```bash
python3 scripts/case_probe.py --case /input/case.json --input-dir /input
python3 scripts/edit_deck.py --deck /input/deck.pptx --edits edits.json --out /app/output
python3 scripts/verify_contract.py --case /input/case.json --result /app/output/result.json
```

自测：

```bash
python3 scripts/edit_deck.py --self-test
```

## 操作清单（edits.json）

| type | 参数 | 说明 |
|---|---|---|
| replace_text | old, new, slide? | 段落内文本替换；保留 run 样式 |
| set_title | slide, text | 改标题占位符 |
| set_bullets | slide, bullets[] | 重写正文要点 |
| set_notes | slide, text | 写讲稿备注 |
| replace_image | slide, shape_name, file | 原位替换图片，保持位置/尺寸 |
| add_slide | layout, title, bullets[], notes | 插页 |
| delete_slide | slide | 删页 |
| duplicate_slide | slide, after | 复制页（含备注） |
| reorder | order[] | 全量页序置换（需是合法排列） |

## 产物

| 文件 | 内容 |
|---|---|
| `edited.pptx` | 编辑后的可编辑演示稿 |
| `slide_diff.json` | 逐页差异（文本/备注/增删） |
| `versions/v00_original.pptx` | 原始版本快照 |
| `versions/v01_edited.pptx` | 编辑版本快照 |
| `preview/*.png` 或 `render/*.pdf` | 预览（区分真实/近似） |
| `result.json` | 操作日志 + 契约字段 |

## 限制

- 文本替换按段落内匹配；跨 run 断词需要精确原文。
- 不改变母版/主题/版式结构。
- 无 LibreOffice 时预览为近似图。
