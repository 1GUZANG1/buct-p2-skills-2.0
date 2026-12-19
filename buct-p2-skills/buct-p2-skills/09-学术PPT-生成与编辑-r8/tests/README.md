# 测试说明

这些测试使用合成数据，在系统临时目录创建输入、起始 deck、模板、论文、CSV、
图片和契约，然后通过真实 CLI 子进程运行。它们不是平台隐藏用例，也不产生
平台分数。

## 运行

在包根目录：

```bash
python -B scripts/selftest.py
# 或
python -B scripts/acadppt.py --self-test
```

可选依赖（Pillow、pypdf、PowerPoint/LibreOffice）缺失时，相关用例会降级，
不会伪造成成功。退出码 0 表示全部通过，1 表示至少一组失败。

## 测试组

| 组 | 覆盖 |
| --- | --- |
| `contract_normalisation_units` | 五类契约形状、嵌套路径、必填/可选字段 |
| `edit_pipeline` | 自然语言编辑：标题/副标题/正文/备注/换图/表格/删除/新增/全篇替换/页脚保留/回滚/AIGC |
| `structured_edit` | case.json 结构化编辑：5 条操作、旧值守卫、表格、备注、零意外改动 |
| `old_value_guard` | 不存在的旧值 → partial、0 applied、原稿不变 |
| `generate_pipeline` | 8 页生成、模板页脚、原生表格、逐页备注、来源定位、读回 |
| `mixed_pipeline` | 保留前 3 页 + 新材料生成 5 页 = 8 页，保留页哈希不变 |
| `contract_shapes` | 同一结果套用五种契约并独立校验 |
| `idempotent_rerun` | 连续两次运行，交付文件 SHA-256 相同，第二次跳过已满足操作 |
| `bad_inputs` | 空目录、损坏 `.pptx`，均写 result.json 且状态诚实 |

## 产物

- 临时 fixture 与输出位于系统临时目录，路径会打印在最后一次 JSON 行。
- `tests/selftest_report.json` 是运行报告（含本机临时路径），**不随包提交**；
  每次运行会覆盖它。提交前应删除或移出包目录。
- 测试不会向 `/input`、`/app/output` 写入，也不会修改包内示例文件。

## 失败排查

1. 看控制台 `FAIL` 组下的第一条失败检查。
2. 打开该组临时目录的 `output/result.json`：
   - `verification.failures` 给出具体页码/字段；
   - `unresolved` 给出未解析的编辑指令；
   - `rendering` 给出渲染器与页数；
   - `summary` 是面向人的摘要。
3. 常见环境原因：
   - 没有 `python-pptx`：所有组都会失败；
   - 没有渲染器：状态会是 `partial`，测试允许 `success/partial`，
     但 `verification` 仍需通过；
   - 没有 Pillow：跳过空页的墨迹检查；
   - 没有 PowerPoint/LibreOffice：`rendering.status=unavailable`，
     不会伪造 `reviewed=true`。

## 手工场景

`examples/` 提供可复制的输入样例：

- `case_generate.json` + `task_generate.md` + `paper.md` + `data.csv`
  可直接作为生成输入（模板 `template.pptx` 需要另行提供）；
- `case_edit.json` / `edits.json` / `task_edit.md` 展示编辑格式，
  需要输入目录中存在 `starting.pptx` 与 `figure.png`；
- `output_contract.json` 展示嵌套契约。

纯文本包不附带二进制 `.pptx` 图片模板；需要时请用自己的 deck 替换。
