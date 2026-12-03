#!/usr/bin/env python3
"""PaperQA2-inspired Genre-Polymorphic Anti-Generalization Evidence Extractor (`lj-read` v4.0, stdlib only).

Reads page-anchored (`<!-- pdf-pNNNN -->`), JATS-anchored (`<!-- jats-sec:... -->`),
archival, or timecoded (`<!-- audio-tHH:MM:SS -->`) Markdown files and emits relevance-scored
(`0-10`) evidence records (`rcs.jsonl`) for a target research question:
  - **Genre-Polymorphic 3-Slot Anti-Generalization Contract:**
    - `paper`: `claim_verbatim` + `denominator_and_unit` (explicit `"unreported_in_source"` when
      absent — never fabricated) + `scope_qualifier` (population/setting/condition cues to counter
      Peters & Chin-Yee 2025 generalization bias).
    - `book` / `archive` / `transcript`: `edition_or_folio` + `observation_verbatim` +
      `provenance_and_context_limit` (never forcing fake statistical denominators onto qualitative works).
  - **Non-Colorblind Sidecar Role Labels:** Pairs `highlight_role` (`evidence` | `caveat` |
    `counterevidence`) with explicit text prefixes (`[实证]` | `[前提·分母]` | `[反证]`, where
    `counterevidence` / `purple` activates ONLY when `--hypothesis` is explicitly provided).
  - **Question-Bound Incremental SHA-256 Cache:** Reuses cached rows only when
    `(md_sha256, extractor_version, question, top_k, min_score, workbench_profile, genre, hypothesis)`
    all match.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
SHARED_DIR = SCRIPT_DIR.parent.parent / "_shared"
if str(SHARED_DIR) not in sys.path:
    sys.path.insert(0, str(SHARED_DIR))

from corpus_schema import clean_doi, compute_work_cluster_id, sha256_bytes  # noqa: E402
from search_local_corpus import parse_frontmatter, split_sections, tokenize_query  # noqa: E402
from workbench import VALID_PROFILES, detect_workbench, format_pdf_locator  # noqa: E402

EXTRACTOR_VERSION = "lj-rcs/v4.0"
VALID_GENRES = ("auto", "paper", "book", "archive", "transcript")

QUANT_CUE_RE = re.compile(
    r"\b(?:n\s*=\s*\d+|p\s*[<=>]\s*0?\.\d+|95%\s*(?:ci|cri|hdi)|r2|r²|effect\s+size|odds\s+ratio|hazard\s+ratio)\b",
    re.IGNORECASE,
)

DENOM_UNIT_RE = re.compile(
    r"(?:\b[Nn]\s*=\s*\d[\d,]*|\b\d+\s*(?:of|/)\s*\d+\s*[A-Za-z\u4e00-\u9fff]*|"
    r"\b\d[\d,]*\s+(?:participants|students|patients|clinicians|sites|plots|trials|papers|studies|sessions|prompts)\b)",
    re.IGNORECASE,
)

QUALIFIER_CUE_RE = re.compile(
    r"\b(?:among|within|restricted\s+to|limited\s+to|under\s+\w+\s+conditions?|in\s+(?:secondary|undergraduate|adult|clinical|laboratory|simulated|observational|cross-sectional)[^.,;]{0,45}|"
    r"assuming|when\s+[^.,;]{3,45}|only\s+(?:in|when|for)\s+[^.,;]{3,45})\b",
    re.IGNORECASE,
)

CAVEAT_CUE_RE = re.compile(
    r"\b(?:bias|biased|confound\w*|limitation\w*|flaw\w*|fail\w*|overestimat\w*|underestimat\w*|"
    r"artifact\w*|attrition|decay\w*|habituat\w*|pseudoreplicat\w*|short-?term|unsubstantiated|"
    r"no effect|null|contradict\w*|caveat\w*|retract\w*|miscalculat\w*|sign error)\b",
    re.IGNORECASE,
)

COUNTER_CUE_RE = re.compile(
    r"\b(?:contrary\s+to|in\s+contrast|however|unexpected\w*|paradox\w*|opposite|refut\w*|disprov\w*|"
    r"did\s+not\s+differ|no\s+significant\s+difference|null\s+effect|backfir\w*|worsen\w*)\b",
    re.IGNORECASE,
)

ROLE_LABELS = {
    "evidence": "[实证]",
    "caveat": "[前提·分母]",
    "counterevidence": "[反证]",
}

ROLE_COLORS = {
    "evidence": "yellow",
    "caveat": "red",
    "counterevidence": "purple",
}


def _infer_genre(meta: dict[str, Any], body: str, md_path: Path, requested: str = "auto") -> str:
    if requested != "auto":
        return requested
    kind = str(meta.get("kind") or meta.get("genre") or meta.get("source_format") or "").lower()
    p_str = md_path.as_posix().lower()
    if "archive" in kind or "facsimile" in kind or "cul-dar" in p_str or "marginalia" in p_str:
        return "archive"
    if "transcript" in kind or "podcast" in kind or "<!-- audio-t" in body or "/transcripts/" in p_str:
        return "transcript"
    if "book" in kind or "/books/" in p_str:
        return "book"
    return "paper"


def _pick_verbatim_quote(sentences: list[str], matched: list[str]) -> str:
    """Select one clean 60-200 char verbatim sentence with strongest term/quant density."""
    best_sent = ""
    best_rank = (-1, -1)
    for sent in sentences:
        s = re.sub(r"\s+", " ", sent).strip()
        if len(s) < 35:
            continue
        low = s.lower()
        term_hits = sum(1 for t in matched if t in low)
        quant_hits = 1 if QUANT_CUE_RE.search(s) else 0
        len_ok = 1 if 55 <= len(s) <= 205 else 0
        rank = (term_hits * 2 + quant_hits + len_ok, -abs(len(s) - 135))
        if rank > best_rank:
            best_rank = rank
            best_sent = s
    if not best_sent and sentences:
        best_sent = re.sub(r"\s+", " ", sentences[0]).strip()
    if len(best_sent) <= 200:
        return best_sent
    words = best_sent[:200].rsplit(" ", 1)[0]
    return words.strip(" ,;:-")


def _extract_polymorphic_slots(
    genre: str,
    txt: str,
    verbatim_quote: str,
    meta: dict[str, Any],
    ch: dict[str, Any],
) -> dict[str, str]:
    if genre == "paper":
        denoms = list(dict.fromkeys(m.group(0).strip() for m in DENOM_UNIT_RE.finditer(txt)))[:3]
        quals = list(dict.fromkeys(m.group(0).strip() for m in QUALIFIER_CUE_RE.finditer(txt)))[:2]
        return {
            "slot_schema": "paper_3slot",
            "claim_verbatim": verbatim_quote,
            "denominator_and_unit": "; ".join(denoms) if denoms else "unreported_in_source",
            "scope_qualifier": "; ".join(quals) if quals else "unreported_in_chunk",
        }
    folio_parts = [
        str(meta.get("venue") or meta.get("source_format") or genre),
        str(ch.get("section") or ""),
        str(ch.get("anchor") or (f"p.{ch['page']}" if ch.get("page") is not None else "")),
    ]
    folio = " · ".join(p for p in folio_parts if p)
    prov_note = str(meta.get("verification_status") or meta.get("status_note") or meta.get("provenance") or "primary_local_text")
    return {
        "slot_schema": f"{genre}_3slot",
        "edition_or_folio": folio or "unanchored",
        "observation_verbatim": verbatim_quote,
        "provenance_and_context_limit": prov_note,
    }


def extract_rcs_from_md(
    md_path: Path,
    question: str,
    top_k: int = 6,
    min_score: int = 2,
    workbench_profile: str = "plain",
    raw_bytes: bytes | None = None,
    genre: str = "auto",
    hypothesis: str = "",
) -> list[dict[str, Any]]:
    buf = raw_bytes if raw_bytes is not None else md_path.read_bytes()
    digest = sha256_bytes(buf)
    raw = buf.decode("utf-8", errors="replace")
    meta, body = parse_frontmatter(raw)
    slug = meta.get("slug") or md_path.stem
    doi = clean_doi(meta.get("doi"))
    pdf_file = meta.get("pdf_file") or ""
    resolved_genre = _infer_genre(meta, body, md_path, requested=genre)
    cid = compute_work_cluster_id({"slug": slug, "doi": doi, "title": meta.get("title"), "authors_year": meta.get("authors_year")})

    phrase, terms = tokenize_query(question)
    _, hyp_terms = tokenize_query(hypothesis) if hypothesis.strip() else ("", [])
    chunks = split_sections(body)
    scored: list[tuple[float, dict[str, Any]]] = []

    for ch in chunks:
        txt = ch["text"]
        if not txt or len(txt) < 40:
            continue
        low = txt.lower()
        matched = [t for t in terms if t in low]
        if not matched and terms:
            continue
        cov = (len(matched) / max(len(terms), 1)) * 6.0
        tf = min(sum(min(low.count(t), 4) for t in matched) * 0.4, 2.5)
        p_bonus = 1.5 if (len(terms) > 1 and phrase in low) else 0.0
        raw_score = min(10.0, round(cov + tf + p_bonus, 1))
        score_int = int(round(raw_score))
        if score_int < min_score:
            continue

        quants = list(dict.fromkeys(m.group(0) for m in QUANT_CUE_RE.finditer(txt)))[:6]
        sentences = [s.strip() for s in re.split(r"(?<=[.!?。！？])\s+", re.sub(r"\s+", " ", txt)) if s.strip()]
        best_sents = [s for s in sentences if any(t in s.lower() for t in matched)][:3] or sentences[:2]
        quote = " ".join(best_sents)[:480]
        verbatim_quote = _pick_verbatim_quote(best_sents if best_sents else sentences, matched)

        probe_text = f"{verbatim_quote} {quote}"
        if hyp_terms and any(ht in probe_text.lower() for ht in hyp_terms) and COUNTER_CUE_RE.search(probe_text):
            role = "counterevidence"
        elif CAVEAT_CUE_RE.search(verbatim_quote or quote):
            role = "caveat"
        else:
            role = "evidence"

        pno = ch["page"]
        if ch["locator_type"] == "pdf-page" and pno is not None and pdf_file:
            locator = format_pdf_locator(pdf_file, pno, f"P{pno}", profile=workbench_profile)
        elif pno is not None:
            locator = f"p.{pno}"
        else:
            locator = ch["anchor"] or "unanchored"

        slots = _extract_polymorphic_slots(resolved_genre, txt, verbatim_quote, meta, ch)

        scored.append((
            raw_score,
            {
                "schema_version": "lj-rcs/v4",
                "extractor_version": EXTRACTOR_VERSION,
                "genre": resolved_genre,
                "slug": slug,
                "work_cluster_id": cid,
                "title": meta.get("title") or slug,
                "authors_year": meta.get("authors_year") or "",
                "venue": meta.get("venue") or "",
                "doi": doi,
                "pdf_file": pdf_file,
                "question": question,
                "hypothesis": hypothesis,
                "top_k": top_k,
                "min_score": min_score,
                "workbench_profile": workbench_profile,
                "relevance_score": score_int,
                "locator_type": ch["locator_type"],
                "page": pno,
                "section": ch["section"],
                "anchor": ch["anchor"],
                "locator": locator,
                "quantitative_cues": quants,
                "verbatim_excerpt": quote,
                "verbatim_quote": verbatim_quote,
                "highlight_role": role,
                "role_label": ROLE_LABELS[role],
                "highlight_color": ROLE_COLORS[role],
                "anti_generalization_slots": slots,
                "md_path": str(md_path),
                "md_sha256": digest,
            },
        ))

    scored.sort(key=lambda x: x[0], reverse=True)
    return [row for _, row in scored[:top_k]]


def _load_incremental_cache(
    out_path: Path,
    question: str,
    top_k: int,
    min_score: int,
    workbench_profile: str,
    genre: str,
    hypothesis: str,
) -> dict[tuple[str, str], list[dict[str, Any]]]:
    """Index existing `rcs.jsonl` rows by `(md_resolved_or_name, md_sha256)` when ALL query params match."""
    cached: dict[tuple[str, str], list[dict[str, Any]]] = {}
    if not out_path.is_file():
        return cached
    q_norm = " ".join(question.split())
    h_norm = " ".join(hypothesis.split())
    for line in out_path.read_text(encoding="utf-8", errors="replace").splitlines():
        s = line.strip()
        if not s:
            continue
        try:
            row = json.loads(s)
        except Exception:
            continue
        if not isinstance(row, dict):
            continue
        if (
            row.get("extractor_version") != EXTRACTOR_VERSION
            or " ".join(str(row.get("question") or "").split()) != q_norm
            or " ".join(str(row.get("hypothesis") or "").split()) != h_norm
            or row.get("top_k") != top_k
            or row.get("min_score") != min_score
            or row.get("workbench_profile") != workbench_profile
            or (genre != "auto" and row.get("genre") != genre)
        ):
            continue
        mp = str(row.get("md_path") or "")
        digest = str(row.get("md_sha256") or "")
        if mp and digest:
            cached.setdefault((Path(mp).name, digest), []).append(row)
    return cached


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Extract genre-polymorphic anti-generalization RCS evidence JSONL (`lj-read` v4.0).")
    ap.add_argument("--md", action="append", default=[], help="Anchored Markdown file(s) to extract from (repeatable)")
    ap.add_argument("--dir", default="", help="Optional directory of anchored .md files")
    ap.add_argument("--question", required=True, help="Target research question or synthesis dimension")
    ap.add_argument("--hypothesis", default="", help="Optional reader hypothesis to activate `[反证]` counterevidence tagging")
    ap.add_argument("--genre", choices=VALID_GENRES, default="auto", help="Source genre override (auto|paper|book|archive|transcript)")
    ap.add_argument("--top-k", type=int, default=5, help="Max chunks per document (default: 5)")
    ap.add_argument("--min-score", type=int, default=2, help="Minimum 0-10 relevance score (default: 2)")
    ap.add_argument("--workbench", choices=VALID_PROFILES, default="auto", help="Locator profile (auto|plain|obsidian-hub)")
    ap.add_argument("--hub-root", type=Path, default=None, help="Explicit Hub/Obsidian vault root")
    ap.add_argument("--incremental", action="store_true", help="Reuse cached rows from --out when (md_sha256, question, hypothesis, params) match")
    ap.add_argument("--out", required=True, type=Path, help="Output JSONL file path (e.g., rcs.jsonl)")
    args = ap.parse_args(argv)

    md_files: list[Path] = [Path(p) for p in args.md if Path(p).is_file()]
    if args.dir and Path(args.dir).is_dir():
        for p in sorted(Path(args.dir).glob("*.md")):
            if not p.name.startswith("_") and p not in md_files:
                md_files.append(p)

    if not md_files:
        ap.error("Provide at least one existing --md file or --dir containing .md files.")

    wb = detect_workbench(md_files[0], profile=args.workbench, hub_root=args.hub_root)
    cache_map = (
        _load_incremental_cache(
            args.out, args.question, args.top_k, args.min_score, wb["profile"], args.genre, args.hypothesis
        )
        if args.incremental
        else {}
    )

    all_rows: list[dict[str, Any]] = []
    reused_docs = 0
    for mf in md_files:
        raw_buf = mf.read_bytes()
        digest = sha256_bytes(raw_buf)
        ckey = (mf.name, digest)
        if args.incremental and ckey in cache_map:
            all_rows.extend([{**r, "md_path": str(mf)} for r in cache_map[ckey]])
            reused_docs += 1
            continue
        all_rows.extend(
            extract_rcs_from_md(
                mf,
                args.question,
                top_k=args.top_k,
                min_score=args.min_score,
                workbench_profile=wb["profile"],
                raw_bytes=raw_buf,
                genre=args.genre,
                hypothesis=args.hypothesis,
            )
        )

    args.out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=args.out.parent, prefix=".rcs-", suffix=".tmp", delete=False) as tf:
        for row in all_rows:
            tf.write(json.dumps(row, ensure_ascii=False) + "\n")
        tmp_out = tf.name
    os.replace(tmp_out, args.out)

    inc_note = f", reused_cached={reused_docs}" if args.incremental else ""
    print(f"Wrote {len(all_rows)} anchored RCS evidence cards ({wb['profile']}) across {len(md_files)} document(s){inc_note} -> {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
