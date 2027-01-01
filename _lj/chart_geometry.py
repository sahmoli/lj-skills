"""Local SVG/PDF chart-geometry evidence shared by the visual carriers."""
from __future__ import annotations

import base64
from functools import lru_cache
from pathlib import Path
import re
import xml.etree.ElementTree as ET


@lru_cache(maxsize=1)
def _probe() -> str:
    return Path(__file__).with_suffix(".js").read_text(encoding="utf-8")


def inspect_page(page, root_selector: str = "") -> dict:
    return _inspect(page, {"rootSelector": root_selector})


def _inspect(page, options: dict) -> dict:
    probe = page.evaluate_handle(_probe(), options)
    try:
        while clip := probe.evaluate("probe => probe.prepareMasks()"):
            image = page.screenshot(clip=clip, scale="css")
            probe.evaluate("(probe, png) => probe.readMasks(png)", base64.b64encode(image).decode("ascii"))
        return probe.evaluate("probe => probe.finish()")
    finally:
        probe.evaluate("probe => probe.dispose()")
        probe.dispose()


def unavailable(reason: str, status="unverified") -> dict:
    return {"status": status, "findings": [], "gaps": [reason]}


def _inert_svg(svg: str) -> str:
    """Use a fresh page with no executable markup or accessible subresources."""
    root = ET.fromstring(svg)
    if root.tag.rsplit("}", 1)[-1] != "svg":
        raise ValueError("expected SVG document")
    for el in root.iter():
        el.tag = el.tag.rsplit("}", 1)[-1]
        for child in list(el):
            if child.tag.rsplit("}", 1)[-1].lower() in {
                "script", "foreignobject", "animate", "animatecolor", "animatetransform",
                "animatemotion", "set", "discard",
            }:
                # Keep a marker so dropped content cannot count as measured.
                child.clear()
                child.tag = "foreignObject"
        for attribute in list(el.attrib):
            key = attribute.rsplit("}", 1)[-1]
            value = el.attrib[attribute]
            if (key.lower().startswith("on") or key in {"href", "src"} and
                    not value.startswith(("#", "data:"))):
                del el.attrib[attribute]
            elif attribute.endswith("}space"):
                del el.attrib[attribute]
                if value == "preserve":
                    el.set("white-space", "pre")
    return ET.tostring(root, encoding="unicode")


def _pdf_glyphs(page) -> dict:
    """Recover positioned glyph outlines from the exact PDF, without font substitution."""
    root = ET.fromstring(page.get_svg_image(text_as_path=True))
    paths, uses = {}, []
    for node in root.iter():
        tag = node.tag.rsplit("}", 1)[-1]
        if tag == "path" and (key := node.get("id")):
            paths[key] = [[node.get("d", ""), node.get("transform")]]
        if tag == "g" and (key := node.get("id")) and not node.get("transform") and len(node):
            if all(child.tag.rsplit("}", 1)[-1] == "path" for child in node):
                paths[key] = [[child.get("d", ""), child.get("transform")] for child in node]
        if tag == "use" and (key := node.get("{http://www.w3.org/1999/xlink}href")):
            char = node.get("data-text", "")
            transform = re.fullmatch(r"matrix\(([^)]+)\)", node.get("transform", ""))
            if transform and char.strip():
                stroke = node.get("stroke") if node.get("fill") == "none" else None
                width = float(node.get("stroke-width", "1")) if stroke else 0
                uses.append([key[1:], char, [float(n) for n in re.split(r"[,\s]+", transform[1])],
                             stroke or node.get("fill", "#000000"), width])
    return {"outlines": paths, "positions": uses}


def inspect_vector(path: Path, pages=None) -> dict:
    """Screen an SVG or PDF. PDF geometry comes from the export's vector display list."""
    from .browser import launch_chromium

    suffix = path.suffix.lower()
    document = None
    try:
        if suffix == ".svg":
            raw = path.read_text(encoding="utf-8-sig")
            # Preserve the headless fallback for diagram-only legacy figures.
            # This is a coverage gap, never a chart geometry pass.
            has_labels_or_marks = re.search(
                r"<(?:[\w-]+:)?(?:text|circle|ellipse|use|image|foreignObject|script)\b", raw, re.I)
            has_curves = re.search(r"""<(?:[\w-]+:)?path\b[^>]*\sd\s*=\s*(['"])[^'"]*[cCqQaA][^'"]*\1""", raw)
            if not (has_labels_or_marks or has_curves):
                return unavailable("SVG has no recognized chart labels or round mark elements", "not-detected")
            vector_pages = [(1, raw)]
        elif suffix == ".pdf":
            import fitz

            # Read the final bytes once. Malformed files must not leave a
            # native file handle locked on Windows if opening the PDF fails.
            document = fitz.open(stream=path.read_bytes(), filetype="pdf")
            selected = range(len(document)) if pages is None else pages
            vector_pages = ((i + 1, document[i].get_svg_image(text_as_path=False)) for i in selected)
        else:
            return unavailable("raster export has no recoverable mark, tick or paint-order geometry")
        from playwright.sync_api import sync_playwright

        results = []
        with sync_playwright() as runtime:
            browser = launch_chromium(runtime)
            ctx = browser.new_context(offline=True, service_workers="block")
            # Internal fragment references and inline data do not need requests.
            ctx.route("**/*", lambda route: route.abort())
            if hasattr(ctx, "route_web_socket"):
                ctx.route_web_socket("**/*", lambda ws: ws.close())
            page = ctx.new_page()
            for number, svg in vector_pages:
                page.set_content('<meta http-equiv="Content-Security-Policy" content="'
                                 "default-src 'none'; style-src 'unsafe-inline'; img-src data:; font-src data:"
                                 '">' + _inert_svg(svg))
                page.evaluate("() => document.fonts.ready")
                glyphs = _pdf_glyphs(document[number - 1]) if document is not None else None
                results.append({"page": number, **_inspect(page, {"pdfGlyphs": glyphs})})
            ctx.close()
            browser.close()
    except Exception as exc:
        return unavailable(f"local vector geometry unavailable ({type(exc).__name__})")
    finally:
        if document is not None:
            document.close()
    findings = [{"page": item["page"], **f} for item in results for f in item["findings"]]
    statuses = {item["status"] for item in results}
    status = next((s for s in ("fail", "partial", "screened") if s in statuses), "not-detected")
    return {"status": status, "findings": findings, "pages": results,
            "gaps": sorted({g for item in results for g in item["gaps"]}),
            "limitations": sorted({g for item in results for g in item["limitations"]})}


def findings_as_errors(result: dict) -> list[str]:
    return [f"chart geometry {f['code']} (page {f.get('page', 1)}, "
            f"SVG {f['svg'] + 1}, paint item {f['shape'] + 1})" for f in result["findings"]]
