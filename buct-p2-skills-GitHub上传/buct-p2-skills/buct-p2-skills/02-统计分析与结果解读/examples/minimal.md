# 合成接口示例

在独立测试目录设置 STAT_INPUT、STAT_WORK、STAT_OUTPUT，分别指向输入、工作和空输出目录。示例仅说明调用，非正式数据。

输入 case.json 可用如下结构。

```json
{"case_id":"demo","analysis":{"group":"arm","design":"independent","outcome":"value","units":{"value":"mg"}},"output_contract":{"required":["tests","quality","interpretation"]}}
```

task.md 写明比较两个独立组 A 和 B 的 value，单位 mg，按 A、B 顺序，双侧分析。唯一材料 measurements.csv 有 arm,value 两列，A 的三个值依次为 1、2、3，B 的三个值为 4、5、6，每个值占一条独立记录。

```sh
python3 -B scripts/flow.py probe
python3 -B scripts/flow.py run
python3 -B scripts/flow.py check
```

示意输出节选为 `{"case_id":"demo","tests":[{"statistic":0,"estimate":-1,"p":0.1,"ci":null}]}`。20 种标签分配中两种同样极端。完全分离使组内重采样的 δ 恒定，脚本标记区间不可估并返回 partial。
