"""Slide-local rectangular packing in inches. Preserve the template's native placeholders."""
from io import BytesIO
from itertools import combinations
from math import ceil
import pptx_utils as P

GAP = .16


def rect(s):
    vals = s.left, s.top, s.width, s.height
    if None in vals:
        return None
    x, y, w, h = (a / 914400 for a in vals)
    return x, y, x+w, y+h


def inside(box, page):
    return box and 0 <= box[0] < box[2] <= page[0] and 0 <= box[1] < box[3] <= page[1]


def overlaps(a, b):
    return max(a[0],b[0]) < min(a[2],b[2]) and max(a[1],b[1]) < min(a[3],b[3])


def geometry(box):
    x, y, r, b = box
    return tuple(P.Inches(v) for v in (x, y, r-x, b-y))


def visible(slide):
    return [s for s in slide.shapes if not s.is_placeholder or P.shape_text(s).strip()
            or s._element.tag.endswith('}pic')]


def ornaments(slide, page):
    for parent in (slide.slide_layout, slide.slide_layout.slide_master):
        for s in parent.shapes:
            box = rect(s)
            if not s.is_placeholder and box:
                if not P.shape_text(s) and box[2]-box[0] >= page[0]*.98 and box[3]-box[1] >= page[1]*.98:
                    continue  # full-bleed background
                yield box


def audit(slide, page):
    boxes = [(s.shape_id, rect(s)) for s in visible(slide)]
    issues = [f"outside page {n}" for n, box in boxes if not inside(box, page)]
    issues.extend(f"overlap {n}/{m}" for (n,a),(m,b) in combinations(boxes,2)
                  if a and b and overlaps(a,b))
    for n, box in boxes:
        if box and any(overlaps(box, b) for b in ornaments(slide, page)):
            issues.append(f"inspect inherited artwork near {n}")
    return dict(boxes_in={str(n):box for n,box in boxes}, issues=issues)


def text_frame(slide, slot, box, value, role, rules, apply_font, report, center=False):
    from pptx.enum.text import MSO_AUTO_SIZE, MSO_ANCHOR, PP_ALIGN
    from pptx.oxml.xmlchemy import OxmlElement
    if slot is None:
        slot = slide.shapes.add_textbox(*geometry(box))
    else:
        slot.left, slot.top, slot.width, slot.height = geometry(box)
    tf = slot.text_frame
    tf.auto_size = MSO_AUTO_SIZE.NONE
    tf.word_wrap = True
    tf.margin_top = tf.margin_bottom = P.Pt(2)
    tf.margin_left = tf.margin_right = P.Pt(4)
    tf.vertical_anchor = MSO_ANCHOR.MIDDLE if center or role != "body" else MSO_ANCHOR.TOP
    tf.text = value
    for p in tf.paragraphs:
        p.space_before = p.space_after = P.Pt(0)
        p.line_spacing = 1.08
        p.alignment = PP_ALIGN.CENTER if center else PP_ALIGN.RIGHT if role == 'number' else PP_ALIGN.LEFT
        props = p._p.get_or_add_pPr()
        props.set("marL","0")
        props.set("indent","0")
        props.insert_element_before(OxmlElement('a:buNone'), 'a:tabLst','a:defRPr','a:extLst')
    color = dict(title="primary",body="text").get(role,"footer")
    size = rules.get(role+"_size", rules["caption_size"])
    apply_font(slot, size, rules["font_family"], rules["colors"].get(color), role=="title")
    report["frames"].append(dict(id=slot.shape_id, role=role, editable=True,
                                 placeholder=slot.placeholder_format.idx if slot.is_placeholder else None))


def cells(box, n, cols):
    x,y,r,b = box
    rows = ceil(n/cols)
    w,h = (r-x+GAP)/cols-GAP, (b-y+GAP)/rows-GAP
    for i in range(n):
        left,top = x+(i%cols)*(w+GAP), y+(i//cols)*(h+GAP)
        yield left,top,left+w,top+h


def fit(box, ratio):
    x,y,r,b = box
    w = min(r-x,(b-y)*ratio)
    h = w/ratio
    return (x+r-w)/2,(y+b-h)/2,(x+r+w)/2,(y+b+h)/2


def pack(slide, images, slots, region, page, report):
    used = report["used_slots"] = []
    placed = report["placements"] = []
    occupied = [rect(s) for s in visible(slide)] + list(ornaments(slide, page))
    def free(box):
        return inside(box,page) and all(b and not overlaps(box,b) for b in occupied)

    # Consume a native slot only when there is a distinct safe slot for each image.
    # Otherwise allocate a new grid in the reserved whitespace.
    native = []
    for s in slots:
        box = rect(s)
        if (not P.shape_text(s).strip() and free(box) and box[0] >= region[0]
                and box[1] >= region[1] and box[2] <= region[2] and box[3] <= region[3]
                and min(box[2]-box[0],box[3]-box[1]) >= 1
                and all(not overlaps(box,a) for _,a in native)):
            native.append((s.placeholder_format.idx, box))
    if len(native) >= len(images):
        targets = native
    else:
        def score(grid):
            area = 0
            count = 0
            for (_,ratio),(_,box) in zip(images,grid):
                x,y,r,b = fit(box,ratio)
                if free(box) and min(r-x,b-y) >= .35:
                    count += 1
                    area += (r-x)*(b-y)
            return count,area
        targets = max(([(None,b) for b in cells(region,len(images),cols)]
                       for cols in range(1,len(images)+1)), key=score)
    for i, ((blob,ratio),(idx,box)) in enumerate(zip(images,targets),1):
        try:
            dst = fit(box,ratio)
            if (not free(box) or not free(dst) or idx in used
                    or min(dst[2]-dst[0],dst[3]-dst[1]) < .35):
                raise ValueError("no safe cell at readable size")
            picture = slide.shapes.add_picture(BytesIO(blob), *geometry(dst))
            occupied.append(rect(picture))
            if idx is not None:
                used.append(idx)
            placed.append(dict(id=picture.shape_id, slot=idx, cell=i, bounds_in=rect(picture)))
        except Exception as e:
            report.setdefault("picture_errors",[]).append(f"Image {i} skipped: {e}")
    report["pictures"] = len(placed)


def rebuild(src, slide, page, rules, report, apply_font, index, total):
    from pptx.enum.shapes import PP_PLACEHOLDER as PH
    w,h = page
    margin = min(float(rules["content_margin_in"]), w*.1, h*.1)
    right = w-margin
    footer_h = max(.34, rules["caption_size"]*1.6/72)
    bottom = h-.12-footer_h-GAP if rules["page_numbers"] or rules["footer_text"] else h-margin
    title = src.shapes.title
    blocks = [s.text for s in P.all_text_shapes(src) if s.text.strip()
              and (title is None or s.shape_id != title.shape_id)]
    slots = [s for s in slide.placeholders if s.placeholder_format.type in
             (PH.BODY, PH.OBJECT, PH.SUBTITLE) and not P.shape_text(s).strip()]
    images = []
    for s in src.shapes:
        if s._element.tag.endswith('}pic'):
            try:
                im = s.image
                images.append((im.blob, im.size[0]/im.size[1]))
            except Exception as e:
                report.setdefault("picture_errors",[]).append(str(e))
    report.update(frames=[],pictures=0,body_blocks=len(blocks))
    cover = not index and not images and len(blocks)<=1 and sum(map(len,blocks))<160
    top = margin/2
    if title is not None and title.text.strip():
        report["title"] = title.text
        start = h*.26 if cover else top
        end = h*.5 if cover else min(h*.27,start+max(1.0,rules["title_size"]*2.7/72))
        text_frame(slide,slide.shapes.title,(margin,start,right,end),title.text,"title",rules,apply_font,report,cover)
        top = end+GAP
    body_right = right
    body_bottom = bottom
    region = (margin,top,right,bottom)
    mode = "full"
    if images and blocks:
        if w >= h*1.15:
            # Retain a genuine right slot where useful. Long prose needs a wider measure.
            mode = "right"
            cut = margin+(right-margin)*(.60 if sum(map(len,blocks))>300 else .46)
            if len(images)==1 and len(slots)>1:
                candidate = rect(slots[1])
                if inside(candidate,page) and cut*.75 <= candidate[0] <= right-1:
                    cut = candidate[0]
            body_right = cut-GAP
            region = (cut,top,right,bottom)
        else:
            mode = "bottom"
            body_bottom = top+(bottom-top)*.59
            region = (margin,body_bottom+GAP,right,bottom)
    report["arrangement"] = mode
    if blocks:
        report["body"] = blocks[0].splitlines()[:6]
        if cover:
            body_bottom = min(bottom,top+1.25)
        cols = 2 if len(blocks)==2 and body_right-margin >= 6 else 1
        for i,(value,box) in enumerate(zip(blocks,cells((margin,top,body_right,body_bottom),len(blocks),cols))):
            text_frame(slide,slots[i] if i<len(slots) else None,box,value,"body",rules,apply_font,report,cover)
    number_w = min(1.25,w*.25) if rules["page_numbers"] else 0
    if rules["footer_text"]:
        text_frame(slide,None,(margin,h-.12-footer_h,right-number_w-GAP,h-.12),
                   rules["footer_text"],"footer",rules,apply_font,report)
    if number_w:
        text_frame(slide,None,(right-number_w,h-.12-footer_h,right,h-.12),
                   f"{index+1}/{total}","number",rules,apply_font,report)
    if images:
        pack(slide,images,slots[len(blocks):],region,page,report)
    # Suppress stale edit prompts under newly positioned objects. Layout links remain.
    for s in list(slide.placeholders):
        if not P.shape_text(s).strip():
            s._element.getparent().remove(s._element)
    if src.has_notes_slide:
        frame = src.notes_slide.notes_text_frame
        if frame and frame.text:
            slide.notes_slide.notes_text_frame.text = frame.text
            report["notes"] = True
