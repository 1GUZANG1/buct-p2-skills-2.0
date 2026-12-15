# SUBMISSION - 论文转学术 PPT（Paper to Academic Deck）

## 好任务

把论文变成学术 PPT 的难点不在"生成幻灯片"，而在取舍与重排：哪些结果值得单独一页、方法压到几条、图 3 和图 4 谁先出现、一页几个要点听众才跟得上。现有工具的典型失败是：论文段落整段贴进文本框、关键数字抄错或按印象取整、图表编号与正文引用错位、模板被覆盖、导出后字体被换/文字溢出。

本题作品把"论文 → 页级主张 → 证据映射 → 可编辑 PPT"这条链路做成确定性流程：Agent 负责读懂论文并写出结构化 outline，脚本负责把 outline 稳定渲染成可编辑、可核对、带讲稿的演示稿。

## 好作品

入口 `SKILL.md`，纯文本资源，运行时依赖 python-pptx：

- `scripts/build_deck.py`：读 `outline.json`（页角色/主张/要点/图引用/来源/备注），按角色选择封面或内容版式生成幻灯片；要点超 6 条自动拆续页；有真实图片文件才插图；每页内容页自动加"来源"脚注；写备注；有模板时以模板为底座（母版/版式/主题真实继承）；保存后重新打开校验，并生成预览（有 LibreOffice 则真实转 PDF，否则输出明确标注为"近似版式预览"的 PNG）。
- 产出 `slides_plan.json`（页序/角色/版式/来源）、`evidence_map.json`（页级主张→论文定位）、`speaker_notes.md`、`result.json`。
- `scripts/pptx_utils.py`：deck 读写、文字溢出估算与缩放、近似预览、契约映射。

关键设计：

1. **证据先行**：每页内容页必须有 `source`（章节/图/表/页码），并落到 `evidence_map.json`；没有来源的页会被验证标出。
2. **不编造**：图只在文件真实存在时插入；数字与引用只能来自 outline（agent 从论文读取），脚本不做二次改写。
3. **可编辑可核对**：交付 `.pptx` 而非图片；同时给页级计划与讲稿，别人能按记录复跑。
4. **预览诚实**：`preview.kind` 明确区分 `real_render`（LibreOffice 转出的 PDF）与 `approximate_layout_preview`（脚本按几何近似画的 PNG）。

## 好效果

用 6 页合成 outline（封面/问题/方法/结果/局限/结论）自测：

- 生成 6 页可编辑 `presentation.pptx`（42KB），每页版式名、来源、备注写进 `slides_plan.json`；
- 6 页备注全部非空、4 页内容页全部有来源，`evidence_map.coverage.with_source = 4/4`；
- 输出 6 张近似版式预览 PNG（本机无 LibreOffice，脚本如实标注为 approximate），并在 `result.json.evidence.preview_kind` 中记录；
- 自测与打包过程中修复 2 个真实缺陷：`add_textbox` 参数名不一致导致的构建崩溃、`outline` 目录下 `case.json` 未加载导致 case_id 丢失。

限制（如实）：自测为合成 outline，不是平台隐藏案例；论文内容由 Agent 阅读后写入 outline，脚本不解析 PDF 正文；复杂版式（双栏、图表混排）需要模板提供对应 layout；无 LibreOffice 时预览为近似图，不代表最终渲染效果。
