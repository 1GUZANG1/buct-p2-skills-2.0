"""G04. All coordinates are in source user units."""
import argparse
import base64
import copy
import csv
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET

SVG = "http://www.w3.org/2000/svg"
XL = "http://www.w3.org/1999/xlink"
ET.register_namespace("", SVG)
ET.register_namespace("xlink", XL)
try:
    from PIL import Image, ImageDraw, ImageFont
except ImportError:
    Image = None


def read(p):
    return json.loads(p.read_text(encoding="utf-8-sig"))


def write(p, data):
    p.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def digest(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def first(d, keys, default=None):
    return next((d[k] for k in keys.split() if d.get(k) not in (None, "")), default)


def tag(e):
    return e.tag.split("}")[-1]


def parse(p):
    s = p.read_text(encoding="utf-8-sig")
    if re.search(r"<!ENTITY|<\?xml-stylesheet|@import|url\(\s*[^#\s]", s, re.I):
        raise ValueError("external CSS/entity or unsupported url()")
    root = ET.fromstring(s)
    if tag(root) != "svg":
        raise ValueError("expected svg")
    for e in root.iter():
        if tag(e) in ("script", "foreignObject", "animate", "set"):
            raise ValueError("active SVG")
        for k, v in e.attrib.items():
            if k.lower().startswith("on") or (k.endswith("href") and not v.startswith(("#", "data:image/png;base64,", "data:image/jpeg;base64,"))):
                raise ValueError("active or linked resource")
    return root


def nodes(root):
    return [e for e in root.iter() if tag(e) == "text"]


def content(e):
    return "".join(e.itertext())


def signature(root, indices):
    r = copy.deepcopy(root)
    for i, e in enumerate(nodes(r)):
        if i in indices:
            tail = e.tail
            e.clear()
            e.tail = tail
    return hashlib.sha256(ET.tostring(r)).hexdigest()


def fields(c):
    if isinstance(c, list):
        return {x if isinstance(x, str) else first(x, "name key field field_name"): x if isinstance(x, dict) else {} for x in c}
    if not isinstance(c, dict):
        return {}
    result = {}
    for key in ("required", "properties", "fields", "output_fields"):
        v = c.get(key)
        if isinstance(v, list):
            result.update(fields(v))
        elif isinstance(v, dict):
            result.update(v)
    return result or {k:v for k,v in c.items() if k not in ("type", "description", "$schema")}


def contracts(case):
    return fields(case.get("output_contract", {})) | fields(case.get("output_fields", []))


def matches(v, spec):
    if not isinstance(spec, dict):
        return True
    types = {"string":str, "array":list, "object":dict, "boolean":bool, "integer":int, "number":(int,float)}
    t = spec.get("type")
    if isinstance(t, str) and t in types and not isinstance(v, types[t]):
        return False
    if "enum" in spec and v not in spec["enum"]:
        return False
    if isinstance(v, dict):
        return all(k in v for k in spec.get("required", [])) and all(matches(v[k], s) for k,s in spec.get("properties", {}).items() if k in v)
    if isinstance(v, list):
        return all(matches(x, spec.get("items")) for x in v)
    return True


def map_result(r, case, extra):
    unresolved = []
    for k, spec in contracts(case).items():
        if k not in r:
            key = k.lower()
            if k in extra:
                r[k] = extra[k]
            elif re.search("language|locale", key):
                r[k] = r["language"]
            elif re.search("label|audit|verification|checklist", key):
                r[k] = r["labels"] if isinstance(spec,dict) and spec.get("type")=="array" else r.get("label_check")
            elif re.search("svg|editable|vector", key):
                r[k] = r.get("svg")
            elif re.search("png|preview|image|figure|artwork", key):
                r[k] = r.get("preview")
            elif key in ("files", "artifacts", "outputs", "output_files"):
                r[k] = list(r["hashes"])
            else:
                r[k] = None
        if r[k] is None or not matches(r[k], spec):
            unresolved.append(k)
    return unresolved


def probe(src, case):
    files = [p for p in sorted(src.rglob("*")) if p.is_file()]
    task = next((p for p in [src/"task.md", Path("task.md"), Path("/app/task.md")] if p.is_file()), None)
    info = {"case_id":case.get("case_id"), "task":task.read_text(encoding="utf-8-sig") if task else None,
            "contract":contracts(case), "files":[p.relative_to(src).as_posix() for p in files], "svg_text":{}}
    for p in files:
        if p.suffix.lower()==".svg":
            try:
                info["svg_text"][str(p)] = [[i,e.get("id"),content(e),e.get("x"),e.get("y")] for i,e in enumerate(nodes(parse(p)))]
            except Exception as exc:
                info["svg_text"][str(p)] = str(exc)
    return info


def inside(src, name):
    p = (src/name).resolve()
    p.relative_to(src.resolve())
    return p


def settings(src, case, info, plan):
    d = {}
    for part in (case.get("inputs"), case, case.get("requirements"), plan):
        if isinstance(part, dict):
            d.update(part)
    name = first(d, "source source_svg input_svg original_image image_file image")
    if not isinstance(name, str):
        choices = [x for x in info["files"] if x.lower().endswith(".svg")]
        if not choices:
            choices = [x for x in info["files"] if x.lower().endswith((".png",".jpg",".jpeg"))]
        if len(choices)!=1:
            raise ValueError("missing or ambiguous source")
        name = choices[0]
    d["source"] = name
    lang = str(first(d,"language target_language output_language language_version version","")).lower().strip()
    for code, names in {"zh":["zh","zh-cn","chinese","中文","中文版"],"en":["en","english","英文","英文版","en-us"],
                        "both":["both","zh-en","zh_en","bilingual","中英双语","双语","中英双语版"],"keep":["keep","original","原语言"]}.items():
        if lang in names:
            d["language"] = code
            break
    else:
        raise ValueError("confirm language in task.md and plan")
    rows = first(d,"labels corrections replacements target_labels label_table labels_file")
    if rows is None:
        choices = [x for x in info["files"] if x.lower().endswith((".csv",".tsv")) or re.search(r"(labels?|corrections?|translations?)\.json$",x,re.I)]
        if len(choices)==1:
            rows = choices[0]
    if isinstance(rows,str):
        p = inside(src, rows)
        if p.suffix.lower()==".json":
            rows = read(p)
        else:
            with p.open(encoding="utf-8-sig",newline="") as f:
                rows = list(csv.DictReader(f,delimiter="\t" if p.suffix.lower()==".tsv" else ","))
    if isinstance(rows,dict):
        rows = rows.get("labels") if "labels" in rows else [{"old":k,"new":v} for k,v in rows.items()]
    if not rows or not isinstance(rows,list):
        raise ValueError("no confirmed labels")
    d["labels"] = rows
    return {k:d[k] for k in ("source","language","labels","font_family","font_size","min_size","order","avoid","font_file","font_index","extra","font") if k in d}


def wording(row, d):
    zh = first(row,"zh cn chinese text_zh target_zh 中文")
    en = first(row,"en english text_en target_en 英文")
    new = first(row,"new replacement corrected_text correct_text target_text corrected target 正确文字")
    lang = d["language"]
    values = {"zh":[zh or new],"en":[en or new],"both":[zh,en],"keep":[new]}[lang]
    if d.get("order")=="en-zh":
        values.reverse()
    if not all(isinstance(v,str) and v.strip() for v in values):
        raise ValueError("missing confirmed wording for "+lang)
    return values


def prop(e,k,default=None):
    style = dict(x.split(":",1) for x in e.get("style","").replace(" ","").split(";") if ":" in x)
    return style.get(k,e.get(k,default))


def number(x):
    return float(str(x).removesuffix("px"))


def canvas(root):
    if root.get("viewBox"):
        return list(map(float,root.get("viewBox").replace(","," ").split()))
    return [0,0,number(root.get("width")),number(root.get("height"))]


def fontpath(d, warnings):
    family = d.get("font_family") or d.get("font")
    path = d.get("font_file")
    if not path and family and shutil.which("fc-match"):
        found = subprocess.check_output(["fc-match","-f","%{family}\n%{file}\n%{index}",family],text=True).splitlines()
        if family.lower() not in found[0].lower():
            warnings.append("font substitution: "+found[0])
        path = found[1]
        d.setdefault("font_index",int(found[2] or 0))
    if not path and os.name=="nt":
        path = {"microsoft yahei":"msyh.ttc","arial":"arial.ttf","simsun":"simsun.ttc"}.get(str(family).lower())
    if Image and path:
        try:
            f = ImageFont.truetype(path,16,index=int(d.get("font_index",0)))
            d["font_file"] = str(f.path)
            if family and family.casefold()!=f.getname()[0].casefold():
                warnings.append("verify family "+f.getname()[0])
            return
        except Exception as exc:
            warnings.append(str(exc))
    d.pop("font_file",None)
    warnings.append("font unavailable or unspecified; estimated measures")


def metric(d,size):
    if Image and d.get("font_file"):
        font = ImageFont.truetype(d["font_file"],round(size*4),index=int(d.get("font_index",0)))
        return lambda s: max(font.getlength(s),font.getbbox(s)[2]-font.getbbox(s)[0])/4
    return lambda s: sum(.65 if ord(c)<128 else 1.05 for c in s)*size


def wrap(s,width,measure):
    lines = []
    for part in s.split("\n"):
        line = ""
        for unit in re.findall(r"[\u3400-\u9fff]|[^\s\u3400-\u9fff]+|\s+",part):
            if line.strip() and measure(line+unit)>width and not unit.isspace() and unit[0] not in "，。；：）】、":
                lines.append(line)
                line = ""
            line += unit
        lines.append(line)
    return lines


def overlap(a,b):
    return all(max(a[i],b[i]) < min(a[i]+a[i+2],b[i]+b[i+2]) for i in (0,1))


def box(value):
    if isinstance(value,str):
        value = json.loads(value)
    x,y,w,h = map(float,value)
    if w<=0 or h<=0:
        raise ValueError("invalid box")
    return x,y,w,h


def arrange(e,row,d,values,view,occupied,warnings):
    size = number(row.get("font_size") or d.get("font_size") or prop(e,"font-size",16))
    low = number(row.get("min_size") or d.get("min_size") or min(size,max(10,size*.76)))
    if not 0<low<=size<=2048:
        raise ValueError("check font bounds")
    anchor = prop(e,"text-anchor","start")
    factor = {"start":0,"middle":.5,"end":1}[anchor]
    if row.get("box"):
        x,y,w,h = box(row["box"])
        cx,cy = x+w*factor,y+h/2
    else:
        cx = number(e.get("x","0"))
        cy = number(e.get("y","0"))-size*.35
        left = cx-view[0]
        right = view[2]-left
        w = min(float(row.get("max_width") or view[2]),{0:right,1:left,.5:2*min(left,right)}[factor])
        h = view[3]
        warnings.append("verify inferred space at "+str(cx))
    for n in range(int((size-low)*2)+2):
        s = max(low,size-n*.5)
        measure = metric(d,s)
        groups = [wrap(t,w*.96,measure) for t in values]
        lines = sum(groups,[])
        width = max(map(measure,lines))*1.04
        height = len(lines)*1.32*s
        bounds = [cx-factor*width,cy-height/2,width,height]
        if width>w or height>h or any(overlap(bounds,b) for b in occupied):
            continue
        if any(bounds[i]<view[i] or bounds[i]+bounds[i+2]>view[i]+view[i+2] for i in (0,1)):
            continue
        occupied.append(bounds)
        for child in list(e):
            e.remove(child)
        e.text = None
        prefix = e.tag[:-4]
        family = row.get("font_family") or d.get("font_family") or d.get("font")
        style = e.get("style","").rstrip(";")
        style += f";font-size:{s:g}px"
        e.set("font-size",str(s))
        if family:
            e.set("font-family",family)
            style += ";font-family:"+family
        e.set("style",style.lstrip(";"))
        e.set("{http://www.w3.org/XML/1998/namespace}space","preserve")
        e.set("x",str(cx))
        e.set("y",str(bounds[1]+s))
        for i,line in enumerate(lines):
            t = ET.SubElement(e,prefix+"tspan",x=str(cx),y=str(bounds[1]+s+i*s*1.32))
            t.text = line
        return {"bounds":bounds,"size":s,"lines":groups}
    raise ValueError("overflow or collision; revise permitted box")



def base(src,d):
    p = inside(src,d["source"])
    if p.suffix.lower()==".svg":
        return parse(p),False
    if not Image:
        raise ValueError("raster requires Pillow")
    with Image.open(p) as im:
        if im.format not in ("PNG","JPEG"):
            raise ValueError("requires PNG/JPEG or SVG")
        root = ET.Element("{"+SVG+"}svg",width=str(im.width),height=str(im.height))
        uri = "data:image/"+im.format.lower()+";base64,"+base64.b64encode(p.read_bytes()).decode()
        ET.SubElement(root,"{"+SVG+"}image",width=str(im.width),height=str(im.height),attrib={"{"+XL+"}href":uri})
        protected = [box(b) for b in d.get("avoid",[])]
        for row in d["labels"]:
            if row.get("plain_background_confirmed") is not True or not row.get("old"):
                raise ValueError("confirm old text and plain background")
            x,y,w,h = box(row["box"])
            if any(overlap((x,y,w,h),b) for b in protected):
                raise ValueError("mask overlaps protected area or another mask")
            protected.append((x,y,w,h))
            if x<0 or y<0 or x+w>im.width or y+h>im.height:
                raise ValueError("mask outside image")
            ET.SubElement(root,"{"+SVG+"}rect",x=str(x),y=str(y),width=str(w),height=str(h),fill=row["background"])
            e = ET.SubElement(root,"{"+SVG+"}text",fill=row.get("fill","black"),attrib={"text-anchor":"middle"})
            e.text = row["old"]
        return root,True


def locate(root,row):
    key = first(row,"id label_id element_id svg_id")
    old = first(row,"old original original_text old_text source_text 原文")
    candidates = [(i,e) for i,e in enumerate(nodes(root))
                  if (key is None or e.get("id")==key) and (old is None or content(e)==old)
                  and ("index" not in row or i==int(row["index"]))]
    if not (key or old or "index" in row) or len(candidates)!=1:
        raise ValueError(f"target mismatch or ambiguous: {key} / {old}")
    return candidates[0]


def render(p,png,d,warnings):
    for tool,args in [("inkscape",[str(p),"--export-filename="+str(png)]),
                      ("rsvg-convert",["-o",str(png),str(p)])]:
        if shutil.which(tool):
            try:
                subprocess.run([tool]+args,check=True,timeout=45,capture_output=True)
                return tool
            except Exception as exc:
                warnings.append(str(exc))
    try:
        import cairosvg
        cairosvg.svg2png(url=str(p),write_to=str(png))
        return "CairoSVG"
    except Exception as exc:
        warnings.append(str(exc))
    if not Image or not d.get("font_file"):
        raise ValueError("no preview renderer")
    root = parse(p)
    x,y,w,h = canvas(root)
    im = Image.new("RGBA",(round(w),round(h)),"white")
    draw = ImageDraw.Draw(im)
    for e in root.iter():
        kind = tag(e)
        if e.get("transform") or kind not in ("svg","rect","line","circle","text","tspan","image","title","desc","g"):
            raise ValueError("Pillow cannot preview "+kind)
        a,b = number(e.get("x",0))-x,number(e.get("y",0))-y
        fill = prop(e,"fill","black")
        stroke = prop(e,"stroke")
        pen = max(1,round(number(prop(e,"stroke-width",1))))
        if kind=="image":
            import io
            with Image.open(io.BytesIO(base64.b64decode(e.get("{"+XL+"}href").split(",")[1]))) as layer:
                im.alpha_composite(layer.convert("RGBA"),(round(a),round(b)))
        if kind=="rect":
            draw.rectangle([a,b,a+number(e.get("width"))-1,b+number(e.get("height"))-1],None if fill=="none" else fill,stroke,pen)
        if kind=="circle":
            cx,cy,r = number(e.get("cx"))-x,number(e.get("cy"))-y,number(e.get("r"))
            draw.ellipse([cx-r,cy-r,cx+r,cy+r],None if fill=="none" else fill,stroke,pen)
        if kind=="line":
            draw.line([number(e.get(k))-off for k,off in zip(("x1","y1","x2","y2"),(x,y,x,y))],stroke,pen)
        if kind=="text":
            font = ImageFont.truetype(d["font_file"],round(number(prop(e,"font-size",16))),index=int(d.get("font_index",0)))
            anchor = {"middle":"ms","start":"ls","end":"rs"}[prop(e,"text-anchor","start")]
            for t in list(e) or [e]:
                draw.text((number(t.get("x",a+x))-x,number(t.get("y",b+y))-y),content(t),fill,font,anchor=anchor)
    im.save(png)
    return "Pillow-approx"


def verify(src,out,r):
    p = out/"layout.json"
    d = read(p)
    root,raster = base(src,d)
    if digest(inside(src,d["source"]))!=r["source_sha256"]:
        raise ValueError("source changed")
    actual = parse(out/"figure.svg")
    audit = read(out/"labels.json")
    if audit!=r["labels"] or len(audit)!=len(d["labels"]):
        raise ValueError("incomplete audit")
    ids = set()
    occupied = [box(b) for b in d.get("avoid",[])]
    for j,(row,entry) in enumerate(zip(d["labels"],audit)):
        i,e = (j,nodes(root)[j]) if raster else locate(root,row)
        t = nodes(actual)[i]
        groups = wording(row,d)
        if i in ids or entry["index"]!=i or content(e)!=entry["before"] or t.get("id")!=e.get("id"):
            raise ValueError("wrong target")
        ids.add(i)
        if groups!=entry["expected"] or ["".join(g) for g in entry["lines"]]!=[v.replace("\n","") for v in groups] or [content(c) for c in t]!=sum(entry["lines"],[]) or content(t)!="".join(groups).replace("\n",""):
            raise ValueError("text mismatch")
        b = box(entry["bounds"])
        if any(overlap(b,z) for z in occupied):
            raise ValueError("collision")
        occupied.append(b)
    sig = signature(root,ids)
    if signature(actual,ids)!=sig or r["protected_sha256"]!=sig:
        raise ValueError("non-target change")
    if r.get("preview"):
        png = out/r["preview"]
        if png.read_bytes()[:8]!=b"\x89PNG\r\n\x1a\n":
            raise ValueError("invalid PNG")
        if Image:
            with Image.open(png) as im:
                im.verify()


def run(src,out,case,plan):
    out.mkdir(exist_ok=True,parents=True)
    r = dict(case_id=case.get("case_id"),status="blocked",uncertainty=[],limitations=["Visual review required for glyphs, connectors, CSS and actual ink bounds."],
             change_records=[],labels=[],language=None,hashes={})
    files = []
    try:
        info = probe(src,case)
        if not r["case_id"] or not info["task"]:
            raise ValueError("case_id or task.md missing")
        d = settings(src,case,info,plan)
        r["language"] = d["language"]
        r["source"] = d["source"]
        r["source_sha256"] = digest(inside(src,d["source"]))
        root,raster = base(src,d)
        warnings = r["uncertainty"]
        if raster:
            warnings.append("raster masks rely on supplied boxes and background confirmation")
        if any(e.get("transform") or tag(e)=="style" for e in root.iter()):
            warnings.append("check transforms and stylesheet")
        fontpath(d,warnings)
        before = copy.deepcopy(root)
        ids = set()
        occupied = [box(b) for b in d.get("avoid",[])]
        audit = []
        for j,row in enumerate(d["labels"]):
            r["pending_row"] = j
            i,old = (j,nodes(before)[j]) if raster else locate(before,row)
            if i in ids:
                raise ValueError("duplicate target")
            ids.add(i)
            e = nodes(root)[i]
            if any(tag(c)!="tspan" or len(c) or set(c.attrib)-{"x","y","dx","dy"} for c in e) or any(k in e.attrib for k in ("textLength","rotate","dx","dy")):
                raise ValueError("rich text needs manual inspection")
            values = wording(row,d)
            entry = dict(index=i,id=e.get("id"),before=content(old),expected=values)
            entry.update(arrange(e,row,d,values,canvas(root),occupied,warnings))
            audit.append(entry)
        r.pop("pending_row")
        r["protected_sha256"] = signature(before,ids)
        ET.ElementTree(root).write(out/"figure.svg",encoding="utf-8",xml_declaration=True)
        write(out/"layout.json",d)
        write(out/"labels.json",audit)
        r.update(svg="figure.svg",label_check="labels.json",layout="layout.json",labels=audit,change_records=[{k:a[k] for k in ("index","before","expected")} for a in audit])
        files = ["figure.svg","labels.json","layout.json"]
        try:
            r["renderer"] = render(out/"figure.svg",out/"preview.png",d,warnings)
            r["preview"] = "preview.png"
            files.append("preview.png")
        except Exception as exc:
            warnings.append("preview unavailable: "+str(exc))
        verify(src,out,r)
        r["status"] = "partial" if not r.get("preview") else "review" if warnings else "ok"
    except Exception as exc:
        r["uncertainty"].append(str(exc))
    r["hashes"] = {n:digest(out/n) for n in files}
    r["unresolved"] = map_result(r,case,plan.get("extra",{}))
    if r["unresolved"] and r["status"]!="blocked":
        r["status"]="partial"
    write(out/"result.json",r)
    print(r["status"],r["uncertainty"],r["unresolved"])
    return 2 if r["status"]=="blocked" else 0


def self_test():
    for c in [{"output_contract":{"required":["image_path"]}},{"output_contract":{"properties":{"image_path":{"type":"string"}}}},
              {"output_contract":{"fields":[{"name":"image_path"}]}},{"output_contract":["image_path"]},{"output_fields":["image_path"]}]:
        r = {"preview":"preview.png"}
        assert not map_result(r,c,{}) and r["image_path"]=="preview.png"
    assert wording({"en":"µM","zh":"浓度"},{"language":"en"})==["µM"]
    assert "".join(wrap("A β ± 2.0 μm",5,len))=="A β ± 2.0 μm"
    assert overlap([1,1,3,2],[2,2,3,2])
    print("PASS 5 contract shapes, language, wrapping, collision")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action",nargs="?",choices=["probe","run","check"])
    parser.add_argument("--input",type=Path,default=Path(os.getenv("G04_INPUT","/input")))
    parser.add_argument("--out",type=Path,default=Path(os.getenv("G04_OUT","/app/output")))
    parser.add_argument("--plan",type=Path)
    parser.add_argument("--self-test",action="store_true")
    a = parser.parse_args()
    if a.self_test:
        self_test()
        return 0
    src,out = a.input,a.out
    case = read(src/"case.json")
    if a.action=="probe":
        print(json.dumps(probe(src,case),ensure_ascii=False,indent=2))
        return 0
    if a.action=="run":
        return run(src,out,case,read(a.plan) if a.plan else {})
    if a.action!="check":
        parser.error("choose probe, run or check")
    r = read(out/"result.json")
    if r["case_id"]!=case["case_id"] or r["status"] not in ("ok","review") or r["unresolved"] or not r.get("preview"):
        raise ValueError("incomplete result: "+str(r["uncertainty"]+r["unresolved"]))
    for k,spec in contracts(case).items():
        if k not in r or r[k] is None or not matches(r[k],spec):
            raise ValueError("contract mismatch: "+k)
    for name,value in r["hashes"].items():
        if digest(inside(out,name))!=value:
            raise ValueError("modified: "+name)
    verify(src,out,r)
    print("PASS contract, files, exact text and protected structure",r["status"])
    return 0


if __name__=="__main__":
    try:
        sys.exit(main())
    except Exception as exc:
        print("ERROR",exc,file=sys.stderr)
        sys.exit(2)
