"""Conservative fallback for flat SVG. Never certify a partial rendering."""
import base64
import io
from PIL import Image, ImageDraw, ImageFont


def draw(root, path):
    def num(v):
        return float(str(v).removesuffix("px"))
    w, h = (round(num(root.get(k))) for k in ("width", "height"))
    if w * h > 16000000 or w < 1 or h < 1:
        raise ValueError("canvas size")
    if root.get("viewBox") and list(map(float, root.get("viewBox").replace(",", " ").split())) != [0, 0, w, h]:
        raise ValueError("viewBox requires renderer")
    img = Image.new("RGBA", (w, h), "white")
    pen = ImageDraw.Draw(img)

    def paint(e, inherited):
        a = dict(inherited)
        a.update(e.attrib)
        for entry in e.get("style", "").split(";"):
            if ":" in entry:
                k, v = entry.split(":", 1)
                a[k.strip()] = v.strip()
        name = e.tag.split("}")[-1]
        if name in ("title", "desc", "metadata", "defs"):
            return
        for k in a:
            if k.startswith("marker") or k in ("transform", "filter", "clip-path", "mask", "display"):
                raise ValueError(k + " requires renderer")
        if name in ("g", "svg"):
            for child in e:
                paint(child, {k: a[k] for k in ("fill", "stroke", "stroke-width", "font-size", "text-anchor") if k in a})
            return

        def n(k):
            return num(a.get(k, 0))
        x, y = n("x"), n("y")
        fill = a.get("fill", "black")
        stroke = a.get("stroke", "none")
        fill = None if fill == "none" else fill
        stroke = None if stroke == "none" else stroke
        lw = max(1, round(num(a.get("stroke-width", 1))))
        if name == "rect":
            pen.rounded_rectangle((x, y, x+n("width"), y+n("height")), n("rx"), fill, stroke, lw)
        elif name in ("ellipse", "circle"):
            u, v = n("cx"), n("cy")
            rx, ry = n("r") or n("rx"), n("r") or n("ry")
            pen.ellipse((u-rx, v-ry, u+rx, v+ry), fill, stroke, lw)
        elif name == "line":
            if stroke:
                pen.line((n("x1"), n("y1"), n("x2"), n("y2")), stroke, lw)
        elif name in ("polygon", "polyline"):
            pts = list(map(float, a["points"].replace(",", " ").split()))
            if fill:
                pen.polygon(pts, fill)
            if stroke:
                pen.line(pts + (pts[:2] if name == "polygon" else []), stroke, lw)
        elif name == "text" and not len(e):
            size = round(num(a.get("font-size", 16)))
            font = ImageFont.load_default(size=size)
            anchor = {"start": "ls", "middle": "ms", "end": "rs"}[a.get("text-anchor", "start")]
            if fill:
                pen.text((x, y), e.text or "", fill, font, anchor=anchor)
        elif name == "image":
            href = e.get("href") or e.get("{http://www.w3.org/1999/xlink}href", "")
            if not href.startswith(("data:image/png;base64,", "data:image/jpeg;base64,")):
                raise ValueError("image requires raster asset")
            tile = Image.open(io.BytesIO(base64.b64decode(href.split(",", 1)[1]))).convert("RGBA")
            s = min(n("width") / tile.width, n("height") / tile.height)
            tile = tile.resize((round(tile.width*s), round(tile.height*s)), Image.Resampling.LANCZOS)
            img.alpha_composite(tile, (round(x+(n("width")-tile.width)/2), round(y+(n("height")-tile.height)/2)))
        else:
            raise ValueError(name + " requires full renderer")
    paint(root, {})
    img.save(path)
