# 科研组间比较与统计解释 1.0

包内 Python 脚本独立编写。使用 Python 3.10+ 标准库，无需联网或安装。可选 SciPy 1.9+ 用于 Shapiro、Brown-Forsythe、ANOVA 与 t 分布，openpyxl 3.0+ 读取单工作表 XLSX 缓存值。使用运行环境已有版本，具体版本见 environment 和 source_details。无需 pandas、NumPy 或绘图库作为直接依赖。入口见 SKILL.md，最小示例见 examples/minimal.md。

## 接口

在包根运行 `python3 -B scripts/flow.py probe`、`python3 -B scripts/flow.py run`、`python3 -B scripts/flow.py check`。三步共享 --input、--work、--output 或 STAT_INPUT、STAT_WORK、STAT_OUTPUT。默认目录依次为 /input、/app/work、/app/output。应使用独立空输出目录。run 可加 --plan 路径。优先级由低至高为 case 顶层常用键、analysis_plan、analysis、显式计划。自动探测单一候选表，多表必须明确来源。脚本不会从自由文本推断研究设计。

|计划键|含义|
|---|---|
|source / table|输入根相对路径及 SQLite 实表名，只读整表查询。静态已合并事务的库，禁止活动 WAL 快照|
|header|无表头文本文件的有序列名列表。CSV、TSV、data 支持 UTF-8、带 BOM 的 UTF-16 或 GB18030，复核编码和分隔符|
|outcomes / units|测量列名列表及列到单位的映射，无量纲明确写 1 的字符串。无 outcomes 时仅探索可解析列|
|id_column / group / order|唯一观察键、分组列及全部组的顺序，组标签按字符串匹配。不指定顺序按首次出现，差值始终前减后|
|design|descriptive 默认仅描述，independent 按组，paired 或 association 用同一行的两列，按 outcomes 排序|
|missing / deduplicate|缺失标记列表会覆盖默认标记。仅布尔 true 按整行完全相同保留首行|
|method / alpha|auto 或下表方法，双侧位置或相关检验，总体 F/H 取上尾。默认 0.05，支持 0.0001 到 0.2|
|posthoc / pair_method|多组时 true 加入所有两两比较，默认 auto，需事先确定|
|mapping / evidence|契约顶层键到真实结果路径，例如 tests.0.p。evidence 存放规则的原文定位|

## 统计口径

记录号从 1 起，指 raw.json 数据记录次序，不含表头。clean.json 保留清洗后的数值及原记录号。缺失标记去空格并忽略大小写，默认空串、NA、N/A、null、NaN、?。不插补，逐指标有效值分析，配对与关联取共同有效行。缺失率分母为去重后总行数。quality.columns.non_numeric 对文本列只表示非数值。组内 1.5 IQR 围栏仅作标记，另给排除标记后的均值供敏感性核对。分位数按 (n−1)p 线性插值，样本方差分母 n−1，偏度为修正 Fisher-Pearson 系数。

|方法|选择条件及解释|
|---|---|
|welch / student|两独立样本。默认 Welch 用 Satterthwaite 自由度，student 仅在等方差口径明确时指定。主效应为均值差与 t 区间，另报合并 SD 标准化 d|
|paired_t / sign|差值 t 与 dz 或剔除零差的精确二项符号检验。后者检验非零差正负平衡，另报含零差的中位差与 bootstrap 区间|
|rank 两组|平均秩处理并列。U 以首组为准，双侧按离期望的绝对距离计尾。组合数≤50000 枚举，否则置换。Cliff δ 为胜率减负率|
|anova / rank 多组|单因素 ANOVA 报组间平方和占比 η²，或并列修正 Kruskal-Wallis H 与 H/(N−1)。置换检验无参数 df|
|spearman / pearson|关联至少 4 对。默认秩相关置换，指定 Pearson 时用 t 和 Fisher z，需线性关系、无强影响点及适当分布假设|

auto 为探索性启发式。先查差值或各组，3 到 5000 个值且有 SciPy 用 Shapiro-Wilk，否则 n≥30 用渐近 Jarque-Bera，其余未知。各组或差值 n≥10 且正态诊断 p≥alpha 时选 Welch 或配对 t。多组还要求有 SciPy 且中位数中心 Levene 检验未拒绝。其余使用秩或符号方法。无 SciPy 时对绝对偏差做置换诊断，仅供参考。显式方法不会因诊断自动改变。检验前筛选会影响错误率，确证分析需预先固定估计目标与方法。置换要求交换性，分布形状不同时秩检验不可直接解释为中位数差。

随机种子 1729，1999 次，Monte Carlo p 用 (极端次数+1)/2000，最小分辨率 0.0005。非参数、ANOVA 和 Spearman 效应区间采用组内或配对百分位 bootstrap。有效率低于 95% 或完全退化则区间缺省。小样本覆盖率有限。所有成功检验作为一个族做 Holm 逐步校正，区间仍为单项区间。极小尾概率可能浮点下溢，显示零须回查并报告数值精度界限。

## 核验与边界

result.json 的 sources 是输入 SHA-256，source_details 记录解析或 SQL，quality 与 change_records 说明处理。descriptive 内 records 对应原编号。tests 逐项绑定样本数、诊断、组序、统计量、df、效应及区间。图以散点表达相关，以点、四分位带及中位线展示组内离散和异常，配对图连线对应同一行。长标签需要目检。check 根据 clean.json 及记录列表独立重走同一计算程序，不能检出所有公式错误，不是完整 JSON Schema 验证器。重现时保留相同输入、Python 与依赖版本，用输出目录中的两个脚本及 plan.json 运行到新目录。

最多 50 个组。适合内存可容纳的静态科研表，不直接处理多级抽样、重复测量模型、协变量调整、生存分析或分类列联表。混合单位、日期解释、外部数据字典与自然语言约束由 Agent 核对。材料及原始快照仅在获准环境内保留。修改数值算法或规则后须重跑两个脚本的 --self-test 及合成案例，记录变更。
