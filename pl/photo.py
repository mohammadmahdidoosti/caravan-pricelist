"""A product's photo cut out of its catalog page, made like the site's own photos (white square, Caravan logo).

A vision model finds the picture that belongs to the product name on the page (a box in page fractions); the box is
cut from a sharp render, trimmed to the product (grey/white object; the catalog's coloured background and empty
margins dropped), centred on a white 1000 px square, and stamped with the Caravan logo bottom-right, the way
product-crawler's images.make does it. A person sees the photo before the product is published.
"""
from __future__ import annotations

import io
import logging
import threading
from collections import OrderedDict
from pathlib import Path

from PIL import Image, ImageOps

from . import llm

log = logging.getLogger(__name__)

LOGO = Path(__file__).resolve().parent.parent / "assets" / "caravan-logo.png"

FIND_SYSTEM = """You look at one page of a supplier's catalog. Find the PRODUCT PICTURE (the photo or drawing of the item
itself, not its title text, not a table, not the maker's logo or a decoration) that belongs to the product named by
the user. Catalog pages usually print one picture beside each block of rows, with the block's product name under or
next to it. Return JSON only: {"box": [x0, y0, x1, y1]} in fractions of the page width and height (0..1), tight
around the picture ONLY: the product's title or any other text under, over or beside it must stay OUTSIDE the box.
Or {"box": null} when the page shows no picture for that product."""


# (5 Dec 2026) pdfium (under pdfplumber) is not thread-safe: four photo requests at once broke it for the whole
# process («Failed to load document (PDFium: Data format error)» on every PDF until a restart). Renders go one at a
# time, and a rendered page is kept: a catalog page holds many rows, and each photo request drew it twice at 300 dpi.
_PDF_LOCK = threading.Lock()
_PAGES: "OrderedDict[tuple, Image.Image]" = OrderedDict()
_PAGES_MAX = 6                                           # ~6 pages of 300 dpi A4 in RAM (~25 MB each)


def page_image(path: Path, page: int, dpi: int) -> Image.Image:
    if path.suffix.lower() == ".pdf":
        key = (str(path), path.stat().st_mtime, page, dpi)
        with _PDF_LOCK:
            img = _PAGES.get(key)
            if img is None:
                import pdfplumber
                with pdfplumber.open(str(path)) as pdf:
                    img = pdf.pages[page - 1].to_image(resolution=dpi).original.convert("RGB")
                _PAGES[key] = img
                while len(_PAGES) > _PAGES_MAX:
                    _PAGES.popitem(last=False)
            else:
                _PAGES.move_to_end(key)
            return img.copy()
    return ImageOps.exif_transpose(Image.open(path)).convert("RGB")


def find_box(img: Image.Image, name: str) -> tuple[list[float] | None, float]:
    small = img.copy()
    small.thumbnail((1600, 1600))
    buf = io.BytesIO()
    small.save(buf, "JPEG", quality=85)
    j, usd = llm.ask([{"role": "system", "content": FIND_SYSTEM},
                      {"role": "user", "content": [{"type": "text", "text": f"Product: {name}"},
                                                   llm.image_part(buf.getvalue())]}], max_tokens=300,
                     title="Caravan catalog photo")
    box = (j or {}).get("box")
    try:
        x0, y0, x1, y1 = (float(v) for v in box)
    except (TypeError, ValueError):
        return None, usd
    if not (0 <= x0 < x1 <= 1 and 0 <= y0 < y1 <= 1) or (x1 - x0) * (y1 - y0) > 0.5:
        return None, usd
    return [x0, y0, x1, y1], usd


def _object_box(im: Image.Image) -> tuple[int, int, int, int] | None:
    """Box of the product: the largest connected patch of pixels that are not near-white and not strongly coloured
    (the catalog's purple/blue background is coloured; PVC fittings are grey or white). The block's title text and
    thin frame lines are separate, smaller patches and are left out."""
    w, h = im.size
    step = max(1, max(w, h) // 220)                   # work on a ~220 px grid
    gw, gh = w // step, h // step
    small = im.resize((gw, gh), Image.BILINEAR)
    hsv = small.convert("HSV").load()
    px = small.load()
    bg = _border_colour(small)
    on = [[False] * gw for _ in range(gh)]
    for y in range(gh):
        for x in range(gw):
            r, g, b = px[x, y]
            # not white, not strongly coloured, not black (titles are printed in black; PVC is grey/white), and
            # (2 Dec, ابزار رسا) not the page's own tint: a pale pink page is the background, not the product
            on[y][x] = min(r, g, b) < 238 and hsv[x, y][1] < 70 and max(r, g, b) > 75 \
                and not (bg and abs(r - bg[0]) + abs(g - bg[1]) + abs(b - bg[2]) < 36)
    seen = [[False] * gw for _ in range(gh)]
    best, best_box, best_cells = 0, None, []
    for y0 in range(gh):
        for x0 in range(gw):
            if not on[y0][x0] or seen[y0][x0]:
                continue
            stack, n, cells = [(x0, y0)], 0, []
            seen[y0][x0] = True
            bx0 = bx1 = x0
            by0 = by1 = y0
            while stack:
                x, y = stack.pop()
                n += 1
                cells.append((x, y))
                bx0, bx1, by0, by1 = min(bx0, x), max(bx1, x), min(by0, y), max(by1, y)
                for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                    nx, ny = x + dx, y + dy
                    if 0 <= nx < gw and 0 <= ny < gh and on[ny][nx] and not seen[ny][nx]:
                        seen[ny][nx] = True
                        stack.append((nx, ny))
            if n > best:
                best, best_box, best_cells = n, (bx0, by0, bx1, by1), cells
    if not best_box or best < 30:
        return None
    # a title printed right under (or over) the picture can touch it: cut the patch at thin rows and keep the
    # biggest part
    rows: dict[int, int] = {}
    for _, y in best_cells:
        rows[y] = rows.get(y, 0) + 1
    widest = max(rows.values())
    parts, cur = [], []
    for y in range(best_box[1], best_box[3] + 1):
        if rows.get(y, 0) <= max(1, int(0.08 * widest)):
            if cur:
                parts.append(cur)
            cur = []
        else:
            cur.append(y)
    if cur:
        parts.append(cur)
    if len(parts) > 1:
        keep_rows = set(max(parts, key=lambda ys: sum(rows[y] for y in ys)))
        best_cells = [(x, y) for x, y in best_cells if y in keep_rows]
        xs = [x for x, _ in best_cells]
        best_box = (min(xs), min(keep_rows), max(xs), max(keep_rows))
    x0, y0, x1, y1 = best_box
    keep = Image.new("L", (gw, gh), 0)
    kp = keep.load()
    for x, y in best_cells:
        kp[x, y] = 255
    from PIL import ImageFilter
    keep = keep.filter(ImageFilter.MaxFilter(3))   # close small holes, keep edges
    _object_box.mask = keep.resize((w, h), Image.BILINEAR)
    return max(0, x0 * step - step), max(0, y0 * step - step), min(w, (x1 + 2) * step), min(h, (y1 + 2) * step)


def _border_colour(im: Image.Image) -> tuple[int, int, int] | None:
    """The colour most of a picture's border has (its background), when it is not white; None for a white page."""
    w, h = im.size
    px = im.load()
    edge = [px[x, y] for x in range(w) for y in (0, h - 1)] + [px[x, y] for y in range(h) for x in (0, w - 1)]
    edge = [tuple(c[:3]) for c in edge]
    med = tuple(sorted(c[i] for c in edge)[len(edge) // 2] for i in range(3))
    near = sum(1 for c in edge if sum(abs(c[i] - med[i]) for i in range(3)) < 36)
    if near < 0.6 * len(edge) or min(med) >= 238:
        return None
    return med


def pale_page(img: Image.Image, box: list[float]) -> bool:
    """(2 Dec, ابزار رسا) True when the product sits on a pale tinted page (pink, cream...). A cut-out there turns the
    product into a pink or white silhouette, and the photo check can't tell it from a real brass or cream product, so
    such a page's product gets a web photo instead. A white page, or a strong purple/blue one, is cut as before."""
    W, H = img.size
    crop = img.convert("RGB").crop((int(box[0] * W), int(box[1] * H), max(int(box[0] * W) + 1, int(box[2] * W)),
                                    max(int(box[1] * H) + 1, int(box[3] * H))))
    bg = _border_colour(crop.resize((max(1, crop.width // 4), max(1, crop.height // 4))))
    return bool(bg) and min(bg) > 150 and max(bg) - min(bg) > 12


def on_tile(pic: Image.Image) -> bool:
    """(2 Dec, نوین تکنیک) True when the cut-out is the product still sitting on the catalog's own square tile (a
    grey-blue box around a welder): the edge of what was kept is one flat colour that is not white. A real cut-out
    touches its edge only where the product does, so most of that edge is white."""
    im = pic.convert("RGB").resize((128, 128))
    px = im.load()
    W, H = im.size
    xs = [x for x in range(W) for y in range(0, H, 4) if min(px[x, y]) < 238]
    ys = [y for y in range(H) for x in range(0, W, 4) if min(px[x, y]) < 238]
    if not xs or not ys:
        return False
    x0, x1, y0, y1 = min(xs) + 1, max(xs) - 1, min(ys) + 1, max(ys) - 1
    if x1 - x0 < 10 or y1 - y0 < 10:
        return False
    edge = [px[x, y] for x in range(x0, x1) for y in (y0, y1)] + [px[x, y] for y in range(y0, y1) for x in (x0, x1)]
    med = tuple(sorted(c[i] for c in edge)[len(edge) // 2] for i in range(3))
    if min(med) >= 238:
        return False
    same = sum(1 for c in edge if sum(abs(c[i] - med[i]) for i in range(3)) < 30)
    return same >= 0.7 * len(edge)


def photo_ok(pic: Image.Image) -> bool:
    """(2 Dec, ابزار رسا) A cut-out fit to publish: something is there, and it is not a pale tinted page (a pink catalog
    page cut out with the product turned white). The automatic publisher puts any draft with a photo on the site.
    Thin products (screwdrivers, drill bits, allen keys) and light grey metal (wrenches, hole saws) are real photos:
    a scan of 300 site photos flagged them by thinness or flat colour, and only the pink pages were wrong."""
    small = pic.convert("RGB").resize((64, 64))
    px = list(small.getdata())
    ink = [c for c in px if min(c) < 235]
    if len(ink) < 0.01 * len(px):
        return False
    tinted = sum(1 for c in ink if max(c) - min(c) > 25 and min(c) > 150)   # pale coloured fill
    return tinted <= 0.35 * len(ink)


def make(img: Image.Image, box: list[float], size: int = 1000) -> Image.Image:
    W, H = img.size
    mx, my = 0.01 * W, 0.01 * H
    crop = img.crop((max(0, int(box[0] * W - mx)), max(0, int(box[1] * H - my)),
                     min(W, int(box[2] * W + mx)), min(H, int(box[3] * H + my))))
    ob = _object_box(crop)
    if ob:
        white = Image.new("RGB", crop.size, (255, 255, 255))
        crop = Image.composite(crop, white, _object_box.mask).crop(ob)   # everything but the product turns white
    side = int(max(crop.size) / 0.84)                  # the product fills ~84% of the square
    out = Image.new("RGB", (side, side), (255, 255, 255))
    out.paste(crop, ((side - crop.width) // 2, (side - crop.height) // 2))
    out = out.resize((size, size), Image.LANCZOS)
    if LOGO.exists():
        logo = Image.open(LOGO).convert("RGBA")
        lw = int(size * 0.09)
        logo = logo.resize((lw, max(1, int(logo.height * lw / logo.width))), Image.LANCZOS)
        m = int(size * 0.025)
        out.paste(logo, (size - lw - m, size - logo.height - m), logo)
    return out


def whiten_backdrop(im: Image.Image) -> Image.Image:
    """(2 Dec, نوین تکنیک) A studio photo on a flat grey/coloured backdrop (huweld.ir's welders all are) gets the
    backdrop turned white, so the product sits on white like the site's other photos instead of in a grey square.
    Only the backdrop touching the picture's edge is filled, within a small colour distance; the product is not
    touched. A photo whose edge is not one flat colour is left as it is."""
    from PIL import ImageDraw
    im = im.convert("RGB")
    W, H = im.size
    px = im.load()
    edge = [px[x, y] for x in range(0, W, max(1, W // 64)) for y in (0, H - 1)] + \
           [px[x, y] for y in range(0, H, max(1, H // 64)) for x in (0, W - 1)]
    med = tuple(sorted(c[i] for c in edge)[len(edge) // 2] for i in range(3))
    if min(med) >= 238:
        return im
    if sum(1 for c in edge if sum(abs(c[i] - med[i]) for i in range(3)) < 36) < 0.85 * len(edge):
        return im
    out = im.copy()
    seeds = [(x, y) for x in range(0, W, max(1, W // 16)) for y in (0, H - 1)] + \
            [(x, y) for y in range(0, H, max(1, H // 16)) for x in (0, W - 1)]
    for xy in seeds:
        if out.getpixel(xy) != (255, 255, 255) and sum(abs(out.getpixel(xy)[i] - med[i]) for i in range(3)) < 36:
            ImageDraw.floodfill(out, xy, (255, 255, 255), thresh=28)
    return out


def square(im: Image.Image, size: int = 1000) -> bytes:
    """A web photo made like the site's own: centred on a white square, the Caravan logo bottom-right, as webp."""
    im = whiten_backdrop(im.convert("RGB"))
    side = int(max(im.size) / 0.9)
    out = Image.new("RGB", (side, side), (255, 255, 255))
    out.paste(im, ((side - im.width) // 2, (side - im.height) // 2))
    out = out.resize((size, size), Image.LANCZOS)
    if LOGO.exists():
        logo = Image.open(LOGO).convert("RGBA")
        lw = int(size * 0.09)
        logo = logo.resize((lw, max(1, int(logo.height * lw / logo.width))), Image.LANCZOS)
        m = int(size * 0.025)
        out.paste(logo, (size - lw - m, size - logo.height - m), logo)
    buf = io.BytesIO()
    out.save(buf, "WEBP", quality=88)
    return buf.getvalue()


def _iou(a: list[float], b: list[float]) -> float:
    ix = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = ix * iy
    union = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / union if union > 0 else 0.0


def agreed_box(img: Image.Image, name: str, tries: int = 3) -> tuple[list[float] | None, float]:
    """The model sometimes points at the wrong spot: ask up to three times and keep a box two answers agree on."""
    boxes, usd = [], 0.0
    for _ in range(tries):
        b, u = find_box(img, name)
        usd += u
        if not b:
            continue
        for o in boxes:
            if _iou(o, b) > 0.5:
                return [round((x + y) / 2, 4) for x, y in zip(o, b)], usd
        boxes.append(b)
    return None, usd


def catalog_photo(path: Path, page: int, name: str) -> tuple[bytes | None, list[float] | None, float]:
    """(webp bytes, box, cost) of the product's picture on that page; (None, None, cost) when none was found."""
    img = page_image(path, page, 300)
    box, usd = agreed_box(img, name)
    if not box:
        import re
        short = re.split(r"[\d۰-۹]", name, maxsplit=1)[0].strip()
        if short and short != name:
            box, u2 = agreed_box(img, short)
            usd += u2
    if not box:
        return None, None, usd
    if pale_page(img, box):
        log.info("catalog photo for %s skipped: a pale tinted page", name)
        return None, box, usd
    pic = make(img, box)
    if not photo_ok(pic) or on_tile(pic):
        log.info("catalog photo for %s rejected (blank, a flat tint, or still on the catalog's tile)", name)
        return None, box, usd
    buf = io.BytesIO()
    pic.save(buf, "WEBP", quality=88)
    return buf.getvalue(), box, usd
