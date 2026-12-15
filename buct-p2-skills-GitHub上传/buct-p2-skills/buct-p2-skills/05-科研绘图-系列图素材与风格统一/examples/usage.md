# 合成示例

假设输入目录含 case.json、task.md、panel.svg 和 assets/approved.png。panel.svg 中一个 image 的 id 为 a，一个圆有 data-stage="sink"，图例组的 id 为 legend，图例外有两个 text。案例授权对图例外文字统一字体并指定图标、颜色。仅在这些条件下从包根执行以下命令。

```sh
python3 -B scripts/series.py probe
python3 -B scripts/series.py run --plan config/series.json
python3 -B scripts/series.py check
```

预期 unified.svg 保留图例，a 的视口与位置不变，图标写入 data URI。检查 asset_mapping.json 的 counts 与 sha256，按 labels.csv 逐项对照源文。配置里 drawings 映射为 SVG 路径数组，只在契约要求该字段时输出。

追加一张纵图时，复制输出的 style_config.json 至工作区，保留 rules，追加 figures 记录，将新图中对应 image 的实际 id 写入 slots。替换时只改对应记录的 file、slots、counts，保持 output 文件名稳定。用 --plan 指向更新后的配置，检查旧图摘要，再核对新图方向与箭头。素材路径相对输入根目录，需要随配置一同保留。
