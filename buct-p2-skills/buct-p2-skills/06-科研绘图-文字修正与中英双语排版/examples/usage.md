# 合成调用示例

仅示意参数。若案例已给出英文版要求和原文对应关系，可在工作区的 plan.json 写入如下映射。输入目录仍须有原图、case.json、task.md。

```json
{"language":"en","labels":[{"old":"Temperture","new":"Temperature (°C)","box":[90,10,230,80]}]}
```

在包目录执行 `python3 scripts/labels.py run --plan /app/work/plan.json` 后运行 `python3 scripts/labels.py check`。核对图中仅出现指定英文更正。config/plan.json 演示另一种双语配置，不会默认加载。
