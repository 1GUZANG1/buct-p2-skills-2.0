# publication-figure-builder

一个面向科研数据的可视化 Agent Skill：从原始表到可投稿图件 + 自包含图注。

## 适用

- 分组比较、连续关系、单变量分布、时间趋势图
- 坐标轴/单位/图例/误差线/样本量的规范标注
- 图注生成（n、误差线定义、数据来源、复现命令）
- 出版级导出：PNG 300 dpi、PDF/SVG 矢量、色盲友好配色

不适用：图像后期美化、统计推断（见统计 Skill）、论文写作、实验设计。

## 依赖

- Python 3.8+；matplotlib 可选（有则用完整渲染，无则自绘 SVG/PNG 回退）。
- 可选：Pillow 用于 PNG 尺寸核验与回退渲染。SQLite 用内置库。

## 快速开始

```bash
python3 scripts/case_probe.py --case /input/case.json --input-dir /input
python3 scripts/make_figures.py --case /input/case.json --out /app/output --plan config/figure_plan.json
python3 scripts/verify_contract.py --case /input/case.json --result /app/output/result.json
```

自测（不需要平台案例）：

```bash
python3 scripts/make_figures.py --self-test
```

## 产物

| 文件 | 内容 |
|---|---|
| `figure_<y>_<x>.png/.pdf/.svg` | 实际图件（PNG 300 dpi，PDF/SVG 矢量） |
| `figure_captions.md` | 自包含图注（n/误差线定义/数据来源/图型理由） |
| `result.json` | 契约输出（figures/captions/chart_plan + 核验 + 证据） |

## 图型规则

- 分组比较（≤8 类）→ box + 散点（median/IQR）；>8 类 → bar
- 两连续变量 → scatter（计划显式要求才加 OLS 拟合线）
- 单变量 → histogram（bins≈√n，5–30）
- 误差线默认 1 SD，并在图注中明确写出；不做纵轴截断造差异

## 限制

- 箱线图在 matplotlib 不可用时回退为分组柱状图（均值+SD），engine 会如实记录。
- 双轴、对数轴、显著性标记等需在 `config/figure_plan.json` 显式声明，当前版本不自动推断。
- 期刊模板级排版（具体栏宽、字体嵌入、CMYK）需按目标要求在计划中指定。
