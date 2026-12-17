#!/usr/bin/env python3
"""Compile exact claims against frozen text or prefilter candidate passages.

PDF corroboration is optional and separately reported. A located quote carries
no automatic verdict on interpretation, independence or reproduction.
"""
from __future__ import annotations

import argparse
from copy import deepcopy
import json
import os
import re
import sys
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))
SHARED_DIR = SCRIPT_DIR.parent.parent / "_shared"
if str(SHARED_DIR) not in sys.path:
    sys.path.insert(0, str(SHARED_DIR))

from corpus_schema import clean_doi, compute_work_cluster_id, sha256_bytes  # noqa: E402
from preflight_work import extract_dataset_fingerprint  # noqa: E402
from search_local_corpus import parse_frontmatter, split_sections, tokenize_query  # noqa: E402
from workbench import VALID_PROFILES, detect_workbench, format_pdf_locator  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from _lj.evidence_contract import checks, comparison_proposal, evidence_digest, read_checks
from _lj.jsonio import loads
from _lj.anchors import locate
from _lj.store import atomic_write, create_once, digest_or_missing, report_conflicts, sha256_file
from _lj.pages import companion, inspect_pages, page_anchor, page_observation

EXTRACTOR_VERSION = "lj-rcs/v7"
VALID_GENRES = ("auto", "paper", "book", "archive", "transcript")
VALID_MATERIAL_STATES = ("inspected", "missing_si_or_code", "unocred_or_truncated")
VALID_SUPPORT_VERDICTS = ("verified", "conditional", "underdetermined", "contradicted", "abstain")
VALID_DISCOURSE_OWNERS = ("prior_work", "author_measured", "author_inference")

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
PRIOR_WORK_CUE_RE = re.compile(
    r"\b(?:previous\s+studies|prior\s+work|traditionally|has\s+been\s+shown\s+by|et\s+al\.\s*\(\d{4}\)\s+(?:reported|found|argued)|it\s+is\s+widely\s+believed)\b",
    re.IGNORECASE,
)
INFERENCE_CUE_RE = re.compile(
    r"\b(?:we\s+speculate|may\s+suggest|potentially\s+implies|could\s+eventually|future\s+policies\s+should)\b",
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


_LEGACY_PAGE_HEADING_RE = re.compile(r"(?m)^##\s+Page\s+(\d+)\b[^\n]*")


def _split_anchored_chunks(body: str) -> list[dict[str, Any]]:
    chunks = split_sections(body)
    if len(chunks) == 1 and chunks[0].get("locator_type") == "unanchored":
        matches = list(_LEGACY_PAGE_HEADING_RE.finditer(body))
        if matches:
            out: list[dict[str, Any]] = []
            for idx, m in enumerate(matches):
                pno = int(m.group(1))
                start = m.end()
                end = matches[idx + 1].start() if idx + 1 < len(matches) else len(body)
                out.append({
                    "locator_type": "pdf-page",
                    "page": pno,
                    "section": f"Page {pno}",
                    "anchor": f"page={pno}",
                    "text": body[start:end].strip(),
                })
            return out
    return chunks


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


def _infer_discourse_owner(text: str, section: str = "") -> str:
    sec_low = section.lower()
    if "introduction" in sec_low or "background" in sec_low or PRIOR_WORK_CUE_RE.search(text):
        return "prior_work"
    if "discussion" in sec_low and INFERENCE_CUE_RE.search(text):
        return "author_inference"
    return "author_measured"


def verify_and_pack_llm_claims(
    md_path: Path,
    claims: list[dict[str, Any]],
    *,
    question: str = "",
    workbench_profile: str = "plain",
    genre: str = "auto",
) -> tuple[list[dict[str, Any]], list[str]]:
    """Deterministically verify LLM-extracted verbatim quotes against primary Markdown pages."""
    buf = md_path.read_bytes()
    digest = sha256_bytes(buf)
    raw = buf.decode("utf-8-sig")
    meta, body = parse_frontmatter(raw)
    slug = meta.get("slug") or md_path.stem
    doi = clean_doi(meta.get("doi"))
    pdf_file = meta.get("pdf_file") or ""
    resolved_genre = _infer_genre(meta, body, md_path, requested=genre)
    cid = compute_work_cluster_id({
        "slug": slug,
        "doi": doi,
        "title": meta.get("title"),
        "authors_year": meta.get("authors_year"),
    })
    ds_fp = extract_dataset_fingerprint(body, meta)

    pages = {int(str(c.get("page"))) for c in claims if isinstance(c, dict)
             and re.fullmatch(r"[1-9][0-9]{0,6}", str(c.get("page")))}
    pdf_path = companion(md_path, pdf_file) if pages else None
    pdf_sha, texts = inspect_pages(pdf_path, pages)
    if pdf_path and not pdf_file:
        pdf_file = pdf_path.name
    seen_ids = set()
    packed: list[dict[str, Any]] = []
    errors: list[str] = []

    for idx, cl in enumerate(claims, start=1):
        if not isinstance(cl, dict):
            errors.append(f"claim #{idx}: expected an object")
            continue
        quote = cl.get("verbatim_quote")
        page = cl.get("page")
        if isinstance(page, str) and re.fullmatch(r"[1-9]\d{0,6}", page):
            page = int(page)
        scope = {k: v for k, v in (("page", page), ("time", cl.get("audio_timecode")),
                                    ("jats", cl.get("jats_section"))) if v is not None and v != ""}
        if not scope and cl.get("section"):
            scope = {"section": cl["section"]}
        if page is not None and (type(page) is not int or not 1 <= page <= 9_999_999):
            errors.append(f"claim #{idx}: invalid page number")
            continue
        anchor_origin = "markdown"
        try:
            anchor = locate(buf, source_id=str(cid), claim_id=cl.get("claim_id"), exact=quote,
                            prefix=cl.get("prefix", ""), suffix=cl.get("suffix", ""), scope=scope,
                            expected_sha256=cl.get("md_sha256"))
        except (ValueError, RuntimeError) as error:
            reason = str(error)
            anchor = None
            if type(page) is int and set(scope) == {"page"} and isinstance(quote, str):
                if page in texts and not texts[page]:
                    reason = f"page {page} outside physical PDF"
                elif (not meta.get("pdf_sha256") or pdf_sha == meta["pdf_sha256"]) and cl.get("md_sha256") in (None, digest):
                    anchor = page_anchor(texts.get(page, ()), page, source_id=str(cid), claim_id=cl.get("claim_id"),
                                         exact=quote, prefix=cl.get("prefix", ""), suffix=cl.get("suffix", ""))
            if anchor:
                anchor_origin = "pdf_page"
            elif page and "not found" in reason:
                reason = f"verbatim_quote NOT on cited page {page}"
            if not anchor:
                errors.append(f"claim #{idx}: {reason}")
                continue

        mat_state = str(cl.get("material_state") or "").strip()
        sup_verdict = str(cl.get("support_verdict") or "").strip()
        disc_owner = str(cl.get("discourse_owner") or "author_measured").strip()
        if not mat_state or not sup_verdict:
            errors.append(f"claim #{idx}: explicit `material_state` and `support_verdict` are required (no silent default)")
            continue
        if mat_state not in VALID_MATERIAL_STATES:
            errors.append(f"claim #{idx}: invalid material_state {mat_state!r} (expected {VALID_MATERIAL_STATES})")
            continue
        if sup_verdict not in VALID_SUPPORT_VERDICTS:
            errors.append(f"claim #{idx}: invalid support_verdict {sup_verdict!r} (expected {VALID_SUPPORT_VERDICTS})")
            continue
        if disc_owner not in VALID_DISCOURSE_OWNERS:
            errors.append(f"claim #{idx}: invalid discourse_owner {disc_owner!r}")
            continue
        if mat_state in ("missing_si_or_code", "unocred_or_truncated") and sup_verdict in ("verified", "contradicted"):
            errors.append(
                f"claim #{idx}: cannot mark support_verdict={sup_verdict!r} when material_state={mat_state!r} (cap at conditional/underdetermined/abstain)"
            )
            continue

        role = str(cl.get("highlight_role") or ("caveat" if sup_verdict in ("underdetermined", "contradicted", "conditional") else "evidence"))
        if sup_verdict == "contradicted":
            role = "counterevidence"
        if role not in ROLE_LABELS:
            role = "evidence"
        role_label = ROLE_LABELS[role]
        color = ROLE_COLORS[role]

        loc_type = {"page": "pdf-page", "time": "audio-time", "jats": "jats-sec"}.get(next(iter(scope), ""), "section")
        locator = ""
        if page is not None:
            pno = int(page)
            locator = (
                format_pdf_locator(
                    pdf_file,
                    pno,
                    f"{role_label} P{pno}",
                    profile=workbench_profile,
                    search=quote,
                    color=color,
                )
                if pdf_file
                else f"{md_path.name}#page={pno}"
            )
        else:
            locator = f"{md_path.name}#{next(iter(scope.values()), 'body')}"

        denom = str(cl.get("denominator_and_unit") or "unreported_in_source")
        qual = str(cl.get("scope_qualifier") or "unreported_in_chunk")
        slots = (
            {
                "slot_schema": "paper_3slot",
                "claim_verbatim": quote,
                "denominator_and_unit": denom,
                "scope_qualifier": qual,
            }
            if resolved_genre == "paper"
            else {
                "slot_schema": f"{resolved_genre}_3slot",
                "edition_or_folio": str(cl.get("edition_or_folio") or (f"p.{page}" if page else "body")),
                "observation_verbatim": quote,
                "provenance_and_context_limit": qual,
            }
        )

        if anchor["claim_id"] in seen_ids:
            errors.append(f"claim #{idx}: duplicate claim_id")
            continue
        seen_ids.add(anchor["claim_id"])
        # Keep the same LF representation in the selector and replayed audit.
        quote = anchor["selector"]["exact"]
        assessment = read_checks(quote, cl, source_sha256=digest)
        basis = "markdown_page" if page else "markdown_body"
        if page and (pdf_file or pdf_path or meta.get("pdf_sha256")):
            try:
                layer = page_observation(texts, page, quote)
            except ValueError as exc:
                errors.append(f"claim #{idx}: {exc}")
                continue
            if meta.get("pdf_sha256") and pdf_sha != meta["pdf_sha256"]:
                assessment["flags"].append("pdf_snapshot_mismatch")
            elif layer == "matched":
                basis = "pdf_page"
            else:
                assessment["flags"].append("pdf_page_unconfirmed")
            if assessment["flags"]:
                assessment["interpretation"] = "needs_review"
        search_locator = locator
        if page and pdf_file:
            locator = format_pdf_locator(pdf_file, page, f"P{page}", profile=workbench_profile)
        packed.append({
            "anchor": anchor,
            **({"anchor_origin": anchor_origin} if anchor_origin != "markdown" else {}),
            "claim_id": anchor["claim_id"],
            "study_cluster_id": cl.get("study_cluster_id"),
            "role": cl.get("role") or "unknown",
            "schema_version": EXTRACTOR_VERSION,
            "verification_mode": "quote_matched",
            "checks": assessment,
            "match_basis": basis,
            "pdf_sha256": pdf_sha,
            "search_locator": search_locator,
            "proposed_support_verdict": sup_verdict,
            "proposed_comparison": deepcopy(comparison_proposal(cl)),
            **({"numeric_checks": deepcopy(cl["numeric_checks"])} if "numeric_checks" in cl else {}),
            "work_cluster_id": cid,
            "slug": slug,
            "genre": resolved_genre,
            "title": meta.get("title") or slug,
            "authors_year": meta.get("authors_year") or "",
            "venue": meta.get("venue") or "",
            "doi": doi,
            "md_file": str(md_path),
            "md_sha256": digest,
            "pdf_file": pdf_file,
            "question": question or str(cl.get("question") or ""),
            "relevance_score": int(cl.get("relevance_score", 9)),
            "locator_type": loc_type,
            "page": page,
            "jats_section": scope.get("jats"),
            "audio_timecode": scope.get("time"),
            "section_heading": scope.get("section"),
            "locator": locator,
            "discourse_owner": disc_owner,
            "epistemic_2d": {
                "material_state": mat_state,
                "support_verdict": "conditional" if sup_verdict in ("verified", "contradicted") else sup_verdict,
            },
            "validity_axis": str(cl.get("validity_axis") or "empirical_claim"),
            "highlight_role": role,
            "role_label": role_label,
            "highlight_color": color,
            "verbatim_quote": quote,
            "verbatim_excerpt": quote[:420],
            "claim_summary": str(cl.get("claim_summary") or ""),
            "anti_generalization_slots": slots,
            "quantitative_cues": [denom] if denom != "unreported_in_source" else [],
            "dataset_fingerprint": ds_fp,
        })
        packed[-1]["evidence_sha256"] = evidence_digest(packed[-1])

    if sha256_file(md_path) != digest or (pdf_path and sha256_file(pdf_path) != pdf_sha):
        return [], ["source changed during verification"]
    return packed, errors


def _pick_verbatim_quote(sentences: list[str], matched: list[str]) -> str:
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
    raw = buf.decode("utf-8-sig")
    meta, body = parse_frontmatter(raw)
    slug = meta.get("slug") or md_path.stem
    doi = clean_doi(meta.get("doi"))
    pdf_file = meta.get("pdf_file") or ""
    resolved_genre = _infer_genre(meta, body, md_path, requested=genre)
    cid = compute_work_cluster_id({"slug": slug, "doi": doi, "title": meta.get("title"), "authors_year": meta.get("authors_year")})
    ds_fp = extract_dataset_fingerprint(body, meta)

    phrase, terms = tokenize_query(question)
    _, hyp_terms = tokenize_query(hypothesis) if hypothesis.strip() else ("", [])
    chunks = _split_anchored_chunks(body)
    scored: list[tuple[float, dict[str, Any]]] = []

    for ch in chunks:
        txt = ch["text"]
        low = txt.lower()
        matched = [t for t in terms if t in low]
        if not matched and phrase not in low:
            continue

        term_coverage = len(matched) / max(len(terms), 1)
        freq = sum(min(low.count(t), 4) for t in matched)
        phrase_bonus = 2.5 if (len(phrase) >= 4 and phrase in low) else 0.0
        quant_matches = [m.group(0) for m in QUANT_CUE_RE.finditer(txt)]
        quant_bonus = min(1.5, 0.5 * len(quant_matches))

        raw_score = term_coverage * 6.0 + min(2.0, freq * 0.35) + phrase_bonus + quant_bonus
        score_10 = min(10, max(1, int(round(raw_score))))

        sentences = re.split(r"(?<=[.!?。！？])\s+", txt.strip())
        picked = [s.strip() for s in sentences if any(t in s.lower() for t in matched)]
        excerpt = " ".join((picked or sentences)[:3])
        excerpt = re.sub(r"\s+", " ", excerpt).strip()[:420]
        verbatim_quote = _pick_verbatim_quote(picked or sentences, matched)

        hyp_hit = bool(hyp_terms) and (any(ht in low for ht in hyp_terms) or bool(matched))
        if hyp_hit and COUNTER_CUE_RE.search(verbatim_quote or excerpt):
            role = "counterevidence"
        elif CAVEAT_CUE_RE.search(verbatim_quote or excerpt):
            role = "caveat"
        else:
            role = "evidence"
        if role == "evidence" and score_10 < min_score:
            continue
        role_label = ROLE_LABELS[role]
        color = ROLE_COLORS[role]
        slots = _extract_polymorphic_slots(resolved_genre, txt, verbatim_quote, meta, ch)
        disc_owner = _infer_discourse_owner(verbatim_quote or excerpt, str(ch.get("section") or ""))

        loc_type = ch.get("locator_type") or ch.get("anchor_type") or "unanchored"
        if loc_type == "pdf-page" and ch["page"] is not None:
            locator = (
                format_pdf_locator(
                    pdf_file,
                    ch["page"],
                    f"{role_label} P{ch['page']}",
                    profile=workbench_profile,
                    search=verbatim_quote,
                    color=color,
                )
                if pdf_file
                else f"{md_path.name}#page={ch['page']}"
            )
        elif loc_type in ("jats-section", "jats-sec", "audio-time"):
            locator = f"{md_path.name}#{ch.get('section') or ch.get('anchor') or 'body'}"
        else:
            locator = f"{md_path.name}#{ch.get('section') or 'body'}"

        search_locator = locator
        if loc_type == "pdf-page" and ch["page"] is not None and pdf_file:
            locator = format_pdf_locator(pdf_file, ch["page"], f"P{ch['page']}", profile=workbench_profile)
        card = {
            "search_locator": search_locator,
            "schema_version": EXTRACTOR_VERSION,
            "verification_mode": "candidate_locator_prefilter",
            "checks": checks(interpretation="pending_review", flags=["locator_candidate_only"]),
            "work_cluster_id": cid,
            "slug": slug,
            "genre": resolved_genre,
            "title": meta.get("title") or slug,
            "authors_year": meta.get("authors_year") or "",
            "venue": meta.get("venue") or "",
            "doi": doi,
            "md_file": str(md_path),
            "md_sha256": digest,
            "pdf_file": pdf_file,
            "question": question,
            "hypothesis": hypothesis,
            "top_k": top_k,
            "keep_adverse": True,
            "min_score": min_score,
            "workbench_profile": workbench_profile,
            "relevance_score": score_10,
            "locator_type": loc_type,
            "page": ch["page"],
            "jats_section": ch["anchor"] if loc_type == "jats-sec" else None,
            "audio_timecode": ch["anchor"] if loc_type == "audio-time" else None,
            "section_heading": ch["section"],
            "locator": locator,
            "discourse_owner": disc_owner,
            "epistemic_2d": {
                "material_state": "inspected",
                "support_verdict": "conditional" if role == "caveat" else "underdetermined",
            },
            "matched_terms": matched,
            "quantitative_cues": list(dict.fromkeys(quant_matches))[:6],
            "highlight_role": role,
            "role_label": role_label,
            "highlight_color": color,
            "verbatim_quote": verbatim_quote,
            "verbatim_excerpt": excerpt,
            "anti_generalization_slots": slots,
            "dataset_fingerprint": ds_fp,
        }
        scored.append((raw_score, card))

    scored.sort(key=lambda x: x[0], reverse=True)
    # Ranking is a discovery heuristic. It must never drop a flagged passage.
    return [card for i, (_, card) in enumerate(scored)
            if i < top_k or card["highlight_role"] in ("counterevidence", "caveat")]


def _load_incremental_cache(
    out_path: Path,
    *,
    question: str,
    hypothesis: str,
    top_k: int,
    min_score: int,
    workbench_profile: str,
    requested_genre: str,
) -> dict[tuple[str, str], list[dict[str, Any]]]:
    by_hash: dict[tuple[str, str], list[dict[str, Any]]] = {}
    if not out_path.is_file():
        return by_hash
    rows = out_path.read_bytes()
    owned = False
    for raw_line in rows.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        try:
            obj = loads(line)
        except ValueError:
            continue
        if not isinstance(obj, dict):
            continue  # disposable cache row, never an evidence promotion
        if obj.get("verification_mode") != "candidate_locator_prefilter":
            raise RuntimeError("CAS 409: incremental output contains records other than generated candidates")
        owned = True
        if (
            obj.get("schema_version") != EXTRACTOR_VERSION
            or obj.get("question") != question
            or obj.get("hypothesis", "") != hypothesis
            or obj.get("keep_adverse") is not True
            or obj.get("top_k") != top_k
            or obj.get("min_score") != min_score
            or obj.get("workbench_profile") != workbench_profile
        ):
            continue
        if requested_genre != "auto" and obj.get("genre") != requested_genre:
            continue
        h = obj.get("md_sha256")
        if isinstance(h, str) and len(h) == 64:
            by_hash.setdefault((h, str(obj.get("md_file") or "")), []).append(obj)
    if rows.strip() and not owned:
        raise RuntimeError("CAS 409: unrecognized incremental output")
    return by_hash


@report_conflicts
def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Compile exact quotes or locate candidate passages.")
    ap.add_argument("--md", action="append", default=[], help="Target .md file(s) (repeatable)")
    ap.add_argument("--dir", help="Directory of .md files to scan")
    ap.add_argument("--verify-claims", type=Path, default=None, help="JSON file of LLM-extracted claims to verify substring-by-substring against --md")
    ap.add_argument("--question", default="", help="Target research question driving extraction")
    ap.add_argument("--hypothesis", default="", help="Optional explicit hypothesis to activate `[反证]` tagging")
    ap.add_argument("--genre", choices=VALID_GENRES, default="auto", help="Source genre")
    ap.add_argument("--top-k", type=int, default=5, help="Ranked candidates per document, plus flagged counterevidence and caveats")
    ap.add_argument("--min-score", type=int, default=2, help="Minimum relevance score (0-10)")
    ap.add_argument("--incremental", action="store_true", help="Reuse cached rows from --out when parameters match")
    ap.add_argument("--out", help="Output .jsonl path (rcs.jsonl)")
    ap.add_argument("--workbench", choices=VALID_PROFILES, default="auto", help="Workbench profile")
    ap.add_argument("--hub-root", type=Path, default=None, help="Explicit Hub/Obsidian vault root")
    args = ap.parse_args(argv)

    paths: list[Path] = [Path(p) for p in args.md]
    if args.dir:
        d = Path(args.dir)
        if not d.is_dir():
            ap.error("--dir is not a readable directory")
        paths.extend(sorted(p for p in d.glob("*.md") if not p.name.startswith("_") and "wanted" not in p.name))

    if not paths:
        ap.error("Provide at least one --md file or --dir directory.")

    if any(not p.is_file() for p in paths):
        ap.error("a requested Markdown source is missing")
    if len({p.resolve() for p in paths}) != len(paths):
        ap.error("a source was supplied more than once")
    if args.out and Path(args.out).suffix.lower() not in {".jsonl", ".ndjson"}:
        ap.error("card output must use .jsonl or .ndjson")
    if args.incremental and args.verify_claims:
        ap.error("--incremental is for generated candidates only")
    expected = digest_or_missing(Path(args.out)) if args.out else "missing"
    if args.out and Path(args.out).resolve() in {p.resolve() for p in paths + ([args.verify_claims] if args.verify_claims else [])}:
        ap.error("a source cannot be used as the card output")
    wb = detect_workbench(paths[0], profile=args.workbench, hub_root=args.hub_root)
    profile = wb["profile"]

    if args.verify_claims is not None:
        if len(paths) != 1 or not paths[0].is_file():
            ap.error("--verify-claims requires exactly one valid --md primary file.")
        try:
            payload = loads(args.verify_claims.read_bytes())
        except (OSError, ValueError):
            ap.error("unreadable or ambiguous claims")
        if not isinstance(payload, (dict, list)):
            ap.error("expected a claim or list of claims")
        claims_list = payload if isinstance(payload, list) else payload.get("claims", [payload])
        if not isinstance(claims_list, list) or not claims_list:
            ap.error("an explicit nonempty list of claims is required")
        all_cards, errs = verify_and_pack_llm_claims(
            paths[0],
            claims_list,
            question=args.question,
            workbench_profile=profile,
            genre=args.genre,
        )
        if errs:
            print("ANCHOR_VERIFICATION_FAILED:\n- " + "\n- ".join(errs), file=sys.stderr)
            return 1
    else:
        if not args.question.strip():
            ap.error("--question is required when not running --verify-claims.")
        out_path = Path(args.out) if args.out else None
        cached_by_hash = (
            _load_incremental_cache(
                out_path,
                question=args.question,
                hypothesis=args.hypothesis,
                top_k=args.top_k,
                min_score=args.min_score,
                workbench_profile=profile,
                requested_genre=args.genre,
            )
            if (args.incremental and out_path is not None)
            else {}
        )
        all_cards = []
        for p in paths:
            buf = p.read_bytes()
            digest = sha256_bytes(buf)
            if (digest, str(p)) in cached_by_hash:
                all_cards.extend(cached_by_hash[digest, str(p)])
            else:
                all_cards.extend(
                    extract_rcs_from_md(
                        p,
                        args.question,
                        top_k=args.top_k,
                        min_score=args.min_score,
                        workbench_profile=profile,
                        raw_bytes=buf,
                        genre=args.genre,
                        hypothesis=args.hypothesis,
                    )
                )

    lines = [json.dumps(c, ensure_ascii=False) for c in all_cards]
    payload_str = ("\n".join(lines) + "\n") if lines else ""
    if args.out:
        out_p = Path(args.out)
        if args.incremental:
            atomic_write(out_p, payload_str, expected)
        else:
            create_once(out_p, payload_str)
        kind = "quote-matched" if args.verify_claims else "candidate"
        print(f"Wrote {len(all_cards)} {kind} card(s) (profile={profile}) -> {out_p}")
    else:
        sys.stdout.write(payload_str)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
