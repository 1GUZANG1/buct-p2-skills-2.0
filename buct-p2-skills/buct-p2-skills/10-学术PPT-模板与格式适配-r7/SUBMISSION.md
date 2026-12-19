# SUBMISSION - 学术 PPT 模板与格式适配（Academic Deck Template Adapter）

## 好任务

"把 deck 套到单位/会议模板上"是科研人员的高频痛点。现有 AI 工具的典型失败是**假套用**：只把封面和前三页改配色，母版与版式根本没继承；其余页面仍是旧模板；文字溢出就压字号到不可读；图片被拉伸变形；导出 PDF 后字体被替换、图片丢失。评审要的不是"看起来像"，而是**母版/版式/占位符继承关系真实存在、页内内容与源材料对得上、整册可复跑核对**。

本题作品的做法是：**以模板文件为底座**打开演示稿（真实继承 slide size / master / layout / theme），清掉模板示例页，把源 deck 每页内容重建到指定的模板版式上，再按规则统一字体/字号/颜色/页脚/页码，并做溢出检测、图片等比适配与逐页记录。

## 好作品

入口 `SKILL.md`，纯文本，运行时依赖 python-pptx：

- `scripts/adapt_template.py`：打开 template 作为基础 deck → 记录 size/masters/layouts → 删除示例页 → 逐页选择模板版式（封面用 Title Slide，内容页用 Content/Body 版式，绝不把内容塞进封面版式）→ 复制标题/正文/图片（等比缩放，保持不拉伸）/备注 → 应用规则字体/字号/颜色 → 文本溢出自动降字号（下限可配，仍溢出则列入 problems）→ 加页脚与页码 → 保存、重开校验、生成 `adapt_report.json`（逐页：模板版式名、占位符数、text_fit 记录、图片数、备注）与预览。
- `scripts/pptx_utils.py`：deck IO、文本框溢出估算与缩放、预览（LibreOffice 真实渲染 / 近似 PNG）、契约映射。

关键设计：

1. **继承可证**：每页都由 `template_prs.slide_layouts` 创建，`result.json.template.size_in/layouts` 与 `layouts_used` 可直接核对母版继承确实发生。
2. **溢出可见**：每页记录 `text_fit`（before/after 字号、行数、是否仍溢出），不允许"压到 6pt 硬塞"而不报告。
3. **图片不拉伸**：按原图宽高比在内容区内等比缩放。
4. **内容不重造**：只搬运源 deck 的文本/图片/备注；表格/图表对象跳过并明确记录，不假装复制成功。

## 好效果

R7 在三组多图留出上用 PowerPoint 实渲，两条路径均保留全部 6 张图片，图图相交由 3 对降为 0 对。详见 REPORT.md。

以下为早期版本记录。

用 4:3 源 deck（3 页）与 16:9 模板 deck（2 个版式）自测：

- 输出 3 页 `adapted.pptx`，模板尺寸继承为 13.333×7.5 in，`layouts_used = ["Title Slide", "Title and Content"]`（封面用封面版式、内容页用内容版式）；
- 逐页 `adapt_report.json` 记录模板版式、文本适配结果、备注；`overflow = 0`；
- 3 张近似版式预览（本机无 LibreOffice，标注为 approximate）；
- 自测修复一个真实缺陷：内容页最初也匹配到了 "Title Slide" 版式，已改为优先匹配 content/body 版式并排除封面版式。

限制（如实）：自测为合成 deck/template，不是平台隐藏案例；表格/图表等非文本非图片对象不重建；复杂分组形状只做可表达部分的复制；无 LibreOffice 时预览为近似图；具体单位模板的字体缺失回退需在运行环境验证。
