"""Render freshly saved files. Keep estimates distinct from Office measurements."""
import os
import json
import shutil
import subprocess
import tempfile
from pathlib import Path
from hashlib import sha256
import pptx_utils as P
import placement


def lineage(layout):
    from pptx.opc.constants import RELATIONSHIP_TYPE as RT
    master = layout.slide_master
    theme = master.part.part_related_by(RT.THEME)
    return {key: sha256(part.blob).hexdigest() for key,part in
            [('layout',layout.part), ('master',master.part), ('theme',theme)]}


def export(path, deck, reports):
    root = path.parent
    dest = root / 'render'
    dest.mkdir(exist_ok=True)
    errors = []
    with tempfile.TemporaryDirectory(dir=root) as temp:
        folder = Path(temp).resolve()
        if os.name == 'nt':
            try:
                cmd = Path(__file__).with_name("render_windows.txt").read_text(encoding="utf8")
                subprocess.run(["powershell.exe","-NoProfile","-NonInteractive","-Command",cmd],
                               capture_output=True, check=True,timeout=90,
                               env=dict(os.environ,R7_DECK=str(path.resolve()),R7_FOLDER=str(folder)))
                data = json.loads((folder/"bounds.json").read_text(encoding="utf-8-sig"))
                if len(data["pages"]) != len(deck.slides):
                    raise ValueError("PowerPoint slide count mismatch")
                previews = []
                for page, report in zip(data["pages"],reports):
                    name = page["file"]
                    if not (folder/name).stat().st_size:
                        raise ValueError("Empty PowerPoint export")
                    shutil.copyfile(folder/name,dest/name)
                    previews.append(dict(path="render/"+name,format="png",kind="real_render"))
                    report["office_bounds"] = page["frames"]
                return previews, "PowerPoint "+data["version"], errors
            except Exception as exc:
                errors.append("PowerPoint export failed: "+str(getattr(exc,"stderr",None) or type(exc).__name__)[:300])
        pdf = P.render_deck_pdf(str(path.resolve()),str(folder))
        if pdf.get("ok") and Path(pdf["pdf"]).stat().st_size:
            shutil.copyfile(pdf["pdf"],dest/"adapted.pdf")
            return [dict(path="render/adapted.pdf",format="pdf",kind="real_render")], "LibreOffice", errors
        errors.append(pdf.get("error","PDF export failed"))
    previews = []
    (root/"preview").mkdir(exist_ok=True)
    for i in range(len(deck.slides)):
        name = f"preview/slide_{i+1:02d}.png"
        if P.render_approx_png(deck,i,str(root/name)).get("ok"):
            previews.append(dict(path=name,format="png",kind="approximate_layout_preview"))
    return previews,"approximate",errors


def check(path, reports, page, floor, source):
    from case_evidence import pictures, notes, lines
    path = Path(path)
    problems = []
    for attempt in range(3):
        deck = P.open_deck(str(path))
        previews, renderer, errors = export(path,deck,reports)
        changed = False
        if not renderer.startswith("PowerPoint"):
            break
        for slide, report in zip(deck.slides,reports):
            spills = {f["id"]:f["spill_pt"] for f in report["office_bounds"] if f["spill_pt"]>1}
            for shape in P.all_text_shapes(slide):
                if shape.shape_id not in spills or attempt==2:
                    continue
                runs = [r for p in shape.text_frame.paragraphs for r in p.runs if r.font.size]
                if runs and runs[0].font.size.pt>floor:
                    before = runs[0].font.size.pt
                    after = max(floor, int(before*.92))
                    for run in runs:
                        run.font.size = P.Pt(after)
                    report.setdefault("corrections",[]).append(dict(id=shape.shape_id,spill_pt=spills[shape.shape_id],
                                                                   before_pt=before,after_pt=after))
                    changed = True
        if not changed:
            break
        deck.save(str(path))
    if renderer == "approximate":
        problems.append("No real Office render. Review estimated previews.")
    if P.slide_size_in(deck)!=page:
        problems.append("Slide size changed")
    for i,(src,slide,report) in enumerate(zip(source.slides,deck.slides,reports),1):
        report["geometry"] = placement.audit(slide,page)
        issues = report["geometry"]["issues"][:]
        try:
            report["inheritance_match"] = lineage(slide.slide_layout)==report["template_hashes"]
            if not report["inheritance_match"]:
                issues.append("Layout/master/theme differs")
            if pictures(src)!=pictures(slide) or lines(src)-lines(slide) or notes(src)!=notes(slide):
                issues.append("Image, text or note mismatch")
            if any(s.has_table or s.has_chart or P.shape_kind(s)=="GROUP" for s in src.shapes):
                issues.append("Inspect unsupported table/chart/group")
        except Exception as exc:
            issues.append("Incomplete readback: "+str(exc))
        if renderer.startswith("PowerPoint"):
            if any(f["spill_pt"]>1 for f in report["office_bounds"]):
                issues.append("PowerPoint text exceeds frame")
            if len(report["office_bounds"])!=len(report.get("frames",[])):
                issues.append("PowerPoint frame count differs")
        problems.extend(f"Slide {i}: {s}" for s in issues)
    return deck, previews, problems, dict(renderer=renderer,errors=errors)
