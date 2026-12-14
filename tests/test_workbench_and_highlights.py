import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SUITE = Path(__file__).resolve().parents[1]
SHARED_DIR = SUITE / "_shared"
SYN_SCRIPTS = SUITE / "lj-synthesis" / "scripts"
READ_SCRIPTS = SUITE / "lj-read" / "scripts"

for p in (SHARED_DIR, SYN_SCRIPTS, READ_SCRIPTS):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from compile_highlights import compile_markdown  # noqa: E402
from extract_rcs import extract_rcs_from_md  # noqa: E402
from pdf_highlight import (  # noqa: E402
    build_page_index,
    parse_pdf_plus_anchor,
    resolve_page_highlight,
    verify_selection_bounds,
)
from verify_synthesis import verify_content  # noqa: E402
from workbench import detect_workbench, format_pdf_locator, upsert_obsidian_workspace  # noqa: E402


class TestWorkbenchAndHighlights(unittest.TestCase):
    def test_detect_workbench_isolation(self) -> None:
        old_hub = os.environ.pop("LJ_HUB_ROOT", None)
        old_papers = os.environ.pop("LJ_PAPERS_DIR", None)
        try:
            with tempfile.TemporaryDirectory() as tmp:
                plain_dir = Path(tmp) / "standalone-paper"
                plain_dir.mkdir(parents=True)
                wb_plain = detect_workbench(plain_dir / "dossier.md", profile="auto")
                self.assertEqual(wb_plain["profile"], "plain")
                self.assertEqual(wb_plain["papers_dir"], plain_dir.resolve() / "corpus")

                hub_dir = Path(tmp) / "mock-hub"
                (hub_dir / "10_raw" / "papers").mkdir(parents=True)
                (hub_dir / "20_wiki").mkdir()
                (hub_dir / "30_work" / "research").mkdir(parents=True)
                wb_hub = detect_workbench(hub_dir / "30_work" / "research" / "dossier.md", profile="auto")
                self.assertEqual(wb_hub["profile"], "obsidian-hub")
                self.assertEqual(wb_hub["vault_root"], hub_dir.resolve())
                self.assertTrue(wb_hub["is_hub_vault"])
        finally:
            if old_hub is not None:
                os.environ["LJ_HUB_ROOT"] = old_hub
            if old_papers is not None:
                os.environ["LJ_PAPERS_DIR"] = old_papers

    def test_format_pdf_locator(self) -> None:
        p_link = format_pdf_locator("corpus/a.pdf", 4, "P4", profile="plain", selection="1,0,2,3", color="yellow")
        self.assertEqual(p_link, "[P4](corpus/a.pdf#page=4)")
        h_link = format_pdf_locator(
            "10_raw/papers/a.pdf", 4, "P4 原句", profile="obsidian-hub", selection="1,0,2,3", color="red", in_table=True
        )
        self.assertEqual(h_link, r"[[10_raw/papers/a.pdf#page=4&selection=1,0,2,3&color=red\|P4 原句]]")

    def test_resolve_page_highlight_ligatures_hyphens_and_bounds(self) -> None:
        items = [
            "Wiley Online Library Downloaded from https://example.com by user",
            "Other types of aban-",
            "",
            "donment show \ufb01xed decline (n = 48).",
            "Second column starts here.",
        ]
        norm_text, _ = build_page_index(items)
        self.assertIn("abandonment show fixed decline", norm_text)
        self.assertNotIn("Wiley Online Library", norm_text)

        kind, param, preview = resolve_page_highlight(
            {"viewBox": [0, 0, 612, 792], "items": items},
            "Other types of abandonment show fixed decline (n = 48).",
        )
        self.assertEqual(kind, "selection")
        self.assertIn("fixed decline", preview)
        parsed = parse_pdf_plus_anchor(f"page=2&selection={param}&color=yellow")
        ok, errs, snip = verify_selection_bounds(parsed, page_items=items)
        self.assertTrue(ok, errs)
        self.assertIn("Other", snip)

        # Out-of-bounds detection
        bad = parse_pdf_plus_anchor("page=2&selection=1,0,99,5&color=yellow")
        ok_bad, errs_bad, _ = verify_selection_bounds(bad, page_items=items)
        self.assertFalse(ok_bad)
        self.assertTrue(any("item count" in e for e in errs_bad))

        # Figure-only rect fallback (<3 non-empty text items)
        rk, rparam, _ = resolve_page_highlight({"viewBox": [0, 0, 600, 800], "items": ["Fig. 1"]}, "__RECT_FIG__")
        self.assertEqual(rk, "rect")
        rparsed = parse_pdf_plus_anchor(f"page=6&rect={rparam}&color=yellow")
        self.assertTrue(verify_selection_bounds(rparsed)[0])

        # Honesty: unmatched explicit phrase never falls back silently
        uk, uparam, _ = resolve_page_highlight({"viewBox": [0, 0, 612, 792], "items": items}, "nonexistent quantum zebra")
        self.assertEqual(uk, "unmatched")
        self.assertEqual(uparam, "")

    def test_compile_highlights_and_verify_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            papers = root / "10_raw" / "papers"
            papers.mkdir(parents=True)
            (root / "20_wiki").mkdir()
            (root / "30_work").mkdir()
            pdf_file = papers / "demo.pdf"
            import pymupdf
            with pymupdf.open() as doc:
                for _ in range(5):
                    doc.new_page()
                doc.save(pdf_file)
            md_file = papers / "demo.md"
            md_file.write_text(
                '---\nslug: demo\ntitle: "Demo Study"\nauthors_year: "Doe 2024"\ndoi: "10.1000/demo"\n'
                'pdf_file: "10_raw/papers/demo.pdf"\npage_count: 5\n---\n\n'
                "<!-- pdf-p0002 -->\nCompensation triggered moral hazard and habitat expansion (n = 42, p < 0.01).\n",
                encoding="utf-8",
            )

            # extract_rcs preserves verbatim_quote and highlight_role
            cards = extract_rcs_from_md(md_file, "compensation moral hazard", workbench_profile="obsidian-hub")
            self.assertEqual(len(cards), 1)
            self.assertIn("Compensation triggered moral hazard", cards[0]["verbatim_quote"])
            from urllib.parse import parse_qs
            self.assertNotIn("search=", cards[0]["locator"])
            locator = cards[0]["search_locator"]
            self.assertTrue(locator.startswith("[[") and locator.endswith("]]"))
            target, sep, label = locator[2:-2].partition("|")
            document, _, fragment = target.partition("#")
            self.assertEqual(document, "10_raw/papers/demo.pdf")
            params = parse_qs(fragment, strict_parsing=True)
            self.assertEqual(params["page"], ["2"])
            self.assertEqual(params["search"], [cards[0]["verbatim_quote"]])
            self.assertTrue(sep and label.endswith("P2"))

            draft = (
                "---\nkind: dossier\nprovenance: ai-draft\nprivacy: lab-internal\nupdated: 2026-11-25\n---\n\n"
                "# Demo Dossier\n\n"
                "## 我的直觉、困惑与主线草稿 (Author Lock)\n- test\n\n"
                "| Study | Finding | Locator |\n"
                "| :--- | :--- | :--- |\n"
                "| **Doe 2024** | Moral hazard ([[10_raw/papers/demo.pdf#page=2|P2 原句]]<!-- hl:red:Compensation triggered moral hazard -->) | [[10_raw/papers/demo.pdf#page=2|P2]] |\n\n"
                "## Changelog\n- `2026-11-25`: test\n"
            )
            dump = {
                "10_raw/papers/demo.pdf": {
                    "2": {
                        "viewBox": [0, 0, 612, 792],
                        "items": ["Header", "Compensation triggered moral hazard and habitat expansion (n = 42, p < 0.01)."],
                    }
                }
            }
            compiled_hub, stats_hub = compile_markdown(draft, root, profile="obsidian-hub", pdfjs_dump=dump, strict=True)
            self.assertTrue(stats_hub["ok"], stats_hub)
            self.assertEqual(stats_hub["selection_hits"], 1)
            self.assertIn("&color=red\\|", compiled_hub)

            res_hub = verify_content(compiled_hub, root / "30_work" / "dossier.md", root, pdfjs_dump=dump)
            self.assertTrue(res_hub["ok"], res_hub)
            self.assertEqual(res_hub["warnings"], [])
            self.assertEqual(res_hub["checked_selections"], 1)

            compiled_plain, stats_plain = compile_markdown(draft, root, profile="plain")
            self.assertIn("[P2 原句](10_raw/papers/demo.pdf#page=2)", compiled_plain)
            self.assertEqual(stats_plain["plain_links"], 2)
            res_plain = verify_content(compiled_plain, root / "30_work" / "dossier.md", root)
            self.assertTrue(res_plain["ok"], res_plain)
            self.assertEqual(res_plain["checked_pdf_links"], 2)

    def test_upsert_obsidian_workspace_preserves_existing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            obs = root / ".obsidian"
            obs.mkdir()
            ws_file = obs / "workspaces.json"
            ws_file.write_text(json.dumps({"workspaces": {"existing-ws": {"active": "leaf1"}}, "active": "existing-ws"}), encoding="utf-8")
            ok = upsert_obsidian_workspace(
                root,
                "SURF26 乱翻书",
                "30_work/research/surf26/dossier.md",
                [("10_raw/papers/a.pdf", 2), ("10_raw/papers/b.pdf", 7)],
                ["30_work/research/surf26/STATUS.md"],
            )
            self.assertTrue(ok)
            updated = json.loads(ws_file.read_text(encoding="utf-8"))
            self.assertIn("existing-ws", updated["workspaces"])
            ws_main = updated["workspaces"]["SURF26 乱翻书"]["main"]["children"]
            self.assertEqual(ws_main[0]["dimension"], 52.0)
            self.assertEqual(ws_main[0]["type"], "split")
            self.assertEqual(ws_main[0]["direction"], "horizontal")
            self.assertEqual(len(ws_main[0]["children"]), 2)
            self.assertEqual(ws_main[1]["dimension"], 48.0)


if __name__ == "__main__":
    unittest.main()
