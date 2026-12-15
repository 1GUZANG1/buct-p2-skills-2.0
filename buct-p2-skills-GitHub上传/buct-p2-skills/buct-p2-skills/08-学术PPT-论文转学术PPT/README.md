# paper-to-academic-deck

把论文/研究材料组织成可编辑学术 PPT 的 Agent Skill（outline → 可编辑演示稿 + 证据映射 + 讲稿）。

## 适用

- 论文/组会/答辩汇报的 PPT 生成
- 需要页级证据映射（每页内容对应论文章节/图/表）与讲稿备注
- 有模板时按模板版式生成

不适用：论文精读结论生成、科研绘图本身、论文写作润色。

## 依赖

- Python 3.8+，`python-pptx`（必需）。
- 可选：LibreOffice/soffice（真实渲染 PDF 预览）；Pillow（近似预览图）。

## 快速开始

```bash
python3 scripts/case_probe.py --case /input/case.json --input-dir /input
python3 scripts/build_deck.py --outline outline.json --out /app/output --template /input/template.pptx
python3 scripts/verify_contract.py --case /input/case.json --result /app/output/result.json
```

自测（不需要平台案例）：

```bash
python3 scripts/build_deck.py --self-test
```

## 产物

| 文件 | 内容 |
|---|---|
| `presentation.pptx` | 可编辑演示稿 |
| `slides_plan.json` | 页序/角色/版式/来源/备注 |
| `evidence_map.json` | 页级主张 → 论文定位 |
| `speaker_notes.md` | 逐页讲稿 |
| `preview/*.png` 或 `render/*.pdf` | 版式预览（区分真实/近似） |
| `result.json` | 契约输出 + 验证信息 |

## 规则

- 一页一个主张；要点 ≤6 条，超出自动拆续页。
- 每页内容页必须有来源（章节/图/表/页）。
- 图只在文件真实存在时插入，不编造图。
- 有模板用模板（母版/版式/主题继承），无模板用 16:9 干净版式。
- 备注必填；预览类型如实标注。

## 限制

- 不解析论文 PDF 正文，内容以 Agent 写出的 outline 为准。
- 复杂版式需要模板提供对应 layout。
- 无 LibreOffice 时预览为近似图，非最终渲染。
