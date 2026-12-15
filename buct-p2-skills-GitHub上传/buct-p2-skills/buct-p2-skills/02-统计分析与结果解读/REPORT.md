# 自检记录

## 设计与预期增益

从估计对象反推计划，清洗后保留原始记录编号，再由这些编号复算描述统计和推断。相对只产出一段解释的流程，可定位分母、方向、假设选择与异常保留的依据。此处描述的是可核查能力，未测量相对基础 Agent 的效果差。

## 真实运行

在 Windows Python 3.12.14、无 SciPy 环境，从题包根目录使用指定解释器，-B 禁写字节码。测试目录为 ../_tests/challenge-c0e1e220/，verify.py 通过环境变量隔离三个路径，逐条执行 SKILL.md 的 probe、run、check。以下均为本地合成案例。

|检查|实测结果|
|---|---|
|CSV 正常流程|三步均退出 0，状态 ok。原 14 行，第 14 行重复第 1 行，第 7 行缺失，第 6 行为异常标记。A 均值 55/6 mg，A、B 各 6 条，U=14，Cliff δ=−2/9，p=4/7，95% 百分位区间约 [−0.83333, 0.44444]。重跑 result.json 字节一致|
|SQLite 故障流程|三步均退出 0，状态 partial。只读查询带空格表名，id=1 对应记录 1、2 冲突。保留 B 均值 8 mg，tests 为空|
|图表|两个 SVG 都通过 XML 解析，未做像素渲染验收|
|flow.py --self-test|required、properties、fields 对象列表、裸列表、output_fields 五种契约均映射到数值 0.25，删除目标键后均检出缺项|
|methods.py --self-test|分位数、t 尾概率与临界值、Welch、配对 t、两组精确秩检验、三组 H、秩相关及 Holm 断言通过|

用同一解释器执行 `python3 -B ../_tests/challenge-c0e1e220/verify.py` 可在本工作区复核。测试夹具不随包提交。安装后可分别运行 `python3 -B scripts/flow.py --self-test` 和 `python3 -B scripts/methods.py --self-test`。

## 未验证与限制

未获得隐藏案例、白板或正式成绩。SciPy 分支、XLSX、超大数据、复杂契约和跨环境数值一致性未实测。自动诊断只提供探索建议，单位、独立性、缺失机制及专业阈值需人工复核。未提供本作品公开仓库地址，无法填写或匿名验证 GITHUB_URL.txt，未发布或提交。
