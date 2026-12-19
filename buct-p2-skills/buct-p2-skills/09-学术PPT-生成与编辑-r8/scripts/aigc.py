"""aigc.py - mandatory AIGC labels for generated/edited PPTX files.

Two labels are applied:
* explicit: a small text box named ``AIGC-Label`` at the bottom of a targeted or final
  slide, text exactly ``内容由AI大模型生成，请仔细甄别``;
* implicit: ``docProps/custom.xml`` property ``AIGC`` whose ``vt:lpwstr`` holds
  the exact flat JSON payload required by the platform, with the content type
  and package relationship registered.

The label shape is excluded from deck semantic hashes (see deckops) so it does
not mask or fake a content change; verification checks it explicitly.
"""

import json
import os
import re
import shutil
import sys
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))

from core import ensure_dir, sha256_bytes, sha256_file

AIGC_LABEL_TEXT = "内容由AI大模型生成，请仔细甄别"
AIGC_LABEL_SHAPE_NAME = "AIGC-Label"

AIGC_PAYLOAD = {
    "Label": "1",
    "ContentProducer": "011191110108700000458B10009",
    "ProduceID": "4p82p4q_93ca285amtp6rjwr_1",
    "ReservedCode1": "56d02f4efb787c4418298afb7fc9b044fe34551dcabcb014c09c27a6eb665d7a",
    "ContentPropagator": "011191110108700000458B10009",
    "PropagateID": "4p82p4q_93ca285amtp6rjwr_1",
    "ReservedCode2": "56d02f4efb787c4418298afb7fc9b044fe34551dcabcb014c09c27a6eb665d7a",
}
AIGC_JSON = json.dumps(AIGC_PAYLOAD, ensure_ascii=False, separators=(",", ":"))

CUSTOM_NS = "http://schemas.openxmlformats.org/officeDocument/2006/custom-properties"
VT_NS = "http://schemas.openxmlformats.org/officeDocument/2006/docPropsVTypes"
REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
CT_NS = "http://schemas.openxmlformats.org/package/2006/content-types"
CUSTOM_REL_TYPE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/custom-properties"
CUSTOM_CT = "application/vnd.openxmlformats-officedocument.custom-properties+xml"


# ---------------------------------------------------------------------------
# explicit label (slide level)
# ---------------------------------------------------------------------------

def add_explicit_label(prs, text=AIGC_LABEL_TEXT, target=None):
    """Use the target slide for edits and last slide for generation. Returns a small report."""
    if prs is None or len(prs.slides) == 0:
        return {"added": False, "present": False, "reason": "deck has no slides"}
    slide = target if target is not None else prs.slides[-1]
    if target is not None and any(s.has_text_frame and s.text == text
                                  for page in prs.slides for s in page.shapes):
        return {"added": False, "present": True}
    for shape in slide.shapes:
        if getattr(shape, "name", "") == AIGC_LABEL_SHAPE_NAME:
            try:
                if shape.has_text_frame:
                    shape.text_frame.text = text
            except Exception:  # noqa: BLE001
                pass
            return {"added": False, "present": True, "shape": AIGC_LABEL_SHAPE_NAME}
        try:
            if shape.has_text_frame and text in shape.text_frame.text:
                return {"added": False, "present": True, "shape": getattr(shape, "name", "")}
        except Exception:  # noqa: BLE001
            continue
    try:
        from pptx.util import Inches, Pt
        from pptx.dml.color import RGBColor
        from pptx.enum.text import PP_ALIGN, MSO_ANCHOR
        sw = prs.slide_width
        sh = prs.slide_height
        width = min(Inches(4.9), sw - Inches(0.6))
        height = Inches(0.22)
        box = slide.shapes.add_textbox(Inches(0.32), sh - height - Inches(0.06), width, height)
        box.name = AIGC_LABEL_SHAPE_NAME
        try:
            box._element.nvSpPr.cNvPr.set("descr", "AIGC explicit label")
        except Exception:  # noqa: BLE001
            pass
        tf = box.text_frame
        tf.word_wrap = False
        tf.margin_left = 0
        tf.margin_right = 0
        tf.margin_top = 0
        tf.margin_bottom = 0
        tf.vertical_anchor = MSO_ANCHOR.BOTTOM
        p = tf.paragraphs[0]
        p.alignment = PP_ALIGN.LEFT
        run = p.add_run()
        run.text = text
        run.font.size = Pt(8)
        run.font.color.rgb = RGBColor(0x7F, 0x7F, 0x7F)
        return {"added": True, "present": True, "shape": AIGC_LABEL_SHAPE_NAME}
    except Exception as exc:  # noqa: BLE001
        return {"added": False, "present": False, "error": "%s: %s" % (type(exc).__name__, exc)}


def remove_explicit_label(prs):
    """Remove label shapes (used before moving the label to a new last slide)."""
    removed = 0
    if prs is None:
        return 0
    for slide in prs.slides:
        for shape in list(slide.shapes):
            if getattr(shape, "name", "") == AIGC_LABEL_SHAPE_NAME:
                try:
                    sp = shape._element
                    sp.getparent().remove(sp)
                    removed += 1
                except Exception:  # noqa: BLE001
                    pass
    return removed


def has_explicit_label(pptx_path):
    try:
        from pptx import Presentation
        prs = Presentation(str(pptx_path))
        if len(prs.slides) == 0:
            return False, "deck has no slides"
        for i, slide in enumerate(prs.slides, 1):
            for shape in slide.shapes:
                if shape.has_text_frame and AIGC_LABEL_TEXT in shape.text_frame.text:
                    return True, "label text found on slide %d" % i
        return False, "label text missing"
    except Exception as exc:  # noqa: BLE001
        return False, "%s: %s" % (type(exc).__name__, exc)


# ---------------------------------------------------------------------------
# implicit metadata (package level)
# ---------------------------------------------------------------------------

def _custom_xml(existing=None):
    if existing:
        try:
            return _append_property(existing)
        except Exception:  # noqa: BLE001
            pass
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        '<Properties xmlns="%s" xmlns:vt="%s">'
        '<property fmtid="{D5CDD505-2E9C-101B-9397-08002B2CF9AE}" pid="2" name="AIGC">'
        '<vt:lpwstr>%s</vt:lpwstr></property>'
        '</Properties>' % (CUSTOM_NS, VT_NS, escape(AIGC_JSON))
    ).encode("utf-8")


def _append_property(xml_bytes):
    """Add/replace the AIGC property while keeping other properties.

    Implemented with regex rather than a full XML rewrite so unknown vendor
    namespaces and prefixes survive byte-for-byte as much as possible.
    """
    text = xml_bytes.decode("utf-8", "replace")
    prop_re = re.compile(
        r'<(?P<p>[A-Za-z0-9_]+:)?property\b(?P<attrs>[^>]*?)\bname\s*=\s*["\']AIGC["\'][^>]*>.*?</(?P=p)?property>',
        re.S,
    )
    new_prop = (
        '<property fmtid="{D5CDD505-2E9C-101B-9397-08002B2CF9AE}" pid="2" name="AIGC">'
        '<vt:lpwstr>%s</vt:lpwstr></property>' % escape(AIGC_JSON)
    )
    if prop_re.search(text):
        return prop_re.sub(new_prop, text, count=1).encode("utf-8")
    close = re.search(r"</(?:[A-Za-z0-9_]+:)?Properties>\s*$", text)
    if not close:
        raise ValueError("custom.xml has no closing Properties element")
    return (text[:close.start()] + new_prop + text[close.start():]).encode("utf-8")


def _ensure_content_type(xml_bytes):
    text = xml_bytes.decode("utf-8", "replace")
    if 'PartName="/docProps/custom.xml"' in text or "PartName='/docProps/custom.xml'" in text:
        return xml_bytes
    override = ('<Override PartName="/docProps/custom.xml" ContentType="%s"/>' % CUSTOM_CT)
    m = re.search(r"</Types>\s*$", text)
    if not m:
        raise ValueError("[Content_Types].xml has no closing Types element")
    return (text[:m.start()] + override + text[m.start():]).encode("utf-8")


def _ensure_relationship(xml_bytes):
    text = xml_bytes.decode("utf-8", "replace")
    if 'Type="%s"' % CUSTOM_REL_TYPE in text or "Target=\"docProps/custom.xml\"" in text:
        return xml_bytes
    ids = set(re.findall(r'\bId\s*=\s*["\']([^"\']+)["\']', text))
    n = 1
    while "rIdCustom%d" % n in ids:
        n += 1
    rel = ('<Relationship Id="rIdCustom%d" Type="%s" Target="docProps/custom.xml"/>'
           % (n, CUSTOM_REL_TYPE))
    m = re.search(r"</Relationships>\s*$", text)
    if not m:
        raise ValueError(".rels has no closing Relationships element")
    return (text[:m.start()] + rel + text[m.start():]).encode("utf-8")


def inject_metadata(pptx_path):
    """Atomically add docProps/custom.xml and its registrations."""
    path = Path(pptx_path)
    if not path.exists():
        return {"ok": False, "error": "file not found", "path": str(path)}
    tmp = path.with_suffix(path.suffix + ".aigc.tmp")
    try:
        with zipfile.ZipFile(path, "r") as zin:
            infos = zin.infolist()
            data = {info.filename: zin.read(info.filename) for info in infos}
        if "docProps/custom.xml" in data:
            data["docProps/custom.xml"] = _custom_xml(data["docProps/custom.xml"])
        else:
            data["docProps/custom.xml"] = _custom_xml(None)
        if "[Content_Types].xml" not in data or "_rels/.rels" not in data:
            return {"ok": False, "error": "not an OOXML package", "path": str(path)}
        data["[Content_Types].xml"] = _ensure_content_type(data["[Content_Types].xml"])
        data["_rels/.rels"] = _ensure_relationship(data["_rels/.rels"])
        order = [i.filename for i in infos]
        if "docProps/custom.xml" not in order:
            # place after core/app props when possible, else before the first ppt/ entry
            insert_at = len(order)
            for i, name in enumerate(order):
                if name.startswith("ppt/"):
                    insert_at = i
                    break
            order.insert(insert_at, "docProps/custom.xml")
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zout:
            for name in order:
                info = zipfile.ZipInfo(name)
                info.compress_type = zipfile.ZIP_DEFLATED
                # deterministic timestamp for the new part; keep the original for others
                info.date_time = (2020, 1, 1, 0, 0, 0) if name == "docProps/custom.xml" else (2020, 1, 1, 0, 0, 0)
                info.external_attr = 0o600 << 16
                zout.writestr(info, data[name])
        os.replace(tmp, path)
        ok, payload, err = read_metadata(path)
        return {"ok": bool(ok), "path": str(path), "payload": payload, "error": err,
                "sha256": sha256_file(path)}
    except Exception as exc:  # noqa: BLE001
        try:
            if tmp.exists():
                tmp.unlink()
        except Exception:  # noqa: BLE001
            pass
        return {"ok": False, "error": "%s: %s" % (type(exc).__name__, exc), "path": str(path)}


def read_metadata(pptx_path):
    try:
        with zipfile.ZipFile(str(pptx_path), "r") as z:
            if "docProps/custom.xml" not in z.namelist():
                return False, {}, "docProps/custom.xml missing"
            text = z.read("docProps/custom.xml").decode("utf-8", "replace")
    except Exception as exc:  # noqa: BLE001
        return False, {}, "%s: %s" % (type(exc).__name__, exc)
    m = re.search(
        r'<(?P<p>[A-Za-z0-9_]+:)?property\b[^>]*\bname\s*=\s*["\']AIGC["\'][^>]*>(.*?)</(?P=p)?property>',
        text, re.S,
    )
    if not m:
        return False, {}, "AIGC property missing"
    inner = m.group(2)
    lm = re.search(r"<(?P<p>[A-Za-z0-9_]+:)?lpwstr[^>]*>(.*?)</(?P=p)?lpwstr>", inner, re.S)
    if not lm:
        return False, {}, "vt:lpwstr missing"
    raw = lm.group(2)
    try:
        import html
        payload = json.loads(html.unescape(raw.strip()))
    except Exception as exc:  # noqa: BLE001
        return False, {}, "payload is not valid JSON: %s" % exc
    if not isinstance(payload, dict):
        return False, payload, "payload is not an object"
    expected = {"Label", "ContentProducer", "ProduceID", "ReservedCode1",
                "ContentPropagator", "PropagateID", "ReservedCode2"}
    if set(payload.keys()) != expected:
        return False, payload, "payload keys differ: %s" % sorted(payload.keys())
    if "AIGC" in payload:
        return False, payload, "payload must not nest an AIGC field"
    if payload != AIGC_PAYLOAD:
        return False, payload, "payload values differ from the required constant"
    return True, payload, ""


def check_aigc(pptx_path):
    ok_meta, payload, err = read_metadata(pptx_path)
    ok_label, label_detail = has_explicit_label(pptx_path)
    problems = []
    if not ok_meta:
        problems.append("metadata: " + (err or "invalid"))
    if not ok_label:
        problems.append("explicit label: " + label_detail)
    return {
        "metadata_ok": ok_meta,
        "explicit_label_ok": ok_label,
        "payload": payload,
        "label_detail": label_detail,
        "problems": problems,
        "ok": ok_meta and ok_label,
    }


def ensure_aigc(pptx_path, prs=None):
    """Apply the explicit label (if a presentation object is given) + metadata."""
    report = {"explicit": None, "metadata": None, "ok": False}
    if prs is not None:
        report["explicit"] = add_explicit_label(prs)
    report["metadata"] = inject_metadata(pptx_path)
    check = check_aigc(pptx_path)
    report["check"] = check
    report["ok"] = bool(check.get("ok"))
    return report


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(description="Add/check AIGC labels on a PPTX")
    ap.add_argument("deck")
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args(argv)
    if args.check:
        print(json.dumps(check_aigc(args.deck), ensure_ascii=False, indent=2))
        return 0 if check_aigc(args.deck).get("ok") else 3
    print(json.dumps(inject_metadata(args.deck), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
