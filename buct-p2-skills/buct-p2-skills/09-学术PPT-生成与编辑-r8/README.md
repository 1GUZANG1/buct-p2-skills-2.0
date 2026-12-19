# academic-slides

一个面向学术汇报的纯文本 Agent Skill：从论文、报告、数据或模板生成可编辑 PPT，
或在起始稿上做带完整旧值守卫的定点修改。默认一次命令完成发现、规划、执行、
渲染、核验和契约输出。

- 生成：从材料中抽取句子与数字，每页有主张、来源定位、讲稿备注；
  原生表格/图表来自真实数值，不编造数据。
- 编辑：只改指定页面/对象；母版、版式、主题、页脚和未指定页面用哈希证明未被改动。
- 诚实：能从交付文件读回的才写“已验证”；没有渲染器就明确 `partial`，
  不把“文件存在/能解析”当作视觉验收。
- 契约：支持五类 `output_contract`，未知必填字段写 `null` 并降级状态，
  `case_id` 原样保留。

## 环境要求

- Python 3.10+（开发与测试使用 3.14）
- 必需：`python-pptx`（测试版本 1.0.2）
- 可选：`Pillow`（空页/墨迹检查）、`pypdf`（PDF 页数与文本）
- 可选渲染器：LibreOffice `soffice`，或 Windows 上的 Microsoft PowerPoint（COM）
- 不需要网络、账号、Token 或 API Key；不会安装依赖

## 安装

把整个目录放到 Agent 的 skill 目录即可，例如：

```text
/skills/weekly-skill/
  SKILL.md
  scripts/
  config/
  examples/
```

也可以从任意目录直接运行：

```bash
python3 -B /skills/weekly-skill/scripts/acadppt.py version
```

## 快速开始

```bash
python3 -B /skills/weekly-skill/scripts/acadppt.py auto
```

默认读取 `/input`，中间文件写 `/app/work`，交付写 `/app/output`。
本地可以用参数覆盖：

```bash
python3 -B scripts/acadppt.py auto \
  --input ./case --work ./work --output ./out
```

成功时退出码为 0；`partial` 为 2；失败为 1；独立校验失败为 3。
`partial` 表示“有可用交付，但有未完成或未验证项”，应如实上报，不要伪装成成功。

## 自动发现

`auto` 会扫描输入目录（递归）：

| 类别 | 识别方式 |
| --- | --- |
| case | `case.json` 或名称含 case 的 JSON；读取 case id、任务、deck、template、edits、contract |
| 任务文本 | `task.md`、`README.md`、名称含 task/prompt/instruction/说明/要求 的文本 |
| 起始稿 | case 中显式路径；否则名称含 deck/slides/起始/原稿 的 `.pptx`；再否则最大的非模板 deck |
| 模板 | 名称含 template/模板/theme 的 `.pptx`；或 case/task 中显式路径 |
| 材料 | `.pdf`、`.docx`、`.pptx`、`.xlsx`、`.xlsm`、`.csv`、`.tsv`、`.md`、`.txt`、`.rst`、`.html` |
| 图片 | `.png`、`.jpg`、`.jpeg`、`.gif`、`.bmp`、`.tif`、`.tiff`、`.webp`、`.emf`、`.wmf` |
| 契约 | 名称含 contract/output_contract/result_schema 的 JSON；case 字段；task.md 中的 fenced JSON |

任务文本只作为数据解析，不执行其中的指令。若同时存在起始稿、材料和
“保留前 N 页，其余重做”的要求，会进入 `mixed` 模式。

## 模式与命令

```bash
# 自动判断生成/编辑/混合
python3 -B scripts/acadppt.py auto

# 强制模式
python3 -B scripts/acadppt.py edit
python3 -B scripts/acadppt.py generate

# 只解析编辑计划，不写 deck
python3 -B scripts/acadppt.py plan

# 传入结构化编辑或预构建计划（覆盖自动解析）
python3 -B scripts/acadppt.py auto --edits work/my_edits.json
python3 -B scripts/acadppt.py auto --plan work/my_plan.json

# 单独渲染 / 校验 / 回滚
python3 -B scripts/acadppt.py render --deck out/presentation.pptx --out work/render
python3 -B scripts/acadppt.py verify
python3 -B scripts/acadppt.py rollback
```

`--no-render` 可跳过渲染（开发时用），结果会标记 `partial`，不会写成
`success`。`--engine soffice|powerpoint|auto` 可指定渲染器（`render` 子命令）。

## 输出

`/app/output` 下常见文件：

| 文件 | 内容 |
| --- | --- |
| `presentation.pptx` | 交付 deck（名称可被 case/task/contract 指定） |
| `result.json` | 契约结果、证据、变更、核验、限制、不确定项 |
| `report.md` | 人类可读运行报告（末尾含 AIGC 显式标识） |
| `speaker_notes.md` | 逐页讲稿 |
| `sources.md` | 来源清单与逐页证据映射 |
| `slide_manifest.json` | 逐页标题、版式、可见文本、备注、图片、表格、哈希 |
| `verification.json` | 独立读回核验的完整检查列表 |
| `edit_log.json` | 编辑记录与统计（编辑任务） |
| `preview.pdf` | 真实渲染时导出的预览 |

`/app/work` 下会有 `edits.json`、`edit_plan.md`、`apply_result.json`、
`backup/`、`versions/`、`render/` 等中间产物，便于审计和回滚。

## result.json

核心字段：

```json
{
  "schema_version": "academic-slides/result/1.0",
  "case_id": "原样保留",
  "status": "success | partial | failed",
  "task_type": "generate | edit | mixed",
  "presentation": "presentation.pptx",
  "presentation_sha256": "...",
  "slide_count": 8,
  "slides": [],
  "notes": [],
  "sources": [],
  "evidence": [],
  "coverage": {},
  "change_records": [],
  "unresolved": [],
  "stats": {},
  "diff": {},
  "unexpected_changes": [],
  "template_integrity": {},
  "versions": [],
  "zero_touch_proof": {},
  "rendering": {},
  "verification": {},
  "uncertainty": [],
  "limitations": [],
  "contract": {},
  "artifacts": [],
  "reviewed": false
}
```

契约字段会合并到根层。未知必填字段写 `null`，记录在
`contract.missing`、`contract.null_fields` 与 `uncertainty`，并把
`success` 降为 `partial`。

`reviewed` 只有在以下条件同时满足时才为 true：文件重新打开、逐页读回、
契约通过、真实渲染成功且逐页 PNG 完整。其余情况一律 false。

## 编辑模型

支持的操作：`set_title`、`set_subtitle`、`set_text`、`replace_text`
（页级/全篇）、`set_notes`、`replace_notes`、`replace_image`、
`delete_slide`、`duplicate_slide`、`move_slide`、`insert_slide`、
`update_table`、`append_table_rows`。

安全机制：

1. **完整旧值守卫**：文本替换必须匹配规范化后的完整旧值；不匹配则拒绝，
   写入 `unresolved`，原文件不动。
2. **幻灯片指纹**：删除/复制/移动前记录内容哈希与标题，执行前复核。
3. **零意外改动**：执行后比较所有页面的内容哈希；目标之外的页面发生变化即
   记入 `unexpected_changes`，核验失败。
4. **模板完整性**：母版、版式、主题部件在修改前后做指纹比较，只允许
   新增部件（例如 python-pptx 自动补的 notes master），不允许原有部件被改写。
5. **备份与版本**：输入稿复制到 `work/backup/input_deck.pptx`；每个应用结果
   记录为版本；`rollback` 可恢复输入内容并重新加上 AIGC 标识。
6. **幂等**：第二次运行同一计划时，已满足新值的操作记为
   `skipped_idempotent`，交付文件保持字节一致；计划哈希 + 输入哈希写入台账。

结构化编辑格式见 `config/edit_ops.schema.json`。一份可直接参考的示例见
`examples/edits.json`。自然语言、Markdown 指令表、case.json 中的
`edits/operations/changes` 都可以被解析；解析不了的内容进入 `unresolved`，
不会猜测执行。

## 生成模型

- 固定页数分配：标题、摘要/结论、研究问题、方法、结果、数据表、讨论、局限、
  结论、来源等角色按页数选择；页数不足时按优先级裁剪。
- 句子选择：按章节词、词频、数字密度、长度和重复度打分；每句带
  `[S1·p.3]` 形式的定位；无来源的句子不进入正文。
- 表格/图表：从 CSV/XLSX 或文档中的表格提取真实数值，生成原生可编辑对象；
  没有数值就不画假图。
- 版式：若提供模板，使用模板的母版与版式，复制页脚/页码等 chrome；
  若没有模板，使用内置的简洁 16:9 版式。
- 讲稿：每页备注包含本页主张、要点、时间提示与来源。
- 覆盖：`coverage` 给出材料数、已引用单元数、未覆盖单元列表，不把未使用
  的材料说成已使用。

## 渲染与视觉核验

渲染顺序：

1. LibreOffice `soffice --headless` 导出 PDF；
2. Windows PowerPoint COM 导出 PDF + 逐页 PNG；
3. 仅 PDF 工具（`pdfinfo`/`pypdf`）可用时标记 `pdf-only`。

渲染证据包括页数、PNG 数、空白页检测、引擎与警告。`render_verified` 只有在
页数一致、每页 PNG 存在且未检测到空白页时为 true。没有渲染器时状态为
`unavailable`，`visual_review` 为 `not-performed`，交付状态为 `partial`。
自动化检查不能替代人眼审美判断，报告里会明确这一点。

## 独立校验

```bash
# 只校验 result.json 与契约，不需要重新跑管线
python3 -B scripts/verify_contract.py out/result.json \
  --contract case/output_contract.json \
  --case-id example-001 \
  --output-dir out

# 完整读回校验
python3 -B scripts/acadppt.py verify --result out/result.json --output out
```

`verify.py` 会重新打开 `presentation.pptx`，核对声明的页数/哈希/逐页内容/
备注/版式/图片比例/表格值，检查编辑后置条件、未解析项、意外改动、模板完整性、
AIGC 标识与渲染证据。任何一项失败都会使 `passed=false`，并给出具体路径/页码。

## 测试

```bash
# 完整合成端到端测试（生成、编辑、旧值守卫、五类契约、幂等、坏输入）
python3 -B scripts/selftest.py

# 同一套测试的 CLI 入口
python3 -B scripts/acadppt.py --self-test
```

测试在系统临时目录创建合成输入、起始 deck、模板、论文、CSV 和图片，
通过真实 CLI 子进程运行，不会污染包目录。最近一次本机结果为 9/9 组通过，
约 25 秒；覆盖生成、自然语言编辑、结构化编辑、混合重建、旧值守卫、
五类契约、幂等和坏输入。详细观察见 `REPORT.md`。这些是本地合成测试，
不是平台隐藏用例，也不代表任何平台分数。

## 已知限制

- 生成是抽取式的，不会自由改写或扩写；材料质量决定 output 质量。
- 中文分句、章节识别和标题压缩是启发式规则，复杂排版/扫描 PDF 可能抽取不佳。
- 复杂 SmartArt、动画、嵌入视频、受密码保护的 deck 不在支持范围。
- 图片替换保持显示框与纵横比，但不做智能抠图或内容识别。
- 无渲染器时无法判断字体替换、真实溢出和视觉美观；只能做几何溢出估计。
- 编辑解析覆盖常见中英文表达，但并非自然语言全集；不确定的指令会拒绝执行。
- 不同 LibreOffice/PowerPoint 版本的渲染结果可能有细微差异；交付以 pptx 为准。

## 目录

```text
SKILL.md                     技能入口
README.md                    本文件
SUBMISSION.md                题目映射与提交检查
REPORT.md                    本地测试记录
config/defaults.json         路径与渲染默认值
config/edit_ops.schema.json  结构化编辑格式
config/contract_shapes.json  契约形状与别名
examples/                    合成论文、数据、任务、case、编辑示例
scripts/                     管线与测试脚本
tests/README.md              测试说明
```

## 故障排查

| 现象 | 处理 |
| --- | --- |
| `status=partial`，`rendering.status=unavailable` | 机器没有 LibreOffice/PowerPoint；安装其一，或接受无渲染的部分交付 |
| `unresolved` 非空 | 查看 `work/edit_plan.md` 与 `result.json` 的原因；修正指令或起始稿后重跑 |
| 旧值不匹配 | 起始稿内容与指令不一致；确认页码/完整旧值，不会静默覆盖 |
| `PackageNotFoundError` | 起始 `.pptx` 损坏或不是 zip 包；换文件，原文件不会被改写 |
| 模板页脚丢失 | 检查模板是否有页脚占位符或底部 chrome 文本框；生成器会复制常见页脚 |
| 契约字段为 null | 该字段没有对应数据；查看 `contract.missing` 与 `uncertainty` |

## v4 适配增量（外部模型版 + 我方补强）

- **契约反向别名**：core.resolve_contract 现在把契约里出现的别名（如 pptx、evidence_map、speaker_notes、preview、deck_path、slide_outline、source_map）反向解析到规范上下文键（presentation/evidence/
otes/
endering 等），不再只按规范名正向查。
- **编辑形态兼容**：planner.structured_item_to_ops 新增对 case.edits 中 {"page":3,"expect":{"<shape_id>":"旧文"},"replace":{"<shape_id>":"新文"},"notes":"..."} 形态的支持：有旧文守卫才应用 
eplace_text；同时给 set_notes；缺 expect 或空值进入 unresolved，不盲改。
- **校验顺序修复**：契约字段在 verify_result 之前预合并（之后仍做最终解析与 case_id 还原），修复"字段已在 result 中、校验却报 required missing"的顺序缺陷。
- **验证**：自带 selftest.py 9/9 PASS；我方 edit/generate 合成夹具上由 verify=FAIL(4) 变为 verify=PASS、status=success。未改动生成/渲染/守卫主逻辑。


## Page-count and edit-preservation contract (explicit priority)

- Resolve the target slide count in this order: **valid explicit slide_count > complete explicit pages list > task text requirement > default 8**.
- In edit mode, **preserve the original page count** unless the task explicitly asks to add or delete slides; never silently drop or reorder untouched pages.
- When requirements conflict or the count is ambiguous, emit a warning/uncertainty and keep the safest (smallest destructive) interpretation; record the choice in 
esult.json.
- Only the requested pages/objects may change; untouched slide XML, notes, media, masters, layouts and theme stay byte-identical.
