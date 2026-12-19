"""Optional set-of-mark overlay: numbered boxes drawn on the screenshot. Needs the [vision] extra (Pillow)."""

from __future__ import annotations

import io

from .ui import Element


def annotate(png: bytes, els: list[Element]) -> bytes:
    try:
        from PIL import Image, ImageDraw
    except ImportError as error:
        raise ImportError("set-of-mark needs Pillow: pip install 'phone-agent-lite[vision]'") from error
    img = Image.open(io.BytesIO(png)).convert("RGB")
    d = ImageDraw.Draw(img)
    for e in els:
        if not e.interactive:
            continue
        x1, y1, x2, y2 = e.bounds
        d.rectangle((x1, y1, x2, y2), outline=(255, 0, 0), width=3)
        d.rectangle((x1, y1, x1 + 14 + 8 * len(str(e.index)), y1 + 18), fill=(255, 0, 0))
        d.text((x1 + 4, y1 + 3), str(e.index), fill=(255, 255, 255))
    out = io.BytesIO()
    img.save(out, format="PNG")
    return out.getvalue()
