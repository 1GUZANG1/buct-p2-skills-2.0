"""deckops.py - safe, auditable PowerPoint operations.

The module deliberately avoids rebuilding a deck from scratch. Edits operate on
shape XML, preserve template masters/layouts, keep native tables and notes, and
return machine-readable before/after records. A semantic fingerprint (content
only, not ZIP bytes) is used to prove which slides changed and which did not.
"""

import copy
import hashlib
import json
import math
import os
import re
from pathlib import Path

try:
    from pptx import Presentation
    from pptx.util import Inches, Pt, Emu
    from pptx.enum.shapes import MSO_SHAPE_TYPE, MSO_SHAPE, MSO_CONNECTOR
    from pptx.enum.text import PP_ALIGN, MSO_ANCHOR
    from pptx.oxml.ns import qn
    from pptx.oxml.xmlchemy import OxmlElement
    from lxml import etree
    PPTX_AVAILABLE = True
    PPTX_IMPORT_ERROR = ""
except Exception as exc:  # noqa: BLE001
    PPTX_AVAILABLE = False
    PPTX_IMPORT_ERROR = str(exc)

from core import ensure_dir, one_line, norm_text, sha256_bytes, sha256_text, truncate, log, warn


EMU_IN = 914400.0
AIGC_LABEL_SHAPE_NAME = "AIGC-Label"
AIGC_LABEL_TEXT = "内容由AI大模型生成，请仔细甄别"


# ---------------------------------------------------------------------------
# opening / saving / identity
# ---------------------------------------------------------------------------

def require_pptx():
    if not PPTX_AVAILABLE:
        raise RuntimeError("python-pptx is required but not importable: %s" % PPTX_IMPORT_ERROR)


def open_deck(path):
    require_pptx()
    return Presentation(str(path))


def save_deck(prs, path):
    require_pptx()
    p = Path(path)
    ensure_dir(p.parent)
    tmp = p.with_name(".__acadppt_tmp_" + p.name)
    try:
        prs.save(str(tmp))
        os.replace(str(tmp), str(p))
    finally:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass
    return p


def slide_layout_name(slide):
    try:
        return slide.slide_layout.name or ""
    except Exception:  # noqa: BLE001
        return ""


def slide_id(slide):
    try:
        return int(slide.slide_id)
    except Exception:  # noqa: BLE001
        return None


def slide_size(prs):
    return int(prs.slide_width), int(prs.slide_height)


def inches(emu):
    try:
        return round(float(emu) / EMU_IN, 3)
    except Exception:  # noqa: BLE001
        return 0.0


def emu(inches_value):
    return int(round(float(inches_value) * EMU_IN))


def iter_shapes(shapes):
    for shape in shapes:
        yield shape
        try:
            if shape.shape_type == MSO_SHAPE_TYPE.GROUP:
                for child in iter_shapes(shape.shapes):
                    yield child
        except Exception:  # noqa: BLE001
            continue


def _shape_type_name(shape):
    try:
        if shape.is_placeholder:
            return "placeholder"
        return str(shape.shape_type).split(".")[-1].split(" ")[0].lower()
    except Exception:  # noqa: BLE001
        return "shape"


def ph_info(shape):
    try:
        if not shape.is_placeholder:
            return None
        pf = shape.placeholder_format
        ptype = str(pf.type).split(".")[-1].split(" ")[0] if pf.type is not None else ""
        return {"type": ptype, "idx": int(pf.idx) if pf.idx is not None else None}
    except Exception:  # noqa: BLE001
        return None


def shape_box(shape):
    try:
        return {
            "left": inches(shape.left),
            "top": inches(shape.top),
            "width": inches(shape.width),
            "height": inches(shape.height),
        }
    except Exception:  # noqa: BLE001
        return {"left": 0, "top": 0, "width": 0, "height": 0}


def shape_alt_text(shape):
    try:
        cNvPr = shape._element.find(".//" + qn("p:cNvPr"))
        if cNvPr is not None:
            return cNvPr.get("descr") or ""
    except Exception:  # noqa: BLE001
        pass
    return ""


def set_shape_alt_text(shape, text):
    try:
        cNvPr = shape._element.find(".//" + qn("p:cNvPr"))
        if cNvPr is not None:
            cNvPr.set("descr", str(text or ""))
    except Exception:  # noqa: BLE001
        pass


def shape_text(shape):
    try:
        if shape.has_text_frame:
            return shape.text_frame.text
    except Exception:  # noqa: BLE001
        pass
    return ""


def title_shape(slide):
    for shape in slide.shapes:
        info = ph_info(shape)
        if info and info["type"] in ("TITLE", "CENTER_TITLE"):
            return shape
    for shape in slide.shapes:
        if "title" in (shape.name or "").lower() and shape.has_text_frame:
            return shape
    return None


def title_text(slide):
    shape = title_shape(slide)
    return one_line(shape_text(shape)) if shape is not None else ""


def body_shape(slide):
    candidates = []
    for shape in slide.shapes:
        info = ph_info(shape)
        if not info:
            continue
        if info["type"] in ("BODY", "OBJECT", "CONTENT"):
            candidates.append((info["idx"] if info["idx"] is not None else 999, shape))
        elif info["type"] in ("SUBTITLE",) and not candidates:
            candidates.append((900, shape))
    if candidates:
        return sorted(candidates, key=lambda x: x[0])[0][1]
    # fallback: largest non-title text box inside the slide
    best = None
    best_area = 0
    for shape in slide.shapes:
        if shape is title_shape(slide) or not getattr(shape, "has_text_frame", False):
            continue
        try:
            area = int(shape.width) * int(shape.height)
        except Exception:  # noqa: BLE001
            continue
        if area > best_area:
            best, best_area = shape, area
    return best


def notes_text(slide):
    try:
        if slide.has_notes_slide:
            return slide.notes_slide.notes_text_frame.text
    except Exception:  # noqa: BLE001
        pass
    return ""


def set_notes_text(slide, text):
    notes_slide = slide.notes_slide
    tf = notes_slide.notes_text_frame
    tf.text = str(text or "")
    return tf


# ---------------------------------------------------------------------------
# semantic fingerprints
# ---------------------------------------------------------------------------

def _round(value, nd=3):
    try:
        return round(float(value), nd)
    except Exception:  # noqa: BLE001
        return value


def _shape_semantic(shape):
    info = ph_info(shape)
    d = {
        "id": getattr(shape, "shape_id", None),
        "name": shape.name,
        "type": _shape_type_name(shape),
        "ph": info,
        "box": {k: _round(v) for k, v in shape_box(shape).items()},
    }
    try:
        if shape.has_text_frame:
            d["text"] = shape.text_frame.text
            sizes = []
            for p in shape.text_frame.paragraphs:
                for r in p.runs:
                    try:
                        if r._r.find(qn("a:rPr")) is not None and r.font.size is not None:
                            sizes.append(round(r.font.size.pt, 1))
                    except Exception:  # noqa: BLE001
                        pass
            if sizes:
                d["font_sizes"] = sizes
    except Exception:  # noqa: BLE001
        pass
    try:
        if shape.shape_type == MSO_SHAPE_TYPE.PICTURE:
            d["image_sha256"] = sha256_bytes(shape.image.blob)
            d["crop"] = [round(shape.crop_left, 4), round(shape.crop_right, 4),
                         round(shape.crop_top, 4), round(shape.crop_bottom, 4)]
            d["image_size_px"] = [shape.image.size[0], shape.image.size[1]]
            d["alt"] = shape_alt_text(shape)
    except Exception:  # noqa: BLE001
        pass
    try:
        if getattr(shape, "has_table", False):
            d["table"] = [[cell.text for cell in row.cells] for row in shape.table.rows]
    except Exception:  # noqa: BLE001
        pass
    try:
        if getattr(shape, "has_chart", False):
            chart = shape.chart
            cats = []
            try:
                cats = [str(c) for c in chart.plots[0].categories]
            except Exception:  # noqa: BLE001
                pass
            series = []
            try:
                for s in chart.series:
                    series.append({"name": s.name, "values": [round(float(v), 6) if v is not None else None for v in s.values]})
            except Exception:  # noqa: BLE001
                pass
            d["chart"] = {"categories": cats, "series": series}
    except Exception:  # noqa: BLE001
        pass
    try:
        if shape.shape_type == MSO_SHAPE_TYPE.GROUP:
            d["children"] = [_shape_semantic(c) for c in shape.shapes]
    except Exception:  # noqa: BLE001
        pass
    return d


def slide_semantic(slide):
    data = {
        "layout": slide_layout_name(slide),
        "notes": notes_text(slide),
        "shapes": [_shape_semantic(s) for s in slide.shapes
                   if getattr(s, "name", "") != AIGC_LABEL_SHAPE_NAME],
        "background": "",
    }
    try:
        bg = slide._element.cSld.find(qn("p:bg"))
        if bg is not None:
            data["background"] = sha256_bytes(etree.tostring(bg, method="c14n"))
    except Exception:  # noqa: BLE001
        pass
    canonical = json.dumps(data, ensure_ascii=False, sort_keys=True, default=str)
    content_data = copy.deepcopy(data)
    content_data["shapes"] = [
        sh for sh in content_data.get("shapes", [])
        if not (isinstance(sh.get("ph"), dict) and sh["ph"].get("type") in ("FOOTER", "SLIDE_NUMBER", "DATE"))
    ]
    content_canonical = json.dumps(content_data, ensure_ascii=False, sort_keys=True, default=str)
    return {
        "hash": sha256_text(canonical),
        "content_hash": sha256_text(content_canonical),
        "title": title_text(slide),
        "layout": data["layout"],
        "notes_chars": len(data["notes"]),
        "shape_count": len(data["shapes"]),
        "visible_text": visible_text(slide),
        "data": data,
    }


def visible_text(slide):
    parts = []
    for shape in iter_shapes(slide.shapes):
        if getattr(shape, "name", "") == AIGC_LABEL_SHAPE_NAME:
            continue
        try:
            if shape.has_text_frame and shape.text_frame.text.strip():
                parts.append(shape.text_frame.text.strip())
        except Exception:  # noqa: BLE001
            continue
        try:
            if getattr(shape, "has_table", False):
                for row in shape.table.rows:
                    for cell in row.cells:
                        if cell.text.strip():
                            parts.append(cell.text.strip())
        except Exception:  # noqa: BLE001
            continue
    return "\n".join(parts)


def deck_semantics(prs):
    out = {}
    for index, slide in enumerate(prs.slides, 1):
        sem = slide_semantic(slide)
        sem["index"] = index
        sem["slide_id"] = slide_id(slide)
        out[str(slide_id(slide))] = sem
    return out


def _part_hash(part):
    try:
        element = getattr(part, "element", None)
        if element is not None:
            return sha256_bytes(etree.tostring(element, method="c14n"))
        blob = getattr(part, "blob", None)
        if blob is not None:
            return sha256_bytes(blob)
    except Exception:  # noqa: BLE001
        pass
    return ""


def template_fingerprint(prs):
    masters, layouts, themes = {}, {}, {}
    try:
        package = prs.part.package
        for part in package.iter_parts():
            name = str(part.partname)
            if "/ppt/slideMasters/" in name:
                masters[name] = _part_hash(part)
            elif "/ppt/slideLayouts/" in name:
                layouts[name] = _part_hash(part)
            elif "/ppt/theme/" in name:
                themes[name] = _part_hash(part)
    except Exception as exc:  # noqa: BLE001
        return {"error": str(exc), "masters": {}, "layouts": {}, "themes": {}}
    return {
        "masters": dict(sorted(masters.items())),
        "layouts": dict(sorted(layouts.items())),
        "themes": dict(sorted(themes.items())),
        "master_count": len(masters),
        "layout_count": len(layouts),
        "theme_count": len(themes),
    }


def compare_template(before, after):
    """Check that every original template part survives byte-for-byte.

    Adding slides may legitimately add a notes master and its theme (python-pptx
    creates one when notes are first written), so extra parts are allowed; the
    original masters/layouts/themes must all still be present and unchanged.
    """
    def preserved(old, new):
        return all(name in (new or {}) and (new or {}).get(name) == digest
                   for name, digest in (old or {}).items())

    out = {
        "masters_preserved": preserved(before.get("masters"), after.get("masters")),
        "layouts_preserved": preserved(before.get("layouts"), after.get("layouts")),
        "themes_preserved": preserved(before.get("themes"), after.get("themes")),
        "before": {"masters": before.get("master_count"), "layouts": before.get("layout_count"),
                   "themes": before.get("theme_count")},
        "after": {"masters": after.get("master_count"), "layouts": after.get("layout_count"),
                  "themes": after.get("theme_count")},
    }
    return out


# ---------------------------------------------------------------------------
# text primitives (formatting-preserving)
# ---------------------------------------------------------------------------

def _first_pPr(tf):
    for p in tf._txBody.findall(qn("a:p")):
        pPr = p.find(qn("a:pPr"))
        if pPr is not None:
            return copy.deepcopy(pPr)
    return None


def _first_rPr(tf):
    for p in tf._txBody.findall(qn("a:p")):
        for r in p.findall(qn("a:r")):
            rPr = r.find(qn("a:rPr"))
            if rPr is not None:
                return copy.deepcopy(rPr)
            return None
    return None


def _new_paragraph(pPr=None, level=None, size_pt=None, bold=None, color_rgb=None):
    p = OxmlElement("a:p")
    if pPr is not None:
        ppr = copy.deepcopy(pPr)
        p.append(ppr)
    else:
        ppr = None
    if level is not None:
        if ppr is None:
            ppr = OxmlElement("a:pPr")
            p.insert(0, ppr)
        ppr.set("lvl", str(int(level)))
    return p, ppr


def _add_run(p, text, rPr=None, size_pt=None, bold=None, color_rgb=None, theme_font=None, theme_ea=None):
    r = OxmlElement("a:r")
    if rPr is not None:
        rpr = copy.deepcopy(rPr)
        r.append(rpr)
    else:
        rpr = OxmlElement("a:rPr")
        rpr.set("lang", "zh-CN")
        r.append(rpr)
    rpr.set("dirty", "0")
    if size_pt is not None:
        rpr.set("sz", str(int(round(float(size_pt) * 100))))
    if bold is not None:
        rpr.set("b", "1" if bold else "0")
    if color_rgb is not None:
        for child in list(rpr):
            if child.tag == qn("a:solidFill"):
                rpr.remove(child)
        fill = OxmlElement("a:solidFill")
        srgb = OxmlElement("a:srgbClr")
        srgb.set("val", str(color_rgb).upper().lstrip("#"))
        fill.append(srgb)
        # solidFill must precede latin/ea/cs etc. but follow a:ln if present
        anchor = None
        for tag in ("a:latin", "a:ea", "a:cs", "a:sym", "a:hlinkClick", "a:hlinkMouseOver", "a:rtl", "a:extLst"):
            anchor = rpr.find(qn(tag))
            if anchor is not None:
                break
        if anchor is not None:
            anchor.addprevious(fill)
        else:
            rpr.append(fill)
    if theme_font:
        latin = rpr.find(qn("a:latin"))
        if latin is None:
            latin = OxmlElement("a:latin")
            rpr.append(latin)
        latin.set("typeface", str(theme_font))
    if theme_ea:
        ea = rpr.find(qn("a:ea"))
        if ea is None:
            ea = OxmlElement("a:ea")
            try:
                rpr.insert_element_before(ea, "a:cs", "a:sym", "a:hlinkClick",
                                          "a:hlinkMouseOver", "a:rtl", "a:extLst")
            except Exception:  # noqa: BLE001
                rpr.append(ea)
        ea.set("typeface", str(theme_ea))
    t = OxmlElement("a:t")
    t.text = str(text)
    r.append(t)
    p.append(r)
    return r


def set_paragraphs(tf, lines, size_pt=None, bullet=False, align=None,
                   color_rgb=None, bold=None, theme_font=None, theme_ea=None):
    """Replace a text frame with paragraphs while cloning first-run formatting.

    lines: list of str or dicts {text, level, size, bold, bullet, color, align}
    """
    pPr_template = _first_pPr(tf)
    rPr_template = _first_rPr(tf)
    txBody = tf._txBody
    for p in list(txBody.findall(qn("a:p"))):
        txBody.remove(p)
    if isinstance(lines, str):
        lines = [lines]
    for item in lines:
        if isinstance(item, dict):
            text = str(item.get("text", ""))
            level = item.get("level", 0)
            size = item.get("size", size_pt)
            is_bullet = item.get("bullet", bullet)
            p_bold = item.get("bold", bold)
            p_color = item.get("color", color_rgb)
            p_align = item.get("align", align)
        else:
            text = str(item)
            level = 0
            size = size_pt
            is_bullet = bullet
            p_bold = bold
            p_color = color_rgb
            p_align = align
        p, ppr = _new_paragraph(pPr_template, level=level)
        if p_align:
            if ppr is None:
                ppr = OxmlElement("a:pPr")
                p.insert(0, ppr)
            ppr.set("algn", str(p_align))
        if is_bullet and ppr is not None:
            if ppr.find(qn("a:buChar")) is None and ppr.find(qn("a:buAutoNum")) is None:
                try:
                    buFont = OxmlElement("a:buFont")
                    buFont.set("typeface", "Arial")
                    buChar = OxmlElement("a:buChar")
                    buChar.set("char", "•")
                    ppr.append(buFont)
                    ppr.append(buChar)
                except Exception:  # noqa: BLE001
                    pass
            if ppr.get("marL") is None:
                ppr.set("marL", "228600")
            if ppr.get("indent") is None:
                ppr.set("indent", "-228600")
        _add_run(p, text, rPr_template, size_pt=size, bold=p_bold, color_rgb=p_color,
                 theme_font=theme_font, theme_ea=theme_ea)
        txBody.append(p)
    if not lines:
        p, _ = _new_paragraph(pPr_template)
        _add_run(p, "", rPr_template, size_pt=size_pt)
        txBody.append(p)
    return tf


def set_bullet_blocks(tf, blocks, size_pt=None, bullet=True, theme_font=None, theme_ea=None,
                     locator_pt=None, locator_color="777777"):
    """Paragraphs with a main run plus a small grey locator run.

    blocks: [{"text": "...", "locator": "[S1·p.2]", "level": 0}]
    """
    pPr_template = _first_pPr(tf)
    rPr_template = _first_rPr(tf)
    txBody = tf._txBody
    for p in list(txBody.findall(qn("a:p"))):
        txBody.remove(p)
    for block in blocks:
        text = str(block.get("text", ""))
        locator = str(block.get("locator", ""))
        level = int(block.get("level", 0) or 0)
        p, ppr = _new_paragraph(pPr_template, level=level)
        if bullet and ppr is None:
            ppr = OxmlElement("a:pPr")
            p.insert(0, ppr)
        if bullet and ppr is not None:
            if ppr.find(qn("a:buChar")) is None and ppr.find(qn("a:buAutoNum")) is None:
                buFont = OxmlElement("a:buFont")
                buFont.set("typeface", "Arial")
                buChar = OxmlElement("a:buChar")
                buChar.set("char", "•")
                ppr.append(buFont)
                ppr.append(buChar)
            if ppr.get("marL") is None:
                ppr.set("marL", "228600")
            if ppr.get("indent") is None:
                ppr.set("indent", "-228600")
        _add_run(p, text, rPr_template, size_pt=size_pt, theme_font=theme_font, theme_ea=theme_ea)
        if locator:
            _add_run(p, " " + locator, rPr_template, size_pt=locator_pt, color_rgb=locator_color,
                     theme_font=theme_font, theme_ea=theme_ea)
        txBody.append(p)
    if not blocks:
        p, _ = _new_paragraph(pPr_template)
        _add_run(p, "", rPr_template, size_pt=size_pt)
        txBody.append(p)
    return tf


def set_shape_text(shape, text, size_pt=None, bullet=False, theme_font=None, theme_ea=None):
    if not getattr(shape, "has_text_frame", False):
        return False
    set_paragraphs(shape.text_frame, text, size_pt=size_pt, bullet=bullet,
                   theme_font=theme_font, theme_ea=theme_ea)
    return True


def set_title(slide, text, size_pt=None, theme_font=None, theme_ea=None):
    shape = title_shape(slide)
    if shape is None:
        return None
    before = shape_text(shape)
    set_shape_text(shape, text, size_pt=size_pt, theme_font=theme_font, theme_ea=theme_ea)
    return {"shape": shape.name, "shape_id": shape.shape_id, "before": before, "after": shape_text(shape)}


def selected_shape(slide, op):
    key = op.get("shape_id")
    if key is None:
        key = op.get("shape", None)
    if key is None:
        key = op.get("shape_name")
    if key is None:
        return None
    shapes = list(iter_shapes(slide.shapes))
    hits = [s for s in shapes if str(s.shape_id) == str(key)]
    if not hits and op.get("shape_id") is None:
        hits = [s for s in shapes if s.name == str(key)]
    if len(hits) != 1:
        raise ValueError("missing or ambiguous shape %r" % key)
    return hits[0]


def replace_in_shape(shape, old, new, limit=None):
    return replace_in_text_frame(shape.text_frame, old, new, limit)


def replace_in_text_frame(tf, old, new, limit=None):
    """Map original match offsets to runs. Never scan replacement text."""
    records = []
    if not old:
        return records
    for p in tf.paragraphs:
        runs = p.runs
        before = "".join(r.text for r in runs)
        if before != p.text:  # fields or explicit line breaks
            if old in p.text:
                raise ValueError("replacement crosses a paragraph with fields or breaks")
            continue
        matches = list(re.finditer(re.escape(old), before))
        if limit is not None:
            matches = matches[:max(0, limit - len(records))]
        offsets = []
        pos = 0
        for run in runs:
            offsets.append((pos, pos + len(run.text), run))
            pos += len(run.text)
        for m in reversed(matches):
            for lo, hi, run in offsets:
                if lo >= m.end() or hi <= m.start() or lo == hi:
                    continue
                left = run.text[:max(0, m.start() - lo)]
                right = run.text[m.end() - lo:]
                run.text = left + (new if lo <= m.start() else "") + right
            records.append({"mode": "run", "before": before, "after": p.text})
    return records


def text_shapes(slide, include_tables=True):
    result = []
    for shape in iter_shapes(slide.shapes):
        try:
            if shape.has_text_frame and shape.text_frame.text:
                result.append(shape)
        except Exception:  # noqa: BLE001
            pass
        if include_tables:
            try:
                if getattr(shape, "has_table", False):
                    result.append(shape)
            except Exception:  # noqa: BLE001
                pass
    return result


def replace_everywhere(prs, old, new, slide_ids=None, target=None):
    """Deck-wide replacement over visible text, tables included."""
    changes = []
    for index, slide in enumerate(prs.slides, 1):
        sid = slide_id(slide)
        if slide_ids is not None and sid not in slide_ids:
            continue
        for shape in ([target] if target is not None else text_shapes(slide)):
            if getattr(shape, "has_table", False):
                for r, row in enumerate(shape.table.rows):
                    for c, cell in enumerate(row.cells):
                        if old in cell.text:
                            before = cell.text
                            recs = replace_in_text_frame(cell.text_frame, old, new)
                            if recs:
                                changes.append({"slide": index, "slide_id": sid, "kind": "table_cell",
                                                "shape_id": shape.shape_id, "row": r + 1, "col": c + 1,
                                                "before": before, "after": cell.text,
                                                "records": recs})
                continue
            if old in shape_text(shape):
                before = shape_text(shape)
                recs = replace_in_shape(shape, old, new)
                if recs:
                    changes.append({"slide": index, "slide_id": sid, "kind": "text",
                                    "shape": shape.name, "before": before,
                                    "after": shape_text(shape), "records": recs})
    return changes


# ---------------------------------------------------------------------------
# images
# ---------------------------------------------------------------------------

def _image_size_px(path):
    try:
        from PIL import Image
        with Image.open(str(path)) as im:
            return int(im.width), int(im.height)
    except Exception:  # noqa: BLE001
        pass
    try:
        with open(path, "rb") as fh:
            data = fh.read(64 * 1024)
        if data[:8] == b"\x89PNG\r\n\x1a\n":
            import struct
            w, h = struct.unpack(">II", data[16:24])
            return int(w), int(h)
        if data[:2] == b"\xff\xd8":
            i = 2
            while i < len(data) - 9:
                if data[i] != 0xFF:
                    i += 1
                    continue
                marker = data[i + 1]
                if marker in (0xC0, 0xC1, 0xC2, 0xC3):
                    h = int.from_bytes(data[i + 5:i + 7], "big")
                    w = int.from_bytes(data[i + 7:i + 9], "big")
                    return int(w), int(h)
                if marker in (0xD8, 0xD9):
                    i += 2
                    continue
                length = int.from_bytes(data[i + 2:i + 4], "big")
                i += 2 + max(2, length)
    except Exception:  # noqa: BLE001
        pass
    return 0, 0


def add_picture_fit(slide, image_path, box, mode="fit", name=None, alt=None):
    """Add a picture inside box (inches) without stretching.

    mode="fit": contain (default, safe). mode="crop": cover + crop.
    """
    w_px, h_px = _image_size_px(image_path)
    if not w_px or not h_px:
        raise ValueError("cannot read image dimensions: %s" % image_path)
    aspect = w_px / float(h_px)
    bw, bh = float(box["width"]), float(box["height"])
    if bw <= 0 or bh <= 0:
        raise ValueError("invalid picture box")
    if mode == "crop":
        left, top, width, height = box["left"], box["top"], bw, bh
        pic = slide.shapes.add_picture(str(image_path), Inches(left), Inches(top),
                                       Inches(width), Inches(height))
        box_aspect = bw / bh
        if aspect > box_aspect:
            total = 1.0 - box_aspect / aspect
            pic.crop_left = total / 2.0
            pic.crop_right = total / 2.0
        elif aspect < box_aspect:
            total = 1.0 - aspect / box_aspect
            pic.crop_top = total / 2.0
            pic.crop_bottom = total / 2.0
    else:
        width = min(bw, bh * aspect)
        height = width / aspect
        left = box["left"] + (bw - width) / 2.0
        top = box["top"] + (bh - height) / 2.0
        pic = slide.shapes.add_picture(str(image_path), Inches(left), Inches(top),
                                       Inches(width), Inches(height))
    if name:
        try:
            pic.name = str(name)
        except Exception:  # noqa: BLE001
            pass
    if alt:
        set_shape_alt_text(pic, alt)
    return pic


def pictures(slide):
    result = []
    for shape in iter_shapes(slide.shapes):
        try:
            if shape.shape_type == MSO_SHAPE_TYPE.PICTURE:
                result.append(shape)
        except Exception:  # noqa: BLE001
            pass
    # deterministic reading order: top then left
    result.sort(key=lambda s: (round(float(s.top or 0)), round(float(s.left or 0))))
    return result


def replace_picture(slide, old_pic, new_path, mode="fit"):
    box = shape_box(old_pic)
    old_name = old_pic.name
    old_alt = shape_alt_text(old_pic)
    old_sha = ""
    try:
        old_sha = sha256_bytes(old_pic.image.blob)
    except Exception:  # noqa: BLE001
        pass
    # Keep the original shape, nonvisual properties, group, z-order and effects.
    blip = old_pic._element.find(".//" + qn("a:blip"))
    if blip is None or blip.get(qn("r:link")):
        raise ValueError("unsupported linked picture")
    pic = add_picture_fit(slide, new_path, box, mode=mode)
    slide.shapes._spTree.remove(pic._element)
    blip.set(qn("r:embed"), pic._element.blip_rId)
    old_pic.left, old_pic.top = pic.left, pic.top
    old_pic.width, old_pic.height = pic.width, pic.height
    for edge in ("crop_left", "crop_right", "crop_top", "crop_bottom"):
        setattr(old_pic, edge, getattr(pic, edge))
    new_sha = sha256_bytes(old_pic.image.blob)
    return {
        "shape_id": old_pic.shape_id,
        "old_shape": old_name,
        "old_sha256": old_sha,
        "new_sha256": new_sha,
        "new_path": str(new_path),
        "box": box,
        "mode": mode,
        "intrinsic_px": list(_image_size_px(new_path)),
    }


# ---------------------------------------------------------------------------
# tables
# ---------------------------------------------------------------------------

def tables(slide):
    result = []
    for shape in slide.shapes:
        try:
            if getattr(shape, "has_table", False):
                result.append(shape)
        except Exception:  # noqa: BLE001
            pass
    return result


def table_values(shape):
    return [[cell.text for cell in row.cells] for row in shape.table.rows]


def set_cell_text(cell, value):
    before = cell.text
    tf = cell.text_frame
    if tf.paragraphs and tf.paragraphs[0].runs:
        try:
            tf.paragraphs[0].runs[0].text = str(value)
            for r in list(tf.paragraphs[0].runs)[1:]:
                r._r.getparent().remove(r._r)
            for p in list(tf.paragraphs)[1:]:
                p._p.getparent().remove(p._p)
        except Exception:  # noqa: BLE001
            tf.text = str(value)
    else:
        tf.text = str(value)
    return {"before": before, "after": cell.text}


def append_table_row(shape, values):
    tbl = shape.table
    trs = shape._element.graphic.graphicData.tbl.findall(qn("a:tr"))
    if not trs:
        raise ValueError("table has no rows")
    new_tr = copy.deepcopy(trs[-1])
    tbl_el = shape._element.graphic.graphicData.tbl
    tbl_el.append(new_tr)
    # re-read table because row count changed
    row = shape.table.rows[-1]
    for i, value in enumerate(values):
        if i < len(row.cells):
            set_cell_text(row.cells[i], value)
    return {"row": len(shape.table.rows), "values": [str(v) for v in values]}


# ---------------------------------------------------------------------------
# slides: add / delete / duplicate / move / chrome
# ---------------------------------------------------------------------------

def delete_slide(prs, index):
    sldIdLst = prs.slides._sldIdLst
    ids = list(sldIdLst)
    if index < 0 or index >= len(ids):
        raise IndexError("slide index out of range")
    sldId = ids[index]
    rId = sldId.rId
    prs.part.drop_rel(rId)
    sldIdLst.remove(sldId)


def move_slide(prs, from_index, to_index):
    sldIdLst = prs.slides._sldIdLst
    ids = list(sldIdLst)
    if from_index < 0 or from_index >= len(ids):
        raise IndexError("slide index out of range")
    el = ids[from_index]
    sldIdLst.remove(el)
    remaining = list(sldIdLst)
    to_index = max(0, min(int(to_index), len(remaining)))
    if to_index >= len(remaining):
        sldIdLst.append(el)
    else:
        remaining[to_index].addprevious(el)


def _copy_rel_attributes(src_part, dst_part, element):
    for node in element.iter():
        for attr in (qn("r:embed"), qn("r:id"), qn("r:link")):
            rId = node.get(attr)
            if not rId:
                continue
            try:
                rel = src_part.rels[rId]
                if rel.is_external:
                    new_rId = dst_part.relate_to(rel.target_ref, rel.reltype, is_external=True)
                else:
                    new_rId = dst_part.relate_to(rel.target_part, rel.reltype)
                node.set(attr, new_rId)
            except Exception:  # noqa: BLE001
                continue


def copy_chrome(src, dst):
    """Copy footer / slide-number / date chrome so added slides look native."""
    copied = []
    try:
        src_shapes = list(src.shapes)
        dst_types = set()
        dst_names = set()
        for shape in dst.shapes:
            dst_names.add(getattr(shape, "name", ""))
            info = ph_info(shape)
            if info:
                dst_types.add(info["type"])
        for shape in src_shapes:
            info = ph_info(shape)
            if not info or info["type"] not in ("FOOTER", "SLIDE_NUMBER", "DATE"):
                continue
            if info["type"] in dst_types:
                continue
            el = copy.deepcopy(shape._element)
            _copy_rel_attributes(src.part, dst.part, el)
            dst.shapes._spTree.append(el)
            dst_types.add(info["type"])
            copied.append(info["type"])
        # Many templates use a plain bottom text box instead of a footer
        # placeholder ("页脚 / BUCT / © ..."). Copy those too, conservatively:
        # bottom band only, short text, and name/text must look like chrome.
        try:
            pres = src.part.package.presentation_part.presentation
            slide_h = pres.slide_height
        except Exception:  # noqa: BLE001
            slide_h = int(7.5 * EMU_IN)
        for shape in src_shapes:
            if ph_info(shape):
                continue
            if getattr(shape, "name", "") in dst_names:
                continue
            if not getattr(shape, "has_text_frame", False):
                continue
            text = shape_text(shape).strip()
            if not text or len(text) > 120:
                continue
            try:
                if (shape.top or 0) < slide_h * 0.78:
                    continue
            except Exception:  # noqa: BLE001
                continue
            name_l = (getattr(shape, "name", "") or "").lower()
            text_l = text.lower()
            looks_like_chrome = (
                any(k in name_l for k in ("footer", "页脚", "slide number", "页码")) or
                any(k in text_l for k in ("页脚", "footer", "©", "copyright", "版权",
                                          "confidential", "buct")) or
                bool(re.fullmatch(r"\d{1,3}", text))
            )
            if not looks_like_chrome:
                continue
            el = copy.deepcopy(shape._element)
            _copy_rel_attributes(src.part, dst.part, el)
            dst.shapes._spTree.append(el)
            dst_names.add(getattr(shape, "name", ""))
            copied.append("FOOTER_TEXT")
    except Exception as exc:  # noqa: BLE001
        warn("chrome copy failed: %s" % exc)
    return copied


def ensure_unique_partname(part, prefix="/ppt/slides/slide%d.xml"):
    """Give a newly added part a partname that no other package part uses.

    python-pptx reuses ``/ppt/slides/slideN.xml`` after a slide has been deleted
    in some versions/states, which would make the saved ZIP contain two entries
    with the same name. This keeps the package valid.
    """
    existing = set()
    try:
        for other in part.package.iter_parts():
            if other is not part:
                existing.add(str(other.partname))
    except Exception:  # noqa: BLE001
        return str(part.partname)
    current = str(part.partname)
    if current not in existing:
        return current
    from pptx.opc.packuri import PackURI
    n = 1
    while (prefix % n) in existing:
        n += 1
    part.partname = PackURI(prefix % n)
    return str(part.partname)


def duplicate_slide(prs, index, target_index=None):
    src = prs.slides[index]
    new = prs.slides.add_slide(src.slide_layout)
    ensure_unique_partname(new.part)
    spTree = new.shapes._spTree
    # keep nvGrpSpPr and grpSpPr
    for child in list(spTree)[2:]:
        spTree.remove(child)
    src_spTree = src.shapes._spTree
    for child in list(src_spTree)[2:]:
        spTree.append(copy.deepcopy(child))
    # relationships referenced from copied XML
    _copy_rel_attributes(src.part, new.part, spTree)
    # background
    try:
        src_cSld = src._element.cSld
        dst_cSld = new._element.cSld
        for child in list(dst_cSld.findall(qn("p:bg"))):
            dst_cSld.remove(child)
        src_bg = src_cSld.find(qn("p:bg"))
        if src_bg is not None:
            name_el = dst_cSld.find(qn("p:cSld/../p:cSld"))  # placeholder, never used
            dst_cSld.insert(0, copy.deepcopy(src_bg))
    except Exception:  # noqa: BLE001
        pass
    # clrMapOvr (usually absent, safe to copy)
    try:
        clr = src._element.find(qn("p:clrMapOvr"))
        if clr is not None:
            old = new._element.find(qn("p:clrMapOvr"))
            if old is not None:
                new._element.remove(old)
            new._element.append(copy.deepcopy(clr))
    except Exception:  # noqa: BLE001
        pass
    # speaker notes
    src_notes = notes_text(src)
    if src_notes:
        set_notes_text(new, src_notes)
    if target_index is None:
        target_index = index + 1
    move_slide(prs, len(prs.slides) - 1, target_index)
    return {"source_index": index + 1, "new_index": target_index + 1, "new_slide_id": slide_id(new)}


def add_slide(prs, layout, position=None, donor_slide=None):
    before_count = len(prs.slides)
    slide = prs.slides.add_slide(layout)
    ensure_unique_partname(slide.part)
    if donor_slide is not None:
        copy_chrome(donor_slide, slide)
    if position is not None and position < before_count:
        move_slide(prs, len(prs.slides) - 1, position)
    return slide


def refresh_slide_numbers(prs):
    for index, slide in enumerate(prs.slides, 1):
        for shape in slide.shapes:
            info = ph_info(shape)
            if not info or info["type"] != "SLIDE_NUMBER":
                continue
            try:
                tf = shape.text_frame
                fields = shape._element.findall(".//" + qn("a:fld"))
                updated = False
                for field in fields:
                    if field.get("type") == "slidenum":
                        for t in field.findall(qn("a:t")):
                            t.text = str(index)
                        updated = True
                if not updated:
                    tf.text = str(index)
            except Exception:  # noqa: BLE001
                continue


# ---------------------------------------------------------------------------
# layouts / theme / placeholders
# ---------------------------------------------------------------------------

def layout_summaries(prs):
    out = []
    for i, layout in enumerate(prs.slide_layouts):
        phs = []
        for shape in layout.shapes:
            info = ph_info(shape)
            if info:
                phs.append({"idx": info["idx"], "type": info["type"], "name": shape.name,
                            "box": shape_box(shape)})
        out.append({"index": i, "name": layout.name, "placeholders": phs})
    return out


def choose_layout(prs, role="content"):
    layouts = list(prs.slide_layouts)
    if not layouts:
        raise RuntimeError("presentation has no slide layouts")
    scored = []
    for i, layout in enumerate(layouts):
        name = (layout.name or "").lower()
        types = []
        for shape in layout.shapes:
            info = ph_info(shape)
            if info:
                types.append(info["type"])
        has_title = any(t in ("TITLE", "CENTER_TITLE") for t in types)
        has_body = any(t in ("BODY", "OBJECT", "CONTENT") for t in types)
        body_count = sum(1 for t in types if t in ("BODY", "OBJECT", "CONTENT"))
        score = 0
        if role == "title":
            if "CENTER_TITLE" in types and "SUBTITLE" in types:
                score += 20
            if re.search(r"title slide|标题幻灯片|封面", name):
                score += 30
            if "TITLE" in types:
                score += 5
        elif role == "section":
            if "SECTION_HEADER" in types:
                score += 30
            if re.search(r"section|节|章节", name):
                score += 15
            if has_title:
                score += 3
        elif role == "two_col":
            if body_count >= 2:
                score += 25
            if re.search(r"two content|comparison|两栏|对比|双栏", name):
                score += 25
            if has_title:
                score += 5
        else:
            if has_title and has_body:
                score += 20
            if body_count == 1:
                score += 5
            if re.search(r"title and content|content|内容|正文", name):
                score += 15
            if re.search(r"title only|仅标题", name):
                score += 2
            if re.search(r"blank|空白", name):
                score -= 15
        if role != "title" and "CENTER_TITLE" in types:
            score -= 3
        scored.append((score, -i, i, layout))
    scored.sort(reverse=True)
    return scored[0][3]


def layout_boxes(layout, slide_w, slide_h):
    title = None
    body = []
    for shape in layout.shapes:
        info = ph_info(shape)
        if not info:
            continue
        box = shape_box(shape)
        if info["type"] in ("TITLE", "CENTER_TITLE"):
            title = box
        elif info["type"] in ("BODY", "OBJECT", "CONTENT"):
            body.append(box)
    return {"title": title, "body": body}


def theme_info(prs):
    info = {
        "major_latin": "Calibri",
        "major_ea": "",
        "minor_latin": "Calibri",
        "minor_ea": "",
        "accents": ["4472C4", "ED7D31", "A5A5A5", "FFC000", "5B9BD5", "70AD47"],
        "dark": "000000",
        "light": "FFFFFF",
    }
    try:
        for part in prs.part.package.iter_parts():
            if "/ppt/theme/" not in str(part.partname):
                continue
            element = getattr(part, "element", None)
            if element is None:
                continue
            ns = {"a": "http://schemas.openxmlformats.org/drawingml/2006/main"}
            for kind, prefix in (("major", "majorFont"), ("minor", "minorFont")):
                node = element.find(".//a:%s" % prefix, ns)
                if node is None:
                    continue
                latin = node.find("a:latin", ns)
                ea = node.find("a:ea", ns)
                if latin is not None and latin.get("typeface"):
                    info["%s_latin" % kind] = latin.get("typeface")
                if ea is not None and ea.get("typeface"):
                    info["%s_ea" % kind] = ea.get("typeface")
            accents = []
            scheme = element.find(".//a:clrScheme", ns)
            if scheme is not None:
                for i in range(1, 7):
                    node = scheme.find("a:accent%d" % i, ns)
                    if node is None:
                        continue
                    srgb = node.find("a:srgbClr", ns)
                    sysclr = node.find("a:sysClr", ns)
                    if srgb is not None and srgb.get("val"):
                        accents.append(srgb.get("val"))
                    elif sysclr is not None and sysclr.get("lastClr"):
                        accents.append(sysclr.get("lastClr"))
                dk = scheme.find("a:dk1/a:srgbClr", ns)
                lt = scheme.find("a:lt1/a:srgbClr", ns)
                if dk is not None and dk.get("val"):
                    info["dark"] = dk.get("val")
                if lt is not None and lt.get("val"):
                    info["light"] = lt.get("val")
            if accents:
                info["accents"] = accents
            break
    except Exception as exc:  # noqa: BLE001
        info["error"] = str(exc)
    return info


def set_font_ea(run, ea_name):
    if not ea_name:
        return
    try:
        rPr = run._r.get_or_add_rPr()
        ea = rPr.find(qn("a:ea"))
        if ea is None:
            ea = OxmlElement("a:ea")
            try:
                rPr.insert_element_before(ea, "a:cs", "a:sym", "a:hlinkClick",
                                          "a:hlinkMouseOver", "a:rtl", "a:extLst")
            except Exception:  # noqa: BLE001
                rPr.append(ea)
        ea.set("typeface", str(ea_name))
    except Exception:  # noqa: BLE001
        pass


# ---------------------------------------------------------------------------
# text fit / overflow estimate
# ---------------------------------------------------------------------------

def text_width_em(text):
    total = 0.0
    for ch in str(text):
        code = ord(ch)
        if ch in ("\n", "\r"):
            continue
        if code >= 0x2E80 or ch in "，。；：！？、（）【】《》“”‘’":
            total += 1.0
        elif ch == " ":
            total += 0.28
        elif ch.isdigit():
            total += 0.52
        elif ch.isupper():
            total += 0.62
        else:
            total += 0.50
    return total


def _run_size_pt(run, default):
    try:
        if run.font.size is not None:
            return float(run.font.size.pt)
    except Exception:  # noqa: BLE001
        pass
    return default


def estimate_tf_height_in(tf, width_in, default_pt=18.0):
    usable_w = max(0.2, float(width_in) - 0.18)
    height = 0.08
    for p in tf.paragraphs:
        text = "".join(r.text for r in p.runs)
        if not text:
            height += 0.12
            continue
        size = max([_run_size_pt(r, default_pt) for r in p.runs] or [default_pt])
        em_per_line = max(1.0, usable_w * 72.0 / size)
        lines = max(1, int(math.ceil(text_width_em(text) / em_per_line)))
        # account for explicit line breaks
        lines += text.count("\n")
        height += lines * size * 1.18 / 72.0
        try:
            if p.space_before is not None:
                height += p.space_before.pt / 72.0
            if p.space_after is not None:
                height += p.space_after.pt / 72.0
        except Exception:  # noqa: BLE001
            pass
    return height


def fit_shape_text(shape, max_pt=28.0, min_pt=10.0, default_pt=18.0, force=False):
    """Shrink (or grow) all runs to the largest size that fits the shape box."""
    if not getattr(shape, "has_text_frame", False):
        return {"changed": False, "size": None, "overflow": False}
    box = shape_box(shape)
    height = box["height"]
    width = box["width"]
    if height <= 0.05 or width <= 0.05:
        return {"changed": False, "size": None, "overflow": False}
    sizes = []
    for p in shape.text_frame.paragraphs:
        for r in p.runs:
            try:
                if r.font.size is not None:
                    sizes.append(r.font.size.pt)
            except Exception:  # noqa: BLE001
                pass
    start = max_pt if force else (max(sizes) if sizes else default_pt)
    chosen = None
    fits = False
    size = float(start)
    while size >= min_pt - 0.01:
        est = estimate_tf_height_in(shape.text_frame, width, default_pt=size)
        if est <= height * 0.98:
            chosen = size
            fits = True
            break
        size -= 1.0
    if chosen is None:
        chosen = min_pt
        fits = estimate_tf_height_in(shape.text_frame, width, default_pt=min_pt) <= height * 1.02
    changed = False
    if force or not fits or (sizes and abs(max(sizes) - chosen) > 0.1):
        for p in shape.text_frame.paragraphs:
            for r in p.runs:
                try:
                    r.font.size = Pt(chosen)
                    changed = True
                except Exception:  # noqa: BLE001
                    pass
    return {"changed": changed, "size": round(chosen, 1), "overflow": not fits,
            "estimated_height": round(estimate_tf_height_in(shape.text_frame, width, default_pt=chosen), 3),
            "box_height": height}


def overflow_report(prs):
    issues = []
    sw, sh = slide_size(prs)
    sw_in, sh_in = inches(sw), inches(sh)
    for index, slide in enumerate(prs.slides, 1):
        for shape in iter_shapes(slide.shapes):
            box = shape_box(shape)
            if box["width"] <= 0 or box["height"] <= 0:
                continue
            right = box["left"] + box["width"]
            bottom = box["top"] + box["height"]
            if box["left"] < -0.03 or box["top"] < -0.03 or right > sw_in + 0.03 or bottom > sh_in + 0.03:
                issues.append({"slide": index, "shape": shape.name, "kind": "outside_slide",
                               "severity": "high", "box": box,
                               "detail": "shape extends outside the slide canvas"})
            if getattr(shape, "has_text_frame", False) and shape.text_frame.text.strip():
                default_pt = 30.0 if shape is title_shape(slide) else 18.0
                est = estimate_tf_height_in(shape.text_frame, box["width"], default_pt=default_pt)
                if est > box["height"] * 1.06:
                    issues.append({"slide": index, "shape": shape.name, "kind": "text_overflow_estimate",
                                   "severity": "medium", "box": box,
                                   "estimated_height": round(est, 2),
                                   "detail": "estimated text height %.2fin exceeds box %.2fin" % (est, box["height"])})
            try:
                if getattr(shape, "has_table", False):
                    rows = len(shape.table.rows)
                    need = rows * 0.32 + 0.1
                    if need > box["height"] * 1.1:
                        issues.append({"slide": index, "shape": shape.name, "kind": "table_height_estimate",
                                       "severity": "medium", "box": box,
                                       "estimated_height": round(need, 2),
                                       "detail": "table may grow beyond its frame"})
            except Exception:  # noqa: BLE001
                pass
            try:
                if shape.shape_type == MSO_SHAPE_TYPE.PICTURE and not any(
                        [shape.crop_left, shape.crop_right, shape.crop_top, shape.crop_bottom]):
                    iw, ih = shape.image.size
                    intrinsic = iw / float(ih)
                    actual = box["width"] / box["height"] if box["height"] else 0
                    if actual and abs(actual - intrinsic) / intrinsic > 0.03:
                        issues.append({"slide": index, "shape": shape.name, "kind": "image_aspect_mismatch",
                                       "severity": "info", "box": box,
                                       "intrinsic_ratio": round(intrinsic, 3),
                                       "display_ratio": round(actual, 3),
                                       "detail": "picture is displayed with a different aspect ratio (may be intentional)"})
            except Exception:  # noqa: BLE001
                pass
    high = [i for i in issues if i["severity"] == "high"]
    medium = [i for i in issues if i["severity"] == "medium"]
    return {"issues": issues, "high": len(high), "medium": len(medium),
            "checked_slides": len(prs.slides), "pass": len(high) == 0}


# ---------------------------------------------------------------------------
# tables -> numeric columns
# ---------------------------------------------------------------------------

def parse_number(raw):
    if raw is None:
        return None
    text = str(raw).strip().replace(",", "").replace("，", "").replace(" ", "")
    if not text:
        return None
    m = re.fullmatch(r"([+\-]?\d+(?:\.\d+)?)\s*(%|‰)?", text)
    if not m:
        return None
    value = float(m.group(1))
    return value, (m.group(2) or "")


def numeric_table(table):
    headers = [one_line(str(h)) for h in table.get("headers", [])]
    rows = table.get("rows", [])
    if not headers or not rows:
        return None
    columns = []
    for ci, header in enumerate(headers):
        values = []
        unit = ""
        for row in rows:
            if ci >= len(row):
                continue
            parsed = parse_number(row[ci])
            if parsed is not None:
                values.append({"raw": str(row[ci]).strip(), "value": parsed[0], "unit": parsed[1]})
                if parsed[1]:
                    unit = parsed[1]
        m = re.search(r"[（(]\s*(%|‰)\s*[）)]", header)
        if m:
            unit = m.group(1)
        columns.append({"index": ci, "name": header, "values": values, "unit": unit,
                        "coverage": len(values) / float(max(1, len(rows)))})
    label_cols = [c for c in columns if len(c["values"]) < max(1, len(rows) * 0.5)]
    value_cols = [c for c in columns if len(c["values"]) >= max(2, len(rows) * 0.6)]
    if not value_cols or not label_cols:
        return None
    label_col = label_cols[0]
    axis_re = re.compile(r"^(?:year|years|date|time|id|no\.?|index|序号|编号|年份|年度|年|时间)$", re.I)
    preferred = [c for c in value_cols if not axis_re.match(c["name"].strip())]
    value_col = (preferred or value_cols)[0]
    n = min(len(rows), 10)
    categories = []
    values = []
    raws = []
    for row in rows[:n]:
        label = str(row[label_col["index"]]).strip() if label_col["index"] < len(row) else ""
        raw = str(row[value_col["index"]]).strip() if value_col["index"] < len(row) else ""
        parsed = parse_number(raw)
        if parsed is None:
            continue
        categories.append(truncate(label or raw, 18))
        values.append(parsed[0])
        raws.append(raw)
    if len(values) < 2:
        return None
    return {
        "label_column": label_col["name"],
        "value_column": value_col["name"],
        "unit": value_col["unit"],
        "categories": categories,
        "values": values,
        "raw_values": raws,
        "rows_used": len(values),
        "rows_total": len(rows),
        "truncated": len(rows) > n,
    }


# ---------------------------------------------------------------------------
# native (shape-based) charts - editable, no external dependency
# ---------------------------------------------------------------------------

def _set_fill(shape, rgb):
    try:
        shape.fill.solid()
        from pptx.dml.color import RGBColor
        shape.fill.fore_color.rgb = RGBColor.from_string(str(rgb).upper().lstrip("#"))
    except Exception:  # noqa: BLE001
        pass


def _set_line(shape, rgb=None, width_pt=None):
    try:
        if rgb is None:
            shape.line.fill.background()
        else:
            from pptx.dml.color import RGBColor
            shape.line.color.rgb = RGBColor.from_string(str(rgb).upper().lstrip("#"))
            if width_pt:
                shape.line.width = Pt(width_pt)
    except Exception:  # noqa: BLE001
        pass


def _textbox(slide, text, left, top, width, height, size=10, bold=False,
             color=None, theme=None, ea=None, align=None, anchor=None):
    box = slide.shapes.add_textbox(Inches(left), Inches(top), Inches(width), Inches(height))
    tf = box.text_frame
    tf.word_wrap = True
    try:
        tf.margin_left = Inches(0.02)
        tf.margin_right = Inches(0.02)
        tf.margin_top = Inches(0.01)
        tf.margin_bottom = Inches(0.01)
    except Exception:  # noqa: BLE001
        pass
    set_paragraphs(tf, [{"text": text, "size": size, "bold": bold, "color": color,
                         "align": align}], theme_font=theme, theme_ea=ea)
    if anchor:
        try:
            tf.vertical_anchor = anchor
        except Exception:  # noqa: BLE001
            pass
    return box


def add_native_chart(slide, data, box, number=1, theme=None, caption_source="", lang="zh"):
    """Draw a real, editable bar/line chart from actual numeric data."""
    accents = (theme or {}).get("accents") or ["4472C4", "ED7D31", "A5A5A5"]
    font = (theme or {}).get("minor_latin") or "Calibri"
    ea = (theme or {}).get("minor_ea") or ""
    dark = (theme or {}).get("dark") or "000000"
    cats = data["categories"]
    vals = data["values"]
    unit = data.get("unit") or ""
    horizontal = len(cats) > 6 or max([len(str(c)) for c in cats] or [0]) > 12
    kind = "bar" if not _looks_ordered(cats) else "line"
    if horizontal:
        kind = "bar"
    left, top, width, height = box["left"], box["top"], box["width"], box["height"]
    chart_h = max(0.8, height - 0.55)
    title = (("图%d" % number) if lang == "zh" else ("Figure %d" % number))
    _textbox(slide, title + "｜" + data["value_column"], left, top, width, 0.28,
             size=10, bold=True, color=dark, theme=font, ea=ea)
    top = top + 0.32
    if kind == "line":
        _draw_line_chart(slide, cats, vals, left, top, width, chart_h, unit, accents, font, ea, dark)
    else:
        _draw_bar_chart(slide, cats, vals, left, top, width, chart_h, unit, accents, font, ea, dark,
                        horizontal=horizontal)
    caption = ("数据：" + data["label_column"] + " / " + data["value_column"]
               if lang == "zh" else "Data: " + data["label_column"] + " / " + data["value_column"])
    if data.get("truncated"):
        caption += ("（仅显示前%d项，完整数据见来源）" % data["rows_used"] if lang == "zh"
                    else " (first %d rows shown)" % data["rows_used"])
    if caption_source:
        caption += "；" + caption_source if lang == "zh" else "; " + caption_source
    _textbox(slide, caption, left, box["top"] + box["height"] - 0.26, width, 0.26,
             size=8, color="666666", theme=font, ea=ea)
    return {"kind": kind, "number": number, "value_column": data["value_column"],
            "unit": unit, "rows_used": data["rows_used"], "rows_total": data["rows_total"],
            "truncated": data["truncated"], "categories": cats, "values": vals,
            "raw_values": data["raw_values"], "caption_source": caption_source, "box": box}


def _looks_ordered(cats):
    nums = []
    for c in cats:
        m = re.fullmatch(r"\s*(\d{1,4})\s*(?:年|年份|Q[1-4]|月)?\s*", str(c), re.I)
        if m:
            nums.append(int(m.group(1)))
    return len(nums) == len(cats) and len(nums) >= 3 and all(nums[i] < nums[i + 1] for i in range(len(nums) - 1))


def _value_label(value, unit):
    text = ("%g" % value)
    return text + (unit or "")


def _draw_bar_chart(slide, cats, vals, left, top, width, height, unit, accents, font, ea, dark, horizontal=False):
    lo = min(0.0, min(vals))
    hi = max(0.0, max(vals))
    span = (hi - lo) or 1.0
    if horizontal:
        label_w = min(2.2, max(0.8, width * 0.32))
        plot_l = left + label_w
        plot_w = max(0.4, width - label_w - 0.45)
        plot_t = top + 0.05
        plot_h = height - 0.1
        n = len(vals)
        bh = plot_h / max(1, n) * 0.62
        gap = plot_h / max(1, n)
        zero_x = plot_l + (0.0 - lo) / span * plot_w
        for i, (cat, val) in enumerate(zip(cats, vals)):
            y = plot_t + i * gap + (gap - bh) / 2
            if val >= 0:
                x = zero_x
                w = (val / span) * plot_w
            else:
                x = zero_x - (abs(val) / span) * plot_w
                w = (abs(val) / span) * plot_w
            bar = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(x), Inches(y),
                                         Inches(max(0.01, w)), Inches(bh))
            _set_fill(bar, accents[i % len(accents)])
            _set_line(bar, None)
            _textbox(slide, str(cat), left, y, label_w - 0.05, bh, size=8, color=dark, theme=font, ea=ea,
                     align=PP_ALIGN.RIGHT)
            label = _value_label(val, unit)
            if val >= 0:
                _textbox(slide, label, x + max(0.0, w) + 0.02, y, 0.7, bh, size=8, color=dark,
                         theme=font, ea=ea)
            else:
                _textbox(slide, label, x - 0.72, y, 0.7, bh, size=8, color=dark, theme=font, ea=ea,
                         align=PP_ALIGN.RIGHT)
        axis_x = zero_x
        line = slide.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, Inches(axis_x), Inches(plot_t),
                                          Inches(axis_x), Inches(plot_t + plot_h))
        _set_line(line, dark, 0.75)
    else:
        label_h = 0.42
        plot_l = left + 0.42
        plot_w = max(0.4, width - 0.55)
        plot_t = top + 0.08
        plot_h = max(0.4, height - label_h - 0.12)
        n = len(vals)
        slot = plot_w / max(1, n)
        bw = slot * 0.58
        zero_y = plot_t + (hi / span) * plot_h
        for i, (cat, val) in enumerate(zip(cats, vals)):
            x = plot_l + i * slot + (slot - bw) / 2
            h = abs(val) / span * plot_h
            y = zero_y - h if val >= 0 else zero_y
            bar = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(x), Inches(y), Inches(bw), Inches(max(0.01, h)))
            _set_fill(bar, accents[i % len(accents)])
            _set_line(bar, None)
            _textbox(slide, _value_label(val, unit), x - 0.1, y - 0.24, bw + 0.2, 0.22,
                     size=8, color=dark, theme=font, ea=ea, align=PP_ALIGN.CENTER)
            _textbox(slide, str(cat), x - 0.12, plot_t + plot_h + 0.02, bw + 0.24, label_h,
                     size=8, color=dark, theme=font, ea=ea, align=PP_ALIGN.CENTER)
        axis = slide.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, Inches(plot_l), Inches(zero_y),
                                          Inches(plot_l + plot_w), Inches(zero_y))
        _set_line(axis, dark, 0.75)


def _draw_line_chart(slide, cats, vals, left, top, width, height, unit, accents, font, ea, dark):
    lo = min(vals)
    hi = max(vals)
    if hi == lo:
        hi = lo + 1.0
    pad = (hi - lo) * 0.12
    lo -= pad
    hi += pad
    plot_l = left + 0.42
    plot_w = max(0.4, width - 0.55)
    plot_t = top + 0.12
    plot_h = max(0.4, height - 0.6)
    n = len(vals)
    points = []
    for i, val in enumerate(vals):
        x = plot_l + (plot_w * i / max(1, n - 1))
        y = plot_t + (hi - val) / (hi - lo) * plot_h
        points.append((x, y))
    for i in range(len(points) - 1):
        line = slide.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, Inches(points[i][0]), Inches(points[i][1]),
                                          Inches(points[i + 1][0]), Inches(points[i + 1][1]))
        _set_line(line, accents[0], 2.0)
    for i, (x, y) in enumerate(points):
        dot = slide.shapes.add_shape(MSO_SHAPE.OVAL, Inches(x - 0.05), Inches(y - 0.05), Inches(0.1), Inches(0.1))
        _set_fill(dot, accents[0])
        _set_line(dot, dark, 0.5)
        _textbox(slide, _value_label(vals[i], unit), x - 0.28, y - 0.26, 0.56, 0.2,
                 size=8, color=dark, theme=font, ea=ea, align=PP_ALIGN.CENTER)
        _textbox(slide, str(cats[i]), x - 0.28, plot_t + plot_h + 0.04, 0.56, 0.3,
                 size=8, color=dark, theme=font, ea=ea, align=PP_ALIGN.CENTER)
    axis = slide.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, Inches(plot_l), Inches(plot_t + plot_h),
                                      Inches(plot_l + plot_w), Inches(plot_t + plot_h))
    _set_line(axis, dark, 0.75)


# ---------------------------------------------------------------------------
# native table rendering
# ---------------------------------------------------------------------------

def add_native_table(slide, headers, rows, box, theme=None, font_size=10, max_rows=8):
    headers = [one_line(str(h)) for h in headers][:6]
    cols = len(headers)
    if cols == 0:
        return None
    rows = [[str(c) for c in row][:cols] for row in rows[:max_rows]]
    n_rows = len(rows) + 1
    frame = slide.shapes.add_table(n_rows, cols, Inches(box["left"]), Inches(box["top"]),
                                   Inches(box["width"]), Inches(box["height"]))
    table = frame.table
    for ci, header in enumerate(headers):
        cell = table.cell(0, ci)
        set_cell_text(cell, header)
        for p in cell.text_frame.paragraphs:
            for r in p.runs:
                try:
                    r.font.bold = True
                    r.font.size = Pt(font_size)
                except Exception:  # noqa: BLE001
                    pass
    for ri, row in enumerate(rows, 1):
        for ci in range(cols):
            cell = table.cell(ri, ci)
            set_cell_text(cell, row[ci] if ci < len(row) else "")
            for p in cell.text_frame.paragraphs:
                for r in p.runs:
                    try:
                        r.font.size = Pt(font_size)
                    except Exception:  # noqa: BLE001
                        pass
    return {"kind": "table", "headers": headers, "rows": rows,
            "rows_total": len(rows), "truncated": len(rows) >= max_rows, "box": box}
