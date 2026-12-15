# multistep-research-analysis-pipeline

一个把"数据导入 → 清洗 → 统计 → 出图 → 报告"串成可审计流水线的 Agent Skill。

## 适用

- 多步骤科研数据分析任务（一份原始表 + 一句分析需求）
- 需要过程可复核、失败可定位、数字可回溯的交付
- CSV/TSV/JSON/SQLite 输入

不适用：实验设计、样本量估算、论文写作、机器学习建模。

## 依赖

- Python 3.8+，仅标准库（statistics 自实现，不依赖 scipy/numpy）。
- matplotlib 可选（无则图段降级为自绘 SVG/PNG）。
- SQLite 用内置 `sqlite3`。

## 快速开始

```bash
python3 scripts/case_probe.py --case /input/case.json --input-dir /input
python3 scripts/pipeline.py --case /input/case.json --out /app/output --plan config/pipeline_plan.json
python3 scripts/verify_contract.py --case /input/case.json --result /app/output/result.json
```

自测：

```bash
python3 scripts/pipeline.py --self-test
```

## 产物

| 路径 | 内容 |
|---|---|
| `data_inventory.json` | 输入盘点（表、行数、列数、来源） |
| `clean/` | 清洗表、质量报告、规则、审计轨迹 |
| `stats/` | 分析数据、统计结果（含效应量与区间）、结果表 |
| `figures/` | 图件（PNG/PDF/SVG）与图注 |
| `report.md` | 由各段产物生成的叙述报告 |
| `result.json` | 契约输出 + 五段 steps 记录 + 证据/不确定性/变更记录 |

## 管线规则

1. 每段记录 `inputs / rules / outputs / status / duration_s / error`。
2. 失败隔离：某段失败不删除前面产物，状态按实际取 completed/partial/failed。
3. 不插补源值；缺失/无效分类留空并审计。
4. 检验方法按正态筛查与样本量选择；效应量与 95% 区间必备；Holm 校正。
5. 报告数字由脚本从产物读取，不靠模型复述。

## 限制

- 无主键列时清洗只删完全相同的整行（避免误删合法重复）。
- 无 scipy 时正态性用偏度/峰度筛查。
- 配对/重复测量需在计划中声明，当前版本给出提示与描述统计。
- 图段无 matplotlib 时为降级渲染（engine 会记录）。
