#!/usr/bin/env python3
"""Map-Reduce batch full-text reader & dossier synthesizer via headless `agy` (`lj-synthesis`).

Separates bulk full-text ingestion from final scientific prose drafting:
  - Map stage (`$LJ_MODEL_FAST` default): packs anchored `.md` sources into `<=120,000`-char
    batches (splitting giant books cleanly along `<!-- pdf-pNNNN -->` / `<!-- audio-tHH:MM:SS -->`
    boundaries), reads them concurrently inside isolated `agy --mode plan --sandbox` runs, and
    persists SHA-256-indexed batch notes so partial or incremental runs never repeat work.
  - Reduce stage (`$LJ_MODEL_REASONING` default, triggered by `--reduce-out`): synthesizes batch
    notes into the canonical `lj-synthesis` Dossier Template while guarding `/20_wiki/` cleanrooms
    and preserving existing `Author Lock` human-authorship sections byte-for-byte.
"""
from __future__ import annotations

import argparse
import concurrent.futures
import datetime as dt
import hashlib
import json
import os
import re
import sys
import tempfile
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
SHARED_DIR = SCRIPT_DIR.parent.parent / "_shared"
for _p in (str(SHARED_DIR), str(SCRIPT_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from file_cas import atomic_write, render_revision
from cli_runner import log_stage_telemetry, run_agy_prompt  # noqa: E402
from verify_synthesis import extract_lock_section, splice_lock_section  # noqa: E402

PROMPT_VERSION = "v2.0"
ANCHOR_SPLIT_RE = re.compile(r"(?=<!--\s*(?:pdf-p\d{4}|audio-t\d{2}:\d{2}:\d{2})\s*-->)")
SKIP_PREFIXES = ("dossier", "search-landscape", "wanted", "batch-")
SKIP_SEED_RE = re.compile(r"^dr-[a-z0-9_-]+-seed\.md$", re.I)


def _atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    norm = text.replace("\r\n", "\n")
    with tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", newline="\n", dir=str(path.parent), prefix=".lj-", suffix=".tmp", delete=False
    ) as tf:
        tf.write(norm)
        tmp_name = tf.name
    os.replace(tmp_name, path)


def _slugify(value: str, fallback: str = "research-dossier") -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")
    return slug[:64] or fallback


def _extract_compact_header(text: str) -> str:
    norm = text.replace("\r\n", "\n").lstrip("\ufeff")
    m = re.match(r"^---\n([\s\S]*?)\n---\n", norm)
    if not m:
        return ""
    kept = [
        ln.strip()
        for ln in m.group(1).splitlines()
        if any(ln.strip().startswith(f"{k}:") for k in ("slug", "title", "pdf_file", "authors", "year", "genre"))
    ]
    return "\n".join(kept)


def _hard_split(text: str, max_chars: int) -> list[str]:
    return [text[i : i + max_chars] for i in range(0, len(text), max_chars)] if text else [""]


def _split_segment_to_limit(seg: str, max_chars: int) -> list[str]:
    if len(seg) <= max_chars:
        return [seg]
    parts: list[str] = []
    cur = ""
    for para in seg.split("\n\n"):
        cand = f"{cur}\n\n{para}" if cur else para
        if len(cand) <= max_chars:
            cur = cand
            continue
        if cur:
            parts.append(cur)
            cur = ""
        if len(para) <= max_chars:
            cur = para
        else:
            parts.extend(_hard_split(para, max_chars))
    if cur:
        parts.append(cur)
    return parts or [""]


def split_large_source(text: str, max_chars: int, *, header_prefix: str = "") -> list[str]:
    """Split oversized markdown along physical page/timecode anchors, preserving compact header on continuations."""
    norm = text.replace("\r\n", "\n")
    if max_chars <= 0 or len(norm) <= max_chars:
        return [norm]

    prefix_block = f"[Source Header Continuation]\n{header_prefix.strip()}\n\n" if header_prefix.strip() else ""
    cont_limit = max(200, max_chars - len(prefix_block))

    raw_segments = [s for s in ANCHOR_SPLIT_RE.split(norm) if s]
    if not raw_segments:
        raw_segments = [norm]

    chunks: list[str] = []
    cur = ""
    first_chunk = True

    def _cur_limit() -> int:
        return max_chars if first_chunk else cont_limit

    for raw_seg in raw_segments:
        pieces = _split_segment_to_limit(raw_seg, _cur_limit())
        for piece in pieces:
            limit = _cur_limit()
            if not cur:
                if len(piece) <= limit:
                    cur = piece
                else:
                    for sub in _split_segment_to_limit(piece, limit):
                        chunks.append(sub if first_chunk else prefix_block + sub)
                        first_chunk = False
                continue
            if len(cur) + len(piece) <= limit:
                cur += piece
            else:
                chunks.append(cur if first_chunk else prefix_block + cur)
                first_chunk = False
                limit = _cur_limit()
                if len(piece) <= limit:
                    cur = piece
                else:
                    for sub in _split_segment_to_limit(piece, limit):
                        chunks.append(sub if first_chunk else prefix_block + sub)
                    cur = ""
    if cur:
        chunks.append(cur if first_chunk else prefix_block + cur)
    return chunks or [norm[:max_chars]]


def collect_source_files(
    *,
    md_paths: list[Path] | None = None,
    dir_path: Path | None = None,
    manifest_path: Path | None = None,
    raw_root: Path | None = None,
    for_agent: bool = False,
) -> list[Path]:
    """Resolve deduplicated source `.md` files from explicit paths, directory scan, and/or manifest."""
    found: list[Path] = []
    seen: set[str] = set()

    def _add(p: Path, within: Path | None = None) -> None:
        if for_agent and (p.is_symlink() or (within and not p.resolve().is_relative_to(within.resolve()))):
            raise PermissionError("source outside approved scope")
        if not p.is_file():
            return
        rp = p.resolve()
        key = str(rp).lower() if os.name == "nt" else str(rp)
        if key not in seen:
            seen.add(key)
            found.append(rp)

    for p in md_paths or []:
        _add(p)

    if dir_path and dir_path.is_dir():
        for cand in sorted(dir_path.glob("*.md"), key=lambda x: x.name.lower()):
            nm = cand.name.lower()
            if nm.startswith("_") or nm.startswith(SKIP_PREFIXES) or SKIP_SEED_RE.match(nm):
                continue
            _add(cand, dir_path)

    if manifest_path and manifest_path.is_file():
        data = json.loads(manifest_path.read_text(encoding="utf-8-sig"))
        items = data.get("items", data) if isinstance(data, dict) else data
        if for_agent:
            from _lj.policy import check_agent_source
            if not isinstance(items, list):
                raise PermissionError("invalid manifest")
            for row in ([data] if isinstance(data, dict) else []) + items:
                if not isinstance(row, dict):
                    raise PermissionError("invalid source")
                fields = ("privacy", "processor", "permitted_processor", "allowed_processor", "processing",
                          "local_only", "confidential", "allow_external", "tdm_scope")
                header = [f"{k}: {v}" for k, v in row.items() if k.lower().replace("-", "_") in fields]
                if header:
                    check_agent_source("---\n" + "\n".join(header) + "\n---")
        search_roots: list[Path] = []
        base_root = raw_root.resolve() if raw_root else manifest_path.resolve().parent
        for cand_root in (base_root, base_root / "papers", base_root / "books", base_root / "media", base_root / "transcripts"):
            if cand_root.is_dir():
                search_roots.append(cand_root)
        if isinstance(items, list):
            for it in items:
                if not isinstance(it, dict):
                    continue
                for key in ("md_file", "raw_md", "transcript_md"):
                    val = it.get(key)
                    if isinstance(val, str) and val.strip():
                        vp = Path(val.strip())
                        _add(vp if vp.is_absolute() else base_root / vp, base_root)
                slug = str(it.get("slug") or "").strip()
                if slug:
                    for rt in search_roots:
                        _add(rt / f"{slug}.md", base_root)
    return found


def pack_sources_into_batches(md_files: list[Path], batch_chars: int = 120000, *, for_agent: bool = False) -> list[list[dict[str, Any]]]:
    """Read each source once, split oversized works cleanly, and pack sequentially up to `batch_chars`."""
    chunks: list[dict[str, Any]] = []
    for path in sorted(md_files, key=lambda p: p.name.lower()):
        raw_bytes = path.read_bytes()
        sha = hashlib.sha256(raw_bytes).hexdigest()
        text = raw_bytes.decode("utf-8-sig").replace("\r\n", "\n")
        if for_agent:
            from _lj.policy import check_agent_source
            check_agent_source(text)
        header_prefix = _extract_compact_header(text)
        parts = split_large_source(text, batch_chars, header_prefix=header_prefix)
        total = len(parts)
        for idx, part_txt in enumerate(parts, start=1):
            chunks.append(
                {
                    "path": str(path),
                    "name": path.name,
                    "sha256": sha,
                    "part_idx": idx,
                    "part_total": total,
                    "chars": len(part_txt),
                    "text": part_txt,
                }
            )

    batches: list[list[dict[str, Any]]] = []
    cur_batch: list[dict[str, Any]] = []
    cur_chars = 0
    for ch in chunks:
        if cur_batch and cur_chars + ch["chars"] > batch_chars:
            batches.append(cur_batch)
            cur_batch = []
            cur_chars = 0
        cur_batch.append(ch)
        cur_chars += ch["chars"]
    if cur_batch:
        batches.append(cur_batch)
    return batches


def compute_batch_fingerprint(
    batch: list[dict[str, Any]],
    *,
    question: str,
    scope: str,
    map_model: str,
    prompt_version: str = PROMPT_VERSION,
    privacy: str = "lab-internal",
) -> str:
    payload = {
        "prompt_version": prompt_version,
        "privacy": privacy,
        "map_model": map_model,
        "question": question,
        "scope": scope,
        "items": [[c["name"], c["sha256"], c["part_idx"], c["part_total"], hashlib.sha256(c["text"].encode()).hexdigest()] for c in batch],
    }
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def build_map_prompt(batch: list[dict[str, Any]], *, question: str, scope: str, batch_id: str) -> str:
    scope_line = f"Scope / Boundary: {scope}\n" if scope else ""
    src_blocks: list[str] = []
    for c in batch:
        tag = f"{c['name']} (part {c['part_idx']}/{c['part_total']}, sha256={c['sha256'][:10]})"
        src_blocks.append(f"===== SOURCE BEGIN: {tag} =====\n{c['text']}\n===== SOURCE END: {tag} =====")
    corpus_block = "\n\n".join(src_blocks)
    return (
        "Read-only research extraction task. Output ONLY Markdown notes for this batch.\n"
        "Strict Methodological Rules (`lj-synthesis` v4.0 First-Principles Spine & Anti-Trivia):\n"
        "1. Read EVERY source chunk carefully. Do NOT blend findings from separate works.\n"
        "2. Tag each work's genre explicitly (`[实证论文]` / `[综述]` / `[专著]` / `[纪实长文]` / `[亲历播客]` / `[预印本]`) AND its ecological validity (`high-validity expert/field/archival` vs `low-validity toy/classroom/widget`).\n"
        "3. Extract the DEEPEST FIRST-PRINCIPLES MECHANISM (`World → Trace → Warrant`: what underlying process generates the trace, what rival process could produce the same observation, and what changes a researcher's warrant or next move).\n"
        "4. Separate MEASURED FACTS (exact sample sizes `n`, denominators, designs) from AUTHOR EXTRAPOLATIONS or rhetoric, preserving vivid load-bearing anomalies and failure boundaries.\n"
        "5. Keep bibliographic/edition/missing-page caveats strictly inside the bottom `Provenance & Coverage Caveats` line—do NOT let minor archival minutiae drown out the core mechanism.\n"
        "6. Anchor EVERY specific claim to verbatim page/timecode markers present in the text (e.g., `p.5` from `<!-- pdf-p0005 -->`, `t00:14:22` from `<!-- audio-t00:14:22 -->`, or section heading for JATS). Never invent page numbers or links.\n"
        "7. Plain Clarity (`浅白明晰 · 零黑话`): explain clearly who measured what, where, what surprised them, and where the claim breaks.\n\n"
        "Required Output Structure (Markdown):\n"
        f"Core Research Question: {question}\n{scope_line}\nBatch ID: {batch_id}\n"
        f"## {batch_id} · 精读摘记\n"
        "For each source chunk in this batch:\n"
        "### <Source Filename & Title> — [体裁标签 | 效度层级]\n"
        "- **First-Principles Mechanism & Core Design:** ...\n"
        "- **Load-Bearing Measured Facts & Denominators:** ...\n"
        "- **Counterintuitive Anomalies / Rival Explanations:** ...\n"
        "- **Failure Boundaries & Positive Leverage:** ...\n"
        "- **Verbatim Page/Timecode Landmarks & Coverage Caveats:** ...\n\n"
        "Full-Text Batch Materials:\n"
        f"{corpus_block}\n"
    )


def build_reduce_prompt(
    batch_notes: list[dict[str, Any]],
    *,
    question: str,
    scope: str,
    topic: str,
    title: str,
    privacy: str,
    source_count: int,
    failed_batches: list[str],
    updated: str,
) -> str:
    notes_joined = "\n\n".join(
        f"--- BATCH NOTE: {bn['batch_id']} ({', '.join(bn['sources'])}) ---\n{bn['text']}"
        for bn in batch_notes
    )
    failed_note = (
        f"\nIncomplete / Failed Map Batches (MUST list explicitly under `### 待补与人工翻阅线索`): {', '.join(failed_batches)}\n"
        if failed_batches
        else ""
    )
    scope_line = f"Scope / Focus: {scope}\n" if scope else ""
    return (
        "You are drafting a canonical `lj-synthesis` Cross-Source Dossier in Chinese with English technical terms where exact.\n"
        f"Research Question: {question}\n"
        f"{scope_line}"
        f"Topic Slug: {topic}\n"
        f"Dossier Title: {title}\n"
        f"Privacy Level: {privacy}\n"
        f"Total Source Files: {source_count}\n"
        f"Date: {updated}\n"
        f"{failed_note}\n"
        "Strict Rules:\n"
        "- Base EVERY factual claim, number, denominator, and locator strictly on the Batch Notes below. Never fabricate DOIs, counts, or PDF wikilinks.\n"
        "- **TWO-TIER ANTI-TRIVIA LAW (`主干讲透底层第一性原理 × 底账沉降法医细目`):** Section `## 一、全景坐标与核心张力` MUST synthesize the deepest unifying first principles (`World → Trace → Warrant → Next Move`), rival generating processes, master failure boundaries, and high-leverage human-AI division of labor, anchored by the highest-validity primary evidence (demoting toy classroom/news/widget micro-studies). **NEVER** clutter Section 一 or opening theses with corpus-accounting minutiae (`29/41 readable`, missing OCR page counts, edition/drawer count discrepancies, online-first vs issue dates)—route all completeness/edition accounting strictly downstairs into `### 待补与人工翻阅线索`!\n"
        "- Reference PDF pages/timecodes clearly in text or backticks (e.g., ``smith-2023.pdf#page=5`` or `p.5`, `t00:14:22`) rather than guessing relative `[[...]]` links.\n"
        "- Follow Plain Clarity (`浅白明晰 · 零黑话`): concrete mechanisms, named exceptions, and explicit claim boundaries.\n"
        "- Use the EXACT canonical section headings below:\n\n"
        "```markdown\n"
        "---\n"
        "kind: dossier\n"
        "mode: dossier\n"
        f'topic: "{topic}"\n'
        f'title: "{title}"\n'
        "provenance: ai-draft\n"
        f"privacy: {privacy}\n"
        f"source_count: {source_count}\n"
        f"updated: {updated}\n"
        "---\n\n"
        f"# {title} · Cross-Source Synthesis Dossier\n\n"
        "## 我的直觉、困惑与主线草稿 (Author Lock)\n"
        "<!-- Human authorship lock: AI and scripts must preserve byte-for-byte -->\n"
        "- 初始问题与直觉：\n"
        "- 翻阅材料撞出的新主线：\n\n"
        "## 一、全景坐标与核心张力\n\n"
        "## 二、一题一议材料导览与证据矩阵\n\n"
        "### 待补与人工翻阅线索\n\n"
        "## 三、换镜重排（横看演变 · 竖看交锋 · 斜看盲区）\n\n"
        "## 四、异构盲区轻拍 & 必翻原页路标\n\n"
        "## Changelog\n"
        f"- `{updated}`: Synthesized via `batch_deep_read.py` (`{source_count}` sources).\n"
        "```\n\n"
        "Batch Map Notes to Synthesize:\n"
        f"{notes_joined}\n"
    )


def _strip_outer_markdown_fence(text: str) -> str:
    s = text.strip()
    m = re.match(r"^```(?:markdown|md)?\s*\n([\s\S]*?)\n```\s*$", s, re.I)
    return m.group(1).strip() if m else s


def ensure_dossier_contract(
    draft_text: str,
    *,
    topic: str,
    title: str,
    privacy: str,
    source_count: int,
    updated: str,
    map_model: str,
    reduce_model: str,
) -> str:
    """Guarantee valid canonical frontmatter, Author Lock, and Changelog without losing model prose."""
    text = _strip_outer_markdown_fence(draft_text).replace("\r\n", "\n")
    if not re.match(r"^---\n[\s\S]*?\n---\n", text):
        fm = (
            "---\n"
            "kind: dossier\n"
            "mode: dossier\n"
            f'topic: "{topic}"\n'
            f'title: "{title}"\n'
            "provenance: ai-draft\n"
            f"privacy: {privacy}\n"
            f"source_count: {source_count}\n"
            f"updated: {updated}\n"
            "---\n\n"
        )
        text = fm + text.lstrip()

    _, lock_txt = extract_lock_section(text)
    if lock_txt is None:
        default_lock = (
            "## 我的直觉、困惑与主线草稿 (Author Lock)\n"
            "<!-- Human authorship lock: AI and scripts must preserve byte-for-byte -->\n"
            "- 初始问题与直觉：\n"
            "- 翻阅材料撞出的新主线："
        )
        text = splice_lock_section(text, default_lock)

    if not re.search(r"^## Changelog\b", text, re.M):
        text = text.rstrip() + (
            "\n\n## Changelog\n"
            f"- `{updated}`: Drafted via `batch_deep_read.py` (Map `{map_model}`, Reduce `{reduce_model}`, `{source_count}` sources).\n"
        )
    return text.rstrip() + "\n"


def _load_batch_index(raw: bytes) -> dict[str, Any]:
    try:
        obj = json.loads(raw.decode("utf-8-sig"))
        if isinstance(obj, dict) and isinstance(obj.get("batches"), dict):
            return obj["batches"]
    except Exception:
        pass
    return {}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Map-Reduce batch full-text reader & dossier synthesizer via headless agent CLI ($LJ_AGENT_BIN).")
    ap.add_argument("--md", action="append", type=Path, default=[], help="Source anchored .md file (repeatable)")
    ap.add_argument("--dir", type=Path, default=None, help="Directory of anchored .md files")
    ap.add_argument("--manifest", type=Path, default=None, help="Optional manifest.json to resolve <slug>.md")
    ap.add_argument("--raw-root", type=Path, default=None, help="Optional root containing raw/papers/books/media .md")
    ap.add_argument("--question", required=True, help="Core research question guiding deep reading")
    ap.add_argument("--scope", default="", help="Optional scope or negative exclusions")
    ap.add_argument("--topic", default="", help="Topic kebab-slug for dossier frontmatter")
    ap.add_argument("--title", default="", help="Dossier title")
    ap.add_argument("--out-dir", required=True, type=Path, help="Output directory for batch-notes/, batch-index.json, _telemetry.jsonl")
    ap.add_argument("--reduce-out", type=Path, default=None, help="Optional target dossier.md path to trigger Reduce synthesis")
    ap.add_argument("--batch-chars", type=int, default=120000, help="Max character budget per Map batch (default: 120000)")
    ap.add_argument("--map-model", default=os.environ.get("LJ_MODEL_FAST", ""), help="Model ID for Map batches ($LJ_MODEL_FAST)")
    ap.add_argument("--reduce-model", default=os.environ.get("LJ_MODEL_REASONING", ""), help="Model ID for Reduce synthesis ($LJ_MODEL_REASONING)")
    ap.add_argument("--workers", type=int, default=3, help="Max concurrent Map workers (default: 3)")
    ap.add_argument("--timeout", type=int, default=240, help="Per-call timeout in seconds (default: 240)")
    ap.add_argument("--no-incremental", action="store_true", help="Ignore cached batch-index.json and re-read all batches")
    ap.add_argument("--privacy", choices=["private", "lab-internal", "public-candidate", "published"], default="lab-internal")
    ap.add_argument("--allow-agent", action="store_true",
                    help="Authorize the configured agent for this public input and question only")
    ap.add_argument("--expect-reduce-sha256", help="Required to replace an existing reviewed dossier")
    ap.add_argument("--dry-run", action="store_true", help="Pack batches and report cache plan without calling external agent CLI")
    ap.add_argument("--json", action="store_true", help="Emit JSON summary on stdout")
    args = ap.parse_args(argv)

    if not args.dry_run and (not args.allow_agent or args.privacy not in {"public-candidate", "published"}):
        print("denied: agent execution requires public input and explicit permission", file=sys.stderr)
        return 13
    original = None
    if args.reduce_out is not None and not args.dry_run:
        if args.reduce_out.is_symlink():
            print("denied: redirected dossier", file=sys.stderr)
            return 13
        if args.reduce_out.exists():
            if not args.expect_reduce_sha256:
                print("CAS 409: existing dossier requires a reviewed digest", file=sys.stderr)
                return 49
            original = args.reduce_out.read_bytes()
        before = hashlib.sha256(original).hexdigest() if original is not None else "missing"
        if args.expect_reduce_sha256 and args.expect_reduce_sha256 != before:
            print("CAS 409: dossier changed", file=sys.stderr)
            return 49
        norm_reduce = args.reduce_out.resolve().as_posix().lower()
        if "/20_wiki/" in norm_reduce:
            print("[FAIL] Cleanroom violation: --reduce-out cannot write inside `20_wiki/`.", file=sys.stderr)
            return 2

    try:
        md_files = collect_source_files(md_paths=args.md, dir_path=args.dir, manifest_path=args.manifest,
                                        raw_root=args.raw_root, for_agent=not args.dry_run)
    except (PermissionError, ValueError):
        print("denied: restricted or ambiguous source list", file=sys.stderr)
        return 13
    if not md_files:
        print("[FAIL] No readable source .md files found.", file=sys.stderr)
        return 1

    if not args.dry_run and (not args.map_model or (args.reduce_out and not args.reduce_model)):
        print("blocked: choose a map model and, for reduction, a reduce model", file=sys.stderr)
        return 12
    try:
        batches = pack_sources_into_batches(md_files, batch_chars=max(1000, int(args.batch_chars)),
                                           for_agent=not args.dry_run)
    except PermissionError:
        print("denied: a source is restricted or has ambiguous processing rights", file=sys.stderr)
        return 13
    out_dir = args.out_dir.resolve()
    notes_dir = out_dir / "batch-notes"
    index_path = out_dir / "batch-index.json"
    index_raw = index_path.read_bytes() if index_path.exists() else None
    index_sha = hashlib.sha256(index_raw).hexdigest() if index_raw is not None else "missing"
    cached_index = _load_batch_index(index_raw or b"{}")

    plan: list[dict[str, Any]] = []
    for idx, batch in enumerate(batches, start=1):
        batch_id = f"batch-{idx:02d}"
        fp = compute_batch_fingerprint(
            batch,
            question=args.question,
            scope=args.scope,
            map_model=args.map_model,
            privacy=args.privacy,
        )
        prev = cached_index.get(batch_id) or {}
        prev_digest = prev.get("note_sha256", "") if isinstance(prev, dict) else ""
        safe_digest = prev_digest if re.fullmatch(r"[a-f0-9]{64}", str(prev_digest)) else "missing"
        # Full fingerprint stays in the index. The content hash identifies the note.
        note_path = notes_dir / f"{batch_id}-{safe_digest}.md"
        if not note_path.is_file() and safe_digest != "missing":
            legacy = notes_dir / f"{batch_id}-{fp}-{safe_digest}.md"
            if legacy.is_file():
                note_path = legacy
        cache_hit = (
            isinstance(prev, dict)
            and not args.no_incremental
            and prev.get("fingerprint") == fp
            and note_path.is_file()
            and prev.get("status") in {"ok", "cached"}
            and prev.get("note_sha256") == hashlib.sha256(note_path.read_bytes()).hexdigest()
        )
        plan.append(
            {
                "batch_id": batch_id,
                "batch": batch,
                "fingerprint": fp,
                "note_path": note_path,
                "cache_hit": cache_hit,
                "chars": sum(c["chars"] for c in batch),
                "sources": [f"{c['name']}#{c['part_idx']}/{c['part_total']}" for c in batch],
            }
        )

    if args.dry_run:
        summary = {
            "ok": True,
            "dry_run": True,
            "source_files": len(md_files),
            "batch_count": len(plan),
            "map_model": args.map_model,
            "reduce_model": args.reduce_model if args.reduce_out else None,
            "batches": [
                {
                    "batch_id": p["batch_id"],
                    "chars": p["chars"],
                    "cache_hit": p["cache_hit"],
                    "sources": p["sources"],
                }
                for p in plan
            ],
        }
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return 0

    out_dir.mkdir(parents=True, exist_ok=True)
    notes_dir.mkdir(parents=True, exist_ok=True)

    def _run_one_batch(item: dict[str, Any]) -> dict[str, Any]:
        bid = item["batch_id"]
        npath: Path = item["note_path"]
        if item["cache_hit"]:
            log_stage_telemetry(
                out_dir,
                stage="batch-map",
                engine="cache",
                model=args.map_model,
                status="cached",
                elapsed_sec=0.0,
                items_count=len(item["batch"]),
            )
            return {
                "batch_id": bid,
                "status": "cached",
                "note_sha256": cached_index[bid]["note_sha256"],
                "elapsed_sec": 0.0,
                "fingerprint": item["fingerprint"],
                "note_path": str(npath),
                "sources": item["sources"],
                "chars": item["chars"],
                "error": "",
            }

        prompt = build_map_prompt(item["batch"], question=args.question, scope=args.scope, batch_id=bid)
        res = run_agy_prompt(prompt, model=args.map_model, timeout_sec=args.timeout)
        log_stage_telemetry(
            out_dir,
            stage="batch-map",
            engine="agent-cli",
            model=args.map_model,
            status=res["status"],
            elapsed_sec=res["elapsed_sec"],
            items_count=len(item["batch"]),
        )
        if res["ok"] and res["text"].strip():
            header = (
                f"<!-- batch_id: {bid} | model: {args.map_model} | fingerprint: {item['fingerprint'][:16]} -->\n\n"
            )
            note = (header + res["text"].strip() + "\n").replace("\r\n", "\n")
            digest = hashlib.sha256(note.encode()).hexdigest()
            npath = notes_dir / f"{bid}-{digest}.md"
            _atomic_write_text(npath, note)
        return {
            "batch_id": bid,
            "status": "ok" if (res["ok"] and res["text"].strip()) else ("error" if res["status"] == "ok" else res["status"]),
            "note_sha256": digest if res["ok"] and res["text"].strip() else None,
            "elapsed_sec": res["elapsed_sec"],
            "fingerprint": item["fingerprint"],
            "note_path": str(npath),
            "sources": item["sources"],
            "chars": item["chars"],
            "error": res.get("error", ""),
        }

    results: list[dict[str, Any]] = []
    max_workers = max(1, min(int(args.workers), len(plan)))
    with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as pool:
        futs = [pool.submit(_run_one_batch, item) for item in plan]
        for fut in futs:
            results.append(fut.result())

    new_index = {
        "question": args.question,
        "scope": args.scope,
        "map_model": args.map_model,
        "reduce_model": args.reduce_model,
        "updated": dt.date.today().isoformat(),
        "attempts": {r["batch_id"]: r["status"] for r in results},
        "batches": {**cached_index, **{
            r["batch_id"]: {
                "fingerprint": r["fingerprint"],
                "status": r["status"],
                "sources": r["sources"],
                "chars": r["chars"],
                "note_path": r["note_path"],
                "note_sha256": r["note_sha256"],
            }
            for r in results if r["status"] in {"ok", "cached"}
        }},
    }
    try:
        atomic_write(index_path, json.dumps(new_index, ensure_ascii=False, indent=2) + "\n", index_sha)
    except RuntimeError as exc:
        print(str(exc), file=sys.stderr)
        return 49

    ok_batches = [r for r in results if r["status"] in ("ok", "cached")]
    failed_batches = [f"{r['batch_id']} ({r['status']}: {r['error']})" for r in results if r["status"] not in ("ok", "cached")]

    reduce_info: dict[str, Any] | None = None
    if args.reduce_out is not None:
        if failed_batches:
            print("incomplete: missing map results; reduce has not run", file=sys.stderr)
            return 11 if ok_batches else 1
        batch_notes_payload = []
        for row in ok_batches:
            payload = Path(row["note_path"]).read_bytes()
            if hashlib.sha256(payload).hexdigest() != row["note_sha256"]:
                print("CAS 409: batch changed before reduce", file=sys.stderr)
                return 49
            batch_notes_payload.append({"batch_id": row["batch_id"], "sources": row["sources"],
                                        "text": payload.decode("utf-8")})
        today = dt.date.today().isoformat()
        topic_slug = args.topic.strip() or _slugify(args.question)
        dossier_title = args.title.strip() or args.question.strip()[:100]
        rprompt = build_reduce_prompt(
            batch_notes_payload,
            question=args.question,
            scope=args.scope,
            topic=topic_slug,
            title=dossier_title,
            privacy=args.privacy,
            source_count=len(md_files),
            failed_batches=failed_batches,
            updated=today,
        )
        rres = run_agy_prompt(rprompt, model=args.reduce_model, timeout_sec=max(int(args.timeout), 240))
        log_stage_telemetry(
            out_dir,
            stage="batch-reduce",
            engine="agent-cli",
            model=args.reduce_model,
            status=rres["status"],
            elapsed_sec=rres["elapsed_sec"],
            items_count=len(ok_batches),
        )
        if not rres["ok"] or not rres["text"].strip():
            print("[FAIL] Reduce stage failed; no dossier committed", file=sys.stderr)
            return 1

        dossier_text = ensure_dossier_contract(
            rres["text"],
            topic=topic_slug,
            title=dossier_title,
            privacy=args.privacy,
            source_count=len(md_files),
            updated=today,
            map_model=args.map_model,
            reduce_model=args.reduce_model,
        )
        reduce_target = args.reduce_out.resolve()
        if original is not None:
            orig_text = original.decode("utf-8-sig")
            _, orig_lock = extract_lock_section(orig_text)
            if orig_lock is not None:
                dossier_text = splice_lock_section(dossier_text, orig_lock)

        try:
            atomic_write(reduce_target, render_revision(original or b"", dossier_text),
                         hashlib.sha256(original).hexdigest() if original is not None else "missing")
        except RuntimeError as exc:
            print(str(exc), file=sys.stderr)
            return 49
        reduce_info = {
            "status": "ok",
            "model": args.reduce_model,
            "elapsed_sec": rres["elapsed_sec"],
            "out": str(reduce_target),
        }

    overall_ok = len(ok_batches) == len(plan) and not failed_batches and (args.reduce_out is None or (reduce_info is not None and reduce_info["status"] == "ok"))
    summary = {
        "ok": overall_ok,
        "source_files": len(md_files),
        "batches_total": len(results),
        "batches_ok": len(ok_batches),
        "batches_failed": failed_batches,
        "map_model": args.map_model,
        "out_dir": str(out_dir),
        "reduce": reduce_info,
    }
    if args.json:
        print(json.dumps(summary, ensure_ascii=False, indent=2))
    else:
        print(
            f"[{'OK' if overall_ok else 'WARN'}] Map {len(ok_batches)}/{len(results)} batches ({args.map_model}) -> {notes_dir}"
            + (f" | Reduce ({args.reduce_model}, {reduce_info['elapsed_sec']}s) -> {reduce_info['out']}" if reduce_info else "")
        )
    return 0 if overall_ok else (11 if ok_batches else 1)


if __name__ == "__main__":
    raise SystemExit(main())
