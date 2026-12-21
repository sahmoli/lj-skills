#!/usr/bin/env python3
"""Pack local bone-paper museum plates (PNG/JPEG/WebP) into an explainer manifest as inline data URIs.

Python 3.11+ standard library only (optionally compresses PNG->JPEG if Pillow is present and --jpeg is passed).
Keeps standalone explainers 100% offline with zero external URLs or local path leaks.
"""
from __future__ import annotations

import argparse
import base64
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from build_explainer import load_strict_json  # noqa: E402

MIME_BY_EXT = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
}


def pack_plates(
    manifest_path: Path,
    plates_dir: Path,
    out_manifest: Path,
    max_width: int = 1600,
    jpeg_quality: int | None = None,
) -> dict:
    manifest = load_strict_json(manifest_path)
    plates: dict[str, str] = {}
    if isinstance(manifest.get("plates"), dict):
        for k, v in manifest["plates"].items():
            if isinstance(v, str) and v.startswith("data:image/"):
                plates[str(k)] = v

    if not plates_dir.is_dir():
        raise FileNotFoundError(f"plates directory not found: {plates_dir}")

    packed_info = []
    for p in sorted(plates_dir.iterdir()):
        if not p.is_file():
            continue
        ext = p.suffix.lower()
        if ext not in MIME_BY_EXT:
            continue
        key = p.stem
        raw = p.read_bytes()
        mime = MIME_BY_EXT[ext]

        if jpeg_quality is not None:
            try:
                from io import BytesIO
                from PIL import Image

                with Image.open(p) as im:
                    im = im.convert("RGB")
                    if im.width > max_width:
                        new_h = max(1, int(round(im.height * (max_width / im.width))))
                        im = im.resize((max_width, new_h), Image.Resampling.LANCZOS)
                    buf = BytesIO()
                    im.save(buf, format="JPEG", quality=jpeg_quality, optimize=True)
                    raw = buf.getvalue()
                    mime = "image/jpeg"
            except ImportError:
                pass

        plates[key] = f"data:{mime};base64," + base64.b64encode(raw).decode("ascii")
        packed_info.append({"key": key, "mime": mime, "bytes": len(raw)})

    manifest["plates"] = plates
    out_manifest.parent.mkdir(parents=True, exist_ok=True)
    out_manifest.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return {
        "ok": True,
        "plates_packed": len(packed_info),
        "total_bytes": sum(x["bytes"] for x in packed_info),
        "plates": packed_info,
        "out_manifest": str(out_manifest),
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Pack local museum plates into an explainer manifest as inline data URIs.")
    ap.add_argument("--manifest", required=True, type=Path, help="Input manifest.json")
    ap.add_argument("--plates-dir", required=True, type=Path, help="Directory of PNG/JPEG/WebP bone-paper plates")
    ap.add_argument("--out", required=True, type=Path, help="Output manifest path")
    ap.add_argument("--max-width", type=int, default=1600, help="Max width when Pillow re-encodes JPEG")
    ap.add_argument("--jpeg-quality", type=int, default=None, help="Optional JPEG quality (e.g. 84) if Pillow is installed")
    args = ap.parse_args(argv)

    try:
        res = pack_plates(args.manifest, args.plates_dir, args.out, max_width=args.max_width, jpeg_quality=args.jpeg_quality)
    except Exception as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False, indent=2))
        return 1
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
