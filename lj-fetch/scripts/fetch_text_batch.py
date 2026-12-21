#!/usr/bin/env python3
"""Stage public text into isolated lanes, merge once, and verify local retrieval."""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from contextlib import closing
import json
import os
from pathlib import Path, PureWindowsPath
import re
import sqlite3
import stat
import sys
import tempfile
import time
from urllib.parse import unquote, urlsplit

SCRIPT_DIR = Path(__file__).resolve().parent
ROOT = SCRIPT_DIR.parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "_shared"), str(SCRIPT_DIR)]

from _lj.jsonio import loads
from _lj.policy import PUBLIC, Denied, boundary, check_payload, external_args, require_external
from _lj.store import atomic_write, digest_or_missing, report_conflicts, writer_lock
from corpus_schema import clean_doi, sha256_bytes, utc_now_iso
from url_policy import is_unsafe_or_forbidden_url, public_url_validator, redact_url as redact_source_url
from search_local_corpus import search_corpus
from text_batch_formats import FORMATS, MAX_BYTES, Held, has_coordinates, parse_source


SCHEMA = "lj-public-text/v1"
LANE_ID = 0x4C4A5458
ROLES = {"catalog", "abstract", "guide", "body"}
LICENSES = {"CC0-1.0", "public-domain", "documented-permission"} | {
    f"CC-{name}-4.0" for name in ("BY", "BY-SA", "BY-ND", "BY-NC", "BY-NC-SA", "BY-NC-ND")
}
TEXT_TYPES = {
    "txt": {"text/plain"}, "md": {"text/plain", "text/markdown"},
    "vtt": {"text/vtt", "text/plain"}, "srt": {"application/x-subrip", "text/plain"},
    "jats": {"application/xml", "text/xml", "application/jats+xml"},
}
SLUG = re.compile(r"[a-z0-9][a-z0-9-]{0,79}\Z")
SHA = re.compile(r"[a-f0-9]{64}\Z")
FIELDS = {"id", "title", "source_url", "privacy", "role", "role_basis", "language", "credit", "doi",
          "license", "rights_url", "rights_basis", "filename", "sha256", "asset_url", "format", "body_anchor"}
PUBLIC_FIELDS = FIELDS - {"id", "filename", "sha256", "body_anchor"}
CONTROLS = re.compile(r"[\x00-\x1f\x7f]")


def json_text(value) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def digest_text(value: str) -> str:
    return sha256_bytes(value.encode("utf-8"))


def url_ok(value: str, *, direct=False) -> bool:
    try:
        parsed = urlsplit(value)
        return (parsed.scheme == "https" and bool(parsed.hostname) and not parsed.username
                and parsed.port in {None, 443} and not re.search(r"[\\\s]", value)
                and not is_unsafe_or_forbidden_url(value)
                and redact_source_url(value) == parsed._replace(fragment="").geturl()
                and (not direct or not (parsed.fragment or parsed.query)))
    except ValueError:
        return False


def url_identity(url: str) -> str:
    parts = urlsplit(url)
    return parts._replace(netloc=parts.hostname).geturl()


def row_check(row: dict, line: int) -> dict:
    if (not isinstance(row, dict) or row.keys() - FIELDS or
            any(not isinstance(value, str) or CONTROLS.search(value) or len(value) > 4096
                for value in row.values())):
        raise ValueError(f"invalid manifest row {line}")
    row = {name: row.get(name, "").strip() for name in FIELDS}
    name, role, fmt = row["id"], row["role"], row["format"]
    if (not SLUG.fullmatch(name) or PureWindowsPath(name + ".md").is_reserved() or
            not row["title"] or role not in ROLES or (fmt and fmt not in FORMATS)):
        raise ValueError(f"invalid id, title, role or format at row {line}")
    if has_coordinates(name):
        raise ValueError(f"invalid location-bearing id at row {line}")
    if row["privacy"] not in PUBLIC:
        raise Denied()
    if any(row[key] and not url_ok(row[key], direct=(key == "asset_url" and not row["filename"]))
           for key in ("source_url", "asset_url", "rights_url")) or not row["source_url"]:
        raise ValueError(f"unsafe or unsupported URL at row {line}")
    row["doi"] = clean_doi(row["doi"]).lower()
    if row["doi"] and not re.fullmatch(r"10\.\d{4,9}/[^\s#?]+", row["doi"]):
        raise ValueError(f"invalid DOI at row {line}")
    if row["filename"]:
        filename = Path(row["filename"])
        windows = PureWindowsPath(row["filename"])
        if (filename.is_absolute() or windows.anchor or windows.is_reserved() or
                any(part == ".." or ":" in part for part in windows.parts) or
                filename.suffix.lower() != FORMATS.get(fmt) or not SHA.fullmatch(row["sha256"])):
            raise ValueError(f"invalid relative text file or digest at row {line}")
    elif row["sha256"]:
        raise ValueError(f"local file required for digest at row {line}")
    return row


def read_manifest(path: Path) -> list[dict]:
    rows = []
    for line, text in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), 1):
        if text.strip():
            try:
                value = loads(text)
            except ValueError as exc:
                raise ValueError(f"invalid JSON at row {line}") from exc
            check_payload(value)
            rows.append(row_check(value, line))
    if not rows or len({row["id"] for row in rows}) != len(rows):
        raise ValueError("manifest must have unique ids and at least one row")
    return rows


def admitted(row: dict) -> bool:
    return (row["role"] != "catalog" and row["license"] in LICENSES and
            all(row[key] for key in ("rights_url", "rights_basis", "role_basis", "credit", "language", "format")) and
            (row["format"] not in {"vtt", "srt"} or (row["asset_url"] and row["role"] == "body")))


def direct_url(url: str, fmt: str) -> bool:
    if not url_ok(url, direct=True) or has_coordinates(url):
        return False
    path = unquote(urlsplit(url).path)
    return (Path(path).suffix.lower() == FORMATS[fmt] or
            (fmt == "jats" and bool(re.fullmatch(r"/europepmc/webservices/rest/PMC\d+/fullTextXML", path))))


def fetch_direct(url: str, fmt: str) -> tuple[bytes | None, dict]:
    from transport import transport

    def validate(target):
        return direct_url(target, fmt) and public_url_validator(target)

    def accept(headers):
        content_type = headers.get_all("Content-Type", [])
        encoding = headers.get_all("Content-Encoding", [])
        length = headers.get_all("Content-Length", [])
        transfer = headers.get_all("Transfer-Encoding", [])
        return (len(content_type) == 1 and "," not in content_type[0] and
                content_type[0].split(";", 1)[0].strip().lower() in TEXT_TYPES[fmt] and
                (not encoding or [value.strip().lower() for value in encoding] == ["identity"]) and
                (not transfer or ([value.strip().lower() for value in transfer] == ["chunked"] and not length)) and
                (not length or (len(length) == 1 and re.fullmatch(r"[0-9]{1,10}", length[0]) and
                                int(length[0]) <= MAX_BYTES)) and not headers.get_all("Content-Range", []))

    with tempfile.TemporaryDirectory(prefix="lj-text-") as temp:
        path = Path(temp) / "text"
        result = transport().download_stream(
            url, dest_path=path, url_validator=validate, accept_headers=accept,
            headers={"Accept": ", ".join(sorted(TEXT_TYPES[fmt])), "User-Agent": "lj-fetch/public-text"},
            max_bytes=MAX_BYTES, max_redirects=3,
        )
        if has_coordinates(result.url):
            raise Held("coordinate-review")
        if result.error or result.status != 200:
            reason = result.error or f"http-{result.status}"
            host = urlsplit(result.url).hostname if url_ok(result.url, direct=True) else urlsplit(url).hostname
            return None, {"reason": reason, "target_domain": host, "attempted_at": utc_now_iso(),
                          "retryable": reason in {"timeout", "network", "http-408", "http-425", "http-429",
                                                  "http-500", "http-502", "http-503", "http-504"}}
        return path.read_bytes(), {"resolved_asset_url": result.url}


def local_text(folder: Path, row: dict) -> bytes:
    target = (folder / row["filename"]).resolve(strict=True)
    if not target.is_relative_to(folder) or not target.is_file():
        raise Held("file-outside-manifest-or-not-regular")
    with target.open("rb") as stream:
        raw = stream.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise Held("text-size-limit")
    if sha256_bytes(raw) != row["sha256"]:
        raise Held("local-source-digest-mismatch")
    return raw


def capture(row: dict, folder: Path, online: bool) -> dict:
    record = {"id": row["id"], "declared_role": row["role"]}
    if any(has_coordinates(value) for value in row.values()):
        return {"id": row["id"], "status": "held", "reason": "coordinate-review"}
    record.update({name: row[name] for name in PUBLIC_FIELDS if name != "role" and row[name]})
    if not admitted(row):
        return dict(record, status="catalog", reason="catalog-only" if row["role"] == "catalog" else "missing-text-admission")
    try:
        if row["filename"]:
            raw = local_text(folder, row)
        elif not (row["asset_url"] and direct_url(row["asset_url"], row["format"])):
            return dict(record, status="catalog", reason="no-supported-text-asset")
        elif not online:
            return dict(record, status="deferred", reason="offline")
        else:
            raw, facts = fetch_direct(row["asset_url"], row["format"])
            record.update(facts)
            if raw is None:
                return dict(record, status="failed")
        role, document, identity = parse_source(raw, row)
    except Denied:
        return {"id": row["id"], "status": "held", "reason": "source-privacy-veto"}
    except Held as exc:
        if str(exc) == "coordinate-review":
            return {"id": row["id"], "status": "held", "reason": str(exc)}
        return dict(record, status="held", reason=str(exc))
    except OSError:
        return dict(record, status="failed", reason="local-file-unavailable", retryable=True)
    return dict(record, status=role, source_sha256=sha256_bytes(raw), text_sha256=digest_text(identity),
                text=document, retrieved_at=utc_now_iso(), locality_screen="heuristic-pass",
                use_scope="local-retrieval-only", media_reviewed=False)


def initialize_lane(lane: Path, binding: str, count: int) -> None:
    if digest_or_missing(lane) != "missing":
        return
    with tempfile.TemporaryDirectory(prefix="lj-text-lane-") as folder:
        pending = Path(folder) / "lane.sqlite"
        with closing(sqlite3.connect(pending)) as db, db:
            db.executescript(f"PRAGMA application_id = {LANE_ID};"
                             "CREATE TABLE lane (binding TEXT PRIMARY KEY, expected INTEGER, seal TEXT);"
                             "CREATE TABLE entries (id TEXT PRIMARY KEY, receipt TEXT);")
            db.execute("INSERT INTO lane VALUES (?, ?, NULL)", (binding, count))
        atomic_write(lane, pending.read_bytes(), "missing")


def lane_state(db: sqlite3.Connection) -> tuple[str, int, str | None, dict[str, str]]:
    if db.execute("PRAGMA application_id").fetchone()[0] != LANE_ID:
        raise ValueError("unsupported lane database")
    (binding, expected, seal), = db.execute("SELECT binding, expected, seal FROM lane")
    entries = dict(db.execute("SELECT id, receipt FROM entries ORDER BY id"))
    if seal is not None and (len(entries) != expected or seal != digest_text(json_text(entries))):
        raise ValueError("invalid lane seal")
    return binding, expected, seal, entries


def collect(args) -> int:
    rows = read_manifest(args.manifest)
    if args.online:
        require_external(args)
    lane = args.lane.absolute()
    binding = digest_text(json_text([SCHEMA, rows]))
    # One worker owns one lane; a SQLite transaction seals each finished item.
    with writer_lock(lane):
        initialize_lane(lane, binding, len(rows))
        with closing(sqlite3.connect(lane)) as db:
            current_binding, expected, _, entries = lane_state(db)
            if current_binding != binding:
                raise RuntimeError("CAS 409 Conflict: changed lane manifest")
            if expected != len(rows) or not entries.keys() <= {row["id"] for row in rows}:
                raise ValueError("invalid lane candidate coverage")
            with db:
                db.execute("UPDATE lane SET seal = NULL")
            for row in rows:
                saved = loads(entries[row["id"]]) if row["id"] in entries else None
                if saved and not ((saved["status"] == "deferred" and args.online) or
                                  (saved["status"] == "failed" and saved.get("retryable") and args.retry_failed)):
                    continue
                record = capture(row, args.manifest.resolve().parent, args.online)
                if saved and record["status"] == "deferred":
                    continue
                if saved and saved.get("attempted_at") and record.get("reason") != "coordinate-review":
                    previous = {key: saved[key] for key in ("reason", "target_domain", "attempted_at")}
                    record["previous_attempts"] = saved.get("previous_attempts", []) + [previous]
                entries[row["id"]] = json_text(record)
                with db:
                    db.execute("REPLACE INTO entries VALUES (?, ?)", (row["id"], entries[row["id"]]))
            with db:
                db.execute("UPDATE lane SET seal = ?", (digest_text(json_text(entries)),))
    counts = Counter(loads(receipt)["status"] for receipt in entries.values())
    print(json_text(counts))
    return 0


def read_lanes(lanes: list[Path]) -> list[dict]:
    records = []
    seen = set()
    for lane in lanes:
        if digest_or_missing(lane) == "missing":
            raise ValueError("invalid lane file")
        with closing(sqlite3.connect(lane.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            db.execute("BEGIN")
            binding, _, seal, entries = lane_state(db)
            if not seal or binding in seen:
                raise ValueError("duplicate or incomplete lane")
            seen.add(binding)
            records.extend((binding, name, loads(receipt)) for name, receipt in entries.items())
    names = {name for _, name, _ in records}
    used = set()
    merged = []
    for binding, name, row in sorted(records):
        if row["id"] != name:
            raise ValueError("invalid lane receipt id")
        if name in used:
            suffix = 1
            candidate = f"{name}-{binding[:12]}"
            while candidate in names or candidate in used:
                candidate = f"{name}-{binding[:12]}-{suffix}"
                suffix += 1
            row.update(manifest_id=name, id=candidate)
        used.add(row["id"])
        merged.append(row)
    return sorted(merged, key=lambda row: row["id"])


def identity_keys(row: dict):
    status, language = row["status"], row["language"].casefold()
    if row["format"] in {"srt", "vtt"}:
        for url in {row.get("asset_url"), row.get("resolved_asset_url")} - {None}:
            yield status, language, "track-url", url_identity(url)
    else:
        yield status, language, "url", url_identity(row["source_url"])
    yield status, language, "text", row["text_sha256"]
    if row.get("doi"):
        yield status, language, "doi", row["doi"]


def adjudicate(records: list[dict]) -> None:
    eligible = [row for row in records if "text" in row]
    parents = list(range(len(eligible)))

    def root(index):
        while parents[index] != index:
            parents[index] = parents[parents[index]]
            index = parents[index]
        return index

    seen, groups = {}, defaultdict(list)
    for index, row in enumerate(eligible):
        for key in identity_keys(row):
            parents[root(index)] = root(seen.setdefault(key, index))
    for index, row in enumerate(eligible):
        groups[root(index)].append(row)
    for group in groups.values():
        digests = {row["text_sha256"] for row in group}
        dois = {row["doi"] for row in group if row.get("doi")}
        if len(digests) > 1 or len(dois) > 1 or len({row["license"] for row in group}) > 1:
            for row in group:
                row.update(status="conflict", reason="identity-content-or-rights-disagree")
            continue
        # Prefer an explicit DOI, then the stable manifest id; keep candidate provenance in the ledger.
        winner = min(group, key=lambda row: (not row.get("doi"), row["id"]))
        for row in group:
            if row is not winner:
                row.update(status="duplicate", duplicate_of=winner["id"])


def markdown(row: dict) -> str:
    return f"{markdown_header(row)}\n{row['text']}\n"


def markdown_header(row: dict) -> str:
    meta = {key: row[key] for key in sorted(row) if key not in {"id", "text", "status", "document", "markdown_sha256"}}
    meta.update(slug=row["id"], provenance="source", text_role=row["status"], source_format=row["format"])
    frontmatter = "\n".join(f"{key}: {json_text(value)}" for key, value in meta.items())
    return f"---\n{frontmatter}\n---\n"


def ordinary_dir(path: Path) -> None:
    if path.is_symlink() or not path.is_dir() or (
            getattr(path.lstat(), "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
        raise RuntimeError("CAS 409 Conflict: invalid snapshot directory")


def snapshot_files(out: Path, records: list[dict]) -> dict[str, dict]:
    ordinary_dir(out)
    if {path.name for path in out.iterdir()} != {"corpus", "reference", "batch.json"}:
        raise RuntimeError("CAS 409 Conflict: unexpected snapshot tree")
    expected = {}
    for row in records:
        if row["status"] in {"body", "abstract", "guide"}:
            folder = "corpus" if row["status"] == "body" else "reference"
            target = f"{folder}/{row['id']}.md"
            if row.get("document") != target or target in expected:
                raise RuntimeError("CAS 409 Conflict: invalid snapshot member")
            expected[target] = row
        elif "document" in row:
            raise RuntimeError("CAS 409 Conflict: ineligible snapshot member")
    for folder in ("corpus", "reference"):
        ordinary_dir(out / folder)
        actual = {path.relative_to(out).as_posix() for path in (out / folder).iterdir()}
        if actual != {target for target in expected if target.startswith(folder + "/")}:
            raise RuntimeError("CAS 409 Conflict: output files differ from ledger")
    for target, row in expected.items():
        path = out / target
        if digest_or_missing(path) != row["markdown_sha256"] or not path.read_text(encoding="utf-8").startswith(markdown_header(row)):
            raise RuntimeError("CAS 409 Conflict: output text or metadata differ from ledger")
    return expected


def publish_snapshot(stage: Path, out: Path) -> None:
    """Retry transient Windows directory locks without replacing another generation."""
    for attempt in range(6):
        if out.exists() or out.is_symlink():
            raise RuntimeError("CAS 409 Conflict: snapshot destination appeared during staging")
        try:
            os.rename(stage, out)
            return
        except OSError as exc:
            if os.name != "nt" or getattr(exc, "winerror", None) not in {5, 32, 33} or attempt == 5:
                raise
            time.sleep(0.05 * (2 ** attempt))


def merge(args) -> int:
    records = read_lanes(args.lane)
    adjudicate(records)
    documents = {}
    for row in records:
        if "text" in row and row["status"] in {"body", "abstract", "guide"}:
            folder = "corpus" if row["status"] == "body" else "reference"
            target = f"{folder}/{row['id']}.md"
            content = markdown(row)
            documents[target] = content
            row.update(document=target, markdown_sha256=digest_text(content))
        row.pop("text", None)
    ledger = json_text({"schema": SCHEMA, "rows": records}) + "\n"
    out = args.out.absolute()
    with writer_lock(out):
        if out.exists():
            ordinary_dir(out)
            if digest_or_missing(out / "batch.json") != digest_text(ledger):
                raise RuntimeError("CAS 409 Conflict: output is another snapshot")
            snapshot_files(out, records)
        else:
            with tempfile.TemporaryDirectory(prefix=".lj-text-stage-", dir=out.parent) as tmp:
                stage = Path(tmp) / "batch"
                (stage / "corpus").mkdir(parents=True)
                (stage / "reference").mkdir()
                for target, content in documents.items():
                    (stage / target).write_bytes(content.encode("utf-8"))
                (stage / "batch.json").write_bytes(ledger.encode("utf-8"))
                publish_snapshot(stage, out)
    print(json_text(Counter(row["status"] for row in records)))
    return 0


def verify(args) -> int:
    out = args.out.absolute()
    ordinary_dir(out)
    ledger_path = out / "batch.json"
    if digest_or_missing(ledger_path) == "missing":
        raise RuntimeError("CAS 409 Conflict: snapshot ledger missing")
    ledger = loads(ledger_path.read_bytes())
    if ledger["schema"] != SCHEMA:
        raise ValueError("unsupported text bundle schema")
    expected = snapshot_files(out, ledger["rows"])
    if args.query:
        folder = "reference" if args.reference else "corpus"
        target = f"{folder}/{args.expect_id}.md"
        hits = search_corpus(out / folder, args.query, limit=sys.maxsize, isolated=True,
                             source_file=out / target) if target in expected else []
        passed = any(hit["slug"] == args.expect_id and (not args.expect_anchor or
                     args.expect_anchor in (hit["anchor"], hit.get("source_anchor"))) for hit in hits)
        print(json_text({"files_verified": len(expected), "hits": len(hits), "expected_hit": passed}))
        return 0 if passed else 1
    print(json_text({"files_verified": len(expected)}))
    return 0


@boundary
@report_conflicts
def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    gather = commands.add_parser("collect", help="ingest one reviewed JSONL manifest into its own lane")
    gather.add_argument("--manifest", required=True, type=Path)
    gather.add_argument("--lane", required=True, type=Path)
    gather.add_argument("--retry-failed", action="store_true")
    external_args(gather)
    join = commands.add_parser("merge", help="seal lane results into a single output directory")
    join.add_argument("--lane", required=True, action="append", type=Path)
    join.add_argument("--out", required=True, type=Path)
    check = commands.add_parser("verify", help="verify a sealed ledger and optionally an expected retrieval hit")
    check.add_argument("--out", required=True, type=Path)
    check.add_argument("--query")
    check.add_argument("--expect-id")
    check.add_argument("--expect-anchor")
    check.add_argument("--reference", action="store_true")
    args = parser.parse_args(argv)
    if args.command == "verify" and (bool(args.query) != bool(args.expect_id) or
                                     (args.expect_anchor and not args.query)):
        parser.error("--query and --expect-id are required together")
    actions = {"collect": collect, "merge": merge, "verify": verify}
    try:
        return actions[args.command](args)
    except Denied:
        raise
    except ValueError as exc:
        # Only our explicit validation messages are safe to print.
        print(str(exc) if type(exc) is ValueError and str(exc).startswith((
            "invalid ", "unsafe ", "local file required", "manifest must", "duplicate or incomplete",
            "unsupported lane database", "unsupported text bundle")) else "invalid batch input", file=sys.stderr)
    except (OSError, sqlite3.Error, KeyError, TypeError):
        print("batch input or output unavailable", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
