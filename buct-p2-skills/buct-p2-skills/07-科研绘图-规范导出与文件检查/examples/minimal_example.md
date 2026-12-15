# Minimal example (synthetic, not a real case answer)

> 自造合成数据与图稿，仅演示调用方式与产物形态，不是平台隐藏案例答案。

## 合成输入

`/input/requirements.json`：

```json
{"file_name": "figure1.tif", "format": "tiff", "width_in": 2.0, "height_in": 1.2,
 "dpi": 300, "color_mode": "CMYK", "compression": "LZW", "max_size_kb": 5000}
```

`/input/plotting_script.py`（节选；真实案例由平台提供）：

```python
import matplotlib.pyplot as plt

def make_figure():
    fig, ax = plt.subplots()
    ax.plot([0, 1, 2], [0, 1, 4])
    ax.set_xlabel("time (s)")
    ax.set_ylabel("signal (a.u.)")
    return fig
```

## 调用

```bash
python3 scripts/export_artwork.py /input/requirements.json /input/plotting_script.py /app/output
```

## 示意输出（预检测量逻辑的真实运行结果，缩略）

```json
{
  "measured": {"format": "TIFF", "size_px": [600, 360], "mode": "CMYK",
                "dpi": [300.0, 300.0], "compression": "tiff_lzw"},
  "metrics": [
    {"metric": "file_name", "required": "figure1.tif", "measured": "figure1.tif", "pass": true},
    {"metric": "dpi", "required": 300.0, "measured": 300.0, "pass": true},
    {"metric": "width_in", "required": 2.0, "measured": 2.0, "pass": true},
    {"metric": "color_mode", "required": "CMYK", "measured": "CMYK", "pass": true},
    {"metric": "compression", "required": "lzw", "measured": "tiff_lzw", "pass": true}
  ],
  "all_pass": true
}
```

`result.json` 会同时给出 `preflight`（完整指标）、`figure`（路径/格式/dpi）与 `contract_fields` 映射。
