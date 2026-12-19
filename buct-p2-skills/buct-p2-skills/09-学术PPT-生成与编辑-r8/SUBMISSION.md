# 提交说明：学术 PPT 生成与编辑

## 好任务

组会、答辩和评审前，研究者经常要"从论文/材料生成一份能讲的学术 PPT"，或在已有汇报上"只改该改的几页"：换一页结果、改标题与讲稿、换图、增删/重排页。真实痛点不是"生成不出幻灯片"，而是：改一页时顺手改坏母版和其他页；关键数字/图号/单位抄错；旧文改漏；模板字体/页脚/主题被覆盖；导出后字体替换或溢出；多轮迭代后回不到上一版、说不清哪版是交付版。本作品把"自动发现输入 → 判断生成/编辑/混合 → 带旧值守卫的编辑或抽取式生成 → 真实渲染 → 从交付文件读回核验 → 契约输出"做成一条可复跑的命令，并保留逐页证据、版本与未决项。

## 好作品

入口 `SKILL.md`（有效 name/description），纯文本；仅依赖 Python 3.10+ 标准库与 `python-pptx`（Pillow/pypdf 可选）。默认一条命令：

```bash
python3 -B /skills/weekly-skill/scripts/acadppt.py auto
```

- **自动发现与分流**：递归扫描 `/input` 的 `case.json`/任务文本/论文/数据/图片/起始稿/模板；`edit`（起始稿+编辑意图）、`mixed`（保留前 N 页、其余重建）、`generate`（模板/材料建稿）自动判定；`case_id` 与契约字段原样保留。
- **只改该改的**：编辑走 `planner.py`+`editor.py`，标题/副标题/正文/备注/全文替换/换图/删/复制/移动/新增页/表格单元格/追加行均带**完整旧值守卫**；旧值不符即拒绝并写 `unresolved`，不静默改错；对未指定页面/母版/版式/主题/页脚用内容哈希证明未变，目标外改动进入 `unexpected_changes`；支持回滚、版本快照、计划哈希与重复运行幂等。
- **生成质量**：抽取式生成从材料取句与数字，每页有主张、要点、来源定位（`[S#·p.#]`+短引）与独立讲稿；原生表格/图表只用真实数据；模板母版/版式/页脚/页码继承；无模板用内置 16:9；字号阶梯与溢出估计；全来源覆盖/未覆盖清单、不确定性与限制如实记录。
- **真实渲染与读回**：优先 LibreOffice `soffice`，Windows 回退 PowerPoint COM；产出 PDF + 逐页 PNG 并检查页数/空白页/墨迹；交付后重新打开 `.pptx` 逐页读回标题、正文、备注、版式、图片、表格与哈希；无渲染器时明确 `partial`，不把"文件存在/可解析"当视觉验收。
- **契约与可核验**：支持五种 `output_contract` 形状、嵌套、别名与类型适配；未知必填字段写 `null` 并降级；`case_id` 最后强制还原；`verify.py` 读回 + `verify_contract.py` 独立复核；`result.json` 含逐页证据、变更记录、模板完整性、渲染记录、不确定性与限制。
- **失败处理**：空输入/损坏 deck/缺模板/缺图/缺字体/超限/路径含空格/跨 cwd 均有处理或降级；出错写 `failed` 结果与原因，不覆盖原稿。

## 好效果

平台隐藏案例与基础 Agent 对照由组织方执行；以下均为本地合成测试（非隐藏案例，不预报平台分数）：

- **自测 9 组**：`python -B scripts/selftest.py` → 9/9 PASS（约 23 秒），覆盖五类契约、自然语言编辑、结构化编辑、旧值守卫、生成、混合重建、契约五形状、幂等重跑、坏输入/空输入/损坏 deck/路径含空格。
- **编辑夹具（4 页起始稿+结构化编辑）**：`auto` 仅改第 3 页标题（"结果"→"收率"）并更新讲稿，其余页/母版未变；旧值守卫命中 1 次；`verify=PASS`（24 checks, 0 failures）；PowerPoint COM 真实渲染 4 页 PDF+4 PNG；`status=success`，`pptx/evidence_map/speaker_notes/preview` 契约字段全部落到真实产物。
- **生成夹具（论文+数据+模板）**：生成 8 页可编辑稿（含原生表格/图片/备注/来源定位）；`verify=PASS`（19 checks）；真实渲染 8 页 PDF+8 PNG；`status=success`。
- **v4 适配增量（对照外部模型版做的补强）**：① 契约字段**反向别名**解析（`pptx`/`evidence_map`/`speaker_notes`/`preview` 等外部命名可映射到真实产物）；② 兼容 `case.edits` 中 `{"page","expect":{shape_id:旧文},"replace":{shape_id:新文},"notes"}` 形态的守卫式编辑（旧文不符则不应用）；③ 契约字段在 `verify` 前预合并，修正"字段已产出但校验仍报缺失"的顺序缺陷。修正后在上述两夹具上由 `FAIL(4)` 变为 `PASS`。
- **限制（如实）**：以上为自造合成输入，隐藏案例格式/内容未知；本机验证使用 Python 3.12 + python-pptx 1.0.2 + PowerPoint COM（另一验证环境为 Python 3.14 + Pillow/pypdf）；没有 LibreOffice 时真实渲染走 PowerPoint COM；自动生成是抽取式，不判断科学结论真伪；技术校验不替代人眼审美/科学复核；未取得/未核实平台隐藏案例与基线分差。公开仓库链接在 `GITHUB_URL.txt`。

---

## 题目

玻尔高校挑战赛·北京化工大学分站赛 第二期，任务 `ppt-6ad93034`：
**学术 PPT 生成与编辑**。要求一个可直接提交、可运行、可核验的纯文本
Agent Skill 包，覆盖从材料生成学术 deck，以及在起始稿上做“只改该改的”
受控编辑，并适配未知的隐藏用例输入格式与输出契约。

## 一句话方案

`python3 -B /skills/weekly-skill/scripts/acadppt.py auto` 一条命令完成：
递归发现输入 → 判断生成/编辑/混合 → 解析需求与契约 → 执行带完整旧值守卫的
编辑或抽取式生成 → 真实渲染 → 从交付文件读回核验 → 写 `result.json` 与证据。
没有渲染器或存在未解析项时，状态诚实降为 `partial`。

## 与题目要求的对应

| 要求 | 实现 |
| --- | --- |
| 一条命令、自动判断类型 | `acadppt.py auto`；`detect_task_type` 综合起始稿、材料、编辑动词和“保留前 N 页重做”模式 |
| 生成 + 编辑都支持 | `generate.py` 抽取式生成；`planner.py` + `editor.py` 守卫式编辑；`mixed` 先保留前 N 页再重建其余页 |
| 真实起始稿/模板/母版/版式 | python-pptx 打开起始稿；模板版式与 chrome 复制；母版/版式/主题哈希审计 |
| 结构化编辑表 | 支持 case.json 的 `edits/operations/changes/slide_edits`、Markdown 指令表、自然语言、`--edits`、`--plan` |
| 编辑操作 | 标题/副标题/正文/备注、全文替换、换图、删除/复制/移动/新增页、表格单元格、追加行 |
| 完整旧值与拒绝 | 文本、备注、表格单元格都带旧值守卫；不匹配即拒绝并写 `unresolved`，原文件不覆盖 |
| 只改该改的 | 内容哈希对比；目标外改动进入 `unexpected_changes`；母版/版式/主题/页脚保护 |
| 回滚/版本/幂等 | `work/backup/`、`versions`、`rollback`；计划哈希 + 输入哈希台账；第二次运行字节一致 |
| 每页主张与来源 | 每页 `claim` + `[S1·p.3]` 定位 + 短引文；`sources.md` 证据映射 |
| 讲稿备注 | 生成时写备注；编辑时保留未指定备注；`speaker_notes.md` 导出 |
| 全来源覆盖/未覆盖 | `coverage` 统计材料、单元、已引用、未覆盖清单，不虚报 |
| 不确定性与限制 | `uncertainty`、`limitations`、`unresolved`、`contract.missing` |
| 真实渲染 | `soffice` → PowerPoint COM → PDF-only；PDF/PNG 页数与空白页检查 |
| 无渲染时诚实 | `rendering.status=unavailable`，`reviewed=false`，整体 `partial` |
| 输出契约 | 五类形状、别名、嵌套路径、类型适配；未知必填写 `null` 并降级 |
| `case_id` 原样 | 契约合并后再次强制写回原始 `case_id` |
| 独立校验 | `verify.py` 读回交付文件；`verify_contract.py` 独立检查契约与文件存在 |
| 坏输入/路径/重跑 | 空输入、损坏 deck、缺失图片、缺失模板、空格/中文路径、跨 cwd、幂等均有处理或测试 |
| 纯文本/无网络 | 仅 Python 标准库 + python-pptx；Pillow/pypdf 可选；无账号/Token/网络请求 |
| 确定性 | 固定排序、固定文件名、固定 JSON 键；同一输入重复运行字节一致 |
| AIGC 标识 | 生成用末页，编辑优先复用或在改动页加显式文案 + `docProps/custom.xml` 七字段隐式标识，注册 content types/rels |

## 相对当前版本的改进（对应缺点 a—g）

### a) 不依赖 Agent 手写复杂中间文件

- `auto` 从 `/input` 直接发现 case/task/deck/template/materials，不需要先由
  Agent 生成一份巨大的 `edits.json`。
- 自然语言、Markdown 指令表、case 字段、`--edits`、`--plan` 四条入口并存；
  默认路径不要求任何手工中间产物。
- 编辑计划、备份、版本、渲染证据都由管线写入 `/app/work`，可审计但非必需。

### b) 自适应发现与容错

- 递归扫描；大小写不敏感的后缀；名称提示（deck/template/起始/模板）。
- 解析多套 case 字段别名；任务文本与 case 文本合并；显式路径优先于猜测。
- 页码支持 `3`、`第3页`、`slide 3`、`page 3`；操作支持中英文别名。
- 缺失模板退化为内置版式；缺失图片进入 `unresolved`；损坏 deck 返回 `failed`
  且不覆盖原文件；空输入仍写 `result.json`。

### c) 输出质量：图表/叙事/模板/溢出/备注/来源

- 原生表格与原生图表只用真实数值；没有数值不造图。
- 固定页数角色分配；标题压缩到约 24 个中文字符；正文要点限长并带定位。
- 模板母版/版式/页脚/页码继承；无模板时使用内置 16:9 简洁版式。
- 文本按形状宽度/高度做字号阶梯与几何溢出估计；渲染后做空白页检查。
- 每页备注包含主张、要点、时间与来源；`speaker_notes.md` 同步导出。
- `coverage.uncovered` 如实列出未使用单元，不把“材料存在”当成“已引用”。

### d) 真正的产物核验

- 交付后重新打开 `.pptx`，逐页读回标题、可见文本、备注、版式、图片、表格。
- 核对声明的 SHA-256、页数、契约字段、编辑后置条件、模板完整性。
- 对比修改前后所有页面的内容哈希，目标外变化即失败。
- 渲染检查页数、PNG 数、空白页；没有渲染就明确 `partial`。
- 任何未解析/失败/契约缺失都会反映在 `status`、`reviewed`、`uncertainty` 中。

### e) 完整契约映射

- 五种形状 + 嵌套路径 + 别名 + 类型适配，见 `config/contract_shapes.json`。
- 未知必填字段写 `null`，记录 `contract.missing/null_fields`，状态降级。
- `case_id` 最后强制写回原值，契约别名不能覆盖。
- `presentation` 文件路径在输出目录中验证存在；结果字段指向真实文件。

### f) 真实渲染，拒绝“文件存在即成功”

- 优先 `soffice`，Windows 上回退 PowerPoint COM；两者都没有才 `unavailable`。
- 逐页 PNG 用 Pillow 做空白页/墨迹检查；PDF 页数与 deck 页数比对。
- `reviewed` 需要真实渲染 + 读回 + 契约通过三者同时成立。
- 报告与 `limitations` 明确：自动化检查不等于人眼审美验收。

### g) 稳健性与预算

- 单次运行通常在数秒到约 1 分钟；selftest 9 组约 25 秒。
- 异常统一捕获，写 `failed` 结果和错误摘要，不留下半成品覆盖原稿。
- 幂等：第二次运行跳过已满足的操作，交付字节一致。
- 纯文本包 ≤50 文件、单文件 ≤500KB、总量 ≤2MB；无二进制、无缓存、无密钥。
- 测试覆盖：生成、自然语言编辑、结构化编辑、混合重建、旧值守卫、
  五类契约、幂等、空输入、损坏输入、回滚、AIGC。

## 隐藏用例适配策略

1. **输入格式未知**：先递归找 `case.json`，再找任务文本，再按名称提示找
   deck/template/materials；不假设固定目录层级或固定文件名。
2. **编辑指令未知**：同时尝试 case 结构化字段、Markdown 表格、自然语言；
   解析不了就进 `unresolved`，不猜。
3. **契约未知**：五类形状 + 别名 + 嵌套；未知字段 null + 降级；绝不改
   `case_id`。
4. **模板未知**：优先显式 template；否则用名称提示；再否则用起始稿当模板/
   内置版式。模板缺失不阻塞生成，只在 `limitations` 说明。
5. **混合任务**：识别“保留前 N 页，其余重做”，先做范围删除，再从材料生成，
   最后统一读回核验；保留页不变由哈希证明。
6. **无渲染环境**：不假设一定有 LibreOffice；没有就 `partial`，不伪造
   `reviewed=true`。
7. **中文/长文本/空格路径**：UTF-8 读写、绝对路径解析、`Path` 处理；
   文本裁剪与字号阶梯避免明显溢出。

## 文件清单

| 文件 | 作用 |
| --- | --- |
| `SKILL.md` | 技能入口、快速开始、模式、契约、限制 |
| `README.md` | 安装、用法、输出、编辑模型、测试、排错 |
| `SUBMISSION.md` | 本文件：题目映射、改进、隐藏用例策略 |
| `REPORT.md` | 本机真实测试命令与观察 |
| `GITHUB_URL.txt` | 提交仓库地址（首行精确 URL） |
| `config/defaults.json` | 默认路径与渲染配置 |
| `config/edit_ops.schema.json` | 结构化编辑 JSON Schema |
| `config/contract_shapes.json` | 五类契约形状、别名与规则 |
| `examples/task_generate.md` | 生成任务示例 |
| `examples/task_edit.md` | 编辑任务示例（自然语言 + 表格） |
| `examples/case_generate.json` | 生成 case 示例 |
| `examples/case_edit.json` | 编辑 case 示例（含结构化 edits） |
| `examples/edits.json` | 独立结构化编辑列表 |
| `examples/edit_instructions.md` | Markdown 指令表示例 |
| `examples/output_contract.json` | 嵌套契约示例 |
| `examples/paper.md` | 合成论文材料 |
| `examples/data.csv` | 合成数值数据 |
| `tests/README.md` | 测试运行说明 |
| `scripts/acadppt.py` | CLI 与编排 |
| `scripts/core.py` | 发现、抽取、需求、契约 |
| `scripts/planner.py` | 指令解析与编辑计划 |
| `scripts/editor.py` | 守卫式应用、版本、回滚 |
| `scripts/generate.py` | 抽取式生成 |
| `scripts/deckops.py` | python-pptx 操作与指纹 |
| `scripts/content.py` | 句子/章节选择与主张 |
| `scripts/render.py` | PDF/PNG 导出与检查 |
| `scripts/verify.py` | 交付物与契约核验 |
| `scripts/verify_contract.py` | 独立契约校验 CLI |
| `scripts/aigc.py` | 显式标识与隐式元数据 |
| `scripts/selftest.py` | 合成端到端测试 |

## 验收命令

```bash
# 1. 技能自检
python3 -B /skills/weekly-skill/scripts/acadppt.py --self-test

# 2. 实际运行
python3 -B /skills/weekly-skill/scripts/acadppt.py auto

# 3. 独立契约校验
python3 -B /skills/weekly-skill/scripts/verify_contract.py \
  /app/output/result.json \
  --contract /input/output_contract.json \
  --case-id "$CASE_ID" \
  --output-dir /app/output

# 4. 交付物读回校验
python3 -B /skills/weekly-skill/scripts/acadppt.py verify
```

## 诚实边界

- 本地测试全部是合成数据；没有运行平台隐藏用例，也没有平台分数。
- 渲染成功只代表本机 PDF/PNG 产出与自动化检查通过，不代表人眼审美验收。
- 抽取式生成不能补写材料之外的知识；覆盖不全时会在 `coverage.uncovered`
  与 `limitations` 中列出。
- 复杂 SmartArt、动画、嵌入视频、密码保护 deck 未实现。
- 自然语言编辑解析不是全集；不确定的指令会拒绝执行并等待人工修正。

## 本地自测摘要

最近一次：`python -B scripts/selftest.py` → **9/9 组通过，24.84 秒**；
`python -B scripts/acadppt.py --self-test` 走同一套测试。覆盖：

- 生成 8 页（模板页脚、原生表格、8/8 备注、真实渲染 8/8、verify 15 checks）；
- 自然语言编辑 6 页（标题/正文/备注/换图/表格/删除/新增/全篇替换/回滚，
  verify 24 checks）；
- 结构化编辑 5 条（applied 5、failed 0、verify 24 checks）；
- 混合模式（保留前 3 页 + 生成 5 页 = 8 页，verify 24 checks）；
- 旧值守卫（partial、0 applied、原稿 6 页不变）；
- 五类契约（各 3 页，20 项检查）；
- 幂等（两次输出 SHA-256 相同）；
- 空输入/损坏输入（partial / failed，均写 result.json）。
