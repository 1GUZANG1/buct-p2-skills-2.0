# academic-deck-template-adapter

把已有学术 deck 真正套进目标模板（母版/版式真实继承）的 Agent Skill。

## 适用

- 论文/汇报 deck 套单位或会议模板
- 整册字体、字号、颜色、页脚、页码统一
- 文字溢出处理、图片等比适配、逐页版式记录
- 需要"模板继承关系可查"的交付

不适用：从零生成演示稿、内容重写、模板设计本身。

## 依赖

- Python 3.8+，`python-pptx`（必需）。
- 可选：LibreOffice/soffice（真实 PDF 预览）；Pillow（近似预览）。

R7 逐页记录母版、版式与主题校验结果，按页面尺寸划分正文、图片与页脚区域。验证方法见 ACCEPTANCE.md，对比结果见 REPORT.md。

## 快速开始

```bash
python3 scripts/case_probe.py --case /input/case.json --input-dir /input
python3 scripts/adapt_template.py --deck /input/source.pptx --template /input/template.pptx \
  --rules config/template_rules.json --out /app/output
python3 scripts/verify_contract.py --case /input/case.json --result /app/output/result.json
```

自测：

```bash
python3 scripts/adapt_template.py --self-test
```

## 产物

| 文件 | 内容 |
|---|---|
| `adapted.pptx` | 套用模板后的可编辑 deck（母版/版式来自模板） |
| `adapt_report.json` | 逐页：模板版式、文本适配、图片、备注、溢出记录 |
| `preview/*.png` 或 `render/*.pdf` | 预览（区分真实/近似） |
| `result.json` | 契约输出 + template 信息 + layouts_used + 验证 |

## 规则

- 模板当底座：slide size / master / layout / theme 全部继承。
- 封面页用封面版式，内容页用 content/body 版式（排除封面版式）。
- 文字先降字号（有下限），仍溢出则如实列入 problems。
- 图片按原比例在内容区内缩放，不拉伸。
- 表格/图表等对象跳过并记录，不假装复制。

## 限制

- 不重建表格/图表/复杂分组对象。
- 优先使用 Windows PowerPoint COM 导出逐页 PNG 并检查文字边界。无 PowerPoint 时尝试 LibreOffice。两者均不可用时仅提供近似图并标记 partial。
- 字体缺失回退效果依赖运行环境，需在目标环境验证。
