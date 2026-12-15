# SUBMISSION — 科研绘图 · G01 系列图的素材与风格统一

## 好任务

一篇论文或一套汇报里常有多张系列科研插图：同类对象画法不同、配色与字体不统一；新增或替换其中一张时，又要重新调视觉细节，整套图很难保持统一。真正的风险不是"画不出来"，而是**改样式时把科学内容也改了**：节点数变了、箭头方向反了、单位/标签被改写、素材贴错对象，或者把整张位图包进 SVG 冒充可编辑图。团队还缺一份能继续复用的素材—角色映射和样式配置，换一张图就要从头再来。

本作品面向"系列图素材复用与风格统一"：从原稿、参考样式、授权素材和任务说明出发，把同类对象绑定到同一素材/样式规则，输出可编辑 SVG、预览、标签表、素材映射与可复用配置，并用独立校验证明**几何与文字未被改动、受保护区域未变**。不负责凭空生成科学结构、推断缺失数据或改写标签语义。

## 好作品

入口 `SKILL.md`（有效 name/description frontmatter），纯文本；运行只需 Python 3 标准库（近似预览可选 Pillow；有 resvg/rsvg-convert/Inkscape/CairoSVG 时用完整渲染器）。快速开始三条命令：

```sh
python3 -B scripts/series.py probe
python3 -B scripts/series.py run
python3 -B scripts/series.py check
python3 -B scripts/verify_preservation.py --input /input --output /app/output   # 保留性证明
```

- **输入/输出**：读 `/input` 的 `case.json`、`task.md`、原稿 SVG、参考样式、授权素材；写 `/app/output` 的每图 SVG（+可用的 PNG 预览）、`style_config.json`、`asset_mapping.json`、`labels.csv`、`result.json`、`preservation_report.json`。`SERIES_INPUT`/`SERIES_OUTPUT` 或 `--input`/`--output` 可改路径；`--plan` 接收整理好的 `/app/work/plan.json`。所有素材路径相对输入根，不覆盖原始材料。
- **角色与实例分离**：`figures` 列每图输出名/方向/节点/标签/计数/保护区；`slots` 把元素 id（或 `index:N`、`data-stage`/`class`/`#id`/`.class`/`@text`）绑到角色；`counts` 约束每个角色的期望命中数；`protect` 锁定不允许改动的子树；`rules` 给出样式（font-family/size/fill/stroke/stroke-width 等）或素材（PNG/JPEG/SVG 嵌入 data URI）；`style_config.json` 可直接作为下一次 `--plan` 复用。
- **改前改后留痕**：`change_records` 记录每个实例的位置与改动前后属性（可回滚）；`asset_mapping.json` 记录素材 SHA-256、实例、渲染方式与保护签名；`labels.csv` 记录每段文字的图、id、内容与坐标；`check` 对照输入重读 SVG、实测摘要、实例样式与保护签名，并做契约检查（required/properties/fields 对象列表/裸列表/output_fields，支持 bindings/evidence，未知字段写 null 并报错）。
- **保留性证明（v5 增量）**：独立脚本 `scripts/verify_preservation.py` 只读原稿与成品 SVG，对比几何（形状标签+坐标/path/transform 多重集，忽略样式属性，允许 `<image href>` 换素材）与文字（`<text>` 多重集），写 `preservation_report.json`；退出码 0/2/1；输入无同名原稿的成品标 `new_figure`，不伪造比对。与 `check`、`labels.csv`、`asset_mapping.json` 构成可复核证据链。
- **诚实失败处理**：缺素材时保留原引用、报告 `partial`，不复制节点凑数；缺完整渲染器时产出"近似预览"并明确标注（或记录预览失败），不把 SVG 可解析或 PNG 文件头当作视觉验收；生图模型不可用时走确定性合成并如实记录"未调用模型"，不把合成说成生成。

## 好效果

平台固定隐藏案例、基础 Agent 对照与评分由组织方执行；以下均为本地合成夹具实测（非平台隐藏案例，不预报任何平台分数）：

- **素材复用与风格统一**：横/纵两张合成图（不同方向、相同角色）统一图标、终点样式、连线（`#344155`, 3px）与字体（Arial 15），生成 2 SVG + 2 近似 PNG；两幅 PNG 的图标采样像素一致（RGB 18,101,97），方向与 12 mL 标签保留。
- **保留性**：`verify_preservation.py` 对照原稿与成品：形状 4→4、文本 2→2，`geometry_preserved=true`、`texts_preserved=true`；篡改一个 polygon 坐标后重跑退出码 2、`geometry_preserved=false`，恢复通过；新增图标 `new_figure`（不伪造比对）。
- **契约与可复用**：五种契约写法（required / properties / fields 对象列表 / 裸列表 / output_fields）各跑 probe→run→check 全部通过，自定义 `drawings` 等字段映射到真实产物；复用 `style_config.json` 重放后横图 SVG 逐字节一致；把标签 12 mL 改为 13 mL 后 `check` 返回 1 并定位差异，恢复后通过。
- **异常与降级**：缺失指定素材且计数不符时两图均报告缺素材、保留原引用、终点实测 1/期望 2，无虚假 PNG，状态 `partial`；`python -S` 无第三方包时仍产出 SVG、预览数组为空并记录失败。
- **限制（如实）**：本机无完整 SVG 渲染器与字体发现工具，字体以 Arial 名义核验、预览为 Pillow 近似，正常样例也如实标 `partial`；复杂 CSS、中文字体、位图分层、生图模型调用、冻结/隐藏案例与官方评测未在本地验证；几何/文字签名只能证明结构与文本未变，不能证明视觉等价（重叠、裁切、字体替换仍需查看预览）。与基础 Agent 的正式分差由平台对照给出。
