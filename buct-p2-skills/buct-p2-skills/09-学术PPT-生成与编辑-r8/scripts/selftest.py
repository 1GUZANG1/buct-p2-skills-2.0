"""selftest.py - synthetic end-to-end tests for academic-slides.

The fixtures are generated at runtime in a temporary directory:
* a 16:9 starting deck with a native table, a picture, speaker notes and a footer
* a template with sample pages
* a paper, a numeric CSV and a figure
* Chinese natural-language edit instructions

Both the edit and generation pipelines are executed through the real CLI
(``acadppt.py auto``), then the artifacts are re-opened and checked.  Rendering
uses whatever engine is available; when none is present the test asserts the
honest ``unavailable/partial`` status rather than pretending.

Run:
    python3 -B scripts/selftest.py
    python3 -B scripts/acadppt.py selftest
"""

import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import traceback
import zlib
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))

import aigc
import core
import deckops
import verify_contract

PACKAGE_ROOT = Path(__file__).resolve().parent.parent
SCRIPT = Path(__file__).resolve().parent / "acadppt.py"
REPORT_PATH = PACKAGE_ROOT / "tests" / "selftest_report.json"


# ---------------------------------------------------------------------------
# tiny fixture writers (standard library first)
# ---------------------------------------------------------------------------

def _write_png(path, w=640, h=360, color=(37, 99, 235)):
    """Write a deterministic RGB PNG using only the standard library."""
    rows = []
    for y in range(h):
        row = bytearray([0])
        for x in range(w):
            f = (x / max(1, w - 1))
            g = (y / max(1, h - 1))
            row += bytes((
                int(color[0] * (0.45 + 0.55 * f)),
                int(color[1] * (0.35 + 0.65 * g)),
                int(color[2] * (0.55 + 0.45 * (1 - f))),
            ))
        rows.append(bytes(row))
    raw = b"".join(rows)

    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    png = b"\x89PNG\r\n\x1a\n"
    png += chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
    png += chunk(b"IDAT", zlib.compress(raw, 9))
    png += chunk(b"IEND", b"")
    Path(path).write_bytes(png)


PAPER = """# 城市湿地碳汇监测研究

## 摘要

本研究面向城市湿地生态修复，构建了“样地—传感器—遥感”三级碳汇监测框架。2022—2024 年，项目组在三个示范样地完成了连续观测，累计获得 1,248 条有效记录。

## 研究背景

城市湿地具有重要的固碳潜力，但传统监测方法依赖人工采样，时间分辨率低、空间覆盖有限，难以支撑精细化管理。

## 研究方法

研究设置 A、B、C 三个样地，每个样地布设 6 个采样点，每月采集一次地上生物量与土壤有机碳样品。观测数据与 Sentinel-2 影像匹配，采用随机森林模型估算区域碳储量。

## 结果

2024 年三个样地的平均碳密度分别为 12.6、10.4 和 16.1 千克/平方米，较 2022 年分别提高 8.4%、6.1% 和 9.7%。模型在验证集上的决定系数为 0.81，均方根误差为 1.37 千克/平方米。

## 讨论

结果表明，水位管理与植被配置是影响城市湿地碳汇能力的关键因素。A 样地的恢复措施效果最稳定，C 样地的碳密度最高但年际波动较大。

## 局限

本研究仅覆盖三个示范样地，观测周期为三年，尚不足以评估长期碳汇演变。遥感反演在云雨天气下存在数据缺口，结论外推需要谨慎。

## 结论

三级监测框架能够提高城市湿地碳汇观测的时空分辨率。后续应扩大样地范围，结合更长时间序列验证模型的稳健性。

图 1 监测框架示意（file: figure.png）。图 1 展示了样地、传感器与遥感数据之间的衔接关系。
"""

TASK_EDIT = """# 编辑任务

请基于起始稿完成以下修改，未提到的页面和对象不要改动。

- 将第1页标题改为「合成测试新标题」
- 将第1页副标题改为「自动化验证副标题」
- 在第2页把“旧结论：A 为 1”替换为“新结论：A 为 2”
- 将第2页备注改为“更新后的备注：保留来源 S1。”
- 将第3页图片替换为 figure.png，并保持比例
- 将第5页表格第2行第2列改为 42
- 删除第4页
- 新增一页，标题为「新增页」，内容为「补充说明：来自材料 S1」
- 将第6页标题改为「总结与展望」
- 全篇把“旧术语”替换为“新术语”
"""

TASK_MISMATCH = """# 编辑任务

- 将第2页中“不存在的旧文本”替换为“不会发生”
"""

TASK_GENERATE = """# 学术汇报

根据提供的论文、数据和图片，生成 8 页中文学术汇报 PPT，受众为研究生，汇报时长 10 分钟。每页要有讲稿，页面要点要给出材料来源，不得虚构数据。
"""


def _set_placeholders(slide, title, body=None, subtitle=None):
    from pptx.util import Inches, Pt
    for ph in slide.placeholders:
        idx = ph.placeholder_format.idx
        if idx == 0:
            ph.left, ph.top, ph.width, ph.height = Inches(0.7), Inches(0.35), Inches(11.9), Inches(0.9)
            ph.text_frame.text = title
            for p in ph.text_frame.paragraphs:
                for r in p.runs:
                    r.font.size = Pt(28)
                    r.font.bold = True
        elif idx == 1:
            if subtitle is not None:
                ph.left, ph.top, ph.width, ph.height = Inches(0.9), Inches(1.45), Inches(11.5), Inches(1.4)
                ph.text_frame.text = subtitle
                for p in ph.text_frame.paragraphs:
                    for r in p.runs:
                        r.font.size = Pt(20)
            elif body is not None:
                ph.left, ph.top, ph.width, ph.height = Inches(0.9), Inches(1.45), Inches(11.5), Inches(5.2)
                tf = ph.text_frame
                tf.clear()
                lines = body if isinstance(body, list) else [body]
                for i, line in enumerate(lines):
                    p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
                    p.text = line
                    p.level = 0
                    for r in p.runs:
                        r.font.size = Pt(18)


def _footer(slide, text="合成页脚 · BUCT"):
    from pptx.util import Inches, Pt
    box = slide.shapes.add_textbox(Inches(0.35), Inches(7.08), Inches(6.0), Inches(0.25))
    box.name = "Footer synthetic"
    box.text_frame.text = text
    for p in box.text_frame.paragraphs:
        for r in p.runs:
            r.font.size = Pt(9)


def _notes(slide, text):
    slide.notes_slide.notes_text_frame.text = text


def make_starting_deck(path, figure_path):
    from pptx import Presentation
    from pptx.util import Inches, Pt
    prs = Presentation()
    prs.slide_width, prs.slide_height = Inches(13.333), Inches(7.5)
    l0, l1, l5 = prs.slide_layouts[0], prs.slide_layouts[1], prs.slide_layouts[5]

    s = prs.slides.add_slide(l0)
    _set_placeholders(s, "原稿标题", subtitle="初始副标题（应被替换）")
    _footer(s)
    _notes(s, "开场：说明这是合成测试稿。")

    s = prs.slides.add_slide(l1)
    _set_placeholders(s, "研究结论", body=[
        "旧结论：A 为 1。",
        "现有方法在小样本上表现稳定，仍需扩大样本验证。",
        "数据来自 2022—2024 年的三个样地。",
    ])
    _footer(s)
    _notes(s, "原始备注：保留这一段。")

    s = prs.slides.add_slide(l5)
    _set_placeholders(s, "实验装置")
    s.shapes.add_picture(str(figure_path), Inches(1.0), Inches(1.55), width=Inches(6.2), height=Inches(3.49))
    cap = s.shapes.add_textbox(Inches(1.0), Inches(5.2), Inches(6.2), Inches(0.4))
    cap.text_frame.text = "图注：合成测试装置示意（应保留）"
    _footer(s)
    _notes(s, "图注：装置示意，替换图片后图注不能丢。")

    s = prs.slides.add_slide(l1)
    _set_placeholders(s, "待删除页", body=["这一页应被删除。"])
    _footer(s)
    _notes(s, "这一页会被删除。")

    s = prs.slides.add_slide(l5)
    _set_placeholders(s, "数据表")
    rows, cols = 3, 3
    table = s.shapes.add_table(rows, cols, Inches(1.0), Inches(1.6), Inches(7.0), Inches(2.2)).table
    data = [["指标", "数值", "单位"], ["A", "1", "ms"], ["B", "2", "ms"]]
    for r in range(rows):
        for c in range(cols):
            table.cell(r, c).text = data[r][c]
            for p in table.cell(r, c).text_frame.paragraphs:
                for run in p.runs:
                    run.font.size = Pt(14)
    _footer(s)
    _notes(s, "表格备注保留。")

    s = prs.slides.add_slide(l1)
    _set_placeholders(s, "结论", body=["旧术语需要替换。", "后续工作将扩大样本。"])
    _footer(s)
    _notes(s, "结论页备注。")

    prs.save(str(path))
    return path


def make_template(path):
    from pptx import Presentation
    from pptx.util import Inches
    prs = Presentation()
    prs.slide_width, prs.slide_height = Inches(13.333), Inches(7.5)
    s = prs.slides.add_slide(prs.slide_layouts[0])
    _set_placeholders(s, "模板示例页（不应出现在成稿）", subtitle="Template sample")
    _footer(s, "模板页脚 · BUCT")
    s = prs.slides.add_slide(prs.slide_layouts[1])
    _set_placeholders(s, "模板内容示例", body=["示例内容，不应出现在成稿。"])
    _footer(s, "模板页脚 · BUCT")
    prs.save(str(path))
    return path


def make_materials(root):
    root = Path(root)
    (root / "paper.md").write_text(PAPER, encoding="utf-8", newline="\n")
    (root / "data.csv").write_text(
        "样地,2022,2023,2024\nA,12.1,13.4,12.6\nB,9.8,10.5,10.4\nC,15.2,16.8,16.1\n",
        encoding="utf-8", newline="\n")
    _write_png(root / "figure.png")
    (root / "template_16x9.pptx").unlink(missing_ok=True)
    make_template(root / "template_16x9.pptx")


def make_edit_input(root):
    root = Path(root)
    core.ensure_dir(root)
    make_materials(root)
    make_starting_deck(root / "starting.pptx", root / "figure.png")
    (root / "case.json").write_text(json.dumps({
        "case_id": "selftest-edit-001",
        "task_type": "edit",
        "deck": "starting.pptx",
        "output_contract": {
            "required": ["presentation", "slide_count", "change_records", "verification"],
            "properties": {
                "presentation": {"type": "string"},
                "slide_count": {"type": "integer"},
                "change_records": {"type": "array"},
                "verification": {"type": "object"},
            },
        },
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    (root / "task.md").write_text(TASK_EDIT, encoding="utf-8", newline="\n")
    return root


def make_generate_input(root):
    root = Path(root)
    core.ensure_dir(root)
    make_materials(root)
    (root / "case.json").write_text(json.dumps({
        "case_id": "selftest-gen-001", "task_type": "generate",
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    (root / "task.md").write_text(TASK_GENERATE, encoding="utf-8", newline="\n")
    return root


# ---------------------------------------------------------------------------
# runner helpers
# ---------------------------------------------------------------------------

def run_cli(args, timeout=300):
    env = os.environ.copy()
    env["PYTHONIOENCODING"] = "utf-8"
    env.setdefault("PYTHONUTF8", "1")
    cmd = [sys.executable, "-B", str(SCRIPT)] + [str(a) for a in args]
    proc = subprocess.run(cmd, cwd=str(PACKAGE_ROOT), env=env,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout)
    return {
        "cmd": cmd,
        "returncode": proc.returncode,
        "stdout": proc.stdout.decode("utf-8", "replace"),
        "stderr": proc.stderr.decode("utf-8", "replace"),
    }


def load_result(output):
    path = Path(output) / "result.json"
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return None


class Case:
    def __init__(self, name):
        self.name = name
        self.checks = []

    def check(self, ok, name, detail=""):
        self.checks.append({"name": name, "ok": bool(ok), "detail": str(detail)})
        return bool(ok)

    def result(self):
        return {
            "name": self.name,
            "passed": all(c["ok"] for c in self.checks),
            "checks": self.checks,
        }


def _manifest_by_index(result):
    return {m.get("index"): m for m in result.get("slides") or [] if isinstance(m, dict)}


def _all_text(prs):
    parts = []
    for slide in prs.slides:
        parts.append(deckops.visible_text(slide))
    return "\n".join(parts)


# ---------------------------------------------------------------------------
# test 1: guarded edit
# ---------------------------------------------------------------------------

def test_edit(base):
    case = Case("edit_pipeline")
    root = Path(base) / "edit"
    inp = make_edit_input(root / "input")
    work, out = root / "work", root / "output"
    run = run_cli(["auto", "--input", inp, "--work", work, "--output", out])
    result = load_result(out)
    case.check(result is not None, "result.json exists", run["stdout"][-500:] + run["stderr"][-1500:])
    if not result:
        return case.result()
    case.check(result.get("case_id") == "selftest-edit-001", "case_id preserved", result.get("case_id"))
    case.check(result.get("task_type") == "edit", "detected edit", result.get("task_type"))
    case.check(result.get("slide_count") == 6, "slide count 6 (delete 1 + add 1)", result.get("slide_count"))
    deck = out / str(result.get("presentation"))
    case.check(deck.exists(), "presentation exists", deck)
    prs = deckops.open_deck(deck)
    by = _manifest_by_index(result)
    text = _all_text(prs)
    case.check("合成测试新标题" in text, "title replaced")
    case.check("自动化验证副标题" in text, "subtitle replaced")
    case.check("新结论：A 为 2" in text and "旧结论：A 为 1" not in text, "guarded text replacement")
    case.check("更新后的备注：保留来源 S1。" in (by.get(2, {}).get("notes") or ""), "notes replaced")
    case.check("待删除页" not in text, "slide 4 deleted")
    case.check("新增页" in text, "slide inserted")
    case.check("总结与展望" in text, "slide 6 title changed")
    case.check("新术语" in text and "旧术语" not in text, "deck-wide replacement")
    case.check("合成页脚 · BUCT" in text, "footer preserved")
    case.check("图注：合成测试装置示意（应保留）" in text, "caption preserved")
    # picture replacement + aspect
    pics = []
    for i, slide in enumerate(prs.slides, 1):
        for p in deckops.pictures(slide):
            pics.append((i, p))
    target = [p for i, p in pics if i <= len(prs.slides)]
    same = [p for i, p in pics if deckops.sha256_bytes(p.image.blob) == core.sha256_file(inp / "figure.png")]
    case.check(bool(same), "replacement picture bytes match figure.png",
               "%d pictures" % len(pics))
    if same:
        p = same[0]
        box = deckops.shape_box(p)
        px = p.image.size
        intrinsic = px[0] / px[1]
        shown = box["width"] / box["height"]
        case.check(abs(shown / intrinsic - 1) < 0.03, "picture aspect preserved",
                   "shown=%.3f intrinsic=%.3f" % (shown, intrinsic))
    # table cell
    table_ok = False
    for slide in prs.slides:
        for table in deckops.tables(slide):
            vals = deckops.table_values(table)
            if len(vals) > 1 and len(vals[1]) > 1 and str(vals[1][1]) == "42":
                table_ok = True
    case.check(table_ok, "table cell updated to 42")
    # AIGC + verification
    aigc_report = aigc.check_aigc(deck)
    case.check(aigc_report.get("metadata_ok") and aigc_report.get("explicit_label_ok"),
               "AIGC labels present", aigc_report.get("problems"))
    ver = result.get("verification") or {}
    case.check(ver.get("passed"), "read-back verification passed",
               [f.get("name") + ": " + f.get("detail", "") for f in ver.get("failures") or []])
    case.check((result.get("status") in ("success", "partial")), "honest status", result.get("status"))
    if result.get("status") == "success":
        case.check(bool(result.get("reviewed") or (result.get("rendering") or {}).get("render_verified")),
                   "success has render/read-back evidence", result.get("reviewed"))
    render = result.get("rendering") or {}
    case.check(render.get("status") in ("rendered", "pdf-only", "unavailable", "failed"),
               "render status recorded", render.get("status"))
    if render.get("status") == "rendered":
        case.check(render.get("page_count") == 6 and render.get("png_count") == 6,
                   "real render page count", "%s/%s" % (render.get("page_count"), render.get("png_count")))
    # rollback
    rb = run_cli(["rollback", "--work", work, "--output", out, "--name", result.get("presentation")])
    rolled = deckops.open_deck(deck) if deck.exists() else None
    case.check(rb["returncode"] == 0 and rolled is not None, "rollback command", rb["stderr"][-500:])
    if rolled is not None:
        case.check("原稿标题" in _all_text(rolled), "rollback restored original title")
    return case.result()


# ---------------------------------------------------------------------------
# test 2: old-value guard
# ---------------------------------------------------------------------------

def test_old_guard(base):
    case = Case("old_value_guard")
    root = Path(base) / "guard"
    inp = make_edit_input(root / "input")
    (inp / "task.md").write_text(TASK_MISMATCH, encoding="utf-8", newline="\n")
    work, out = root / "work", root / "output"
    run = run_cli(["auto", "--input", inp, "--work", work, "--output", out])
    result = load_result(out)
    case.check(result is not None, "result.json exists", run["stderr"][-1000:])
    if not result:
        return case.result()
    case.check(result.get("status") == "partial", "status partial on mismatch", result.get("status"))
    case.check(any("不存在" in json.dumps(u, ensure_ascii=False) or "old" in json.dumps(u, ensure_ascii=False).lower()
                   for u in result.get("uncertainty") or []), "unresolved instruction recorded")
    case.check((result.get("stats") or {}).get("applied", 0) == 0, "no edit applied", result.get("stats"))
    deck = out / str(result.get("presentation"))
    case.check(deck.exists(), "safe copy still delivered", deck)
    if deck.exists():
        prs = deckops.open_deck(deck)
        case.check("研究结论" in _all_text(prs), "original content untouched")
    return case.result()


# ---------------------------------------------------------------------------
# test 3: generation from paper + template
# ---------------------------------------------------------------------------

def test_generate(base):
    case = Case("generate_pipeline")
    root = Path(base) / "generate"
    inp = make_generate_input(root / "input")
    work, out = root / "work", root / "output"
    run = run_cli(["auto", "--input", inp, "--work", work, "--output", out])
    result = load_result(out)
    case.check(result is not None, "result.json exists", run["stdout"][-500:] + run["stderr"][-1500:])
    if not result:
        return case.result()
    case.check(result.get("case_id") == "selftest-gen-001", "case_id preserved", result.get("case_id"))
    case.check(result.get("task_type") == "generate", "detected generate", result.get("task_type"))
    case.check(result.get("slide_count") == 8, "requested 8 slides", result.get("slide_count"))
    deck = out / str(result.get("presentation"))
    case.check(deck.exists(), "presentation exists", deck)
    prs = deckops.open_deck(deck)
    text = _all_text(prs)
    case.check("模板示例页" not in text and "示例内容" not in text, "template samples removed")
    case.check("模板页脚 · BUCT" in text, "template footer inherited")
    case.check("城市湿地碳汇监测研究" in text or "城市湿地" in text or "碳汇" in text, "paper content used")
    case.check(len(result.get("sources") or []) >= 2, "sources indexed", len(result.get("sources") or []))
    case.check(bool(result.get("evidence")), "evidence map present", len(result.get("evidence") or []))
    case.check((result.get("coverage") or {}).get("units", 0) > 0, "coverage computed")
    notes = result.get("notes") or []
    case.check(len(notes) == 8 and all((n.get("notes") or "").strip() for n in notes),
               "speaker notes on every page", "%d/%d" % (sum(1 for n in notes if (n.get("notes") or "").strip()), len(notes)))
    tables = sum(len(deckops.tables(s)) for s in prs.slides)
    charts = 0
    for s in prs.slides:
        for sh in s.shapes:
            try:
                if getattr(sh, "has_chart", False) or (sh.shape_type is not None and "CHART" in str(sh.shape_type)):
                    charts += 1
            except Exception:  # noqa: BLE001
                pass
    case.check(tables + charts > 0, "native table/chart from data", "tables=%d charts=%d" % (tables, charts))
    case.check(aigc.check_aigc(deck).get("ok"), "AIGC labels present")
    ver = result.get("verification") or {}
    case.check(ver.get("passed"), "read-back verification passed",
               [f.get("name") + ": " + f.get("detail", "") for f in ver.get("failures") or []])
    case.check(result.get("status") in ("success", "partial"), "honest status", result.get("status"))
    render = result.get("rendering") or {}
    case.check(render.get("status") in ("rendered", "pdf-only", "unavailable", "failed"),
               "render status recorded", render.get("status"))
    if render.get("status") == "rendered":
        case.check(render.get("page_count") == 8 and render.get("png_count") == 8,
                   "real render 8 pages", "%s/%s" % (render.get("page_count"), render.get("png_count")))
    return case.result()


# ---------------------------------------------------------------------------
# test 4: five contract shapes through the CLI
# ---------------------------------------------------------------------------

CONTRACTS = {
    "shape1_required_properties": {
        "case_id": "contract-shape1",
        "required": ["presentation", "slide_count", "notes"],
        "properties": {
            "presentation": {"type": "string"},
            "slide_count": {"type": "integer"},
            "notes": {"type": "array"},
        },
    },
    "shape2_fields": {
        "case_id": "contract-shape2",
        "fields": [
            {"name": "presentation", "type": "string"},
            {"name": "slide_count", "type": "integer"},
            {"name": "sources", "type": "array"},
        ],
    },
    "shape3_bare_list": {
        "case_id": "contract-shape3",
        "output_contract": ["presentation", "slide_count", "slides"],
    },
    "shape4_output_fields": {
        "case_id": "contract-shape4",
        "output_fields": {
            "presentation": {"type": "string"},
            "slide_count": {"type": "integer"},
            "slides": {"type": "array", "items": {"type": "object",
                                                   "properties": {"index": {"type": "integer"},
                                                                  "title": {"type": "string"}}}},
        },
    },
    "shape5_nested": {
        "case_id": "contract-shape5",
        "type": "object",
        "properties": {
            "presentation": {"type": "string"},
            "slide_count": {"type": "integer"},
            "slides": {"type": "array", "items": {"type": "object", "properties": {
                "index": {"type": "integer"}, "notes": {"type": "string"}}}},
            "verification": {"type": "object", "properties": {"passed": {"type": "boolean"}}},
        },
    },
}


def test_contracts(base):
    case = Case("contract_shapes")
    root = Path(base) / "contracts"
    for name, contract in CONTRACTS.items():
        inp = make_generate_input(root / name / "input")
        (inp / "case.json").write_text(json.dumps(contract, ensure_ascii=False, indent=2),
                                       encoding="utf-8")
        (inp / "task.md").write_text("生成 3 页中文汇报，受众：本科生。", encoding="utf-8", newline="\n")
        work, out = root / name / "work", root / name / "output"
        run = run_cli(["auto", "--input", inp, "--work", work, "--output", out, "--no-render"])
        result = load_result(out)
        ok = case.check(result is not None, name + ": result.json", run["stderr"][-800:])
        if not ok:
            continue
        case.check(result.get("case_id") == contract["case_id"], name + ": case_id", result.get("case_id"))
        report = verify_contract.check(result, contract, contract["case_id"])
        case.check(report.get("passed"), name + ": contract fields",
                   "; ".join(report.get("failures") or []))
        case.check(result.get("slide_count") == 3, name + ": 3 slides", result.get("slide_count"))
    return case.result()


# ---------------------------------------------------------------------------
# test 5: idempotent rerun
# ---------------------------------------------------------------------------

def test_idempotent(base):
    case = Case("idempotent_rerun")
    root = Path(base) / "idempotent"
    inp = make_edit_input(root / "input")
    work, out = root / "work", root / "output"
    run_cli(["auto", "--input", inp, "--work", work, "--output", out])
    first = load_result(out)
    case.check(first is not None, "first result", "")
    if not first:
        return case.result()
    sha1 = first.get("presentation_sha256")
    run2 = run_cli(["auto", "--input", inp, "--work", work, "--output", out])
    second = load_result(out)
    case.check(second is not None, "second result", run2["stderr"][-800:])
    if not second:
        return case.result()
    case.check(second.get("presentation_sha256") == sha1, "output byte-identical",
               "%s / %s" % (sha1, second.get("presentation_sha256")))
    edits2 = second.get("edits")
    first_edit = (edits2[0] if isinstance(edits2, list) and edits2
                  else (edits2 if isinstance(edits2, dict) else {}))
    case.check((second.get("stats") or {}).get("reused_from_ledger") or
               first_edit.get("status") in ("skipped_idempotent", "applied", None),
               "ledger/idempotent path recorded", second.get("stats"))
    ver = second.get("verification") or {}
    case.check(ver.get("passed"), "second verification passed",
               [f.get("name") for f in ver.get("failures") or []])
    return case.result()


# ---------------------------------------------------------------------------
# test 6: bad input robustness
# ---------------------------------------------------------------------------

def test_bad_inputs(base):
    case = Case("bad_inputs")
    root = Path(base) / "bad"
    # empty directory
    empty = root / "empty"
    core.ensure_dir(empty)
    run = run_cli(["auto", "--input", empty, "--work", root / "empty_work",
                   "--output", root / "empty_out", "--no-render"], timeout=120)
    result = load_result(root / "empty_out")
    case.check(result is not None, "empty input writes result.json", run["stderr"][-800:])
    if result:
        case.check(result.get("status") in ("partial", "failed"), "empty input not success", result.get("status"))
    # corrupt deck
    corrupt = root / "corrupt"
    core.ensure_dir(corrupt)
    (corrupt / "starting.pptx").write_bytes(b"not a zip")
    (corrupt / "task.md").write_text("将第1页标题改为「X」", encoding="utf-8", newline="\n")
    (corrupt / "case.json").write_text(json.dumps({"case_id": "bad-corrupt", "task_type": "edit"}),
                                       encoding="utf-8")
    run = run_cli(["auto", "--input", corrupt, "--work", root / "corrupt_work",
                   "--output", root / "corrupt_out", "--no-render"], timeout=120)
    result = load_result(root / "corrupt_out")
    case.check(result is not None, "corrupt deck writes result.json", run["stderr"][-800:])
    if result:
        case.check(result.get("status") == "failed", "corrupt deck failed honestly", result.get("status"))
        case.check("error" in result, "corrupt deck error recorded", result.get("error"))
    return case.result()


# ---------------------------------------------------------------------------
# test 7: contract normalisation unit cases
# ---------------------------------------------------------------------------

def test_contract_units():
    case = Case("contract_normalisation_units")
    specs = core.normalize_contract(CONTRACTS["shape1_required_properties"])
    by = {s["name"]: s for s in specs}
    case.check(by.get("presentation", {}).get("required") is True, "shape1 required presentation")
    case.check(by.get("slide_count", {}).get("required") is True, "shape1 required slide_count")
    case.check(by.get("notes", {}).get("required") is True, "shape1 required notes")
    case.check(by.get("notes", {}).get("type") == "array", "shape1 notes type")

    specs = core.normalize_contract(CONTRACTS["shape2_fields"])
    by = {s["name"]: s for s in specs}
    case.check(by.get("presentation", {}).get("type") == "string", "shape2 type preserved")
    case.check(by.get("sources", {}).get("type") == "array", "shape2 sources type")

    specs = core.normalize_contract(CONTRACTS["shape3_bare_list"])
    case.check(len(specs) == 3, "shape3 three fields", len(specs))

    specs = core.normalize_contract(CONTRACTS["shape5_nested"])
    paths = {s["path"] for s in specs}
    case.check("slides[].index" in paths and "verification.passed" in paths,
               "shape5 nested paths", sorted(paths))

    result = {"case_id": "x", "presentation": "p.pptx", "slide_count": 3,
              "notes": [{"slide": 1, "notes": "n"}], "sources": [],
              "slides": [{"index": 1, "title": "t", "notes": "n"}],
              "verification": {"passed": True}}
    report = verify_contract.check(result, CONTRACTS["shape5_nested"], "x")
    case.check(report.get("passed"), "shape5 result valid", report.get("failures"))
    return case.result()


# ---------------------------------------------------------------------------
# main
# ---------------------------------------------------------------------------

def test_structured_edit(base):
    """case.json structured edits: guards, table, notes, delete, zero-touch."""
    case = Case("structured_edit")
    root = Path(base) / "structured"
    inp = make_edit_input(root / "input")
    data = json.loads((inp / "case.json").read_text(encoding="utf-8"))
    data["edits"] = [
        {"op": "set_title", "slide": 1, "old": "原稿标题", "new": "结构化修改后的标题",
         "reason": "manual structured test"},
        {"op": "replace_text", "slide": 2, "old": "旧结论：A 为 1", "new": "新结论：A 为 3",
         "reason": "manual structured test"},
        {"op": "update_table", "slide": 5, "row": 2, "col": 2, "old_value": "1", "new": "99",
         "reason": "manual structured test"},
        {"op": "delete_slide", "slide": 4, "reason": "duplicate"},
        {"op": "set_notes", "slide": 2, "old": "原始备注：保留这一段。",
         "new": "结构化备注已更新。", "reason": "manual structured test"},
    ]
    (inp / "case.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    (inp / "task.md").write_text("按 case.json 中的结构化编辑执行；未提到的页面不要改动。",
                                 encoding="utf-8")
    work, out = root / "work", root / "output"
    run = run_cli(["auto", "--input", inp, "--work", work, "--output", out])
    result = load_result(out)
    case.check(result is not None, "result.json exists", run["stdout"][-400:] + run["stderr"][-1000:])
    if not result:
        return case.result()
    case.check(result.get("status") in ("success", "partial"), "honest status", result.get("status"))
    case.check(result.get("task_type") == "edit", "detected edit", result.get("task_type"))
    case.check(result.get("slide_count") == 5, "slide count 5 (delete 1)", result.get("slide_count"))
    stats = result.get("stats") or {}
    case.check(stats.get("applied") == 5 and not stats.get("failed"),
               "five structured edits applied", stats)
    case.check(not (result.get("unresolved") or []), "no unresolved", result.get("unresolved"))
    deck = out / str(result.get("presentation"))
    case.check(deck.exists(), "presentation exists", deck)
    if deck.exists():
        prs = deckops.open_deck(deck)
        text = _all_text(prs)
        case.check("结构化修改后的标题" in text, "guarded title replacement")
        case.check("新结论：A 为 3" in text and "旧结论：A 为 1" not in text,
                   "guarded text replacement")
        table_ok = any(deckops.table_values(table) ==
                       [["指标", "数值", "单位"], ["A", "99", "ms"], ["B", "2", "ms"]]
                       for slide in prs.slides for table in deckops.tables(slide))
        case.check(table_ok, "table cell updated to 99")
        case.check("结构化备注已更新。" in deckops.notes_text(prs.slides[1]),
                   "notes updated")
    case.check(not (result.get("unexpected_changes") or []), "zero unexpected changes",
               result.get("unexpected_changes"))
    case.check((result.get("verification") or {}).get("passed"), "read-back verification passed",
               [f.get("name") + ": " + f.get("detail", "")
                for f in (result.get("verification") or {}).get("failures") or []])
    return case.result()


def test_mixed(base):
    """Keep the first N pages, rebuild the rest from materials."""
    case = Case("mixed_pipeline")
    root = Path(base) / "mixed"
    inp = make_edit_input(root / "input")
    data = json.loads((inp / "case.json").read_text(encoding="utf-8"))
    task = ("请保留前 3 页，其余页面基于 paper.md 与 data.csv 重做，总页数 8 页。"
            "受众为研究生，时长 10 分钟。")
    data["task"] = task
    data["task_type"] = "mixed"
    data.pop("edits", None)
    (inp / "case.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    (inp / "task.md").write_text(task, encoding="utf-8")
    work, out = root / "work", root / "output"
    run = run_cli(["auto", "--input", inp, "--work", work, "--output", out])
    result = load_result(out)
    case.check(result is not None, "result.json exists", run["stdout"][-400:] + run["stderr"][-1000:])
    if not result:
        return case.result()
    case.check(result.get("task_type") == "mixed", "detected mixed", result.get("task_type"))
    case.check(result.get("slide_count") == 8, "eight final slides", result.get("slide_count"))
    case.check(result.get("status") in ("success", "partial"), "honest status", result.get("status"))
    deck = out / str(result.get("presentation"))
    case.check(deck.exists(), "presentation exists", deck)
    if deck.exists():
        prs = deckops.open_deck(deck)
        titles = [deckops.title_text(s) for s in list(prs.slides)[:3]]
        case.check(titles[:3] == ["原稿标题", "研究结论", "实验装置"],
                   "first three pages preserved", titles)
        notes_ok = sum(1 for s in prs.slides
                       if s.has_notes_slide and s.notes_slide.notes_text_frame.text.strip())
        case.check(notes_ok == len(prs.slides), "notes on every page", notes_ok)
    stats = result.get("stats") or {}
    case.check(int(stats.get("generated_slides") or 0) > 0, "generated pages recorded",
               stats)
    case.check(stats.get("slides_after") == result.get("slide_count"),
               "stats.slides_after matches final deck", stats)
    case.check(not (result.get("unexpected_changes") or []), "zero unexpected changes",
               result.get("unexpected_changes"))
    case.check((result.get("verification") or {}).get("passed"), "read-back verification passed",
               [f.get("name") + ": " + f.get("detail", "")
                for f in (result.get("verification") or {}).get("failures") or []])
    return case.result()


def run(verbose=True):
    base = Path(tempfile.mkdtemp(prefix="acadppt-selftest-"))
    started = __import__("time").time()
    tests = [
        ("contract_units", lambda: test_contract_units()),
        ("edit", lambda: test_edit(base)),
        ("structured_edit", lambda: test_structured_edit(base)),
        ("guard", lambda: test_old_guard(base)),
        ("generate", lambda: test_generate(base)),
        ("mixed", lambda: test_mixed(base)),
        ("contracts", lambda: test_contracts(base)),
        ("idempotent", lambda: test_idempotent(base)),
        ("bad_inputs", lambda: test_bad_inputs(base)),
    ]
    results = []
    for name, fn in tests:
        try:
            res = fn()
        except Exception as exc:  # noqa: BLE001
            res = {"name": name, "passed": False,
                   "checks": [{"name": "exception", "ok": False,
                               "detail": "%s: %s\n%s" % (type(exc).__name__, exc,
                                                         traceback.format_exc()[-1500:])}]}
        results.append(res)
        if verbose:
            print(("PASS " if res.get("passed") else "FAIL ") + res.get("name", name))
            for c in res.get("checks") or []:
                if not c.get("ok"):
                    print("  - %s: %s" % (c.get("name"), c.get("detail", ""))[:1200])
    elapsed = round(__import__("time").time() - started, 2)
    report = {
        "schema": "academic-slides/selftest/1.0",
        "temp_dir": str(base),
        "elapsed_seconds": elapsed,
        "tests": results,
        "passed": all(r.get("passed") for r in results),
        "summary": "%d/%d test groups passed" % (sum(1 for r in results if r.get("passed")), len(results)),
        "note": "Synthetic fixtures only; these are not platform hidden cases and no platform score is claimed.",
    }
    core.ensure_dir(REPORT_PATH.parent)
    REVIEW = None
    try:
        REPORT_PATH.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass
    if verbose:
        print(json.dumps({"passed": report["passed"], "summary": report["summary"],
                          "elapsed_seconds": elapsed, "report": str(REPORT_PATH)}, ensure_ascii=False))
    return 0 if report["passed"] else 1


def main(argv=None):
    return run(verbose=True)


if __name__ == "__main__":
    raise SystemExit(main())
