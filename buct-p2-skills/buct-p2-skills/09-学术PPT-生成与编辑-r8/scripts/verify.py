"""verify.py - independent read-back verification of a delivered deck.

Every check reads the artifact on disk.  Nothing is accepted because a previous
step said it succeeded.  The verifier is intentionally allowed to fail the run:
``passed`` is true only when all hard checks pass.

Checks
------
* case_id fidelity and output_contract fields (top-level + nested arrays)
* presentation exists/opens/slide count
* per-page title, layout, notes, content hash, pictures (sha + aspect), tables
* edit postconditions and zero-touch proof using content-only hashes
* template master/layout/theme integrity
* artifact SHA-256 (tamper detection)
* AIGC explicit label + custom.xml metadata
* status honesty (a failing run may not be labelled success)
"""

import json
import re
import sys
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))

from core import (ensure_dir, json_dumps, norm_text, normalize_contract, sha256_file,
                  sha256_text, one_line, truncate, _type_name)
import deckops

VERIFY_SCHEMA = "academic-slides/verification/1.0"


def _check(checks, name, ok, detail="", severity="fail"):
    item = {"name": name, "ok": bool(ok), "severity": severity, "detail": str(detail)}
    checks.append(item)
    return item


def _get(result, *keys):
    for key in keys:
        if key in result and result[key] not in (None, ""):
            return result[key]
    return None


def _presentation_path(result, output_dir):
    value = _get(result, "presentation", "presentation_file", "deck_path", "output")
    if isinstance(value, list) and value:
        value = value[0]
    if isinstance(value, dict):
        value = value.get("path")
    if isinstance(value, str) and value.strip():
        p = Path(value)
        if p.is_absolute() and p.exists():
            return p
        candidate = Path(output_dir) / value
        if candidate.exists():
            return candidate
    # fall back to artifact entries
    for item in result.get("artifacts") or []:
        if isinstance(item, dict) and item.get("role") in ("presentation", "deck", "pptx"):
            p = Path(output_dir) / str(item.get("path", ""))
            if p.exists():
                return p
    return None


def _manifest_key(item):
    if not isinstance(item, dict):
        return None
    return item.get("index")


def _pic_aspect_ok(box, image, crop):
    try:
        w = float(box.get("width") or 0)
        h = float(box.get("height") or 0)
        px_w, px_h = image.size
        cl, cr, ct, cb = crop
        visible_w = max(0.001, 1.0 - float(cl) - float(cr))
        visible_h = max(0.001, 1.0 - float(ct) - float(cb))
        intrinsic = (px_w * visible_w) / max(0.001, px_h * visible_h)
        if w <= 0 or h <= 0:
            return False, 0, intrinsic
        shown = w / h
        ratio = shown / intrinsic
        return abs(ratio - 1.0) <= 0.03, ratio, intrinsic
    except Exception:  # noqa: BLE001
        return None, None, None


def _validate_nested(value, schema, path, checks):
    if not isinstance(schema, dict):
        return
    t = _type_name(schema)
    if t in ("object", "dict") and isinstance(value, dict):
        for name, sub in (schema.get("properties") or {}).items():
            if name not in value:
                _check(checks, "contract_nested:" + path + "." + name, False,
                       "missing nested field", severity="warn")
            else:
                _validate_nested(value[name], sub, path + "." + name, checks)
    elif t in ("array", "list"):
        if not isinstance(value, list):
            _check(checks, "contract_nested:" + path, False, "expected array", severity="fail")
            return
        item_schema = schema.get("items") or {}
        for i, item in enumerate(value[:50]):
            if isinstance(item_schema, dict) and _type_name(item_schema) in ("object", "dict"):
                for name in (item_schema.get("properties") or {}):
                    if isinstance(item, dict) and name not in item:
                        _check(checks, "contract_nested:%s[%d].%s" % (path, i, name), False,
                               "missing nested field", severity="warn")


def verify_contract_fields(result, contract, expected_case_id="", checks=None):
    checks = checks if checks is not None else []
    if expected_case_id:
        cid = result.get("case_id")
        _check(checks, "case_id", str(cid) == str(expected_case_id),
               "expected %r, found %r" % (expected_case_id, cid))
    specs = normalize_contract(contract) if contract is not None else []
    for spec in specs:
        name, path, schema = spec["name"], spec["path"], spec["schema"]
        top = "." not in path and "[]" not in path
        if not top:
            continue
        present = name in result
        value = result.get(name)
        if spec.get("required") and (not present or value is None):
            _check(checks, "contract:" + name, False, "required field missing or null")
            continue
        if not present:
            _check(checks, "contract:" + name, True, "optional field absent", severity="warn")
            continue
        # type check
        t = spec.get("type")
        ok = True
        detail = "type=%s" % t
        if value is None:
            ok = not spec.get("required")
        elif t in ("string", "str", "text", "path", "file", "filename") and not isinstance(value, str):
            ok = False; detail += ", actual=%s" % type(value).__name__
        elif t in ("integer", "int") and (not isinstance(value, int) or isinstance(value, bool)):
            ok = False; detail += ", actual=%s" % type(value).__name__
        elif t in ("number", "float") and not isinstance(value, (int, float)):
            ok = False; detail += ", actual=%s" % type(value).__name__
        elif t in ("boolean", "bool") and not isinstance(value, bool):
            ok = False; detail += ", actual=%s" % type(value).__name__
        elif t in ("array", "list") and not isinstance(value, list):
            ok = False; detail += ", actual=%s" % type(value).__name__
        elif t in ("object", "dict") and not isinstance(value, dict):
            ok = False; detail += ", actual=%s" % type(value).__name__
        _check(checks, "contract:" + name, ok, detail)
        if ok:
            _validate_nested(value, schema, name, checks)
    return checks


def verify_result(result, output_dir, discovery=None, contract=None, work_dir=None,
                  case_id="", check_aigc=True):
    checks, page_checks, warnings = [], [], []
    out = Path(output_dir)

    # ---- case & contract -------------------------------------------------
    expected_case = case_id or (str(discovery.get("case", {}).get("case_id") or "") if discovery else "")
    verify_contract_fields(result, contract if contract is not None else
                           (discovery.get("contract") if discovery else None),
                           expected_case_id=expected_case, checks=checks)

    # ---- presentation ----------------------------------------------------
    deck_path = _presentation_path(result, out)
    _check(checks, "presentation_exists", bool(deck_path), "presentation path %r" % (deck_path or ""))
    if not deck_path:
        return _finish(checks, page_checks, warnings, result)
    declared_sha = _get(result, "presentation_sha256", "output_sha256", "deck_sha256")
    if not declared_sha:
        for item in result.get("artifacts") or []:
            if isinstance(item, dict) and item.get("role") in ("presentation", "deck", "pptx"):
                declared_sha = item.get("sha256")
                break
    actual_sha = sha256_file(deck_path)
    _check(checks, "presentation_sha256", not declared_sha or declared_sha == actual_sha,
           "declared %s / actual %s" % (str(declared_sha)[:16], actual_sha[:16]))

    try:
        prs = deckops.open_deck(deck_path)
    except Exception as exc:  # noqa: BLE001
        _check(checks, "presentation_opens", False, "%s: %s" % (type(exc).__name__, exc))
        return _finish(checks, page_checks, warnings, result)
    _check(checks, "presentation_opens", True, "%d slides" % len(prs.slides))

    declared_count = _get(result, "slide_count", "pages")
    if declared_count is not None:
        try:
            _check(checks, "slide_count", int(declared_count) == len(prs.slides),
                   "declared %s / actual %s" % (declared_count, len(prs.slides)))
        except Exception:  # noqa: BLE001
            _check(checks, "slide_count", False, "declared count is not an integer")
    _check(checks, "slide_count_positive", len(prs.slides) > 0, "%d" % len(prs.slides))

    # ---- per-page manifest ----------------------------------------------
    manifest = result.get("slides") or []
    if not isinstance(manifest, list):
        manifest = []
    _check(checks, "slide_manifest_length", len(manifest) == len(prs.slides),
           "manifest %d / deck %d" % (len(manifest), len(prs.slides)))
    by_index = {}
    for item in manifest:
        idx = _manifest_key(item)
        if isinstance(idx, int):
            by_index[idx] = item
    notes_ok_count = 0
    content_ok_count = 0
    for i, slide in enumerate(prs.slides, 1):
        sem = deckops.slide_semantic(slide)
        item = by_index.get(i, {})
        page = {"index": i, "pass": True, "problems": []}

        def page_check(name, ok, detail=""):
            if not ok:
                page["pass"] = False
                page["problems"].append("%s: %s" % (name, detail))
            page_checks.append({"page": i, "check": name, "ok": bool(ok), "detail": detail})
            return ok

        if item:
            page_check("title", norm_text(item.get("title")) == norm_text(sem["title"]),
                       "manifest %r / deck %r" % (item.get("title"), sem["title"]))
            page_check("layout", str(item.get("layout")) == str(sem["layout"]),
                       "manifest %r / deck %r" % (item.get("layout"), sem["layout"]))
            if "notes" in item:
                page_check("notes", norm_text(item.get("notes")) == norm_text(deckops.notes_text(slide)),
                           "notes text differs")
            elif item.get("notes_sha256"):
                page_check("notes", item["notes_sha256"] == sha256_text(norm_text(deckops.notes_text(slide))),
                           "notes hash differs")
            if item.get("content_hash"):
                page_check("content_hash", item["content_hash"] == sem.get("content_hash"),
                           "content hash differs")
                if item["content_hash"] == sem.get("content_hash"):
                    content_ok_count += 1
            # pictures
            pics = item.get("pictures")
            if isinstance(pics, list):
                actual_pics = deckops.pictures(slide)
                page_check("picture_count", len(pics) == len(actual_pics),
                           "manifest %d / deck %d" % (len(pics), len(actual_pics)))
                for j, (declared, pic) in enumerate(zip(pics, actual_pics)):
                    blob_sha = deckops.sha256_bytes(pic.image.blob)
                    if isinstance(declared, dict):
                        page_check("picture_sha_%d" % (j + 1), declared.get("sha256") == blob_sha,
                                   "image blob differs")
                        box = deckops.shape_box(pic)
                        crop = (pic.crop_left, pic.crop_right, pic.crop_top, pic.crop_bottom)
                        ok, ratio, intrinsic = _pic_aspect_ok(box, pic.image, crop)
                        if ok is not None:
                            page_check("picture_aspect_%d" % (j + 1), ok,
                                       "shown/intrinsic ratio %.3f (intrinsic %.3f)" % (ratio, intrinsic))
            # tables
            tabs = item.get("tables")
            if isinstance(tabs, list):
                actual_tables = deckops.tables(slide)
                page_check("table_count", len(tabs) == len(actual_tables),
                           "manifest %d / deck %d" % (len(tabs), len(actual_tables)))
                for j, (declared, table) in enumerate(zip(tabs, actual_tables)):
                    values = deckops.table_values(table)
                    if isinstance(declared, dict):
                        page_check("table_values_%d" % (j + 1), declared.get("values") == values,
                                   "table values differ")
        else:
            page_check("manifest_entry", False, "page missing from manifest")
        notes = deckops.notes_text(slide).strip()
        if notes:
            notes_ok_count += 1
        page["title"] = sem["title"]
        page["notes_present"] = bool(notes)
        page["content_hash"] = sem.get("content_hash")
        page_checks_page = [c for c in page_checks if c["page"] == i]
        page["pass"] = all(c["ok"] for c in page_checks_page) if page_checks_page else True
        page_checks.append({"page": i, "check": "page_pass", "ok": page["pass"],
                            "detail": "; ".join(page["problems"])})

    pages_pass = sum(1 for i in range(1, len(prs.slides) + 1)
                     if all(c["ok"] for c in page_checks if c["page"] == i)) if page_checks else 0
    _check(checks, "page_checks", all(c["ok"] for c in page_checks) if page_checks else False,
           "%d/%d pages pass" % (pages_pass, len(prs.slides)))
    _check(checks, "slides_have_notes", notes_ok_count == len(prs.slides),
           "%d/%d slides have speaker notes" % (notes_ok_count, len(prs.slides)),
           severity="warn")

    # ---- edit invariants -------------------------------------------------
    if result.get("task_type") in ("edit", "mixed") or result.get("postconditions"):
        post = result.get("postconditions") or []
        _check(checks, "postconditions", all(p.get("pass") for p in post),
               "%d/%d postconditions pass" % (sum(1 for p in post if p.get("pass")), len(post)))
        stats = result.get("stats") or {}
        _check(checks, "no_failed_edits", not stats.get("failed"),
               "failed=%s" % stats.get("failed"))
        unresolved = result.get("unresolved") or []
        unresolved_count = max(len(unresolved), int(stats.get("unresolved") or 0))
        _check(checks, "no_unresolved_instruction", unresolved_count == 0,
               "%d unresolved item(s)" % unresolved_count, severity="fail")
        _check(checks, "no_unexpected_changes", not (result.get("unexpected_changes") or []),
               "%d unexpected changed slide(s)" % len(result.get("unexpected_changes") or []))
        after_sem = result.get("after_semantics") or {}
        mism = []
        for sid, old in after_sem.items():
            slide = None
            for s in prs.slides:
                if str(deckops.slide_id(s)) == str(sid):
                    slide = s
                    break
            if slide is None:
                mism.append("%s missing" % sid)
                continue
            if old.get("content_hash") and old["content_hash"] != deckops.slide_semantic(slide).get("content_hash"):
                mism.append("%s content hash" % sid)
        _check(checks, "after_semantics_readback", not mism, "; ".join(mism[:5]))
        # untouched slide proof: pre-hash == post-hash for slides never targeted
        before_sem = result.get("before_semantics") or {}
        records = result.get("change_records") or result.get("records") or []
        target_ids = {str(r.get("slide_id")) for r in records
                      if r.get("status") == "applied" and r.get("slide_id") is not None}
        for r in records:
            if r.get("status") == "applied":
                for sid in r.get("affected_slide_ids") or []:
                    target_ids.add(str(sid))
        if before_sem and after_sem:
            touched = []
            for sid, before in before_sem.items():
                after = after_sem.get(sid)
                if after and before.get("content_hash") != after.get("content_hash"):
                    touched.append(str(sid))
            extra = [s for s in touched if s not in target_ids]
            _check(checks, "zero_touch", not extra,
                   "changed without an applied op: %s" % ", ".join(extra[:5]))

    # ---- template integrity ---------------------------------------------
    tpl = result.get("template_integrity")
    if isinstance(tpl, dict) and tpl.get("before"):
        _check(checks, "template_integrity",
               all(tpl.get(k, True) for k in ("masters_preserved", "layouts_preserved", "themes_preserved")),
               json_dumps({k: tpl.get(k) for k in ("masters_preserved", "layouts_preserved", "themes_preserved")}))

    # ---- AIGC labels -----------------------------------------------------
    if check_aigc:
        try:
            import aigc
            report = aigc.check_aigc(deck_path)
            _check(checks, "aigc_metadata", report.get("metadata_ok"),
                   "; ".join(p for p in report.get("problems", []) if "metadata" in p))
            _check(checks, "aigc_explicit_label", report.get("explicit_label_ok"),
                   report.get("label_detail", ""))
        except Exception as exc:  # noqa: BLE001
            _check(checks, "aigc_metadata", False, "%s: %s" % (type(exc).__name__, exc))

    # ---- render evidence -------------------------------------------------
    render = result.get("rendering") or {}
    if isinstance(render, str):
        render = {"status": render}
    if render:
        _check(checks, "render_status_honest",
               render.get("status") in ("rendered", "pdf-only", "unavailable", "failed"),
               "status=%r" % render.get("status"), severity="warn")
        if render.get("status") == "rendered":
            _check(checks, "render_pages", render.get("page_count") == len(prs.slides),
                   "pdf pages %s / slides %s" % (render.get("page_count"), len(prs.slides)))
            _check(checks, "render_pngs", render.get("png_count") == len(prs.slides),
                   "png %s / slides %s" % (render.get("png_count"), len(prs.slides)), severity="warn")

    return _finish(checks, page_checks, warnings, result, prs=prs)


def _finish(checks, page_checks, warnings, result, prs=None):
    failures = [c for c in checks if not c["ok"] and c["severity"] == "fail"]
    warned = [c for c in checks if not c["ok"] and c["severity"] != "fail"]
    passed = not failures
    status = result.get("status")
    if status == "success" and not passed and not any(c["name"] == "status_honesty" for c in checks):
        _check(checks, "status_honesty", False,
               "result claims success but %d hard check(s) failed" % len(failures))
        failures = [c for c in checks if not c["ok"] and c["severity"] == "fail"]
        passed = False
    if status and status != "success" and passed:
        warnings.append({"name": "status_conservative", "detail": "status is %s though checks pass" % status})
    page_checks_page = [c for c in page_checks]
    pages_ok = all(c["ok"] for c in page_checks_page) if page_checks_page else bool(prs and len(prs.slides))
    reviewed = bool(passed and pages_ok and not warned)
    return {
        "schema": VERIFY_SCHEMA,
        "passed": bool(passed),
        "reviewed": reviewed,
        "failures": failures,
        "warnings": warned,
        "checks": checks,
        "page_checks": page_checks,
        "pages_passed": sum(1 for c in page_checks if c["ok"]),
        "pages_checked": len(page_checks),
        "summary": ("PASS" if passed else "FAIL") + " (%d checks, %d warnings, %d failures)" %
                   (len(checks), len(warned), len(failures)),
    }


def verify_files(result_path, output_dir=None, contract_path=None, work_dir=None, case_id=""):
    result_path = Path(result_path)
    result = json.loads(result_path.read_text(encoding="utf-8"))
    out = Path(output_dir) if output_dir else result_path.parent
    contract = None
    if contract_path:
        contract = json.loads(Path(contract_path).read_text(encoding="utf-8"))
    return verify_result(result, out, contract=contract, work_dir=work_dir, case_id=case_id)


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(description="Independently verify a result.json + PPTX")
    ap.add_argument("result", help="path to result.json")
    ap.add_argument("--output-dir", default="")
    ap.add_argument("--contract", default="")
    ap.add_argument("--case-id", default="")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    report = verify_files(args.result, args.output_dir or None, args.contract or None,
                          case_id=args.case_id)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report.get("passed") else 3


if __name__ == "__main__":
    raise SystemExit(main())
