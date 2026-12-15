# 科研系列图素材复用

从 SKILL.md 的三条命令开始。建议 Python 3.10+，使用 -B 避免在只读安装目录生成缓存。输入与输出分离，每次使用干净输出目录。可用 SERIES_INPUT、SERIES_OUTPUT 或 --input、--output 改路径。只处理可信、静态、自包含的 SVG，运行前排除外链、活动内容与不可信 CSS。

## 配置

probe 汇总 JSON、任务文本、材料路径、SVG 元素与可见的命令行渲染器，控制台只打印前 4000 字符。run 依次合并输入根的 style_config.json、asset_mapping.json、series.json、case.json 和显式 --plan，顶层同名键后者覆盖。明确提供 rules 的外部计划优先于旧的 styles 和 asset_mapping 简写。不要混用冲突规则。所有素材路径相对输入根。

| 键 | 值与用途 |
|---|---|
| figures 或 drafts | 字符串路径数组，或对象数组。file 可写作 path 或 source，output 是无扩展名文件名，缺省为源文件主名。缺清单时递归推测 SVG，须人工排除参考图 |
| slots | 每图 id 到规则名的映射，优先于自动匹配。无 id 的元素可用 index:序号，序号从根节点 0 起按 XML 前序计 |
| counts 与 protect | 每图规则名到期望命中数的对象，以及锁定子树的 id 数组。数量统计按命中元素计算。一个科学节点请选择一个锚点计数 |
| rules | 键匹配 data-stage、data-role、id，也支持 #id、.class、@text 等单标签。值含 style 或 asset。多条自动规则可合并，冲突跳过该稿 |
| style | 叶节点的 fill、stroke、stroke-width、stroke-linecap、stroke-linejoin、color、font-family、font-size、font-weight。避免对有嵌套 tspan 的父级做宽泛修改 |
| asset | 现有 image 槽使用的 PNG、JPEG 或独立 SVG，嵌入 data URI。图标能整体替换，内部路径不会自动展开 |
| styles、asset_mapping | 可选简写，分别为规则名到属性字典、规则名到素材路径 |
| bindings、evidence | 契约键到数据源名的映射，及有可查证依据的补充字段对象 |

具体格式见 config/series.json 和 examples/usage.md。参考图没有结构化规则时，由 Agent 按 SKILL.md 提取并复核。需要局部替换矢量组时，在工作区基于已核实的边界建立同尺寸 image 槽，保留原变换、层级和其他节点。把预处理差异记入 evidence。严禁删除组内非目标。

## 结果与校验

result.json 保存 case_id、status、uncertainty、limitations、change_records、evidence 和文件摘要。change_records 包含实例位置与改前改后属性，可能含内嵌图像。回滚时优先按 source_sha256 找原稿，或按 index 恢复 before 整组属性。style_config.json 可作为下一次 --plan 输入。asset_mapping.json 的 figures_used 记录实测数量、实例、渲染方式与保护签名。labels.csv 以 text 为单位记载文本及本地坐标，按纯文本打开。输出路径均相对输出根。

识别 required、properties、fields、裸列表、output_fields。bindings 的数据源可选 svg_files、png_files、files、figures、figure_count、style_config、asset_mapping、labels、rules、mapping、evidence。files 仅含图稿和预览。例子见配置。固定字段沿用其真实语义。自定义结构在 evidence 中按契约键给出真实值，必要时先试跑再据产物填入重跑。未知字段写 null 并报错。检查常见类型、enum、minItems、嵌套 required 与 items，不实现完整 JSON Schema。额外路径、复杂嵌套、禁止额外字段等要求需 Agent 逐条比对。

check 对照输入重读 SVG、实测摘要、实例样式、素材字节和保护签名。签名按 XML 元素顺序、标签、非授权属性、文本和尾文计算，忽略命名空间前缀和属性顺序。目标元素的 style 字符串整体排除，脚本保留未命中的声明。无法判断样式继承、视觉等价或科学含义。check 返回 0 表明契约基础检查和文件完整性通过，仍须查看 partial。返回 1 表明检查不符，2 表明执行失败或无可用图。自测用 `python3 -B scripts/series.py --self-test`。

优先尝试 resvg、rsvg-convert、Inkscape、CairoSVG。可选 Pillow 10.1+ 仅近似画平面图元、简单文字和 PNG/JPEG，白色画布、默认字体，透明度、排版、图形边界可能不同。复杂路径、变换和 SVG 图标需完整渲染器。无可用后端时保留 SVG 与诊断。fc-match 只提示可能替代字体。不得把 SVG 可解析或 PNG 文件头检查当成视觉验收。

## 保留性证明（v5 增量）

scripts/verify_preservation.py 独立于 series.py，只读原稿与成品 SVG，不做任何修改：
- 几何签名 = 形状标签（path/rect/line/circle/ellipse/polygon/polyline）及其坐标、d、points、transform 的多重集；样式属性不参与，<image> 的 href 允许随素材替换而改变（图片数量与几何仍比较）。
- 文字签名 = <text> 字符串多重集；texts_preserved 单独给出。
- 输出 preservation_report.json：逐图 geometry_preserved/texts_preserved/形状数/文本数/改前后样式摘要/差异；输入无同名原稿的成品标 
ew_figure（不伪造比对）；坏 SVG 记 error。
- 退出码 0=全部保持，2=有几何或文字变化，1=无输出/输入错误。合成夹具实测见 REPORT.md。

与 series.py check 的关系：check 校验契约、受保护子树签名、素材摘要与实例样式；verify_preservation 补齐全图形几何与文字保持的独立证据，并支持"输入原稿 → 成品"的逐图对照；两者都通过仍不替代人工视觉验收（重叠、字体、裁切需看预览）。
