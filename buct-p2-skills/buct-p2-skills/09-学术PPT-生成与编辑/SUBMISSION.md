# SUBMISSION - 学术 PPT 生成与编辑（Academic Deck Editor）

## 好任务

真实科研演示稿很少一次成型：改一页数字、换一张图、补一页 backup、调整页序、被导师要求"把这段压缩成三句话"。现有 AI 工具的失败集中在"改一页时改坏整册"：直接用 python-pptx 循环改文本，把格式/版式/母版一起动掉；改完没有版本记录，说不清哪一版是交付版；改坏后无法回退；替换文字时匹配不上却静默跳过。

本题作品把"编辑指令 → 结构化操作 → 逐条应用 → 差异与版本记录"做成确定性流程：把自然语言修改转成 `edits.json` 操作清单，脚本逐条校验执行，保存前后版本快照并输出逐页 diff。

## 好作品

入口 `SKILL.md`，纯文本，运行时依赖 python-pptx：

- `scripts/edit_deck.py`：支持 9 类操作——`replace_text`（保留段落/run 结构）、`set_title`、`set_bullets`、`set_notes`、`replace_image`（原位替换、保持尺寸/名称）、`add_slide`、`delete_slide`、`duplicate_slide`（深拷贝 shapes + 备注）、`reorder`（置换校验）。每条操作记录 before/after/status；原文与成品分别存入 `versions/v00_original.pptx`、`versions/v01_edited.pptx`；输出 `slide_diff.json` 逐页差异；预览区分真实/近似。
- `scripts/pptx_utils.py`：deck 读写、形状查找、复制/移动页、预览、契约映射。

关键设计：

1. **操作而非自由编辑**：所有修改必须落成可复核的 operation 清单，`no_match`/`failed`/`unsupported` 都是显式结果，不静默跳过。
2. **版本可回退**：每次编辑自动保存原始版本快照，满足"多轮迭代可回到上一版"。
3. **差异可核对**：`slide_diff.json` 按页记录文本/备注/版式是否变化，配合 operation 日志可定位"哪一版、改了什么"。
4. **不编造**：替换文本必须来自案例给定内容；缺失图片/形状明确记录。

## 好效果

用 3 页合成 deck 跑 6 条操作（替换文本、改标题、加备注、插页、删页、重排）自测：

- 6/6 操作 `applied`，最终 3 页，`slide_diff.json` 正确反映页数变化与文本/备注改动；
- 原始版本 `v00_original.pptx` 与编辑版 `v01_edited.pptx` 均落盘，可回溯；
- 输出 3 张近似版式预览（本机无 LibreOffice，标注为 approximate）；
- 自测中验证了深拷贝/重排/删除后 deck 仍可被 python-pptx 重新打开（完整性检查）。

限制（如实）：自测为合成 deck，不是平台隐藏案例；文本替换按段落内 run 合并处理，跨 run 断词需要用原文精确匹配；不负责版式重设计（见模板适配 Skill）；无 LibreOffice 时预览为近似图。
