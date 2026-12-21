"""Internal zero-dependency PNG decoder and rendered-pixel WCAG contrast helpers.

Private implementation module behind `_lj/browser.py`. Supports 8-bit non-interlaced
RGB/RGBA PNG buffers produced by Chromium screenshots without requiring Pillow.
"""
from __future__ import annotations

import re
import struct
import zlib


def rel_luminance(rgb: tuple[int, int, int]) -> float:
    def ch(c: int) -> float:
        s = c / 255.0
        return s / 12.92 if s <= 0.03928 else ((s + 0.055) / 1.055) ** 2.4

    r, g, b = rgb
    return 0.2126 * ch(r) + 0.7152 * ch(g) + 0.0722 * ch(b)


def contrast_ratio(c1: tuple[int, int, int], c2: tuple[int, int, int]) -> float:
    l1, l2 = rel_luminance(c1), rel_luminance(c2)
    hi, lo = max(l1, l2), min(l1, l2)
    return (hi + 0.05) / (lo + 0.05)


def parse_rgba(css_color: str) -> tuple[int, int, int, float]:
    s = (css_color or "").strip().lower()
    if s.startswith("#") and len(s) == 7:
        return int(s[1:3], 16), int(s[3:5], 16), int(s[5:7], 16), 1.0
    if s.startswith("#") and len(s) == 4:
        return int(s[1] * 2, 16), int(s[2] * 2, 16), int(s[3] * 2, 16), 1.0
    if s.startswith("color(srgb"):
        nums = [float(x) for x in re.findall(r"[\d.]+", s)[:4]]
        if len(nums) >= 3:
            a = nums[3] if len(nums) >= 4 else 1.0
            return (
                int(round(max(0.0, min(1.0, nums[0])) * 255)),
                int(round(max(0.0, min(1.0, nums[1])) * 255)),
                int(round(max(0.0, min(1.0, nums[2])) * 255)),
                max(0.0, min(1.0, a)),
            )
    nums = [float(x) for x in re.findall(r"[\d.]+", s)[:4]]
    if len(nums) >= 3:
        a = nums[3] if len(nums) >= 4 else 1.0
        return int(round(nums[0])), int(round(nums[1])), int(round(nums[2])), max(0.0, min(1.0, a))
    return 31, 29, 26, 1.0


def composite_rgba(fg: tuple[int, int, int, float], bg: tuple[int, int, int]) -> tuple[int, int, int]:
    a = fg[3]
    return (
        int(round(fg[0] * a + bg[0] * (1.0 - a))),
        int(round(fg[1] * a + bg[1] * (1.0 - a))),
        int(round(fg[2] * a + bg[2] * (1.0 - a))),
    )


def decode_png_rgb(data: bytes) -> tuple[int, int, tuple[bytearray, int]]:
    """Decode an 8-bit non-interlaced RGB/RGBA PNG into (width, height, (buffer, bpp))."""
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("not a PNG image")
    pos = 8
    width = height = color_type = bit_depth = 0
    idat = bytearray()
    while pos + 8 <= len(data):
        length, ctype = struct.unpack(">I4s", data[pos:pos + 8])
        chunk = data[pos + 8:pos + 8 + length]
        pos += 12 + length
        if ctype == b"IHDR":
            width, height, bit_depth, color_type, _, _, interlace = struct.unpack(">IIBBBBB", chunk)
            if bit_depth != 8 or interlace != 0 or color_type not in (2, 6):
                raise ValueError(f"unsupported PNG format bit={bit_depth} color={color_type} interlace={interlace}")
        elif ctype == b"IDAT":
            idat.extend(chunk)
        elif ctype == b"IEND":
            break
    raw = zlib.decompress(bytes(idat))
    bpp = 3 if color_type == 2 else 4
    stride = width * bpp
    recon = bytearray(height * stride)
    off = 0
    for y in range(height):
        flt = raw[off]
        off += 1
        row_start = y * stride
        for x in range(stride):
            val = raw[off + x]
            a = recon[row_start + x - bpp] if x >= bpp else 0
            b = recon[row_start - stride + x] if y > 0 else 0
            c = recon[row_start - stride + x - bpp] if (y > 0 and x >= bpp) else 0
            if flt == 0:
                p = 0
            elif flt == 1:
                p = a
            elif flt == 2:
                p = b
            elif flt == 3:
                p = (a + b) >> 1
            elif flt == 4:
                pa, pb, pc = abs(b - c), abs(a - c), abs(a + b - 2 * c)
                p = a if (pa <= pb and pa <= pc) else (b if pb <= pc else c)
            else:
                raise ValueError(f"unknown PNG filter {flt}")
            recon[row_start + x] = (val + p) & 255
        off += stride
    return width, height, (recon, bpp)


def sample_10_slice_contrast(bg_png: bytes, text_boxes: list[dict], *, scale: float = 1.0) -> list[dict]:
    """Evaluate 10 horizontal background samples per visible SVG text box against rendered PNG pixels.

    Returns a list of finding dicts for offscreen or low-contrast boxes.
    """
    img_w, img_h, (buf, bpp) = decode_png_rgb(bg_png)
    stride = img_w * bpp
    findings: list[dict] = []
    for txt in text_boxes:
        if txt.get("offscreen"):
            findings.append({"code": "gcontrast.offscreen", "text": txt.get("text", "")[:24]})
            continue
        r_fg, g_fg, b_fg, a_fg = parse_rgba(txt.get("fill", "#1F1D1A"))
        fg_rgba = (r_fg, g_fg, b_fg, a_fg * float(txt.get("alpha", 1.0)))
        bx = txt["box"]
        min_cr = 999.0
        valid = 0
        for s_idx in range(10):
            px = int((bx["x"] + bx["w"] * (s_idx + 0.5) / 10.0) * scale)
            py = int((bx["y"] + bx["h"] * 0.5) * scale)
            if 0 <= px < img_w and 0 <= py < img_h:
                idx_px = py * stride + px * bpp
                bg_rgb = (buf[idx_px], buf[idx_px + 1], buf[idx_px + 2])
                eff_fg = composite_rgba(fg_rgba, bg_rgb)
                min_cr = min(min_cr, contrast_ratio(eff_fg, bg_rgb))
                valid += 1
        eff_size = float(txt.get("effSize", 16.0))
        floor = 3.0 if eff_size >= 24.0 else 4.5
        if valid == 0:
            findings.append({"code": "gcontrast.offscreen", "text": txt.get("text", "")[:24]})
        elif min_cr < floor:
            findings.append({
                "code": "gcontrast.slice_low",
                "text": txt.get("text", "")[:24],
                "min_contrast": round(min_cr, 2),
                "floor": floor,
                "samples": valid,
            })
    return findings
