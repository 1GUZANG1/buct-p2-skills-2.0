# SUBMISSION - 科研数据清洗与处理（Scientific Data Cleaning）

## 好任务

真实科研数据在进入分析前必须过一遍"脏路"：仪器导出的宽表列名缩写、缺失值有的写空格有的写 -999、同一样品在三张表里各出现一次、单位一处 mg/L 一处 μg/mL、去重只删完全相同的整行、格式转换静默丢精度、质量报告最后一页的数字与清洗后的表对不上。这类任务单看每步都不难，但要求**一次做对、反复做对、别人能核对**：每个字段的处理要有明确规则和依据，清洗结果要能直接支撑下游统计，整个过程要能按记录复跑并逐字段核对。

本题作品针对的就是这条链路：把"缺失/异常/重复/格式单位/质量报告"五类处理做成一个可被 Agent 调用的确定性 Skill，而不是让模型每次自由发挥。

## 好作品

作品入口为 `SKILL.md`，全部资源为纯文本，运行时只依赖 Python 3 标准库：

- `scripts/case_probe.py`：先盘点 `/input` 与 `case.json`，取出 `case_id`、`output_contract` 字段和材料文件清单（含编码探测），避免"不看输入就写脚本"。
- `scripts/clean_tables.py`：清洗引擎。自动发现 CSV/TSV/TXT/JSON 表格、SQLite 数据库（`.db/.sqlite/.sqlite3`）与 `.xlsx/.xlsm`（openpyxl 存在时），按 utf-8-sig/utf-8/gb18030/latin-1 依次探测编码，嗅探分隔符；对每个单元格分类为 number / missing / below_lod / invalid_sentinel / date / text；对数值列推断数量级与单位并给出可逆换算因子；按候选主键（id/sample/编号/时间戳等）做精确去重与"大小写/空格/单位写法"归一化近似去重；声明测量规则时先换算再判断范围，越界值留空，原值写入 ledger。同键异值保留并写入 quarantine。
- `scripts/verify_contract.py` 核对字段路径、类型、表格和审计记录。
- `auto.py` 提供自动清洗和核验入口。详细流程见 SKILL.md。

## 好效果

三组本地留出均通过。单位组保留 11 行，复合键组去除 3 条重复并保留 2 条冲突，工单组输出整数 Count 和字符串 Summary。冲突需人工复核。详见 REPORT.md。
