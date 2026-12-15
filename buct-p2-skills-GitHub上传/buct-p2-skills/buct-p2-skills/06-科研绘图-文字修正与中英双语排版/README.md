# G04 使用说明

按 SKILL.md 三条命令运行。Python 3.9+，标准库完成 SVG 编辑、文本回读与结构摘要。推荐 Pillow 9.2+ 配合实际字体测宽，位图输入必须有 Pillow。PNG 优先用 Inkscape、rsvg-convert、CairoSVG，其次用 Pillow 对简单图形近似绘制。无渲染器时保留 SVG 并报告 partial。可运行 `python3 scripts/labels.py --self-test`。

每步可传 --input 与 --out，或设 G04_INPUT 和 G04_OUT。使用独立输出目录。输入需 case.json、task.md 和原图。自动找唯一 SVG 或 PNG/JPEG。可在 source 指定输入相对路径。labels 支持对象数组、原文到新文的映射、JSON 或带表头的 UTF-8 CSV/TSV 路径。单语可用 new，双语须有 zh 和 en。字段见 config/plan.json。box 和 avoid 中每个矩形均为 [左,上,宽,高]，CSV 中 box 用 JSON 字符串。字号使用 SVG 用户单位。font_file 可指本地字体，字体集合用 font_index。位图每项还需 old、background、plain_background_confirmed 为真，可选 fill。

脚本将原始位图嵌入 SVG，遮罩与文字独立可编辑。原文仍存在于底图中。SVG 只重排选中的简单 text。还原时按 layout.json 的来源取回原图，核验 source_sha256。结构检查从源重建，屏蔽目标 text 后比较序列化摘要。它不证明 CSS、滤镜、字体渲染或视觉语义相同。自动碰撞只覆盖目标估算框与显式 avoid。无 box 时沿用原锚点估算空间。旋转、复杂 tspan、外链资源和非纯色修补需专门处理。Pillow 近似模式不复现复杂样式和继承。

输出与状态见 SKILL.md。check 以零表示脚本级核验通过，review 需另做视觉核对。契约适配支持常见字段别名和基础类型检查，无法推断任意自定义语义。示例见 examples/usage.md。
