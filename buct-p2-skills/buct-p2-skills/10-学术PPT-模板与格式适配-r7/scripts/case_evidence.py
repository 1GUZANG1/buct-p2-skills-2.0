"""Attach source locators and read-back evidence to a case-bound adaptation."""
from collections import Counter
from hashlib import sha256
from pathlib import Path

import pptx_utils as P
from verify_contract import extract_contract, get_case_id, load_json


def notes(slide):
    frame = slide.notes_slide.notes_text_frame if slide.has_notes_slide else None
    return frame.text if frame is not None else ""


def pictures(slide):
    return [sha256(s.image.blob).hexdigest() for s in slide.shapes
            if s._element.tag.endswith("}pic")]


def lines(slide):
    return Counter(line.strip() for s in P.all_text_shapes(slide)
                   for line in s.text.splitlines() if line.strip())


def attach(result, case_path, deck_path, source, output):
    case = load_json(case_path)
    root = Path(case_path).parent.resolve()
    problems = result["problems"]
    result.update(case_id=get_case_id(case), pptx_path="adapted.pptx",
                  evidence_map=[], speaker_notes=[])
    if result["case_id"] is None:
        problems.append("No readable case identifier")
    try:
        name = Path(deck_path).resolve().relative_to(root).as_posix()
    except ValueError:
        name = Path(deck_path).name
    # A literal match is a locator only, never a judgement of scientific support.
    index = {}
    for path in sorted(root.glob("*.txt")):
        try:
            if path.stat().st_size <= 2000000:
                for num, line in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), 1):
                    if line.strip():
                        index.setdefault(line.strip(), (path.name, num))
        except (OSError, UnicodeError):
            continue
    for i, (src, dst) in enumerate(zip(source.slides, output.slides), 1):
        row = dict(source_file=name, source_slide=i, target_slide=i,
                   layout=dst.slide_layout.name, title=P.shape_text(src.shapes.title))
        if row["title"] in index:
            file, line = index[row["title"]]
            row["title_match"] = dict(file=file, line=line, quote=row["title"])
        result["speaker_notes"].append("")
        try:
            result["speaker_notes"][-1] = notes(dst)
            row["missing_lines"] = list((lines(src) - lines(dst)).elements())
            row["source_images"] = pictures(src)
            row["output_images"] = pictures(dst)
            row["notes_match"] = notes(src) == result["speaker_notes"][-1]
            row["unsupported"] = [P.shape_kind(s) for s in src.shapes
                                  if s.has_table or s.has_chart or P.shape_kind(s) == "GROUP"]
            if (row["missing_lines"] or row["unsupported"] or not row["notes_match"]
                    or Counter(row["source_images"]) != Counter(row["output_images"])):
                problems.append(f"Slide {i}: check content differences in evidence_map")
        except Exception as exc:
            problems.append(f"Slide {i}: incomplete comparison ({exc})")
        result["evidence_map"].append(row)
    fields, _ = extract_contract(case)
    missing = [f for f in fields if f not in result]
    if missing:
        problems.append("Unmapped contract fields for agent review: " + ", ".join(missing))
    if problems:
        result["status"] = "partial"
    result["change_records"].append(dict(step="readback", pages=len(result["evidence_map"]),
                                         issues=len(problems)))
