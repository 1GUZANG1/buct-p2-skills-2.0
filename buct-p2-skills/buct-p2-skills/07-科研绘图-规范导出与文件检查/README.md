# research-artwork-export-preflight

按规范导出科研图稿，并对真实生成的文件做逐项预检的 Agent Skill。

## 适用

- 按配置导出 TIFF / PDF / EPS（物理尺寸、dpi、颜色模式、压缩、字体、线宽、文件大小上限）
- 生成 preflight.json（required / measured / pass / all_pass）
- 需要"预检结果必须来自真实文件"的交付

不适用：图像美化、重新设计科学内容、期刊投稿系统操作。

## 依赖

- Python 3.8+
- matplotlib（作图脚本提供 `make_figure()` 时必需）
- Pillow（TIFF/PNG 模式转换与测量；无 Pillow 时 raster 预检能力受限，会如实记录）

## 快速开始

```bash
python3 scripts/export_artwork.py /input/requirements.json /input/plotting_script.py /app/output
python3 scripts/verify_contract.py --case /input/case.json --result /app/output/result.json
```

自测（不需要 matplotlib，验证预检测量逻辑）：

```bash
python3 scripts/export_artwork.py --self-test
```

## 产物

| 文件 | 内容 |
|---|---|
| `<file_name>` | 按要求的格式导出的图稿 |
| `preflight.json` | 逐项 required/measured/pass + all_pass + 实测原始值 + 问题列表 |
| `result.json` | 契约输出（case_id + output_contract 字段 + 证据/不确定性/变更记录） |

## 预检覆盖

- 文件名与扩展名；格式（tif/tiff 归一）
- 像素尺寸 + dpi + 物理英寸（像素/实测 dpi 反推）
- 颜色模式（CMYK/RGB/Gray）与 TIFF 压缩标签（LZW/ZIP/JPEG/none/PackBits）
- 文件大小上限
- PDF 头/MediaBox/字体对象数/EPS 头与 BoundingBox
- 可读性（能否重新打开）

## 边界

- 不声称在外部软件中验证过兼容性；不通过改文件头伪造 dpi；不对位图插值放大后声称原生分辨率。
- 无法从文件验证内容层面的版面效果（如期刊模板），会在 limitations 中说明。
