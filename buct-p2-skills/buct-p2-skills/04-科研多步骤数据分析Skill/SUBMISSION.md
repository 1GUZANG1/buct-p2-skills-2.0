# SUBMISSION - 多步骤数据分析 Agent（Multi-step Research Analysis Pipeline）

## 好任务

科研人员交给 Agent 的往往不是一道干净的编程题，而是一批原始表格加一句需求："缺失和重复怎么处理、分组有没有差异、结果画成什么图、最后给我一份能放组会材料的说明。"真实形态是多步骤编排：导入、核对字段、清洗、统计、出图、写报告，每一步依赖上一步产物，任何一步口径走偏，后面的数字和图形就整体失真。常见失败恰恰是过程不可复核：只剩一个结论，清洗掉多少行、按什么规则、异常怎么定都说不清，失败后只能从头再来。

本题作品把这条链做成**五段可审计流水线**：导入盘点 → 清洗 → 统计 → 出图 → 报告。每段都留下 inputs / rules / outputs / status / duration / error，报告里的数字全部从各段产物里读出来，而不是模型重打一遍。

## 好作品

入口 `SKILL.md`，纯文本资源，仅依赖 Python 3 标准库（统计部分自实现分布函数，不依赖 scipy）：

- `scripts/pipeline.py`：五段编排器。每段包在独立的 `stage()` 里，失败只记录 traceback、不抹掉前面已产出的文件；最后汇总 `result.json.steps`、`artifacts`、契约字段映射，状态如实取 `completed/partial/failed`。
- `scripts/clean_tables.py`：清洗引擎，缺失/低于检出限/非法哨兵分类留空、近似重复按主键归一化识别、单位可逆换算、逐单元格审计，**不做任何插补**。
- `scripts/stats_analysis.py` + `stats_core.py`：描述统计、正态筛查、参数/秩方法自动选择、效应量与 95% 区间、Holm 多重校正。
- `scripts/make_figures.py`：图型按数据结构选择，图注含 n/误差线定义/数据来源，导出 PNG 300 dpi + 矢量。
- `scripts/case_probe.py` / `scripts/verify_contract.py`：先盘点输入与契约，最后校验全字段。

关键设计：

1. **阶段化失败隔离**：某段崩溃不影响已产出的清洗表/统计结果，`steps[i].error` 保留原因，可断点续跑。
2. **数字同源**：`report.md` 由脚本从 `quality_report.json`、`stats_results.json`、`figures/result.json` 读取生成，正文数字与产物一致。
3. **不做静默处理**：去重、缺失、异常、单位转换全部出现在审计文件与不确定性段落。
4. **契约适配**：把 `output_contract` 声明的字段自动映射到清洗/统计/图/报告/步骤记录，缺失时显式置 null 并说明，而不是假装满足。

## 好效果

随包合成数据（24 行、两组、含重复与噪声）自测：

- 五段全部 `completed`，`result.json.steps` 完整记录每段 inputs/rules/outputs/duration；
- 清洗段保留质量报告与审计；统计段自动识别分组，输出 3 个比较（含 ANOVA 与相关），p 值经独立数值方法交叉验证；
- 图段产出 SVG/PNG 与自包含图注；报告段从三段产物生成 `report.md`，行数/检验数/图数与 `result.json` 一致；
- 检出并修复了一个真实缺陷：无主键列时清洗段原本会按第一列去重、把合法重复行误删，现改为"无主键只删完全相同的整行"，并记录在测试记录中。

限制（如实）：自测为合成数据，不是平台隐藏案例；清洗段与统计段对"真实高值 vs 录入错误"的异常值只标记不删除；图段在无 matplotlib 环境下降级为 SVG/PNG 回退；配对/重复测量设计需在计划中显式声明。
