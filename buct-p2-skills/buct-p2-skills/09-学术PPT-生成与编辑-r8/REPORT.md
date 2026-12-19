# Round 8 编辑与保真复核

2026-12-19 在 Windows 用同一批合成输入实测。旧最佳历史成绩 67.00（163778），R5b 和 R8 无平台成绩。本次未提交、未推送，GITHUB_URL 指向待发布的 -r8 目录。旧版本和旧目录保留。

|实测项目|R8|R5b|旧最佳|
|---|---|---|---|
|local_rewrite|success，仅第 3 页 XML 改动|success，1–4 页全改|success，1–4 页全改|
|cross_page|success，改第 3 页 XML 与第 3、4 页备注|partial，4 页 XML 全改，漏第 4 页备注|partial，同 R5b|
|image_text|success，4 页，1 图，1 张原生表，4 页讲稿|success，8 页，0 图，1 表|success，8 页，0 图，1 表|
|原 edit / generate 回归|4 / 4 页，均 success|4 / 8 页，均 success|4 / 8 页，均 success|

以各包 scripts/acadppt.py auto 或 R8 根 auto.py 指向同一 input，分开 work 与 output。三组留出均用 PowerPoint 导出 PDF 和 PNG。各版本两次编辑均各 4 页，生成分别为 4、8、8 页，PNG 与 PDF 页数一致。三版四个契约字段 pptx、evidence_map、speaker_notes、preview 均通过。R8 内置 verify 分别通过 24、24、19 项。复看 R8 三组渲染缩略图，核对了标题、原图、替换素材和表格。输出字段通过仍需另查实际页数与素材。

按 ZIP 部件解压后逐字节比较。两次编辑均将第 3 页对象 2 的“结果”改为“收率”，讲稿为“报告收率为12.30%。”。跨页另写第 4 页“说明样本有限，不能外推（修订）。”。除上述 slide3.xml 和相应 notesSlide XML，ppt/ 下所有部件一致，含全部关系、原图、表格所在页、母版、布局和主题。包级另改 [Content_Types].xml、_rels/.rels、docProps/custom.xml 用于 AIGC。生成实查 4 页均引用 slideLayout2 → slideMaster1，模板原有母版、布局、theme1 无字节变化，新增备注母版及 theme2。四页备注逐字回读一致。第 2 页 A/B/C 为 12.30%、14.50%、11.80%。第 3 页图片 SHA-256 与 640×360 输入一致，为 5b695a1ce20854e264ddc384e1eb0d8a12f10630dd9502ac218bdbc911407052。

补充反例在第 2 页放入跨 run 的 Alpha、同文邻框、表格及两个共享图片的对象。两旧版误改邻框、表格、第一页正文及备注，且未换指定图。R8 仅将对象 6 改成 Beta，保留加粗后缀，替换对象 9，保留对象 8 和原媒体。错误表格旧值、过期备注和不存在的对象均拒绝，整体 partial。仅 slide2.xml、其关系及新增 image2.png 在 ppt/ 中有差异，PowerPoint 实渲 4 页。

planner.py 保留对象键、旧值和独立 notes。editor.py 按对象回读，固定页序还原受保护部件。deckops.py 避免读字体时创建节点，按原始区间替换，换图保留对象身份。aigc.py 优先复用标签或落在改动页。acadppt.py 与 generate.py 读取声明页数和完整 pages，显式图片绕过文件名与大小筛选，缺素材报告 partial。selftest.py 原正例将旧值 1 指向表头“指标”，旧实现覆盖旧值后误改表头仍通过。修正为第 2 行第 2 列，断言整表。修正后自测 9/9。保留质量路径 probe → 读计划 → run --plan → check，跨页实测通过。另在不同工作目录以 ACADPPT_INPUT、ACADPPT_WORK、ACADPPT_OUTPUT 指定路径后零参数运行 auto.py，局部编辑通过。

限制与回滚。probe 仍可能提示自然语言页数、时长或受众未识别，生成阶段优先采用明确 slide_count。固定页序且部件编号常规时才还原原字节，增删重排、异序编号和复杂嵌入对象需另查。仅改备注时若缺显式标识，会在目标页加标识。无可执行编辑时保留原页，可能缺显式标识，需复核 partial。复杂字段、跨段匹配、同页多素材和长表需人工核对。精确恢复原稿可复制 work/backup/input_deck.pptx，rollback 命令会重加标识。包回滚使用独立 R5b 或旧最佳快照。

以下保留此前版本的测试记录，历史数字仅对应当时版本。

# 本地测试报告

本报告只记录本机实际执行的命令与观察。测试数据全部为合成数据；没有运行比赛
平台的隐藏用例，也没有任何平台分数。渲染成功指本机渲染器产出了 PDF/PNG 并
通过页数与空白页检查，不代表人眼审美验收。

## 环境

| 项 | 值 |
| --- | --- |
| 操作系统 | Windows（Git Bash 终端） |
| Python | 3.14.6 |
| python-pptx | 1.0.2 |
| Pillow | 13.0.0 |
| pypdf | 6.21.2 |
| LibreOffice | 不在 PATH（`soffice` 不可用） |
| PowerPoint | 本机安装，COM 渲染可用；结果中 `rendering.engine = powerpoint` |
| 网络 | 测试期间未使用 |

## 命令

在包根目录执行：

```bash
python -B scripts/acadppt.py version
python -B scripts/selftest.py
python -B scripts/acadppt.py --self-test
```

`version` 输出：

```json
{"name": "academic-slides", "version": "1.0.0", "schema": "academic-slides/result/1.0"}
```

（实际输出还包含本机包路径，此处省略。）

最近一次完整测试结果：

```text
PASS contract_normalisation_units
PASS edit_pipeline
PASS structured_edit
PASS old_value_guard
PASS generate_pipeline
PASS mixed_pipeline
PASS contract_shapes
PASS idempotent_rerun
PASS bad_inputs
{"passed": true, "summary": "9/9 test groups passed", "elapsed_seconds": 24.84, ...}
```

`--self-test` 走同一套测试，结果为 9/9 通过。测试在系统临时目录创建 fixture，
不写入包内的输入/输出目录。

## 分组观察

### 1. contract_normalisation_units（9 项检查）

- 五类契约形状都能被归一化：required+properties、fields 列表、裸列表、
  output_fields 对象、嵌套路径。
- 必填字段识别正确；可选字段缺失不报错。
- 嵌套路径 `slides[].index`、`slides[].notes`、`verification.passed` 均能解析。
- 构造的结果对象通过字段校验。

### 2. edit_pipeline（26 项检查）

合成起始稿 6 页，含标题、副标题、正文、图片与图注、原生表格、页脚和备注。
任务文本包含标题替换、正文替换、备注替换、换图、表格单元格更新、删除页、
新增页、末页标题修改和全篇术语替换。

观察：

- 最终 6 页（删除 1 页、新增 1 页）。
- 标题、副标题、正文、备注、末页标题均按预期更新。
- 图片字节与替换源文件一致；显示框纵横比 1.777，原图 1.778，误差小于 3%。
- 原生表格目标单元格更新为 `42`。
- 页脚 `合成页脚 · BUCT` 与图注保留。
- 全篇替换后旧术语消失、新术语存在。
- `unexpected_changes = []`；模板母版/版式/主题保留。
- 独立读回核验 24 checks、0 warnings、0 failures；状态 `success`，
  `reviewed = true`；PowerPoint 渲染 6 页、6 张 PNG。
- 回滚命令恢复输入内容，且重新加上 AIGC 标识。

### 3. structured_edit（13 项检查）

`case.json` 直接提供 5 条结构化编辑：标题、正文替换、表格单元格、删除页、
备注。所有旧值都使用起始稿中的真实文本。

观察：

- `planned=5, applied=5, failed=0, unresolved=0`。
- 6 页变为 5 页；标题、正文、备注、表格 `99` 均读回成功。
- `unexpected_changes = []`；模板完整性为 true。
- 独立核验 24 checks、0 failures；状态 `success`，`reviewed = true`。

### 4. old_value_guard（6 项检查）

任务要求把一段不存在的旧文本替换为新文本。

观察：

- 状态 `partial`；`planned=0, applied=0, unresolved=1`。
- 未解析原因记录为 `old text not found in target scope`。
- 交付的是输入稿的安全副本，原有 6 页内容未变。
- 没有把失败伪装成成功。

### 5. generate_pipeline（18 项检查）

用合成论文、CSV、PNG 和模板生成 8 页中文汇报，固定受众/时长/页数。

观察：

- 8 页，每页都有备注。
- 第 5 页含 1 个来自 CSV 的原生可编辑表格。
- 模板页脚保留，模板母版/版式/主题保留。
- 生成标题长度受控（中文标题上限约 24 字），没有整段摘要直接塞进标题。
- 每页正文要点带 `[S1·...]` 形式来源定位。
- 独立核验 15 checks、0 failures；PowerPoint 渲染 8 页、8 张 PNG；
  状态 `success`，`reviewed = true`。
- 覆盖统计：3 份来源、18 个单元、7 个单元在页面中出现，
  11 个未覆盖单元列入 `coverage.uncovered`。这是抽取式生成的真实覆盖，
  没有把未使用材料声称为已使用。

### 6. mixed_pipeline（11 项检查）

合成起始稿 6 页 + 合成论文/CSV；任务为“保留前 3 页，其余页面基于材料重做，
总页数 8 页”。

观察：

- 任务类型识别为 `mixed`。
- 前 3 页标题保持 `原稿标题`、`研究结论`、`实验装置`。
- 删除原第 4—6 页，生成 5 页新材料页，最终 8 页。
- `stats.applied=3`（范围删除），`stats.generated_slides=5`，
  `stats.slides_after=8`，与最终页数一致。
- 8 页均有备注；`unexpected_changes = []`。
- 独立核验 24 checks、0 failures；状态 `success`，`reviewed = true`。

### 7. contract_shapes（20 项检查）

对同一份 3 页生成结果分别使用五种契约：

1. `required` + `properties`
2. `fields` 列表
3. 裸字符串列表
4. `output_fields` 对象
5. 嵌套 `slides[].index`、`verification.passed`

观察：五种形状的 `result.json` 都包含原始 `case_id`、`presentation`、
`slide_count` 和契约要求的字段；页数均为 3；独立契约校验通过。

### 8. idempotent_rerun（5 项检查）

对同一输入连续运行两次编辑计划。

观察：

- 第二次运行记录 `skipped_idempotent=1`，其余已应用操作不再重复写入。
- 两次交付文件 SHA-256 完全相同：
  `195153ed89fd14bddb2a511f28651cf33be471dfecd5ce1c68b1c7682f74edf5`。
- 第二次独立核验仍通过。

### 9. bad_inputs（5 项检查）

- 空输入目录：仍写出 `result.json`，状态 `partial`，不是 `success`。
- 损坏的 `.pptx`：状态 `failed`，错误记录为
  `cannot open starting deck: PackageNotFoundError`；原文件未被覆盖。

## 示例输入与带空格路径

把 `examples/` 中的 `paper.md`、`data.csv`、`case_generate.json`、
`task_generate.md`、`output_contract.json` 复制到带空格的临时目录：

```text
<input space>/  ->  --input
<work area>/    ->  --work
<output area>/  ->  --output
```

执行 `auto` 后的观察：

- 退出码 0，`status=success`，`task_type=generate`，8 页。
- `verify PASS (22 checks, 0 warnings, 0 failures)`；
  PowerPoint 渲染 8 页、8 张 PNG；`reviewed=true`。
- 嵌套契约（`slides[].index/title/notes`、`verification.passed/reviewed`）
  `missing=[]`、`null_fields=[]`、`type_mismatches=[]`。
- 最终标题示例：`水位管理与植被配置是影响城市湿地碳汇能力的关键…`、
  `关键数据｜biomass_t_ha`、`遥感反演在云雨天气下存在数据缺口`。
- 原生表格 1 个；材料中的“说明：本文为合成材料”免责声明没有进入正文。
- 带空格的输入/工作/输出路径均正常，未出现路径拼接错误。

## 额外手工检查

除 selftest 外，还从命令行手工运行过：

- 结构化 `case.json` 编辑（5 条）：`status=success`，`verify PASS`，
  `unexpected=[]`，PowerPoint 渲染 5/5。
- 混合模式：3 页保留 + 5 页生成，`status=success`，`verify PASS`，
  `generated_slides=5`，`slides_after=8`。

这些运行与 selftest 的新增分组一致，因此最终版本把两者纳入自动测试。

## 真实渲染与视觉检查

- 本机没有 LibreOffice，`render.py` 自动选择 PowerPoint COM：
  `Presentations.Open` → `SaveAs(..., 32)` 导出 PDF → `Export(..., 'PNG', 1280, 720)`。
- 每个成功用例的 `rendering.page_count` 与 `png_count` 都等于最终页数。
- PNG 空白页检测使用 Pillow 的墨迹比例；未发现空白页。
- 只做了自动化检查（页数、PNG 完整性、空白页、几何溢出估计），
  **没有**逐页人眼审美评审，也没有做字体替换/字形覆盖的专业检查。
  `rendering.visual_review` 因此是 `automated-only`。

## 已知限制与未验证项

1. 生成是抽取式的，不能改写或扩写；材料之外的背景知识不会被补充。
2. 中文分句、章节识别、标题压缩是启发式规则；扫描 PDF、双栏排版、
   复杂公式可能抽取不佳。
3. 复杂 SmartArt、动画、嵌入视频、受密码保护的 deck 未测试，也不在支持范围。
4. 图片替换只保证显示框和纵横比，不做内容识别或智能裁剪。
5. 无渲染器时只能做几何溢出估计，不能判断真实字体替换和视觉美观；
   此时状态为 `partial`，`reviewed=false`。
6. 自然语言编辑解析覆盖常见中英文表达，但不是全集；不确定的指令会进入
   `unresolved`，需要人工修正后重跑。
7. 隐藏用例的输入格式未知；本包通过递归发现、名称提示、case 字段和
   多形状契约做适配，但不能保证覆盖所有可能的字段命名。
8. 不同 PowerPoint/LibreOffice 版本的渲染像素可能有差异；交付以 `.pptx`
   内容为准。
9. 本报告所有数字均来自本机合成测试，不是平台分数，也不能外推为隐藏用例
   的通过率。

## v4 复测（我方环境，非隐藏案例）

- 环境：Windows 11、Python 3.12.14（DSH 运行时）、python-pptx 1.0.2、Pillow 12.x、PowerPoint COM 可用（soffice 不在 PATH）、无网络。
- 命令与观察：
  - python -B scripts/selftest.py → {"passed": true, "summary": "9/9 test groups passed", "elapsed_seconds": 23.28}。
  - 编辑夹具（4 页起始稿 + case.edits 的 page/expect/replace/notes 形态）：auto 只改第 3 页标题（结果→收率）并更新讲稿；verify=PASS (24 checks, 0 warnings, 0 failures)；PowerPoint COM 渲染 4 页 PDF+PNG；status=success；契约字段 pptx/evidence_map/speaker_notes/preview 均落到真实产物。
  - 生成夹具（论文+CSV+PNG+模板）：生成 8 页（含原生表格、图片、备注、来源定位）；verify=PASS (19 checks)；渲染 8 页；status=success。
- 增量说明：新增契约反向别名、expect/replace 编辑形态兼容、verify 前契约预合并；修正前两夹具均 FAIL(4)（4 个契约字段 required missing），修正后 PASS。测试输入为合成数据，非平台隐藏案例；不虚构平台分数。

## Round 5b - ppt-6ad93034

Only SKILL.md and this report changed from R5. The new opening explains how
to inspect probe output, plan guarded edits, run auto and verify the deck.
The one-command auto.py fallback follows. All original instructions and
examples remain. Neither BASELINE nor the original R5 out directory contained
ACCEPTANCE.md, so the package retains the same 32 files.

- Local DPS passed all five checks for this task against BASELINE. A temporary
  drive isolated the default paths. From an unrelated directory, auto.py with
  zero arguments returned 0 and wrote a successful result.
- scripts/selftest.py passed 9/9 groups. On the synthetic edit fixture, probe
  detected edits and flagged the declared count, duration and audience for
  review. The separate verify command passed.
- OLD_BEST auto, R5b auto and the fallback each produced four slides and passed
  24 checks. Slide 3 changed to 收率 with updated notes. Slides, notes, status,
  statistics and contract matched after excluding only the differing PDF hash
  in the preview. The presentation hash matched.
- pre_submit.py and the UTF-8, exact GitHub URL and baseline file checks passed.
  No external model trial or platform submission was performed.

To roll back, copy SKILL.md and REPORT.md from BASELINE over the two files
in out/.


## Lead 修订（2026-12-16 15:43）

- 按 6.3 评审与 Lead 复核，去掉 description 中的“默认一键 auto”，并将第 3 步改为“probe 确认自动模式匹配才用 auto；否则准备 guarded edit plan 用 run --plan”；质量路径/fallback 保留；不再出现“默认一键”的首屏冲突。
- 本文件与 SKILL.md 同步；auto.py 为弱模型/预算只够一次时的 fallback；核心脚本未改（仅 R5b 的纯加法 probe/alias）。


## 页数契约补明（2026-12-19 14:30）

- 按 6.3 复审补充：优先级 有效 slide_count > 完整 pages > 任务要求 > 默认 8；编辑模式保持原页数（除非明确增删）；冲突/歧义给 warning/uncertainty；未指定页数/缺省规则已写进 SKILL/README；行为代码未改。
- 三组留出均指定 4 页；缺省 8 页场景未在留出覆盖（已知限制），代码已有默认逻辑。
