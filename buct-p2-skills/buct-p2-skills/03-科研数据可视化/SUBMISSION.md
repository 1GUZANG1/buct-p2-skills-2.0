# SUBMISSION - 科研数据可视化（Publication Figure Builder）

## 好任务

科研可视化不是"画张图"，而是一条从原始数据表到可投稿图件的链条：确认数据口径 → 判断统计假设 → 选图表类型 → 决定视觉编码 → 补标注与图注 → 按目标格式导出。任何一个环节出错，图看起来仍然漂亮，但结论可能已经被改变：分类比较画成饼图、时间序列画成并列柱、纵轴截断制造差异、误差线不写清是 SD 还是 SE、中文乱码、300 dpi 不够、源数据与图上的数字对不上。

本题作品把这条链路做成一个确定性的 Skill：图表选择有规则、图注能独立读懂、导出可核验、图与源数据可逐点对照。

## 好作品

入口 `SKILL.md`，纯文本资源，运行时优先用 matplotlib，缺失时自动回退到自绘 SVG/PNG（同一份数据、同一套计划），保证任何环境都有真实产物：

- `scripts/make_figures.py`：数据接入（CSV/TSV/JSON/SQLite）、列画像、图表计划（显式 `config/figure_plan.json` 或自动推断）、绘图、图注生成、PNG(300 dpi)/PDF/SVG 导出、产物核验（文件存在、非空、PNG 尺寸、数据摘要重算）。
- `scripts/case_probe.py` / `scripts/verify_contract.py`：输入盘点与 `case_id`/`output_contract` 校验。

关键设计：

1. **图型由数据结构决定**：分组比较 → box/bar（误差线明确为 1 SD）；连续×连续 → 散点（仅在有依据时加拟合线并写明 OLS 方程）；单变量 → 直方图。计划与结果都记录在图注里。
2. **图注自包含**：数据来源表、n、均值/SD、误差线定义、图型选择理由、复现命令，全部写进 `figure_captions.md`。
3. **可读性约束**：色盲友好调色板（Okabe-Ito）、≥7 pt 字号、无基线截断、单栏宽度 6.5 in 画布。
4. **导出可核验**：PNG 300 dpi、PDF/SVG 矢量；`result.json` 记录格式、dpi、画布尺寸、文件字节数、PNG 像素尺寸，缺文件会置 `partial`。
5. **诚实回退**：matplotlib 不可用时用自绘 SVG/PNG，并在 `evidence.verification.engine` 与 `uncertainty` 中如实写明。

## 好效果

随包合成数据（3 组 × 8 行）自测：

- 自动识别分组列与数值列，选择分组柱状图（组均值 + 1 SD 误差线）；
- 输出 `figure_value_group.svg`、`figure_value_group.png` 与 `figure_captions.md`，图注中的 n/均值/SD 与 `result.json.data_summary/group_summary` 完全来自同一次计算；
- 产物核验通过（文件非空、PNG 尺寸正常），`result.json` 映射出 `figures`/`captions`/`chart_plan` 三个声明契约字段；
- 在无 matplotlib 的本地环境走通了回退渲染路径（engine 如实记录为 svg-fallback）。

限制（如实）：自测为合成数据，不是平台隐藏案例；回退渲染器的标注丰富度低于 matplotlib（正式评测环境若带 matplotlib 则使用完整渲染）；期刊模板级排版（栏宽/双栏/字体嵌入策略）需按目标期刊在计划中指定；统计显著性标记只在计划显式提供时绘制，不臆造 p 值。
