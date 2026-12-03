import json
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

SUITE = Path(__file__).resolve().parents[1]
SHARED_DIR = SUITE / "_shared"
READ_SCRIPTS = SUITE / "lj-read" / "scripts"

for p in (SHARED_DIR, READ_SCRIPTS):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from extract_rcs import extract_rcs_from_md, main as rcs_main  # noqa: E402
from preflight_work import run_preflight, static_audit_code_bundle  # noqa: E402
from promote_to_wiki import promote_companion_to_wiki  # noqa: E402
from workbench import upsert_obsidian_workspace  # noqa: E402


class TestReadV4AndDeepReadWorkbench(unittest.TestCase):
    def test_preflight_catches_unocred_jats_omission_and_truncation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            # 1. Un-OCRed stub pages (Feynman-style)
            book_md = root / "feynman-stub.md"
            pages = ["<!-- pdf-p0001 -->\nForeword text with terminal period.\n"]
            pages.extend(
                f"<!-- pdf-p{i:04d} -->\n*(本页无可提取文本，可能为扫描图或纯图形页)*\n"
                for i in range(2, 11)
            )
            book_md.write_text(
                '---\nkind: book\ntitle: "Stub Book"\npriority: P0\n---\n\n' + "\n".join(pages),
                encoding="utf-8",
            )
            rep_book = run_preflight(book_md, workbench_profile="plain")
            self.assertEqual(rep_book["genre"], "book")
            self.assertEqual(rep_book["recommended_gear"], "Forensic-Interactive")
            self.assertEqual(rep_book["completeness"]["coverage_tier"], "partial")
            codes_book = {f["code"] for f in rep_book["completeness"]["flags"]}
            self.assertIn("missing_or_corrupt_text_layer", codes_book)

            # 2. JATS XML table cells omitted in Markdown (Nelms-style)
            jats_md = root / "nelms.md"
            jats_xml = root / "nelms.jats.xml"
            jats_md.write_text(
                '---\ntitle: "Think Aloud"\n---\n<!-- jats-sec:1 -->\nComplete prose sentence.\n',
                encoding="utf-8",
            )
            jats_xml.write_text(
                "<article><body><table-wrap><table><tr><th>Group</th><th>Constructive</th></tr>"
                "<tr><td colspan='1'>Faculty</td><td>75%</td></tr></table></table-wrap></body></article>",
                encoding="utf-8",
            )
            rep_jats = run_preflight(jats_md, workbench_profile="plain")
            self.assertEqual(rep_jats["completeness"]["coverage_tier"], "partial")
            self.assertIn(
                "jats_table_cells_omitted_in_md",
                {f["code"] for f in rep_jats["completeness"]["flags"]},
            )

            # 3. Mid-sentence EOF truncation ignoring page-number footer (Marshall-style)
            trunc_md = root / "marshall.md"
            trunc_md.write_text(
                '---\ntitle: "Annotation"\n---\n<!-- pdf-p0006 -->\n'
                "**_Interpretive._** In these markings we may find both the sublime and\n\n**_136_**\n",
                encoding="utf-8",
            )
            rep_trunc = run_preflight(trunc_md, workbench_profile="plain")
            self.assertIn(
                "mid_sentence_eof_truncation",
                {f["code"] for f in rep_trunc["completeness"]["flags"]},
            )

    def test_static_code_audit_and_zip_traversal_guard(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            zpath = Path(tmp) / "sim.zip"
            with zipfile.ZipFile(zpath, "w", compression=zipfile.ZIP_DEFLATED) as zf:
                zf.writestr(
                    "sim/publishedsimcode.R",
                    "q1 = quantile(df$Chc, na.rm=TRUE)[c(2,4)]\n"
                    "sitesvals = c(2,5,10,25,50)\n"
                    "se = qnorm(0.975)*sqrt(var(c(tempta))/length(c(tempta)))\n",
                )
                zf.writestr("sim/empiricaldata.csv", "DatasetID,Chc\n1,0.2\n2,0.4\n")
                zf.writestr("../../evil.py", "import os\n")

            audit = static_audit_code_bundle([zpath])
            self.assertFalse(audit["reproduction_executed"])
            kinds = {c["kind"] for c in audit["cues"]}
            self.assertIn("quantile_or_iqr_trim", kinds)
            self.assertIn("sample_or_grid_vector", kinds)
            self.assertIn("se_or_ci_formula", kinds)
            self.assertIn("dataset_table_summary", kinds)
            self.assertTrue(any("path traversal" in w for w in audit["warnings"]))

    def test_polymorphic_rcs_and_question_bound_cache(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            paper_md = root / "study.md"
            paper_md.write_text(
                '---\nslug: study\ntitle: "RCT"\npdf_file: "corpus/study.pdf"\n---\n'
                "<!-- pdf-p0003 -->\nAmong undergraduate students (N = 195), replacing text with summaries "
                "contrary to expectations worsened retention (p < 0.01).\n",
                encoding="utf-8",
            )
            cards_p = extract_rcs_from_md(
                paper_md,
                "summaries retention undergraduate",
                hypothesis="summaries improve retention",
                workbench_profile="plain",
            )
            self.assertEqual(len(cards_p), 1)
            c0 = cards_p[0]
            self.assertEqual(c0["highlight_role"], "counterevidence")
            self.assertEqual(c0["role_label"], "[反证]")
            self.assertEqual(c0["anti_generalization_slots"]["slot_schema"], "paper_3slot")
            self.assertIn("N = 195", c0["anti_generalization_slots"]["denominator_and_unit"])

            arch_md = root / "cul-dar119.md"
            arch_md.write_text(
                '---\nslug: cul-dar119\nkind: archive\nvenue: "CUL-DAR119"\n---\n'
                "## Folio 2v\nDarwin marked Dr Lang Australia as Trash skimmed in his reading notebook.\n",
                encoding="utf-8",
            )
            cards_a = extract_rcs_from_md(arch_md, "Darwin skimmed notebook", workbench_profile="plain")
            self.assertEqual(cards_a[0]["genre"], "archive")
            self.assertEqual(cards_a[0]["anti_generalization_slots"]["slot_schema"], "archive_3slot")
            self.assertNotIn("denominator_and_unit", cards_a[0]["anti_generalization_slots"])

            # Incremental cache must invalidate when --question changes
            out_jsonl = root / "rcs.jsonl"
            rcs_main(["--md", str(paper_md), "--question", "summaries retention", "--incremental", "--out", str(out_jsonl)])
            first_rows = [json.loads(ln) for ln in out_jsonl.read_text(encoding="utf-8").splitlines() if ln.strip()]
            self.assertEqual(first_rows[0]["question"], "summaries retention")

            rcs_main(["--md", str(paper_md), "--question", "undergraduate students", "--incremental", "--out", str(out_jsonl)])
            second_rows = [json.loads(ln) for ln in out_jsonl.read_text(encoding="utf-8").splitlines() if ln.strip()]
            self.assertEqual(second_rows[0]["question"], "undergraduate students")

    def test_deep_read_workspace_layouts_and_clean_room_promotion(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".obsidian").mkdir()
            upsert_obsidian_workspace(
                root,
                "Deep Read Laptop",
                "30_work/proj/reading/comp.md",
                [("10_raw/papers/p.pdf", 8)],
                layout="deep-read",
                pinned_leaves=[("10_raw/papers/p.pdf", 4)],
            )
            upsert_obsidian_workspace(
                root,
                "Deep Read Wide",
                "30_work/proj/reading/comp.md",
                [("10_raw/papers/p.pdf", 8)],
                layout="deep-read-wide",
                pinned_leaves=[("10_raw/papers/p.pdf", 4)],
            )
            ws_data = json.loads((root / ".obsidian" / "workspaces.json").read_text(encoding="utf-8"))

            laptop = ws_data["workspaces"]["Deep Read Laptop"]
            self.assertTrue(laptop["right"]["collapsed"])
            self.assertEqual([c["dimension"] for c in laptop["main"]["children"]], [62.0, 38.0])
            self.assertEqual(len(laptop["main"]["children"][0]["children"]), 2)
            self.assertEqual(
                laptop["main"]["children"][1]["children"][0]["state"]["state"]["mode"],
                "source",
            )

            wide = ws_data["workspaces"]["Deep Read Wide"]
            self.assertEqual([c["dimension"] for c in wide["main"]["children"]], [42.0, 24.0, 34.0])

            # Test companion skeleton emission + validator + clean-room promotion stripping AI <details>
            md_src = root / "paper.md"
            md_src.write_text(
                '---\ntitle: "Test Paper"\nauthors_year: "Lee 2026"\nvenue: "Ecology"\n'
                'serves: "proj-a"\nwhy_read: "Check SE denominator"\n---\n<!-- pdf-p0001 -->\nFull text body.\n',
                encoding="utf-8",
            )
            comp_path = root / "30_work" / "proj-a" / "reading" / "comp.md"
            run_preflight(md_src, workbench_profile="plain", emit_companion=comp_path)

            # Empty scratchpad must be blocked from polluting 20_wiki/notes/
            wiki_target = root / "20_wiki" / "notes" / "lee-2026-insight.md"
            with self.assertRaises(ValueError):
                promote_companion_to_wiki(comp_path, wiki_target)

            # Add human reflection while keeping AI <details> block
            populated = comp_path.read_text(encoding="utf-8").replace(
                "- **我的预判 / 自解**：",
                "- **我的预判 / 自解**：大样本只压低抽样标准误，消不掉基线偏倚（见 [P8](corpus/p.pdf#page=8)）。",
            )
            comp_path.write_text(populated, encoding="utf-8")

            val = subprocess.run(
                [sys.executable, str(READ_SCRIPTS / "validate_companion.py"), str(comp_path)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(val.returncode, 0, val.stdout + val.stderr)

            prom = promote_companion_to_wiki(comp_path, wiki_target, today="2026-12-01")
            self.assertTrue(prom["ok"])
            wiki_txt = wiki_target.read_text(encoding="utf-8")
            self.assertIn("provenance: author-confirmed", wiki_txt)
            self.assertIn("大样本只压低抽样标准误", wiki_txt)
            self.assertNotIn("<details", wiki_txt)
            self.assertNotIn("【解释模型】", wiki_txt)


if __name__ == "__main__":
    unittest.main()
