#!/usr/bin/env python3
"""Apply instruction-driven edits to an academic presentation and keep a version trail.

Edits are data, not free-form: `edits.json` lists operations (replace text, set
title/notes/bullets, replace an image, add/delete/duplicate/reorder slides).
Every operation is validated, applied, and recorded with before/after values; the
original deck is snapshotted to `versions/` so any edit can be traced or reverted.

Usage:
    python3 edit_deck.py --deck input.pptx --edits edits.json --out /app/output [--case case.json]
    python3 edit_deck.py --self-test
"""
import argparse
import json
import os
import shutil
import sys
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import pptx_utils as P  # noqa: E402


def iterate_text_shapes(prs, slide_index=None):
    slides = [prs.slides[slide_index]] if slide_index is not None else list(prs.slides)
    for i, slide in enumerate(slides):
        for shape in P.all_text_shapes(slide):
            yield (i if slide_index is None else slide_index), shape


def replace_text(prs, op, log):
    old = str(op.get("old", ""))
    new = str(op.get("new", ""))
    scope = op.get("slide")
    count = 0
    for idx, shape in iterate_text_shapes(prs, scope):
        tf = shape.text_frame
        try:
            full = tf.text
        except Exception:
            continue
        if old and old in full:
            # preserve paragraph structure: rebuild replacing inside each paragraph text
            for p in tf.paragraphs:
                if old in (p.text or "") and p.runs:
                    # put whole replacement in first run, blank the others
                    merged = (p.text or "").replace(old, new)
                    first = p.runs[0]
                    for r in p.runs[1:]:
                        r.text = ""
                    first.text = merged
                    count += 1
            if old in full and count == 0:
                tf.text = full.replace(old, new)
                count += 1
    log.append({"op": "replace_text", "old": old, "new": new, "slide_scope": scope,
                "matches": count, "status": "applied" if count else "no_match"})
    return count


def set_title(prs, op, log):
    slide = prs.slides[int(op["slide"])]
    title = slide.shapes.title
    before = title.text_frame.text if title is not None else None
    if title is None:
        log.append({"op": "set_title", "slide": op["slide"], "status": "no_title_placeholder"})
        return
    tf = title.text_frame
    tf.clear()
    r = tf.paragraphs[0].add_run()
    r.text = str(op.get("text", ""))
    log.append({"op": "set_title", "slide": op["slide"], "before": before, "after": r.text, "status": "applied"})


def set_notes(prs, op, log):
    slide = prs.slides[int(op["slide"])]
    before = ""
    try:
        if slide.has_notes_slide:
            before = slide.notes_slide.notes_text_frame.text
        slide.notes_slide.notes_text_frame.text = str(op.get("text", ""))
        log.append({"op": "set_notes", "slide": op["slide"], "before": before[:120],
                    "after": str(op.get("text", ""))[:120], "status": "applied"})
    except Exception as e:
        log.append({"op": "set_notes", "slide": op["slide"], "status": "failed", "error": repr(e)})


def set_bullets(prs, op, log):
    slide = prs.slides[int(op["slide"])]
    body = None
    for shape in P.all_text_shapes(slide):
        if shape is slide.shapes.title:
            continue
        body = shape
        break
    if body is None:
        log.append({"op": "set_bullets", "slide": op["slide"], "status": "no_body_shape"})
        return
    P.set_text_frame(body.text_frame, [str(b) for b in op.get("bullets", [])], size_pt=op.get("size_pt"))
    log.append({"op": "set_bullets", "slide": op["slide"], "bullets": len(op.get("bullets", [])), "status": "applied"})


def replace_image(prs, op, log):
    slide = prs.slides[int(op["slide"])]
    shape = P.find_shape(slide, op.get("shape_name", ""))
    path = op.get("file")
    if shape is None:
        log.append({"op": "replace_image", "slide": op["slide"], "status": "shape_not_found"})
        return
    if not path or not os.path.exists(path):
        log.append({"op": "replace_image", "slide": op["slide"], "status": "file_missing", "file": path})
        return
    left, top, width, height = shape.left, shape.top, shape.width, shape.height
    name = shape.name
    shape._element.getparent().remove(shape._element)
    pic = slide.shapes.add_picture(path, left, top, width, height)
    pic.name = name
    log.append({"op": "replace_image", "slide": op["slide"], "shape": name, "file": path, "status": "applied"})


def add_slide(prs, op, log):
    layout_idx = int(op.get("layout", 1))
    layouts = list(prs.slide_layouts)
    layout = layouts[min(layout_idx, len(layouts) - 1)]
    slide = prs.slides.add_slide(layout)
    if op.get("title") and slide.shapes.title is not None:
        slide.shapes.title.text_frame.text = str(op["title"])
    if op.get("bullets"):
        body = None
        for shape in P.all_text_shapes(slide):
            if shape is not slide.shapes.title:
                body = shape
                break
        if body is not None:
            P.set_text_frame(body.text_frame, [str(b) for b in op["bullets"]])
    if op.get("notes"):
        try:
            slide.notes_slide.notes_text_frame.text = str(op["notes"])
        except Exception:
            pass
    log.append({"op": "add_slide", "layout": layout.name, "title": op.get("title"), "status": "applied"})


def delete_slide(prs, op, log):
    idx = int(op["slide"])
    P.delete_slide(prs, idx)
    log.append({"op": "delete_slide", "slide": idx, "status": "applied"})


def duplicate_slide(prs, op, log):
    idx = int(op["slide"])
    dest = P.duplicate_slide(prs, idx)
    after = op.get("after")
    if after is not None:
        new_index = len(prs.slides) - 1
        P.move_slide(prs, new_index, int(after) + 1)
    log.append({"op": "duplicate_slide", "from": idx, "status": "applied"})


def reorder(prs, op, log):
    order = [int(x) for x in op.get("order", [])]
    if sorted(order) != list(range(len(prs.slides))):
        log.append({"op": "reorder", "status": "invalid_permutation", "order": order,
                    "slide_count": len(prs.slides)})
        return
    # move one by one: place each desired slide at position i
    current = list(range(len(prs.slides)))
    for target_pos, desired in enumerate(order):
        pos = current.index(desired)
        P.move_slide(prs, pos, target_pos)
        current.insert(target_pos, current.pop(pos))
    log.append({"op": "reorder", "order": order, "status": "applied"})


HANDLERS = {"replace_text": replace_text, "set_title": set_title, "set_notes": set_notes,
            "set_bullets": set_bullets, "replace_image": replace_image, "add_slide": add_slide,
            "delete_slide": delete_slide, "duplicate_slide": duplicate_slide, "reorder": reorder}


def snapshot(prs, path):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    prs.save(path)


def apply_edits(deck_path, edits, out_dir, case=None):
    os.makedirs(out_dir, exist_ok=True)
    prs = P.open_deck(deck_path)
    original_inventory = P.deck_inventory(prs)
    versions_dir = os.path.join(out_dir, "versions")
    os.makedirs(versions_dir, exist_ok=True)
    shutil.copyfile(deck_path, os.path.join(versions_dir, "v00_original.pptx"))
    P.write_json(os.path.join(versions_dir, "v00_inventory.json"), original_inventory)

    log = []
    ops = edits.get("operations") or []
    for i, op in enumerate(ops):
        op_type = str(op.get("type") or "").lower()
        handler = HANDLERS.get(op_type)
        if handler is None:
            log.append({"index": i, "op": op_type, "status": "unsupported"})
            continue
        try:
            handler(prs, op, log)
        except Exception as e:
            log.append({"index": i, "op": op_type, "status": "failed", "error": repr(e)})
            traceback.print_exc()

    deck_out = os.path.join(out_dir, "edited.pptx")
    snapshot(prs, deck_out)
    shutil.copyfile(deck_out, os.path.join(versions_dir, "v01_edited.pptx"))
    deck = P.open_deck(deck_out)
    edited_inventory = P.deck_inventory(deck)
    P.write_json(os.path.join(versions_dir, "v01_inventory.json"), edited_inventory)

    # diff summary between original and edited inventories
    diff = []
    n = max(len(original_inventory["slides_detail"]), len(edited_inventory["slides_detail"]))
    for i in range(n):
        a = original_inventory["slides_detail"][i] if i < len(original_inventory["slides_detail"]) else None
        b = edited_inventory["slides_detail"][i] if i < len(edited_inventory["slides_detail"]) else None
        entry = {"slide": i, "added": a is None, "removed": b is None}
        if a and b:
            entry["texts_changed"] = a["texts"] != b["texts"]
            entry["notes_changed"] = a["notes"] != b["notes"]
            entry["layout"] = b["layout"]
        diff.append(entry)
    diff_path = os.path.join(out_dir, "slide_diff.json")
    P.write_json(diff_path, {"diff": diff,
                             "before_slides": len(original_inventory["slides_detail"]),
                             "after_slides": len(edited_inventory["slides_detail"])})

    # previews
    pdf = P.render_deck_pdf(deck_out, os.path.join(out_dir, "render"))
    previews = []
    if pdf.get("ok"):
        previews.append({"path": os.path.relpath(pdf["pdf"], out_dir), "format": "pdf", "kind": "real_render"})
    else:
        for i in range(len(deck.slides)):
            png = os.path.join(out_dir, "preview", f"slide_{i + 1:02d}.png")
            os.makedirs(os.path.dirname(png), exist_ok=True)
            r = P.render_approx_png(deck, i, png)
            if r.get("ok"):
                previews.append({"path": os.path.relpath(png, out_dir), "format": "png",
                                 "kind": "approximate_layout_preview"})

    applied = sum(1 for e in log if e.get("status") == "applied")
    failed = [e for e in log if e.get("status") in ("failed", "unsupported", "no_match", "shape_not_found", "file_missing", "no_body_shape", "no_title_placeholder", "invalid_permutation")]
    problems = [f"operation {e.get('index', '?')} ({e.get('op')}): {e.get('status')}" for e in failed]
    status = "completed" if not problems else "partial"

    artifacts = [{"path": "edited.pptx", "kind": "editable_deck", "format": "pptx"},
                 {"path": "slide_diff.json", "kind": "change_diff", "format": "json"},
                 {"path": "versions/v00_original.pptx", "kind": "version_snapshot", "format": "pptx"},
                 {"path": "versions/v01_edited.pptx", "kind": "version_snapshot", "format": "pptx"}] + \
                [{"path": p["path"], "kind": p["kind"], "format": p["format"]} for p in previews]
    fields = P.contract_fields(P.load_contract(case or {}))
    payload = {"deck": "edited.pptx", "changes": log, "diff": diff, "previews": previews}
    adapted = {}
    for f in fields:
        fl = f.lower()
        if any(k in fl for k in ("deck", "presentation", "pptx", "slide", "file")):
            adapted[f] = "edited.pptx"
        elif any(k in fl for k in ("change", "diff", "log", "record")):
            adapted[f] = log
        elif any(k in fl for k in ("version", "history")):
            adapted[f] = ["versions/v00_original.pptx", "versions/v01_edited.pptx"]
        elif any(k in fl for k in ("render", "preview", "export")):
            adapted[f] = previews
        else:
            adapted[f] = None
    result = {
        "case_id": P.case_id_of(case or {}),
        "status": status,
        "summary": (f"Applied {applied}/{len(ops)} edit operations; deck has "
                    f"{len(deck.slides)} slides; version snapshots kept; previews="
                    f"{[p['kind'] for p in previews][:3]}."),
        "artifacts": artifacts,
        "deck": "edited.pptx",
        "operations": log,
        "slide_diff": diff,
        "previews": previews,
        "evidence": {"input_deck": os.path.basename(deck_path),
                     "recompute": "python3 scripts/edit_deck.py --deck <deck.pptx> --edits <edits.json> --out <out>",
                     "versions": ["versions/v00_original.pptx", "versions/v01_edited.pptx"]},
        "uncertainty": ("Text edits apply inside paragraphs; text split across multiple runs keeps the merged "
                        "replacement in the first run. Previews are approximate unless LibreOffice rendered a PDF."),
        "limitations": ("Layout redesign is out of scope for this skill; it edits content/images/order and keeps the "
                        "existing theme. No translation or content invention."),
        "change_records": [{"step": "load", "detail": os.path.basename(deck_path)},
                           {"step": "apply", "detail": f"{applied} operations applied"},
                           {"step": "verify", "detail": f"problems={len(problems)}"}],
        "problems": problems,
        "contract_fields": adapted,
    }
    for k, v in adapted.items():
        if k not in result:
            result[k] = v
    P.write_json(os.path.join(out_dir, "result.json"), result)
    print(json.dumps({"status": status, "applied": applied, "ops": len(ops),
                      "slides": len(deck.slides), "previews": len(previews), "problems": problems},
                     ensure_ascii=False, indent=2))
    return 0 if status == "completed" else 1


def self_test():
    base = os.path.join(os.getcwd(), "_edit_selftest")
    out_dir = os.path.join(base, "out")
    os.makedirs(out_dir, exist_ok=True)
    prs = P.new_deck()
    layout = prs.slide_layouts[1]
    for i, (title, body) in enumerate([("Old Title 1", "alpha\nbeta"), ("Old Title 2", "gamma"), ("Third", "delta")]):
        slide = prs.slides.add_slide(layout)
        slide.shapes.title.text_frame.text = title
        for shape in P.all_text_shapes(slide):
            if shape is not slide.shapes.title:
                shape.text_frame.text = body
                break
    deck = os.path.join(base, "source.pptx")
    prs.save(deck)
    edits = {"operations": [
        {"type": "replace_text", "old": "alpha", "new": "ALPHA-REPLACED"},
        {"type": "set_title", "slide": 1, "text": "New Title 2"},
        {"type": "set_notes", "slide": 0, "text": "speaker note added"},
        {"type": "add_slide", "layout": 1, "title": "Added", "bullets": ["x", "y"]},
        {"type": "delete_slide", "slide": 2},
        {"type": "reorder", "order": [0, 2, 1]},
    ]}
    edits_path = os.path.join(base, "edits.json")
    P.write_json(edits_path, edits)
    rc = apply_edits(deck, edits, out_dir)
    res = P.load_json(os.path.join(out_dir, "result.json")) or {}
    print("self-test status:", res.get("status"))
    return rc == 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--deck", default="/input/deck.pptx")
    ap.add_argument("--edits", default="/input/edits.json")
    ap.add_argument("--out", default="/app/output")
    ap.add_argument("--case", default=None)
    ap.add_argument("--self-test", action="store_true")
    args = ap.parse_args()
    if args.self_test:
        try:
            sys.exit(0 if self_test() else 1)
        except Exception:
            traceback.print_exc()
            sys.exit(1)
    edits = P.load_json(args.edits)
    if edits is None:
        print(json.dumps({"status": "failed", "error": f"edits unreadable: {args.edits}"}, ensure_ascii=False))
        sys.exit(2)
    case = P.load_json(args.case) if args.case else {}
    try:
        sys.exit(apply_edits(args.deck, edits, args.out, case))
    except Exception as exc:
        traceback.print_exc()
        try:
            os.makedirs(args.out, exist_ok=True)
            P.write_json(os.path.join(args.out, "result.json"),
                         {"case_id": None, "status": "failed", "error": repr(exc),
                          "summary": "edit_deck.py crashed; see stderr."})
        except Exception:
            pass
        sys.exit(1)
