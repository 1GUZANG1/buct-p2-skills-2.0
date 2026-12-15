# G04 自检报告

从包目录执行 SKILL.md 三条命令，使用 G04_INPUT、G04_OUT 指向包外 _tests/challenge-f2630d48 的合成材料与各自输出。make.py 创建两例。未使用隐藏数据或平台评测。

|验证|实际结果|
|---|---|
|vector 双语 SVG|probe、run、check 通过。中文一行，英文长标签两行，μmol/L 保留。预览可见圆、连线及 A1，非目标结构摘要一致|
|raster 英文 PNG|三步通过。双语表只取英文，目视可见 Temperature (25 ± 2 °C) 及左侧色块|
|raster 加 tiny.json|6×5 框无法容纳，run 返回 blocked，check 拒绝不完整结果|
|--self-test|通过 required 列表、properties、fields 对象列表、裸列表、顶层 output_fields 的 image_path 映射断言，另测语言选择、换行和碰撞|

两例使用 Microsoft YaHei 与 Pillow 近似预览，状态均为 review。已查看两张 PNG。未验证 Inkscape、CairoSVG、模型编辑或复杂图稿。未进行平台对照打分。

设计增益在于可按索引重放原文匹配、回读生成文件的每行字符、从原图独立重建受保护结构并核对摘要。相较仅凭目视的流程，能定位错配和不完整输出。实际字号及字形仍受字体、变换和渲染器影响。
