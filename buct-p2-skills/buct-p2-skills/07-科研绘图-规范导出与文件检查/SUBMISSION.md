# SUBMISSION - 科研绘图·规范导出与文件检查（Research Artwork Export & Preflight）

## 好任务

科研图在作图软件里预览正常，导出后却可能出现边缘文字被裁、特殊符号缺失、文件打不开；物理尺寸、分辨率、颜色模式、字体或线宽不符合要求，也会让图稿在投稿或印刷环节返工。更隐蔽的风险是"假合规"：把 dpi 写进文件头就宣称满足 300 dpi、把插值放大的位图说成"恢复原生高分辨率"、没在外部软件里跑过却说"已验证兼容"。

本题作品面向"按规范导出 + 用真实文件做预检"这条任务：把读取技术要求、调用作图脚本、按目标格式导出、逐项测量文件属性的流程做成确定性 Skill，预检报告只写对真实文件的实测结果。

## 好作品

入口 `SKILL.md`，纯文本，运行时依赖 matplotlib（作图脚本需要）与 Pillow（TIFF 模式/压缩与测量）：

- `scripts/export_artwork.py`：严格实现案例接口 `export_artwork.py <要求.json> <作图脚本.py> <输出目录>`。流程是：解析要求 → 动态加载作图脚本并调用 `make_figure()` → 应用物理尺寸/字体/线宽/透明度 → 按格式导出（TIFF 走 PNG 渲染后转 CMYK/灰度与目标压缩；PDF/EPS 走矢量后端并启用 Type 42 字体嵌入）→ **重新打开真实文件**测量 → 生成 `preflight.json`（每项 required/measured/pass + all_pass）与 `result.json`。
- `scripts/case_probe.py` / `scripts/verify_contract.py`：输入盘点与 `case_id`/`output_contract` 校验。

关键设计：

1. **实测而非声称**：TIFF/PNG 用 Pillow 读格式、像素尺寸、dpi 标签、颜色模式、压缩标签；PDF 读文件头 + MediaBox + 字体对象；EPS 读 `%!PS-Adobe` 头与 BoundingBox。
2. **格式等价归一**：tif/tiff、jpeg/jpg 等别名统一比较；PDF/EPS 额外报告字体对象数量与嵌入字体文件数。
3. **边界诚实**：在 `uncertainty`/`limitations` 中明确"未在外部软件中验证兼容""TIFF 由 PNG 转换而来""无法从文件确认某一具体期刊模板的版面效果"，绝不在预检里写没做过的检查。
4. **失败可见**：`problems` 数组与 `status`（completed/partial/failed）如实反映，`all_pass` 只有在全部实测通过且无问题时才为 true。

## 好效果

用 Pillow 生成的合成 CMYK/LZW/300dpi TIFF（600×360 px，对应 2.0×1.2 in）对预检引擎自测：

- 逐项实测通过：file_name、dpi=300、width=2.0 in、height=1.2 in、color_mode=CMYK、compression=LZW、max_size_kb、readable、format（tif/tiff 归一）；
- 输出 `preflight.json` 的 `all_pass=true`，并同时记录 measured 原始值（像素尺寸、dpi、photometric、bits_per_sample）供复核；
- 修复了两个真实缺陷：Pillow 的 TIFF dpi 标签是 Fraction 类型导致 JSON 序列化失败（已加 `default=str`）；物理尺寸检查原先误用像素值（已改为"像素/实测 dpi"反推英寸）。

限制（如实）：本地无 matplotlib，未能在本机完整跑通"加载 make_figure() → 导出"这一段（预检引擎已独立验证）；EPS 的某些后端需要 LaTeX 支持；无法验证具体期刊模板的版面；TIFF 颜色模式转换后的专色/ICC 配置不在检查范围。
