#!/usr/bin/env python3
"""acadppt.py - one-command academic slide generation / guarded editing.

Typical use (competition sandbox):
    python3 -B /skills/weekly-skill/scripts/acadppt.py auto
    # reads /input, writes /app/work and /app/output/result.json

The ``auto`` command discovers the input layout, decides between generation and
editing (including a simple mixed mode), executes, renders, verifies and writes
all contract-facing fields.  Everything is deterministic and offline.
"""

import argparse
import json
import os
import re
import shutil
import sys
import traceback
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))

import aigc
import content
import core
import deckops
import editor
import generate
import planner
import render
import verify

SKILL_NAME = core.SKILL_NAME
SKILL_VERSION = core.SKILL_VERSION
PACKAGE_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUTPUT = "presentation.pptx"

EDIT_VERBS = re.compile(
    r"(修改|编辑|调整|改版|替换|删除|删掉|移除|新增|添加|插入|复制|克隆|移动|改写|重写|润色|"
    r"change|edit|replace|delete|remove|add|insert|duplicate|move|rewrite|update)", re.I)
GEN_VERBS = re.compile(
    r"(生成|制作|做一份|创建|撰写|汇报|演示文稿|幻灯片|PPT|slides?|deck|presentation|build|create|generate)",
    re.I)
SLIDE_REF_LINE = re.compile(r"(第\s*[0-9一二三四五六七八九十两]+\s*[页张]|slide\s*#?\s*\d+|page\s*\d+)", re.I)


# ---------------------------------------------------------------------------
# config / paths
# ---------------------------------------------------------------------------

def load_config(path=""):
    candidates = []
    if path:
        candidates.append(Path(path))
    candidates.append(PACKAGE_ROOT / "config" / "defaults.json")
    for p in candidates:
        if p.is_file():
            try:
                return json.loads(p.read_text(encoding="utf-8"))
            except Exception:  # noqa: BLE001
                pass
    return {}


def resolve_paths(args):
    cfg = load_config(getattr(args, "config", ""))
    paths = cfg.get("paths") or {}
    input_dir = args.input or os.environ.get("ACADPPT_INPUT") or paths.get("input") or "/input"
    work_dir = args.work or os.environ.get("ACADPPT_WORK") or paths.get("work") or "/app/work"
    output_dir = args.output or os.environ.get("ACADPPT_OUTPUT") or paths.get("output") or "/app/output"
    return Path(input_dir), Path(work_dir), Path(output_dir)


def case_id_of(discovery):
    case = discovery.get("case") or {}
    for key in ("case_id", "caseId", "caseID", "id", "task_id", "taskId"):
        if key in case and case[key] is not None:
            return case[key]
    # explicit field in task text, e.g. case_id: abc
    m = re.search(r"case[_ ]?id\s*[:：=]\s*([A-Za-z0-9_\-]+)", discovery.get("task_text") or "", re.I)
    if m:
        return m.group(1)
    return ""


def _material_infos(discovery):
    mapping = discovery.get("material_abs") or {}
    infos = []
    for item in discovery.get("materials") or []:
        rel = item.get("rel")
        if rel in mapping:
            inf = dict(item)
            inf["path"] = mapping[rel]
            infos.append(inf)
    return infos


def build_corpus(discovery, starting_deck_as_material=False):
    infos = _material_infos(discovery)
    if starting_deck_as_material:
        abs_path = discovery.get("starting_deck_abs") or ""
        info = discovery.get("starting_deck") or {}
        if abs_path and info.get("rel") and all(i.get("rel") != info["rel"] for i in infos):
            inf = dict(info)
            inf["path"] = abs_path
            infos.append(inf)
    return core.build_corpus(discovery.get("input_dir") or ".", infos)


def contract_output_name(contract):
    if contract is None:
        return ""
    for spec in core.normalize_contract(contract):
        if spec["name"] not in ("presentation", "presentation_file", "deck", "deck_file", "pptx", "file"):
            continue
        schema = spec.get("schema") or {}
        for key in ("default", "const", "example", "examples"):
            value = schema.get(key)
            if isinstance(value, list) and value:
                value = value[0]
            if isinstance(value, str) and value.lower().endswith((".pptx", ".pptm", ".ppsx")):
                return core.clean_filename(value)
    return ""


# ---------------------------------------------------------------------------
# task classification
# ---------------------------------------------------------------------------

def detect_task_type(discovery, corpus):
    hint = str(discovery.get("task_type_hint") or "").lower()
    text = discovery.get("task_text") or ""
    payload = discovery.get("edit_payload")
    deck = discovery.get("starting_deck")
    materials = bool(corpus.get("units"))

    keep = re.search(
        r"(?:保留|留下|保持)\s*(?:前|第\s*1\s*至\s*第?)?\s*(\d+)\s*[页张].{0,60}?"
        r"(?:其余|剩余|后面|之后).{0,60}?(?:重做|重新生成|重新制作|补充|生成|制作)",
        text, re.I | re.S)
    if deck and materials and keep:
        return "mixed", {"keep": int(keep.group(1))}

    edit_signals = 0
    if payload is not None:
        edit_signals += 5
    for line in text.splitlines():
        if len(line) > 600:
            continue
        if SLIDE_REF_LINE.search(line) and EDIT_VERBS.search(line):
            edit_signals += 2
        elif re.search(r"(标题|备注|讲稿|图片|表格|替换|删除|新增|插入|移动到)", line) and EDIT_VERBS.search(line):
            edit_signals += 1
    gen_signals = 1 if materials else 0
    if discovery.get("template") or discovery.get("template_abs"):
        gen_signals += 1
    if GEN_VERBS.search(text):
        gen_signals += 1
    if re.search(r"(生成|制作|做一份|从零|全新|创建)", hint):
        gen_signals += 3
    if re.search(r"(修改|编辑|调整|改写|修订|edit|modify|revise)", hint):
        edit_signals += 4
    if re.search(r"(基于|根据|按照).{0,30}(论文|材料|报告|数据).{0,20}(生成|制作|做)", text, re.I):
        gen_signals += 2
    if deck and edit_signals >= 2:
        return "edit", {}
    if deck and not materials and not re.search(r"(生成|制作|做一份|创建)", text):
        return "edit", {}
    if deck and materials and re.search(r"(重做|重新生成|重新制作|其余|剩余)", text) and edit_signals >= 2:
        return "mixed", {}
    if deck and edit_signals > gen_signals:
        return "edit", {}
    return "generate", {}


# ---------------------------------------------------------------------------
# plan helpers
# ---------------------------------------------------------------------------

def _load_payload(path):
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if isinstance(data, list):
        return {"edits": data}
    return data


def _make_plan(discovery, prs, input_dir, work_dir, args):
    if getattr(args, "plan", ""):
        data = json.loads(Path(args.plan).read_text(encoding="utf-8"))
        if isinstance(data, list):
            data = {"edits": data}
        plan = data
        plan.setdefault("schema", "academic-slides/edit-plan/1.0")
        plan.setdefault("source_deck", (discovery.get("starting_deck") or {}).get("rel", ""))
        plan.setdefault("slide_count_before", len(prs.slides) if prs is not None else 0)
        plan.setdefault("unresolved", [])
        plan.setdefault("warnings", [])
        if "plan_hash" not in plan:
            plan["plan_hash"] = core.sha256_text(core.json_dumps({k: v for k, v in plan.items() if k != "plan_hash"}))
        core.write_json(Path(work_dir) / "edits.json", plan)
        return plan
    if getattr(args, "edits", ""):
        discovery = dict(discovery)
        discovery["edit_payload"] = _load_payload(args.edits)
        discovery["edit_payload_key"] = "cli:--edits"
    return planner.build_plan(discovery, prs, input_dir, work_dir)


def _add_range_deletes(plan, prs, keep):
    hashes = {}
    for i, slide in enumerate(prs.slides, 1):
        hashes[i] = (deckops.slide_id(slide), deckops.slide_semantic(slide), deckops.title_text(slide))
    for i in range(keep + 1, len(prs.slides) + 1):
        sid, sem, title = hashes[i]
        plan["edits"].append({
            "op": "delete_slide", "slide": i, "slide_id": sid,
            "expected_slide_hash": sem["hash"], "expected_title": title,
            "reason": "mixed mode: keep first %d pages, rebuild the rest from materials" % keep,
            "source": "auto:mixed",
        })
    plan["plan_hash"] = core.sha256_text(core.json_dumps({k: v for k, v in plan.items() if k != "plan_hash"}))
    return plan


# ---------------------------------------------------------------------------
# result assembly
# ---------------------------------------------------------------------------

def _notes_list(manifest):
    return [{"slide": m.get("index"), "title": m.get("title", ""), "notes": m.get("notes", "")}
            for m in manifest]


def _slide_titles(manifest):
    return [m.get("title", "") for m in manifest]


def _figures(prs):
    out = []
    for i, slide in enumerate(prs.slides, 1):
        for j, pic in enumerate(deckops.pictures(slide), 1):
            out.append({
                "slide": i, "index": j, "name": getattr(pic, "name", ""),
                "sha256": deckops.sha256_bytes(pic.image.blob),
                "size_px": list(pic.image.size),
                "box": deckops.shape_box(pic),
                "crop": [pic.crop_left, pic.crop_right, pic.crop_top, pic.crop_bottom],
                "alt": deckops.shape_alt_text(pic),
            })
    return out


def _tables(prs):
    out = []
    for i, slide in enumerate(prs.slides, 1):
        for j, shape in enumerate(deckops.tables(slide), 1):
            table = shape.table
            out.append({
                "slide": i, "index": j, "rows": len(table.rows), "cols": len(table.columns),
                "values": deckops.table_values(shape),
            })
    return out


def _generation_evidence(specs):
    evidence, claims = [], []
    for spec in specs:
        srcs = []
        seen = set()
        for block in spec.get("bullets") or []:
            s = block.get("sentence") if isinstance(block, dict) else None
            if not s:
                continue
            key = (s.get("source_id"), s.get("loc"), s.get("text", "")[:40])
            if key in seen:
                continue
            seen.add(key)
            srcs.append({
                "source_id": s.get("source_id"),
                "source": s.get("source"),
                "locator": s.get("loc"),
                "quote": content.quote_of(s, 240),
                "unit_id": s.get("unit_id"),
            })
        item = {
            "slide": spec.get("rendered_index"),
            "claim": spec.get("claim"),
            "role": spec.get("role"),
            "sources": srcs,
            "notes_claim": spec.get("claim"),
        }
        evidence.append(item)
        claims.append({"slide": spec.get("rendered_index"), "claim": spec.get("claim"),
                       "role": spec.get("role"), "sources": [x.get("source_id") for x in srcs]})
    return evidence, claims


def _edit_evidence(records):
    evidence = []
    for rec in records:
        evidence.append({
            "slide": rec.get("slide"),
            "claim": rec.get("reason") or rec.get("op"),
            "kind": "edit",
            "operation": rec.get("op"),
            "instruction": rec.get("reason") or rec.get("instruction"),
            "source": rec.get("source"),
            "guard": rec.get("guard"),
            "status": rec.get("status"),
        })
    return evidence


def _uncertainty(discovery, corpus, reqs, plan, contract_report, verification, render_ev,
                 extra=None):
    out = []
    for u in (plan or {}).get("unresolved", []):
        out.append({"kind": "unresolved_instruction", "detail": u.get("reason", ""),
                    "source": u.get("text", "")[:300]})
    for warn in discovery.get("warnings") or []:
        out.append({"kind": "discovery_warning", "detail": warn})
    for src in corpus.get("sources", []):
        for w in src.get("warnings") or []:
            out.append({"kind": "extraction_warning", "source": src.get("id"),
                        "detail": core.one_line(w)[:300]})
    if not corpus.get("units"):
        out.append({"kind": "no_material_text",
                    "detail": "no readable material text was found; generated pages are limited to honest fallbacks"})
    if reqs.get("slide_count") is None:
        out.append({"kind": "slide_count_not_specified",
                    "detail": "the requested slide count was not explicit; a deterministic default was used"})
    if (contract_report or {}).get("null_fields"):
        for name in contract_report["null_fields"]:
            out.append({"kind": "contract_field_unknown",
                        "detail": "output_contract field %r could not be resolved; written as null" % name})
    for mismatch in (contract_report or {}).get("type_mismatches") or []:
        out.append({"kind": "contract_type_mismatch", "detail": str(mismatch)})
    if render_ev and render_ev.get("status") != "rendered":
        out.append({"kind": "render_not_verified",
                    "detail": "real render status is %s; visual acceptance is not claimed" % render_ev.get("status")})
    if verification and not verification.get("passed"):
        for f in verification.get("failures") or []:
            out.append({"kind": "verification_failure", "detail": f.get("name") + ": " + f.get("detail", "")})
    for item in extra or []:
        out.append(item)
    # de-duplicate by kind+detail
    seen, dedup = set(), []
    for item in out:
        key = (item.get("kind"), item.get("detail"))
        if key in seen:
            continue
        seen.add(key)
        dedup.append(item)
    return dedup


def _limitations(render_ev, using_template, task_type, corpus):
    out = [
        "内容生成采用抽取式（extractive）策略：页面要点与讲稿来自材料原句并附定位，不做外部事实补全，也不虚构数据或曲线。",
        "图表只使用材料表格中的真实数值；无可验证数值时不画趋势线。",
        "编辑模式只修改指令指向的幻灯片/对象；母版、版式、主题、页脚和未指定页面保持不变。",
        "字体可用性与最终视觉效果取决于运行环境；渲染检查是自动化的结构/空白/标题匹配，不等同于人工审美评审。",
    ]
    if not using_template:
        out.append("未发现可用模板，使用内置 16:9 版式；配色与字体为通用默认值。")
    if render_ev and render_ev.get("status") != "rendered":
        out.append("未获得完整 PDF+PNG 真实渲染（状态：%s），版面溢出为估算值，视觉验收不成立。" % render_ev.get("status"))
    if not corpus.get("units"):
        out.append("材料中没有可读文本，部分页面为诚实的空内容/说明页，状态不应被理解为内容完整。")
    if task_type == "edit":
        out.append("编辑结果的回滚以完整输入备份为准；逆操作记录只覆盖文本/备注/表格/图片。")
    return out


def _write_text_files(output_dir, result):
    out = Path(output_dir)
    manifest = result.get("slides") or []
    lines = ["# Speaker notes", ""]
    for item in manifest:
        lines.append("## %s. %s" % (item.get("index"), item.get("title", "")))
        lines.append("")
        notes = (item.get("notes") or "").strip()
        lines.append(notes if notes else "_（本页没有讲稿）_")
        lines.append("")
    (out / "speaker_notes.md").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    src = ["# Sources / 来源", ""]
    for s in result.get("sources") or []:
        src.append("- **%s** `%s` (%s, %s units)%s" % (
            s.get("id"), s.get("path"), s.get("kind"), s.get("units"),
            (" — " + "; ".join(s.get("warnings") or [])) if s.get("warnings") else ""))
    if not result.get("sources"):
        src.append("_No external sources were used._")
    src.append("")
    src.append("## Evidence map")
    for ev in result.get("evidence") or []:
        src.append("")
        src.append("### Slide %s — %s" % (ev.get("slide"), core.one_line(ev.get("claim"))[:120]))
        for s in ev.get("sources") or []:
            src.append("- `%s%s` %s" % (s.get("source_id") or "", ("·" + s["locator"]) if s.get("locator") else "",
                                        core.one_line(s.get("quote") or "")[:240]))
    (out / "sources.md").write_text("\n".join(src) + "\n", encoding="utf-8", newline="\n")
    core.write_json(out / "slide_manifest.json", {"slides": manifest})
    core.write_json(out / "verification.json", result.get("verification") or {})
    core.write_json(out / "versions.json", {"versions": result.get("versions") or []})
    if result.get("change_records") is not None:
        core.write_json(out / "edit_log.json", {"records": result.get("change_records"),
                                                "stats": result.get("stats")})


def _report_markdown(result):
    lines = ["# 运行报告 / Run report", ""]
    lines.append("- case_id: `%s`" % result.get("case_id"))
    lines.append("- task_type: `%s`" % result.get("task_type"))
    lines.append("- status: `%s`" % result.get("status"))
    lines.append("- presentation: `%s`" % result.get("presentation"))
    lines.append("- slides: %s" % result.get("slide_count"))
    lines.append("- reviewed: %s" % result.get("reviewed"))
    lines.append("")
    lines.append("## 摘要 / Summary")
    lines.append("")
    lines.append(result.get("summary") or "")
    lines.append("")
    ver = result.get("verification") or {}
    lines.append("## 核验 / Verification")
    lines.append("")
    lines.append("- passed: %s" % ver.get("passed"))
    lines.append("- reviewed: %s" % ver.get("reviewed"))
    for c in ver.get("checks") or []:
        if not c.get("ok"):
            lines.append("- [%s] %s: %s" % (c.get("severity"), c.get("name"), c.get("detail")))
    lines.append("")
    rend = result.get("rendering") or {}
    lines.append("## 渲染 / Rendering")
    lines.append("")
    lines.append("- status: %s" % rend.get("status"))
    lines.append("- engine: %s" % (rend.get("engine") or "n/a"))
    lines.append("- pages: %s, PNG: %s, render_verified: %s" % (
        rend.get("page_count"), rend.get("png_count"), rend.get("render_verified")))
    for w in rend.get("warnings") or []:
        lines.append("- warning: %s" % w)
    lines.append("")
    lines.append("## 变更 / Changes")
    lines.append("")
    stats = result.get("stats") or {}
    if stats:
        lines.append("- " + json.dumps(stats, ensure_ascii=False))
    for rec in (result.get("change_records") or [])[:30]:
        lines.append("- `%s` slide %s `%s` → `%s` (%s)" % (
            rec.get("op"), rec.get("slide"), core.one_line(rec.get("before"))[:90],
            core.one_line(rec.get("new") or rec.get("after"))[:90], rec.get("status")))
    lines.append("")
    lines.append("## 不确定项 / Uncertainty")
    lines.append("")
    for u in result.get("uncertainty") or []:
        lines.append("- [%s] %s" % (u.get("kind"), core.one_line(u.get("detail"))[:300]))
    lines.append("")
    lines.append("## 限制 / Limitations")
    lines.append("")
    for l in result.get("limitations") or []:
        lines.append("- " + l)
    lines.append("")
    lines.append("内容由AI大模型生成，请仔细甄别")
    return "\n".join(lines) + "\n"


def _artifacts(output_dir, result):
    entries = []
    out = Path(output_dir)
    deck = result.get("presentation")
    if deck:
        entries.append(core.artifact_entry(out, deck, "presentation"))
    for rel, role in (("speaker_notes.md", "notes"), ("sources.md", "sources"),
                      ("slide_manifest.json", "manifest"), ("verification.json", "verification"),
                      ("versions.json", "versions"),
                      ("edit_log.json", "change_log"), ("preview.pdf", "render"),
                      ("report.md", "report")):
        if (out / rel).exists():
            entries.append(core.artifact_entry(out, rel, role))
    return entries


def adapt_contract_context(result, contract):
    """Shape known fields to the contract's declared type (array/object/string)."""
    if contract is None:
        return result
    manifest = result.get("slides") or []
    notes = _notes_list(manifest)
    for spec in core.normalize_contract(contract):
        if not spec.get("top_level"):
            continue
        name = spec["name"]
        t = spec.get("type")
        if name == "notes":
            if t in ("object", "dict"):
                result[name] = {str(x["slide"]): x["notes"] for x in notes}
            elif t in ("string", "str"):
                result[name] = "speaker_notes.md"
            else:
                result[name] = notes
        elif name == "slides":
            if t in ("object", "dict"):
                result[name] = {str(m.get("index")): m for m in manifest}
        elif name == "sources":
            if t in ("string", "str"):
                result[name] = "sources.md"
            elif t in ("object", "dict"):
                result[name] = {s.get("id"): s for s in result.get("sources") or []}
        elif name == "change_records":
            if t in ("string", "str"):
                result[name] = "edit_log.json"
        elif name == "versions":
            if t in ("string", "str"):
                result[name] = "versions.json"
        elif name == "verification":
            if t in ("string", "str"):
                result[name] = "verification.json"
    return result


# ---------------------------------------------------------------------------
# execution
# ---------------------------------------------------------------------------

def _safe_open(path):
    try:
        return deckops.open_deck(path), ""
    except Exception as exc:  # noqa: BLE001
        return None, "%s: %s" % (type(exc).__name__, exc)


def _save_generated(prs, output_dir, output_name):
    core.ensure_dir(output_dir)
    path = Path(output_dir) / output_name
    deckops.save_deck(prs, path)
    return path


def _write_result(result, output_dir, work_dir):
    core.ensure_dir(output_dir)
    core.ensure_dir(work_dir)
    core.write_json(Path(output_dir) / "result.json", result)
    core.write_json(Path(work_dir) / "result.json", result)


def _fatal(case_id, task_type, message, output_dir, work_dir, discovery=None):
    result = core.make_result(case_id, "failed", task_type, message)
    result["error"] = message
    result["uncertainty"] = [{"kind": "fatal", "detail": message}]
    result["limitations"] = ["运行在产生可用演示文稿前终止；未声称任何成功或视觉验收。"]
    _write_result(result, output_dir, work_dir)
    return result


def run_auto(args):
    input_dir, work_dir, output_dir = resolve_paths(args)
    core.ensure_dir(work_dir)
    core.ensure_dir(output_dir)
    cfg = load_config(getattr(args, "config", ""))
    task_type = "unknown"
    discovery = None
    case_id = ""
    try:
        if not input_dir.exists():
            return _fatal(case_id, task_type, "input directory not found: %s" % input_dir,
                          output_dir, work_dir)
        discovery = core.discover(input_dir)
        case_id = case_id_of(discovery)
        corpus = build_corpus(discovery)
        reqs = core.parse_requirements(discovery.get("task_text") or "", discovery.get("case") or {}, corpus)
        task_type, mixed_info = detect_task_type(discovery, corpus)
        if getattr(args, "mode", ""):
            task_type = args.mode
        core.log("acadppt: case_id=%r task_type=%s materials=%d sources=%d template=%s deck=%s" % (
            case_id, task_type, len(corpus.get("units", [])), len(corpus.get("sources", [])),
            bool(discovery.get("template_abs")), bool(discovery.get("starting_deck_abs"))))

        contract = discovery.get("contract")
        output_name = (core.clean_filename(reqs.get("output_name"))
                       or contract_output_name(contract) or DEFAULT_OUTPUT)
        # contract may require a fixed slide count / language
        if reqs.get("language") not in ("zh", "en"):
            reqs["language"] = "zh"

        plan = None
        applied = None
        gen = None
        specs = []
        prs = None
        using_template = False

        if task_type in ("edit", "mixed"):
            deck_abs = discovery.get("starting_deck_abs") or ""
            if not deck_abs:
                return _fatal(case_id, task_type, "edit task but no starting .pptx was discovered",
                              output_dir, work_dir, discovery)
            prs, err = _safe_open(deck_abs)
            if prs is None:
                return _fatal(case_id, task_type, "cannot open starting deck: " + err,
                              output_dir, work_dir, discovery)
            plan = _make_plan(discovery, prs, input_dir, work_dir, args)
            if task_type == "mixed":
                keep = int(mixed_info.get("keep") or 0)
                if keep <= 0:
                    m = re.search(r"(?:保留|留下|保持)\s*(?:前|第\s*1\s*至\s*第?)?\s*(\d+)\s*[页张]",
                                  discovery.get("task_text") or "")
                    keep = int(m.group(1)) if m else 1
                if keep < len(prs.slides):
                    plan = _add_range_deletes(plan, prs, keep)
            if not plan.get("edits") and task_type == "edit":
                # no parsed operation: copy the input as an honest partial deliverable
                shutil.copy2(deck_abs, Path(output_dir) / output_name)
                aigc.inject_metadata(Path(output_dir) / output_name)
                applied = {
                    "deck_path": output_name, "records": [], "stats": {
                        "planned": 0, "applied": 0, "skipped_idempotent": 0, "failed": 0,
                        "unresolved": len(plan.get("unresolved", [])),
                        "slides_before": len(prs.slides), "slides_after": len(prs.slides),
                        "postconditions_passed": 0, "postconditions_total": 0},
                    "diff": {"changed": [], "added": [], "removed": [], "unchanged": []},
                    "unexpected_changes": [], "postconditions": [],
                    "manifest": editor._slide_manifest(prs), "overflow": deckops.overflow_report(prs),
                    "template_integrity": {"masters_preserved": True, "layouts_preserved": True,
                                           "themes_preserved": True},
                    "pass": not plan.get("unresolved"),
                    "before_semantics": {}, "after_semantics": {},
                }
            else:
                input_sha = core.sha256_file(deck_abs)
                hit = editor.ledger_hit(work_dir, plan.get("plan_hash"), input_sha, output_dir, output_name)
                if hit:
                    prev_path = Path(work_dir) / "apply_result.json"
                    if prev_path.exists():
                        try:
                            applied = json.loads(prev_path.read_text(encoding="utf-8"))
                            applied["reused_from_ledger"] = True
                        except Exception:  # noqa: BLE001
                            applied = None
                    if applied is None:
                        out_prs = deckops.open_deck(hit["output_path"])
                        applied = {
                            "deck_path": output_name, "records": [], "stats": {},
                            "diff": {}, "unexpected_changes": [], "postconditions": [],
                            "manifest": editor._slide_manifest(out_prs),
                            "overflow": deckops.overflow_report(out_prs),
                            "template_integrity": {"masters_preserved": True, "layouts_preserved": True,
                                                   "themes_preserved": True},
                            "pass": True, "before_semantics": {}, "after_semantics": {},
                            "reused_from_ledger": True,
                        }
                else:
                    applied = editor.apply_plan(prs, plan, discovery, corpus, reqs, work_dir,
                                                output_dir, output_name, deck_abs)
                    core.write_json(Path(work_dir) / "apply_result.json", applied)

            # mixed: append material-driven pages after the guarded edit
            out_path = Path(output_dir) / output_name
            if task_type == "mixed" and plan.get("edits"):
                try:
                    prs2 = deckops.open_deck(out_path)
                    target = reqs.get("slide_count") or max(len(prs2.slides) + 2, 8)
                    remaining = max(0, int(target) - len(prs2.slides))
                    if remaining > 0 and corpus.get("units"):
                        reqs2 = dict(reqs)
                        reqs2["slide_count"] = remaining
                        # remove the old label, generate, then re-add on the new last slide
                        aigc.remove_explicit_label(prs2)
                        prs2, gen2, specs2 = generate.generate_deck(
                            corpus, reqs2, discovery.get("template_abs") or discovery.get("starting_deck_abs") or "",
                            work_dir, output_dir, existing_prs=prs2, existing_count=len(prs2.slides))
                        aigc.add_explicit_label(prs2)
                        deckops.save_deck(prs2, out_path)
                        aigc.inject_metadata(out_path)
                        specs.extend(specs2)
                        if isinstance(applied.get("stats"), dict):
                            applied["stats"]["slides_after"] = len(prs2.slides)
                            applied["stats"]["generated_slides"] = len(specs2)
                except Exception as exc:  # noqa: BLE001
                    core.warn("mixed generation failed: %s" % exc)

        elif task_type == "generate":
            template_abs = discovery.get("template_abs") or ""
            using_template = bool(template_abs)
            if not corpus.get("units") and discovery.get("starting_deck_abs"):
                corpus = build_corpus(discovery, starting_deck_as_material=True)
                if not template_abs:
                    template_abs = discovery.get("starting_deck_abs") or ""
                    using_template = True
                    discovery["template_abs"] = template_abs
                    discovery["template"] = discovery.get("starting_deck")
            case = discovery.get("case") or {}
            pages = case.get("pages")
            count = case.get("slide_count")
            if str(count).isdigit() and 1 <= int(count) <= 200:
                reqs["slide_count"] = int(count)
            if isinstance(pages, list) and pages and all(
                    isinstance(page, dict) and isinstance(page.get("claim"), str)
                    and page["claim"].strip() for page in pages):
                if reqs.get("slide_count") in (None, len(pages)):
                    reqs["slide_count"] = len(pages)
                    reqs["specified_pages"] = pages
                else:
                    reqs["page_errors"] = ["pages length differs from slide count"]
            if reqs.get("slide_count") is None:
                reqs["slide_count"] = 8
            prs, gen, specs = generate.generate_deck(corpus, reqs, template_abs, work_dir, output_dir)
            aigc.add_explicit_label(prs)
            out_path = _save_generated(prs, output_dir, output_name)
            aigc.inject_metadata(out_path)
        else:
            return _fatal(case_id, task_type, "unknown task type: %s" % task_type,
                          output_dir, work_dir, discovery)

        out_path = Path(output_dir) / output_name
        if not out_path.exists():
            return _fatal(case_id, task_type, "pipeline produced no presentation file",
                          output_dir, work_dir, discovery)

        # reopen the final artifact and rebuild all evidence from it
        final_prs, err = _safe_open(out_path)
        if final_prs is None:
            return _fatal(case_id, task_type, "delivered deck cannot be reopened: " + err,
                          output_dir, work_dir, discovery)
        manifest = editor._slide_manifest(final_prs)
        aigc_report = aigc.check_aigc(out_path)
        if applied:
            records = applied.get("records") or []
            stats = applied.get("stats") or {}
            diff = applied.get("diff") or {}
            unexpected = applied.get("unexpected_changes") or []
            post = applied.get("postconditions") or []
            template_integrity = applied.get("template_integrity") or {}
            before_sem = applied.get("before_semantics") or {}
            after_sem = applied.get("after_semantics") or {}
        else:
            records = []
            stats = {"planned": len(specs), "applied": len(specs), "failed": 0,
                     "unresolved": 0, "slides_before": 0, "slides_after": len(manifest),
                     "postconditions_passed": 0, "postconditions_total": 0}
            diff = {"added": [m["index"] for m in manifest], "removed": [], "changed": [], "unchanged": []}
            unexpected, post = [], []
            template_integrity = {}
            if using_template and discovery.get("template_abs"):
                try:
                    tpl_prs = deckops.open_deck(discovery["template_abs"])
                    template_integrity = deckops.compare_template(
                        deckops.template_fingerprint(tpl_prs), deckops.template_fingerprint(final_prs))
                    template_integrity["template"] = (discovery.get("template") or {}).get("rel", "")
                except Exception as exc:  # noqa: BLE001
                    template_integrity = {"error": str(exc)}
            else:
                template_integrity = {"using_default_deck": True}
            before_sem, after_sem = {}, {}

        # evidence / coverage
        if specs:
            gen_evidence, claims = _generation_evidence(specs)
        else:
            gen_evidence, claims = [], []
        edit_evidence = _edit_evidence(records)
        evidence = edit_evidence + gen_evidence
        cited_units = set()
        for spec in specs:
            for block in spec.get("bullets") or []:
                s = block.get("sentence") if isinstance(block, dict) else None
                if s and s.get("unit_id"):
                    cited_units.add(s["unit_id"])
        coverage = content.coverage(corpus, cited_units) if corpus.get("units") else {
            "materials": len(corpus.get("sources") or []), "materials_cited": 0,
            "units": 0, "units_cited": 0, "uncovered_units": 0, "uncovered": [],
            "note": "no readable material units",
        }

        render_ev = {"status": "unavailable", "engine": "", "page_count": None, "png_count": 0,
                     "render_verified": False, "visual_review": "not-performed", "warnings": []}
        if not getattr(args, "no_render", False):
            render_ev = render.render_deck(out_path, Path(work_dir) / "render",
                                           timeout=int((cfg.get("render") or {}).get("timeout", 180)),
                                           engine=(cfg.get("render") or {}).get("engine", "auto"))
            core.write_json(Path(work_dir) / "render" / "render.json", render_ev)
            if render_ev.get("pdf"):
                try:
                    shutil.copy2(Path(work_dir) / "render" / render_ev["pdf"], Path(output_dir) / "preview.pdf")
                except Exception:  # noqa: BLE001
                    pass

        # base result
        title = (reqs.get("title") or "").strip()
        if not title:
            for m in manifest:
                if m.get("title"):
                    title = m["title"]
                    break
        summary = {
            "generate": "Generated a %d-slide academic deck from %d source(s), with per-page notes, source locators and editable native charts/tables." % (
                len(manifest), len(corpus.get("sources") or [])),
            "edit": "Applied %d guarded edit(s) to the starting deck; untouched slides, masters, layouts and themes were verified by content hashes." % (
                stats.get("applied", 0)),
            "mixed": "Kept the requested leading pages, rebuilt the remaining pages from materials, and verified the edited pages remained untouched." ,
        }.get(task_type, "Completed the requested deck operation.")
        result = core.make_result(case_id, "partial", task_type, summary)
        result.update({
            "title": title,
            "audience": reqs.get("audience") or "",
            "duration_minutes": reqs.get("duration_minutes"),
            "language": reqs.get("language") or "zh",
            "presentation": output_name,
            "presentation_sha256": core.sha256_file(out_path),
            "slide_count": len(manifest),
            "slides": manifest,
            "notes": _notes_list(manifest),
            "notes_file": "speaker_notes.md",
            "sources": corpus.get("sources") or [],
            "sources_file": "sources.md",
            "evidence": evidence,
            "claims": claims,
            "coverage": coverage,
            "change_records": records,
            "edits": records,
            "unresolved": (plan or {}).get("unresolved") or [],
            "stats": stats,
            "diff": diff,
            "unexpected_changes": unexpected,
            "postconditions": post,
            "template": (discovery.get("template") or {}).get("rel", ""),
            "template_integrity": template_integrity,
            "versions": applied.get("versions") if applied else [
                {"id": "v1_delivered", "role": "delivered deck", "path": output_name,
                 "sha256": core.sha256_file(out_path), "slides": len(manifest)}],
            "zero_touch_proof": {
                "before": before_sem,
                "after": after_sem,
                "unexpected_changes": unexpected,
                "note": "content-only hashes exclude footer/slide-number/date chrome and the AIGC label",
            },
            "figures": _figures(final_prs),
            "tables": _tables(final_prs),
            "rendering": render_ev,
            "aigc": aigc_report,
            "result_file": "result.json",
            "report": "report.md",
            "slide_titles": _slide_titles(manifest),
            "reviewed": False,
        })
        result["limitations"] = _limitations(render_ev, using_template or bool(discovery.get("template_abs")),
                                             task_type, corpus)

        # shape known fields for the contract before running contract checks
        result = adapt_contract_context(result, contract)
        # Pre-merge contract fields (alias-aware) so verify_result's contract
        # checks can see them: verification runs before final contract resolution.
        if contract is not None:
            try:
                _pre_values, _pre_report = core.resolve_contract(
                    contract, result, artifact_paths=[output_name])
                core.merge_contract_fields(result, _pre_values)
            except Exception:  # noqa: BLE001
                pass
        # placeholder so nested contract checks on verification.passed/reviewed
        # validate against a real object rather than an empty dict
        result["verification"] = {"passed": False, "reviewed": False, "checks": []}
        # verify from disk
        verification = verify.verify_result(result, output_dir, discovery=discovery, contract=contract,
                                           work_dir=work_dir, case_id=str(case_id))
        result["verification"] = verification
        result["reviewed"] = bool(verification.get("passed") and verification.get("reviewed")
                                  and render_ev.get("status") == "rendered")

        # status: success only with real render + full read-back; otherwise honest partial
        structure_ok = (len(manifest) > 0 and all(m.get("content_hash") for m in manifest)
                        and bool(aigc_report.get("ok")))
        if task_type == "edit" and not stats.get("applied") and not stats.get("skipped_idempotent"):
            result["status"] = "partial"
        elif verification.get("passed") and render_ev.get("status") == "rendered" \
                and render_ev.get("render_verified") and structure_ok:
            result["status"] = "success"
        elif structure_ok:
            result["status"] = "partial"
        else:
            result["status"] = "failed"

        if reqs.get("page_errors"):
            result["limitations"].extend(reqs["page_errors"])
            if result["status"] == "success":
                result["status"] = "partial"
        result["uncertainty"] = _uncertainty(discovery, corpus, reqs, plan,
                                             {"null_fields": [], "type_mismatches": []},
                                             verification, render_ev)

        # contract resolution happens last, after adapt-typing
        result = adapt_contract_context(result, contract)
        contract_values, contract_report = core.resolve_contract(
            contract, result, artifact_paths=[output_name]) if contract is not None else ({}, {
                "conformant": True, "missing": [], "null_fields": [], "type_mismatches": [],
                "specs": 0, "note": "no output_contract supplied"})
        result["contract"] = contract_report
        if contract_report.get("missing") or contract_report.get("null_fields"):
            unknown = list(contract_report.get("missing") or []) + [
                n for n in (contract_report.get("null_fields") or [])
                if n not in (contract_report.get("missing") or [])]
            extra = [{"kind": "contract_field_unknown",
                      "detail": "output_contract field %r was not resolvable; null written" % n}
                     for n in unknown]
            result["uncertainty"] += extra
            if result["status"] == "success":
                result["status"] = "partial"
        core.merge_contract_fields(result, contract_values)
        # never let a contract alias overwrite the original case id
        result["case_id"] = case_id

        # text artifacts + report + artifact manifest (hashes computed last)
        _write_text_files(output_dir, result)
        (Path(output_dir) / "report.md").write_text(_report_markdown(result), encoding="utf-8", newline="\n")
        result["artifacts"] = _artifacts(output_dir, result)
        # report.md hash is present in artifacts; rewrite the report after artifact list? keep stable.
        _write_result(result, output_dir, work_dir)
        core.log("acadppt: status=%s slides=%d render=%s verify=%s" % (
            result["status"], len(manifest), render_ev.get("status"), verification.get("summary")))
        return result
    except Exception as exc:  # noqa: BLE001
        detail = "%s: %s" % (type(exc).__name__, exc)
        core.warn("fatal: " + detail)
        try:
            core.warn(traceback.format_exc()[-2000:])
        except Exception:  # noqa: BLE001
            pass
        return _fatal(case_id, task_type, detail, output_dir, work_dir, discovery)


# ---------------------------------------------------------------------------
# subcommands
# ---------------------------------------------------------------------------

def cmd_auto(args):
    result = run_auto(args)
    print(json.dumps({"status": result.get("status"), "presentation": result.get("presentation"),
                      "slides": result.get("slide_count"), "reviewed": result.get("reviewed"),
                      "result": "result.json"}, ensure_ascii=False))
    return {"success": 0, "partial": 2, "failed": 1}.get(result.get("status"), 1)


def cmd_plan(args):
    input_dir, work_dir, output_dir = resolve_paths(args)
    discovery = core.discover(input_dir)
    deck_abs = discovery.get("starting_deck_abs") or ""
    if not deck_abs:
        print("no starting deck found")
        return 1
    prs = deckops.open_deck(deck_abs)
    plan = _make_plan(discovery, prs, input_dir, work_dir, args)
    print(planner.plan_markdown(plan))
    return 0 if not plan.get("unresolved") else 2


def cmd_edit(args):
    if not args.mode:
        args.mode = "edit"
    return cmd_auto(args)


def cmd_generate(args):
    if not args.mode:
        args.mode = "generate"
    return cmd_auto(args)


def cmd_render(args):
    input_dir, work_dir, output_dir = resolve_paths(args)
    deck = Path(args.deck) if args.deck else Path(output_dir) / DEFAULT_OUTPUT
    if not deck.exists():
        print("deck not found: %s" % deck)
        return 1
    ev = render.render_deck(deck, Path(args.out or (Path(work_dir) / "render")),
                            timeout=args.timeout, engine=args.engine)
    print(json.dumps({"status": ev.get("status"), "engine": ev.get("engine"),
                      "pages": ev.get("page_count"), "png": ev.get("png_count"),
                      "verified": ev.get("render_verified"), "warnings": ev.get("warnings")},
                     ensure_ascii=False, indent=2))
    return 0 if ev.get("status") in ("rendered", "pdf-only") else 2


def cmd_verify(args):
    result_path = Path(args.result) if args.result else Path(args.output) / "result.json"
    if not result_path.exists():
        print("result.json not found: %s" % result_path)
        return 1
    report = verify.verify_files(result_path, args.output, args.contract or None,
                                 args.work, args.case_id)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report.get("passed") else 3


def cmd_rollback(args):
    input_dir, work_dir, output_dir = resolve_paths(args)
    backup = Path(work_dir) / "backup" / "input_deck.pptx"
    if not backup.exists():
        print("backup not found: %s" % backup)
        return 1
    name = args.name or DEFAULT_OUTPUT
    out = Path(output_dir) / name
    core.ensure_dir(output_dir)
    if out.exists():
        rollback_dir = Path(work_dir) / "backup"
        core.ensure_dir(rollback_dir)
        shutil.copy2(out, rollback_dir / ("before_rollback_%s.pptx" % core.sha256_file(out)[:12]))
    shutil.copy2(backup, out)
    # restore exact input content, then re-apply mandatory labels
    try:
        prs = deckops.open_deck(out)
        aigc.add_explicit_label(prs)
        deckops.save_deck(prs, out)
        aigc.inject_metadata(out)
    except Exception as exc:  # noqa: BLE001
        core.warn("rollback label re-application failed: %s" % exc)
    print(json.dumps({"restored": str(out), "source": str(backup),
                      "sha256": core.sha256_file(out)}, ensure_ascii=False))
    return 0


def cmd_selftest(args):
    import selftest
    return selftest.run(verbose=not args.quiet)


def cmd_version(args):
    print(json.dumps({"name": SKILL_NAME, "version": SKILL_VERSION, "schema": core.RESULT_SCHEMA,
                      "package": str(PACKAGE_ROOT)}, ensure_ascii=False))
    return 0


def build_parser():
    ap = argparse.ArgumentParser(description="Academic PPT generation and guarded editing")
    ap.add_argument("--self-test", action="store_true",
                    help="run the bundled synthetic end-to-end tests and exit")
    sub = ap.add_subparsers(dest="command")

    def common(p):
        p.add_argument("--input", default="", help="input directory (default /input)")
        p.add_argument("--work", default="", help="intermediate directory (default /app/work)")
        p.add_argument("--output", default="", help="output directory (default /app/output)")
        p.add_argument("--config", default="", help="config JSON path")
        p.add_argument("--mode", default="", choices=["", "edit", "generate", "mixed"])
        p.add_argument("--edits", default="", help="structured edits JSON (override discovery)")
        p.add_argument("--plan", default="", help="pre-built plan JSON (override)")
        p.add_argument("--no-render", action="store_true", help="skip real rendering (status partial)")

    for name in ("auto", "edit", "generate", "probe"):
        p = sub.add_parser(name)
        common(p)

    p = sub.add_parser("plan")
    common(p)

    p = sub.add_parser("render")
    p.add_argument("--input", default="")
    p.add_argument("--work", default="")
    p.add_argument("--output", default="")
    p.add_argument("--config", default="")
    p.add_argument("--deck", default="")
    p.add_argument("--out", default="")
    p.add_argument("--timeout", type=int, default=180)
    p.add_argument("--engine", default="auto", choices=["auto", "soffice", "powerpoint"])

    p = sub.add_parser("verify")
    p.add_argument("--input", default="")
    p.add_argument("--work", default="")
    p.add_argument("--output", default="")
    p.add_argument("--config", default="")
    p.add_argument("--result", default="")
    p.add_argument("--contract", default="")
    p.add_argument("--case-id", default="")

    p = sub.add_parser("rollback")
    p.add_argument("--input", default="")
    p.add_argument("--work", default="")
    p.add_argument("--output", default="")
    p.add_argument("--config", default="")
    p.add_argument("--name", default="")

    p = sub.add_parser("selftest")
    p.add_argument("--quiet", action="store_true")

    sub.add_parser("version")
    return ap


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or (argv[0].startswith("-") and argv[0] not in ("--self-test", "-h", "--help")):
        argv.insert(0, "auto")
    check = argv[0] == "check"
    if argv[0] in ("run", "check", "case_probe"):
        argv[0] = {"run": "auto", "check": "verify", "case_probe": "probe"}[argv[0]]
    args = build_parser().parse_args(argv)
    if check and not args.output and not args.result:
        args.output = str(resolve_paths(args)[2])
    if args.command == "probe":
        from case_probe import inspect_case
        return inspect_case(args)
    if getattr(args, "self_test", False):
        return cmd_selftest(argparse.Namespace(quiet=False))
    if not getattr(args, "command", ""):
        return cmd_auto(args)
    handlers = {
        "auto": cmd_auto, "edit": cmd_edit, "generate": cmd_generate,
        "plan": cmd_plan, "render": cmd_render, "verify": cmd_verify,
        "rollback": cmd_rollback, "selftest": cmd_selftest, "version": cmd_version,
    }
    return handlers[args.command](args)


if __name__ == "__main__":
    raise SystemExit(main())
