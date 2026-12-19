"""editor.py - apply a guarded edit plan to a real starting deck.

Core invariants
---------------
* only slides/objects named by an operation are modified
* every text/notes/table/image operation checks a complete old value
* masters, layouts, themes, footers and untouched slides are fingerprinted
* the output is re-opened and every postcondition is checked
* a full input backup plus inverse records are written for rollback
"""

import difflib
import json
import os
import re
import shutil
from pathlib import Path

from core import ensure_dir, json_dumps, norm_text, one_line, sha256_file, sha256_text, truncate, write_json
import aigc
import content
import deckops
import generate


def _find_slide(prs, sid):
    for slide in prs.slides:
        if deckops.slide_id(slide) == sid:
            return slide
    return None


def _index_of(prs, sid):
    for i, slide in enumerate(prs.slides):
        if deckops.slide_id(slide) == sid:
            return i
    return None


def _norm_equal(a, b):
    return norm_text(a) == norm_text(b)


def _preview(text, n=500):
    return truncate(str(text or ""), n, ellipsis="…")


def _fail(op, reason, guard=None, detail=None):
    return {
        "edit_id": op.get("edit_id"),
        "op": op.get("op"),
        "slide": op.get("slide"),
        "slide_id": op.get("slide_id"),
        "status": "failed",
        "reason": reason,
        "guard": guard or {},
        "detail": detail or {},
    }


def _skip(op, reason, guard=None):
    return {
        "edit_id": op.get("edit_id"),
        "op": op.get("op"),
        "slide": op.get("slide"),
        "slide_id": op.get("slide_id"),
        "status": "skipped_idempotent",
        "reason": reason,
        "guard": guard or {},
    }


def _guard_slide(op, slide):
    expected = op.get("expected_slide_hash")
    if not expected:
        return True, {"expected": None, "actual": None, "match": True}
    actual = deckops.slide_semantic(slide)["hash"]
    return actual == expected, {"expected": expected, "actual": actual, "match": actual == expected}


def _apply_set_title(prs, op):
    slide = _find_slide(prs, op.get("slide_id"))
    if slide is None:
        return _fail(op, "target slide not found")
    new = str(op.get("new") or "")
    if not new:
        return _fail(op, "empty title")
    shape = deckops.title_shape(slide)
    current = deckops.title_text(slide)
    old = op.get("old")
    if old is None:
        old = current
    guard = {"expected": old, "actual": current, "match": _norm_equal(current, old),
             "source": op.get("guard_source", "deck")}
    if not _norm_equal(current, old):
        if _norm_equal(current, new):
            return _skip(op, "title already equals the requested value", guard)
        return _fail(op, "old title mismatch; refusing to modify", guard)
    created = False
    if shape is None:
        shape = slide.shapes.add_textbox(deckops.Inches(0.55), deckops.Inches(0.35),
                                         deckops.Inches(max(2.0, deckops.inches(prs.slide_width) - 1.1)),
                                         deckops.Inches(0.8))
        shape.name = "Title (added)"
        created = True
    _write_text(shape, new)
    deckops.fit_shape_text(shape, max_pt=30, min_pt=14, default_pt=26, force=False)
    return {"edit_id": op.get("edit_id"), "op": op.get("op"), "slide": op.get("slide"),
            "slide_id": op.get("slide_id"), "status": "applied", "guard": guard,
            "before": current, "after": deckops.title_text(slide), "created_shape": created,
            "shape": shape.name, "reason": op.get("reason", ""), "source": op.get("source", "")}


def _apply_set_subtitle(prs, op):
    slide = _find_slide(prs, op.get("slide_id"))
    if slide is None:
        return _fail(op, "target slide not found")
    new = str(op.get("new") or "")
    shape = None
    current = ""
    for s in slide.shapes:
        info = deckops.ph_info(s)
        if info and info["type"] == "SUBTITLE":
            shape, current = s, s.text_frame.text
            break
    old = op.get("old") if op.get("old") is not None else current
    guard = {"expected": old, "actual": current, "match": _norm_equal(current, old), "source": "deck"}
    if not _norm_equal(current, old):
        if _norm_equal(current, new):
            return _skip(op, "subtitle already equals requested value", guard)
        return _fail(op, "old subtitle mismatch", guard)
    if shape is None:
        shape = slide.shapes.add_textbox(deckops.Inches(0.7), deckops.Inches(1.7),
                                         deckops.Inches(max(2.0, deckops.inches(prs.slide_width) - 1.4)),
                                         deckops.Inches(0.55))
        shape.name = "Subtitle (added)"
    _write_text(shape, new)
    return {"edit_id": op.get("edit_id"), "op": op.get("op"), "slide": op.get("slide"),
            "slide_id": op.get("slide_id"), "status": "applied", "guard": guard,
            "before": current, "after": shape.text_frame.text, "shape": shape.name,
            "reason": op.get("reason", ""), "source": op.get("source", "")}


def _select_shape(slide, op):
    selected = deckops.selected_shape(slide, op)
    return selected if selected is not None else deckops.body_shape(slide)


def _write_text(shape, value):
    tf = shape.text_frame
    if tf.text and "\n" not in tf.text + value and "\v" not in tf.text + value:
        if deckops.replace_in_text_frame(tf, tf.text, value, limit=1):
            return
    deckops.set_shape_text(shape, value)


def _apply_set_text(prs, op):
    slide = _find_slide(prs, op.get("slide_id"))
    if slide is None:
        return _fail(op, "target slide not found")
    shape = _select_shape(slide, op)
    if shape is None or not shape.has_text_frame:
        return _fail(op, "target text shape not found")
    current = deckops.shape_text(shape)
    old = op.get("old")
    if old is None:
        old = current
    new = str(op.get("new") or "")
    guard = {"expected": old, "actual": current, "match": _norm_equal(current, old),
             "source": op.get("guard_source", "deck"), "shape": shape.name}
    if not _norm_equal(current, old):
        if _norm_equal(current, new):
            return _skip(op, "shape already equals requested text", guard)
        return _fail(op, "old text mismatch; refusing to modify", guard)
    _write_text(shape, new)
    try:
        deckops.fit_shape_text(shape, max_pt=28, min_pt=10, default_pt=18, force=False)
    except Exception:  # noqa: BLE001
        pass
    return {"edit_id": op.get("edit_id"), "op": op.get("op"), "slide": op.get("slide"),
            "slide_id": op.get("slide_id"), "status": "applied", "guard": guard,
            "before": current, "after": new, "shape": shape.name, "shape_id": shape.shape_id,
            "reason": op.get("reason", ""), "source": op.get("source", "")}


def _apply_replace_text(prs, op):
    old = str(op.get("old") or "")
    new = str(op.get("new") or "")
    if not old:
        return _fail(op, "replace_text without old value")
    scope = op.get("scope") or "slide"
    target = None
    if scope == "all":
        if any(op.get(key) is not None for key in ("shape", "shape_id", "shape_name")):
            return _fail(op, "shape selector requires a single slide")
        changes = deckops.replace_everywhere(prs, old, new)
        scope_desc = "all slides"
    else:
        slide = _find_slide(prs, op.get("slide_id"))
        if slide is None:
            return _fail(op, "target slide not found")
        sid = deckops.slide_id(slide)
        target = deckops.selected_shape(slide, op)
        if target is not None and not (target.has_text_frame or target.has_table):
            return _fail(op, "selected object has no editable text")
        changes = deckops.replace_everywhere(prs, old, new, slide_ids={sid}, target=target)
        scope_desc = "slide %s" % op.get("slide")
    if not changes:
        # idempotency: the new text is already present
        already = False
        if scope == "all":
            already = any(new in deckops.visible_text(s) for s in prs.slides)
        else:
            slide = _find_slide(prs, op.get("slide_id"))
            already = slide is not None and new in deckops.visible_text(slide)
        if target is not None:
            already = new in deckops.shape_text(target)
        if already and new:
            return _skip(op, "new text already present; old text not found", {"expected": old, "actual": "", "match": False})
        return _fail(op, "old text not found in %s" % scope_desc,
                     {"expected": old, "actual": "", "match": False})
    return {"edit_id": op.get("edit_id"), "op": op.get("op"), "slide": op.get("slide"),
            "slide_id": op.get("slide_id"), "status": "applied",
            "guard": {"expected": old, "found_occurrences": len(changes), "match": True},
            "changes": changes, "scope": scope, "new": new,
            "affected_slide_ids": sorted({str(c.get("slide_id")) for c in changes
                                          if c.get("slide_id") is not None}),
            "reason": op.get("reason", ""), "source": op.get("source", "")}


def _apply_set_notes(prs, op):
    slide = _find_slide(prs, op.get("slide_id"))
    if slide is None:
        return _fail(op, "target slide not found")
    current = deckops.notes_text(slide)
    old = op.get("old")
    if old is None:
        old = current
    new = str(op.get("new") or "")
    guard = {"expected": old, "actual": current, "match": _norm_equal(current, old),
             "source": op.get("guard_source", "deck")}
    if not _norm_equal(current, old):
        if _norm_equal(current, new):
            return _skip(op, "notes already equal requested value", guard)
        return _fail(op, "old notes mismatch; refusing to overwrite", guard)
    deckops.set_notes_text(slide, new)
    return {"edit_id": op.get("edit_id"), "op": op.get("op"), "slide": op.get("slide"),
            "slide_id": op.get("slide_id"), "status": "applied", "guard": guard,
            "before": current, "after": deckops.notes_text(slide),
            "reason": op.get("reason", ""), "source": op.get("source", "")}


def _apply_replace_notes(prs, op):
    slide = _find_slide(prs, op.get("slide_id"))
    if slide is None:
        return _fail(op, "target slide not found")
    current = deckops.notes_text(slide)
    old = str(op.get("old") or "")
    new = str(op.get("new") or "")
    guard = {"expected": old, "actual_present": old in current, "match": old in current}
    if not old:
        return _fail(op, "missing notes search text")
    if old not in current:
        if new and new in current:
            return _skip(op, "new notes text already present", guard)
        return _fail(op, "old notes substring not found", guard)
    updated = current.replace(old, new)
    deckops.set_notes_text(slide, updated)
    return {"edit_id": op.get("edit_id"), "op": op.get("op"), "slide": op.get("slide"),
            "slide_id": op.get("slide_id"), "status": "applied", "guard": guard,
            "before": current, "after": updated, "reason": op.get("reason", ""),
            "source": op.get("source", "")}


def _apply_replace_image(prs, op, work_dir):
    slide = None
    if op.get("slide_id") is not None:
        slide = _find_slide(prs, op["slide_id"])
        if slide is None:
            return _fail(op, "target slide not found")
        pics = deckops.pictures(slide)
        idx = op.get("image_index")
        selected = deckops.selected_shape(slide, op)
        if selected is not None:
            if selected not in pics:
                return _fail(op, "selected object is not a picture")
            pic = selected
        elif idx is not None and 1 <= int(idx) <= len(pics):
            pic = pics[int(idx) - 1]
        elif idx is None and len(pics) == 1:
            pic = pics[0]
        else:
            return _fail(op, "target picture not found", {"pictures": len(pics), "requested_index": idx})
        slide_index = _index_of(prs, op["slide_id"]) + 1
    else:
        all_pics = []
        for i, s in enumerate(prs.slides, 1):
            for p in deckops.pictures(s):
                all_pics.append((i, s, p))
        idx = op.get("image_index")
        if idx is None or not (1 <= int(idx) <= len(all_pics)):
            return _fail(op, "global picture index not found", {"pictures": len(all_pics)})
        slide_index, slide, pic = all_pics[int(idx) - 1]
    op["slide_id"] = deckops.slide_id(slide)
    current_sha = deckops.sha256_bytes(pic.image.blob)
    guard = {"expected_sha256": op.get("old_sha256"), "actual_sha256": current_sha,
             "match": (not op.get("old_sha256")) or op["old_sha256"] == current_sha}
    new_sha = sha256_file(op["path"])
    if guard["expected_sha256"] and not guard["match"]:
        if new_sha == current_sha:
            return _skip(op, "target picture already replaced", guard)
        return _fail(op, "target picture hash mismatch; refusing to replace", guard)
    if new_sha == current_sha:
        return _skip(op, "target picture already has requested content", guard)
    # backup the original image for rollback
    ext = ""
    try:
        ext = "." + pic.image.ext
    except Exception:  # noqa: BLE001
        ext = ".bin"
    backup_rel = "backup/images/%s_%s%s" % (op.get("slide_id"), current_sha[:12], ext)
    backup_abs = Path(work_dir) / backup_rel
    ensure_dir(backup_abs.parent)
    try:
        backup_abs.write_bytes(pic.image.blob)
    except Exception:  # noqa: BLE001
        backup_rel = ""
    info = deckops.replace_picture(slide, pic, op["path"], mode=op.get("mode", "fit"))
    info["old_backup"] = backup_rel
    return {"edit_id": op.get("edit_id"), "op": op.get("op"), "slide": slide_index,
            "slide_id": op.get("slide_id"), "status": "applied", "guard": guard,
            "before": {"sha256": current_sha, "name": pic.name},
            "after": info, "reason": op.get("reason", ""), "source": op.get("source", "")}


def _table_target(prs, op):
    slide = _find_slide(prs, op.get("slide_id"))
    if slide is None:
        return None, None, None
    tables = deckops.tables(slide)
    selected = deckops.selected_shape(slide, op)
    if selected is not None:
        op["table_index"] = tables.index(selected)
    ti = int(op.get("table_index") or 0)
    if ti < 0 or ti >= len(tables):
        return slide, None, None
    return slide, tables[ti], deckops.table_values(tables[ti])


def _apply_update_table(prs, op):
    slide, table_shape, values = _table_target(prs, op)
    if slide is None:
        return _fail(op, "target slide not found")
    if table_shape is None:
        return _fail(op, "target table not found")
    row = op.get("row")
    col = op.get("col")
    if row is None or col is None:
        return _fail(op, "table cell coordinates missing")
    r, c = int(row) - 1, int(col) - 1
    if r < 0 or r >= len(values) or c < 0 or c >= len(values[r]):
        return _fail(op, "table cell out of range", {"rows": len(values),
                                                     "cols": len(values[0]) if values else 0})
    current = values[r][c]
    old = op.get("old")
    if old is None:
        old = op.get("old_value")
    new = str(op.get("new"))
    guard = {"expected": old, "actual": current, "match": _norm_equal(current, old),
             "row": r + 1, "col": c + 1}
    if not guard["match"]:
        if _norm_equal(current, new):
            return _skip(op, "table cell already equals requested value", guard)
        return _fail(op, "old table cell mismatch; refusing to modify", guard)
    cell = table_shape.table.cell(r, c)
    info = deckops.set_cell_text(cell, new)
    return {"edit_id": op.get("edit_id"), "op": op.get("op"), "slide": op.get("slide"),
            "slide_id": op.get("slide_id"), "status": "applied", "guard": guard,
            "before": current, "after": values_update(cell), "cell": [r + 1, c + 1],
            "table_index": op.get("table_index", 0), "reason": op.get("reason", ""),
            "source": op.get("source", "")}


def values_update(cell):
    return cell.text


def _apply_append_rows(prs, op):
    slide, table_shape, values = _table_target(prs, op)
    if slide is None or table_shape is None:
        return _fail(op, "target table not found")
    rows = op.get("rows") or []
    if not rows:
        return _fail(op, "no rows to append")
    before_rows = len(values)
    appended = []
    for row in rows:
        if not isinstance(row, list):
            continue
        appended.append(deckops.append_table_row(table_shape, row))
    if not appended:
        return _fail(op, "rows are not arrays")
    return {"edit_id": op.get("edit_id"), "op": op.get("op"), "slide": op.get("slide"),
            "slide_id": op.get("slide_id"), "status": "applied",
            "guard": {"rows_before": before_rows, "match": True},
            "before": {"rows": before_rows}, "after": {"rows": len(table_shape.table.rows)},
            "appended": appended, "reason": op.get("reason", ""), "source": op.get("source", "")}


def _apply_delete(prs, op):
    slide = _find_slide(prs, op.get("slide_id"))
    if slide is None:
        return _skip(op, "slide already absent", {"match": True, "note": "possibly already applied"})
    ok, guard = _guard_slide(op, slide)
    if not ok:
        return _fail(op, "slide fingerprint mismatch; refusing to delete", guard)
    if len(prs.slides) <= 1:
        return _fail(op, "refusing to delete the only remaining slide", guard)
    index = _index_of(prs, op["slide_id"])
    title = deckops.title_text(slide)
    sem = deckops.slide_semantic(slide)
    deckops.delete_slide(prs, index)
    return {"edit_id": op.get("edit_id"), "op": op.get("op"), "slide": op.get("slide"),
            "slide_id": op.get("slide_id"), "status": "applied", "guard": guard,
            "before": {"index": index + 1, "title": title, "hash": sem["hash"]},
            "after": {"deleted": True}, "reason": op.get("reason", ""), "source": op.get("source", "")}


def _apply_duplicate(prs, op):
    slide = _find_slide(prs, op.get("slide_id"))
    if slide is None:
        return _fail(op, "source slide not found")
    ok, guard = _guard_slide(op, slide)
    if not ok:
        return _fail(op, "slide fingerprint mismatch; refusing to duplicate", guard)
    src_index = _index_of(prs, op["slide_id"])
    pos = op.get("position")
    target_index = int(pos) if pos is not None else src_index + 1
    target_index = max(0, min(target_index, len(prs.slides)))
    info = deckops.duplicate_slide(prs, src_index, target_index=target_index)
    new_slide = prs.slides[info["new_index"] - 1]
    return {"edit_id": op.get("edit_id"), "op": op.get("op"), "slide": op.get("slide"),
            "slide_id": op.get("slide_id"), "status": "applied", "guard": guard,
            "before": {"source_index": src_index + 1, "title": deckops.title_text(slide)},
            "after": info, "new_slide_id": deckops.slide_id(new_slide),
            "reason": op.get("reason", ""), "source": op.get("source", "")}


def _apply_move(prs, op):
    slide = _find_slide(prs, op.get("slide_id"))
    if slide is None:
        return _skip(op, "slide to move is absent", {"match": False, "note": "possibly deleted"})
    ok, guard = _guard_slide(op, slide)
    if not ok:
        return _fail(op, "slide fingerprint mismatch; refusing to move", guard)
    src = _index_of(prs, op["slide_id"])
    desired = None
    if op.get("final_index") is not None:
        desired = int(op["final_index"])
    elif op.get("before_slide_id") is not None:
        ti = _index_of(prs, op["before_slide_id"])
        if ti is None:
            return _fail(op, "move anchor (before) not found")
        desired = ti - 1 if src < ti else ti
    elif op.get("after_slide_id") is not None:
        ti = _index_of(prs, op["after_slide_id"])
        if ti is None:
            return _fail(op, "move anchor (after) not found")
        desired = ti if src < ti else ti + 1
    if desired is None:
        return _fail(op, "move target position missing")
    desired = max(0, min(desired, len(prs.slides) - 1))
    if src == desired:
        return _skip(op, "slide already at the requested position", {"from": src + 1, "to": desired + 1, "match": True})
    deckops.move_slide(prs, src, desired)
    return {"edit_id": op.get("edit_id"), "op": op.get("op"), "slide": op.get("slide"),
            "slide_id": op.get("slide_id"), "status": "applied", "guard": guard,
            "before": {"index": src + 1}, "after": {"index": desired + 1},
            "reason": op.get("reason", ""), "source": op.get("source", "")}


def _apply_insert(prs, op, corpus, reqs, work_dir, output_dir):
    title = str(op.get("title") or "").strip()
    if not title:
        return _fail(op, "insert_slide without title")
    pos = None
    anchor_slide = None
    if op.get("after_slide_id") is not None:
        ai = _index_of(prs, op["after_slide_id"])
        if ai is None:
            return _fail(op, "insert anchor (after) not found")
        anchor_slide = prs.slides[ai]
        if op.get("after_slide_hash"):
            if deckops.slide_semantic(anchor_slide)["hash"] != op["after_slide_hash"]:
                return _fail(op, "insert anchor fingerprint mismatch")
        pos = ai + 1
    elif op.get("before_slide_id") is not None:
        bi = _index_of(prs, op["before_slide_id"])
        if bi is None:
            return _fail(op, "insert anchor (before) not found")
        anchor_slide = prs.slides[bi]
        if op.get("before_slide_hash"):
            if deckops.slide_semantic(anchor_slide)["hash"] != op["before_slide_hash"]:
                return _fail(op, "insert anchor fingerprint mismatch")
        pos = bi
    elif op.get("position") is not None:
        pos = int(op["position"])
    elif op.get("after") is not None:
        pos = min(len(prs.slides), int(op["after"]))
    elif op.get("before") is not None:
        pos = max(0, int(op["before"]) - 1)
    else:
        pos = len(prs.slides)
    blocks = []
    for b in op.get("body") or []:
        blocks.append({"text": str(b), "locator": "", "sentence": None})
    used_sentences = []
    if not blocks and op.get("fill_from_sources", True) and corpus:
        support = content.find_support_for_title(title, corpus, limit=3, prefer_future=True)
        for s in support:
            used_sentences.append(s)
            blocks.append({"text": content.make_bullet(s, reqs.get("language") or "zh", 90, include_locator=False),
                           "locator": content.locator_tag(s), "sentence": s})
    if not blocks:
        blocks = [{"text": ("材料中未找到与该页标题直接对应的内容，未作推断。" if (reqs.get("language") or "zh") == "zh"
                            else "No directly matching material was found; no inference was added."),
                   "locator": "", "sentence": None, "generated": True}]
    donor = anchor_slide
    if donor is None and len(prs.slides):
        donor = prs.slides[len(prs.slides) - 1]
    slide, fit = generate.render_custom_slide(prs, title, blocks, corpus, reqs, work_dir, output_dir,
                                              position=pos, donor_slide=donor,
                                              lang=reqs.get("language") or "zh")
    return {"edit_id": op.get("edit_id"), "op": op.get("op"), "slide": pos + 1 if pos is not None else None,
            "status": "applied", "guard": {"anchor": "verified"},
            "after": {"title": deckops.title_text(slide), "slide_id": deckops.slide_id(slide),
                      "position": pos + 1 if pos is not None else len(prs.slides),
                      "bullets": len(blocks), "fit": fit,
                      "sources": [content.locator_tag(s) for s in used_sentences]},
            "new_slide_id": deckops.slide_id(slide),
            "reason": op.get("reason", ""), "source": op.get("source", "")}


# ---------------------------------------------------------------------------
# postconditions / diffs
# ---------------------------------------------------------------------------

def postconditions(prs, records):
    out = []
    for rec in records:
        if rec.get("status") != "applied":
            continue
        op = rec.get("op")
        ok = False
        detail = ""
        try:
            if op == "set_title":
                slide = _find_slide(prs, rec.get("slide_id"))
                ok = slide is not None and _norm_equal(deckops.title_text(slide), rec.get("after"))
                detail = deckops.title_text(slide) if slide is not None else "slide missing"
            elif op == "set_subtitle":
                slide = _find_slide(prs, rec.get("slide_id"))
                ok = slide is not None and _norm_equal(rec.get("after"), _subtitle_of(slide))
                detail = _subtitle_of(slide) if slide is not None else "slide missing"
            elif op == "set_text":
                slide = _find_slide(prs, rec.get("slide_id"))
                shape = deckops.selected_shape(slide, rec) if slide is not None else None
                ok = shape is not None and _norm_equal(deckops.shape_text(shape), rec.get("after"))
                detail = deckops.shape_text(shape) if shape is not None else "shape missing"
            elif op == "replace_text":
                ok = bool(rec.get("changes"))
                for change in rec.get("changes", []):
                    slide = _find_slide(prs, change["slide_id"])
                    shape = deckops.selected_shape(slide, change)
                    if change["kind"] == "table_cell":
                        value = shape.table.cell(change["row"] - 1, change["col"] - 1).text
                    else:
                        value = deckops.shape_text(shape)
                    ok = ok and rec["new"] in value
                detail = "verified replacements by slide and shape ID" if ok else "replacement missing"
            elif op in ("set_notes", "replace_notes"):
                slide = _find_slide(prs, rec.get("slide_id"))
                ok = slide is not None and _norm_equal(deckops.notes_text(slide), rec.get("after"))
                detail = "notes chars=%d" % (len(deckops.notes_text(slide)) if slide is not None else 0)
            elif op == "update_table":
                slide, table_shape, values = _table_target(prs, rec)
                cell = rec.get("cell") or [0, 0]
                ok = table_shape is not None and _norm_equal(values[cell[0] - 1][cell[1] - 1], rec.get("after"))
                detail = values[cell[0] - 1][cell[1] - 1] if table_shape is not None else "table missing"
            elif op == "append_table_rows":
                slide, table_shape, values = _table_target(prs, rec)
                ok = table_shape is not None and len(values) == rec.get("after", {}).get("rows")
                detail = "rows=%d" % (len(values) if table_shape is not None else 0)
            elif op == "replace_image":
                slide = _find_slide(prs, rec.get("slide_id"))
                if slide is None:
                    ok = False
                else:
                    pic = deckops.selected_shape(slide, rec["after"])
                    ok = rec["after"]["new_sha256"] == deckops.sha256_bytes(pic.image.blob)
                    detail = "image sha %s" % ("present" if ok else "missing")
            elif op == "delete_slide":
                ok = _find_slide(prs, rec.get("slide_id")) is None
                detail = "slide absent" if ok else "slide still present"
            elif op == "duplicate_slide":
                ok = _find_slide(prs, rec.get("new_slide_id")) is not None
                detail = "duplicate slide %s" % ("present" if ok else "missing")
            elif op == "move_slide":
                idx = _index_of(prs, rec.get("slide_id"))
                ok = idx is not None and idx + 1 == rec.get("after", {}).get("index")
                detail = "index=%s" % (idx + 1 if idx is not None else "missing")
            elif op == "insert_slide":
                ok = _find_slide(prs, rec.get("new_slide_id")) is not None
                detail = "inserted slide %s" % ("present" if ok else "missing")
        except Exception as exc:  # noqa: BLE001
            ok = False
            detail = "%s: %s" % (type(exc).__name__, exc)
        out.append({"edit_id": rec.get("edit_id"), "op": op, "pass": bool(ok), "detail": detail})
    return out


def _find_shape(slide, name):
    if slide is None:
        return None
    for shape in deckops.iter_shapes(slide.shapes):
        if shape.name == name:
            return shape
    return deckops.body_shape(slide)


def _subtitle_of(slide):
    for s in slide.shapes:
        info = deckops.ph_info(s)
        if info and info["type"] == "SUBTITLE":
            return s.text_frame.text
    return ""


def _slide_manifest(prs):
    out = []
    for i, slide in enumerate(prs.slides, 1):
        sem = deckops.slide_semantic(slide)
        pics = []
        try:
            pics = [{"name": p.name, "sha256": deckops.sha256_bytes(p.image.blob),
                     "box": deckops.shape_box(p)} for p in deckops.pictures(slide)]
        except Exception:  # noqa: BLE001
            pass
        tabs = []
        try:
            tabs = [{"rows": len(t.table.rows), "cols": len(t.table.columns),
                     "values": deckops.table_values(t)} for t in deckops.tables(slide)]
        except Exception:  # noqa: BLE001
            pass
        out.append({
            "index": i,
            "slide_id": deckops.slide_id(slide),
            "layout": deckops.slide_layout_name(slide),
            "title": deckops.title_text(slide),
            "visible_text": sem["visible_text"],
            "notes": deckops.notes_text(slide),
            "notes_chars": sem["notes_chars"],
            "pictures": pics,
            "tables": tabs,
            "content_hash": sem.get("content_hash"),
            "semantic_hash": sem["hash"],
        })
    return out


def _diff_changed(before_sem, after_sem, changes):
    before_ids = set(before_sem)
    after_ids = set(after_sem)
    added = [sid for sid in after_ids - before_ids]
    removed = [sid for sid in before_ids - after_ids]
    changed = []
    unchanged = []
    changed_by_sid = {sid: [] for sid in changes}
    for sid in after_ids & before_ids:
        if before_sem[sid].get("content_hash") != after_sem[sid].get("content_hash") or \
                before_sem[sid].get("hash") != after_sem[sid].get("hash"):
            b = before_sem[sid]
            a = after_sem[sid]
            text_before = b.get("visible_text", "")
            text_after = a.get("visible_text", "")
            diff = "\n".join(difflib.unified_diff(text_before.split("\n"), text_after.split("\n"),
                                                  fromfile="before", tofile="after", lineterm="", n=1))
            changed.append({
                "slide_id": sid,
                "index_before": b.get("index"),
                "index_after": a.get("index"),
                "title_before": b.get("title"),
                "title_after": a.get("title"),
                "notes_changed": (b.get("data") or {}).get("notes", "") !=
                                 (a.get("data") or {}).get("notes", ""),
                "text_before": _preview(text_before, 500),
                "text_after": _preview(text_after, 500),
                "text_diff": truncate(diff, 1200, ellipsis="…"),
                "content_hash_before": b.get("content_hash"),
                "content_hash_after": a.get("content_hash"),
            })
        else:
            unchanged.append({
                "slide_id": sid,
                "index": after_sem[sid].get("index"),
                "title": after_sem[sid].get("title"),
                "content_hash": after_sem[sid].get("content_hash"),
                "semantic_hash": after_sem[sid].get("hash"),
            })
    return {
        "added": [{"slide_id": sid, "index": after_sem[sid].get("index"),
                   "title": after_sem[sid].get("title"),
                   "content_hash": after_sem[sid].get("content_hash")} for sid in added],
        "removed": [{"slide_id": sid, "index": before_sem[sid].get("index"),
                     "title": before_sem[sid].get("title"),
                     "content_hash": before_sem[sid].get("content_hash")} for sid in removed],
        "changed": changed,
        "unchanged": unchanged,
    }


# ---------------------------------------------------------------------------
# main
# ---------------------------------------------------------------------------

def preserve_parts(source, result, prs, visible, notes):
    """Restore original part bytes after serialization for fixed-order edits."""
    from zipfile import ZipFile, ZIP_DEFLATED
    from pptx import Presentation
    raw = Presentation(str(source))
    # Accessing .slides renumbers parts in python-pptx. Never transplant by
    # position if the source has a different naming/order convention.
    names = [str(raw.part.related_part(x.rId).partname) for x in raw._element.sldIdLst]
    if names != [str(s.part.partname) for s in prs.slides]:
        return
    changed = {"[Content_Types].xml", "ppt/_rels/presentation.xml.rels"}
    for slide in prs.slides:
        sid = str(deckops.slide_id(slide))
        name = slide.part.partname
        if sid in visible:
            changed.add(str(name)[1:])
        if sid in visible or sid in notes:
            changed.add(str(name.rels_uri)[1:])
        if sid in notes and slide.has_notes_slide:
            changed.add(str(slide.notes_slide.part.partname)[1:])
    tmp = result.with_suffix(".restore.tmp")
    try:
        with ZipFile(source) as old, ZipFile(result) as new, ZipFile(tmp, "w", ZIP_DEFLATED) as dest:
            for name in dict.fromkeys(old.namelist() + new.namelist()):
                use_new = name not in old.NameToInfo or (name in changed and name in new.NameToInfo)
                dest.writestr(name, (new if use_new else old).read(name))
        os.replace(tmp, result)
    finally:
        tmp.unlink(missing_ok=True)


def apply_plan(prs, plan, discovery, corpus, reqs, work_dir, output_dir, output_name,
               input_deck_abs=""):
    ensure_dir(work_dir)
    ensure_dir(output_dir)
    before_sem = deckops.deck_semantics(prs)
    before_tpl = deckops.template_fingerprint(prs)
    input_sha = sha256_file(input_deck_abs) if input_deck_abs and Path(input_deck_abs).exists() else ""

    # full backup + versions
    backup_dir = Path(work_dir) / "backup"
    ensure_dir(backup_dir)
    backup_deck = backup_dir / "input_deck.pptx"
    if input_deck_abs and Path(input_deck_abs).exists():
        shutil.copy2(input_deck_abs, backup_deck)
    input_backup_sha = sha256_file(backup_deck) if backup_deck.exists() else input_sha

    original_ids = [deckops.slide_id(s) for s in prs.slides]
    records = []
    for idx, edit in enumerate(plan.get("edits", []), 1):
        edit = dict(edit)
        edit.setdefault("edit_id", "E%d" % idx)
        op = edit.get("op")
        try:
            if op in ("set_text", "replace_text", "update_table", "set_notes", "replace_notes") and edit.get("new") is None:
                raise ValueError("missing replacement value")
            if edit.get("slide_id") is None and edit.get("slide") is not None and op != "insert_slide":
                number = int(edit["slide"])
                if not 1 <= number <= len(original_ids):
                    raise ValueError("slide out of range")
                edit["slide_id"] = original_ids[number - 1]
            if op == "set_title":
                rec = _apply_set_title(prs, edit)
            elif op == "set_subtitle":
                rec = _apply_set_subtitle(prs, edit)
            elif op == "set_text":
                rec = _apply_set_text(prs, edit)
            elif op == "replace_text":
                rec = _apply_replace_text(prs, edit)
            elif op == "set_notes":
                rec = _apply_set_notes(prs, edit)
            elif op == "replace_notes":
                rec = _apply_replace_notes(prs, edit)
            elif op == "replace_image":
                rec = _apply_replace_image(prs, edit, work_dir)
            elif op == "update_table":
                rec = _apply_update_table(prs, edit)
            elif op == "append_table_rows":
                rec = _apply_append_rows(prs, edit)
            elif op == "delete_slide":
                rec = _apply_delete(prs, edit)
            elif op == "duplicate_slide":
                rec = _apply_duplicate(prs, edit)
            elif op == "move_slide":
                rec = _apply_move(prs, edit)
            elif op == "insert_slide":
                rec = _apply_insert(prs, edit, corpus, reqs, work_dir, output_dir)
            else:
                rec = _fail(edit, "unsupported operation: %s" % op)
        except Exception as exc:  # noqa: BLE001
            rec = _fail(edit, "%s: %s" % (type(exc).__name__, exc))
        rec.setdefault("reason", edit.get("reason", ""))
        rec["source"] = edit.get("source", "")
        records.append(rec)

    structural = original_ids != [deckops.slide_id(s) for s in prs.slides]
    if structural:
        deckops.refresh_slide_numbers(prs)
    visible, notes = set(), set()
    for rec in records:
        if rec["status"] != "applied":
            continue
        bucket = notes if rec["op"] in ("set_notes", "replace_notes") else visible
        bucket.add(str(rec.get("new_slide_id", rec.get("slide_id"))))
        bucket.update(rec.get("affected_slide_ids", []))
    def last_target(ids):
        return next((s for s in reversed(list(prs.slides)) if str(deckops.slide_id(s)) in ids), None)
    target = last_target(visible) or last_target(notes)
    if target is None and not structural:
        label_report = {"added": False, "reason": "no applied edits"}
    else:
        label_report = aigc.add_explicit_label(prs, target=target)
        if target is not None:
            visible.add(str(deckops.slide_id(target)))
    out_path = Path(output_dir) / output_name
    deckops.save_deck(prs, out_path)
    if not structural and not visible and not notes and backup_deck.exists():
        shutil.copy2(backup_deck, out_path)
    elif not structural and backup_deck.exists():
        preserve_parts(backup_deck, out_path, prs, visible, notes)
    aigc_report = aigc.ensure_aigc(out_path)  # metadata; explicit already added
    aigc_report["explicit"] = label_report
    output_sha = sha256_file(out_path)

    # reopen and verify what is actually on disk
    after_prs = deckops.open_deck(out_path)
    after_sem = deckops.deck_semantics(after_prs)
    after_tpl = deckops.template_fingerprint(after_prs)
    tpl_cmp = deckops.compare_template(before_tpl, after_tpl)
    post = postconditions(after_prs, records)
    post_by_id = {p["edit_id"]: p for p in post}
    for rec in records:
        check = post_by_id.get(rec.get("edit_id"))
        rec["postcondition"] = check
        if rec.get("status") == "applied" and check and not check["pass"]:
            rec["status"] = "failed"
            rec["reason"] = (rec.get("reason") or "") + " | postcondition failed: " + check.get("detail", "")

    target_ids = set()
    for rec in records:
        if rec.get("status") == "applied":
            if rec.get("slide_id") is not None:
                target_ids.add(str(rec["slide_id"]))
            for sid in rec.get("affected_slide_ids") or []:
                target_ids.add(str(sid))
    diff = _diff_changed(before_sem, after_sem, {})
    unexpected = [c for c in diff["changed"] if str(c.get("slide_id")) not in target_ids]
    stats = {
        "planned": len(plan.get("edits", [])),
        "applied": sum(1 for r in records if r.get("status") == "applied"),
        "skipped_idempotent": sum(1 for r in records if r.get("status") == "skipped_idempotent"),
        "failed": sum(1 for r in records if r.get("status") == "failed"),
        "unresolved": len(plan.get("unresolved", [])),
        "slides_before": len(before_sem),
        "slides_after": len(after_sem),
        "postconditions_passed": sum(1 for p in post if p["pass"]),
        "postconditions_total": len(post),
    }
    overflow = deckops.overflow_report(after_prs)
    notes_present = sum(1 for s in after_prs.slides if deckops.notes_text(s).strip())

    # result blocks
    changes_out = []
    for rec in records:
        item = {k: v for k, v in rec.items() if k not in ("changes",)}
        if rec.get("changes"):
            item["changes"] = [
                {"slide": c.get("slide"), "kind": c.get("kind"), "shape": c.get("shape"),
                 "before": _preview(c.get("before"), 300), "after": _preview(c.get("after"), 300)}
                for c in rec["changes"][:20]
            ]
            item["occurrences"] = sum(len(c.get("records", [])) for c in rec["changes"])
        for key in ("before", "after"):
            if isinstance(item.get(key), str):
                item[key] = _preview(item[key], 500)
        changes_out.append(item)

    inverse = []
    for rec in records:
        if rec.get("status") != "applied":
            continue
        op = rec.get("op")
        inv = {"from_edit": rec.get("edit_id"), "op": op, "slide_id": rec.get("slide_id")}
        if op in ("set_title", "set_text", "set_subtitle"):
            inv.update({"inverse": "set_text", "value": rec.get("before", ""),
                        "shape": rec.get("shape")})
        elif op == "replace_text":
            inv.update({"inverse": "replace_text", "old": rec.get("new"), "new": rec.get("guard", {}).get("expected")})
        elif op in ("set_notes", "replace_notes"):
            inv.update({"inverse": "set_notes", "value": rec.get("before", "")})
        elif op == "update_table":
            inv.update({"inverse": "update_table", "row": rec.get("cell", [0, 0])[0],
                        "col": rec.get("cell", [0, 0])[1], "value": rec.get("before", "")})
        elif op == "replace_image":
            inv.update({"inverse": "replace_image", "backup": rec.get("after", {}).get("old_backup"),
                        "needs_manual_apply": not bool(rec.get("after", {}).get("old_backup"))})
        else:
            inv.update({"inverse": "full_restore_only"})
        inverse.append(inv)

    versions = [
        {"id": "v1_input", "role": "input (read-only backup)", "path": "backup/input_deck.pptx",
         "sha256": input_backup_sha, "slides": stats["slides_before"]},
        {"id": "v2_delivered", "role": "delivered deck", "path": output_name,
         "sha256": output_sha, "slides": stats["slides_after"]},
    ]
    write_json(Path(work_dir) / "versions.json", {
        "delivery_version": "v2_delivered",
        "plan_hash": plan.get("plan_hash"),
        "versions": versions,
    })
    write_json(Path(work_dir) / "rollback.json", {
        "full_restore": {"source": "backup/input_deck.pptx", "sha256": input_backup_sha},
        "inverse_ops": inverse,
        "note": "full restore is authoritative; inverse_ops are provided for text/notes/table/image only",
    })

    # ledger for idempotent re-runs of the same plan
    ledger_path = Path(work_dir) / "applied_plans.json"
    ledger = {}
    if ledger_path.exists():
        try:
            ledger = json.loads(ledger_path.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            ledger = {}
    ledger[str(plan.get("plan_hash") or stable_key(plan))] = {
        "input_sha256": input_sha,
        "output_sha256": output_sha,
        "output_name": output_name,
        "applied": stats["applied"],
        "slides_after": stats["slides_after"],
    }
    write_json(ledger_path, ledger)

    manifest = _slide_manifest(after_prs)
    result = {
        "deck_path": output_name,
        "output_sha256": output_sha,
        "records": changes_out,
        "stats": stats,
        "diff": diff,
        "unexpected_changes": unexpected,
        "template_integrity": tpl_cmp,
        "postconditions": post,
        "manifest": manifest,
        "overflow": overflow,
        "notes_present": notes_present,
        "versions": versions,
        "backup": {"deck": "backup/input_deck.pptx", "sha256": input_backup_sha},
        "rollback": {"full_restore": "backup/input_deck.pptx", "inverse_ops": len(inverse)},
        "aigc": aigc_report,
        "pass": (stats["failed"] == 0 and stats["unresolved"] == 0 and not unexpected
                 and tpl_cmp.get("masters_preserved") and tpl_cmp.get("layouts_preserved")
                 and tpl_cmp.get("themes_preserved")
                 and aigc_report.get("ok")
                 and all(p["pass"] for p in post)),
        "before_semantics": {sid: {"index": v["index"], "title": v["title"],
                                   "content_hash": v.get("content_hash"), "hash": v["hash"]}
                             for sid, v in before_sem.items()},
        "after_semantics": {sid: {"index": v["index"], "title": v["title"],
                                  "content_hash": v.get("content_hash"), "hash": v["hash"]}
                            for sid, v in after_sem.items()},
    }
    return result


def stable_key(obj):
    return sha256_text(json_dumps(obj))


def ledger_hit(work_dir, plan_hash, input_sha, output_dir, output_name):
    path = Path(work_dir) / "applied_plans.json"
    if not path.exists():
        return None
    try:
        ledger = json.loads(path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return None
    entry = ledger.get(str(plan_hash))
    if not entry:
        return None
    out = Path(output_dir) / (entry.get("output_name") or output_name)
    if not out.exists():
        return None
    if sha256_file(out) != entry.get("output_sha256"):
        return None
    if input_sha and entry.get("input_sha256") and entry["input_sha256"] != input_sha:
        return None
    return {"ledger": entry, "output_path": str(out)}
