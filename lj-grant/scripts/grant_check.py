#!/usr/bin/env python3
"""Local deterministic checks for grant drafts and submission bundles (Python 3.11+)."""

import argparse
from collections import defaultdict
from datetime import date, datetime, timezone
from decimal import Decimal, ROUND_HALF_UP, localcontext
import hashlib
import json
from pathlib import Path
import re
import sys
import tomllib


def unique_keys(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError("duplicate JSON key")
        obj[key] = value
    return obj


def load_structured(path, raw=None):
    source = (path.read_bytes() if raw is None else raw).decode("utf-8-sig")
    if path.suffix.lower() == ".toml":
        return tomllib.loads(source, parse_float=Decimal)
    if path.suffix.lower() == ".json":
        return json.loads(source, parse_float=Decimal, parse_constant=number, object_pairs_hook=unique_keys)
    raise ValueError("expected a JSON or TOML input")


CJK = re.compile("[\u3005\u3007\u3041-\u3096\u309d-\u309f\u30a1-\u30fa\u30fc-\u30ff\u3105-\u312f\u31a0-\u31bf\u3400-\u4dbf\u4e00-\u9fff"
                 "\u1100-\u11ff\u3131-\u318e\ua960-\ua97c\uac00-\ud7a3\ud7b0-\ud7fb\uf900-\ufaff\uff66-\uff9f"
                 "\U00020000-\U0002ebef\U0002ebf0-\U0002ee5f\U0002f800-\U0002fa1f\U00030000-\U000323af]")
WORD = re.compile(r"[^\W_]+(?:['’\-][^\W_]+)*")
MODES = ("en-words", "cjk-chars", "nsfc-plain", "chars-with-spaces", "bilingual-units")


def count(args, report):
    raw = sys.stdin.buffer.read() if args.file == "-" else Path(args.file).read_bytes()
    draft = raw.decode("utf-8-sig").replace("\r\n", "\n").replace("\r", "\n")
    words = len(WORD.findall(CJK.sub(" ", draft)))
    cjk = len(CJK.findall(draft))
    values = dict(zip(MODES, (words, cjk, len(re.sub(r"\s", "", draft)), len(draft), words + cjk)))
    limits = [(args.mode, args.max)]
    if args.brief_check:
        limits.append(("bilingual-units", 1500))
    for mode, limit in limits:
        report["checks"].append({"mode": mode, "count": values[mode], "max": limit})
        if limit is not None and values[mode] > limit:
            report["failures"].append(f"{mode} exceeds its cap of {limit}")
    if args.max is None and not args.brief_check:
        report["not_checked"].append("count limit (none supplied)")
        return False
    return True


def number(value):
    if type(value) not in (int, str, Decimal) or not re.fullmatch(
        r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?", str(value)
    ):
        raise ValueError("expected a finite decimal number")
    result = Decimal(value)
    _, digits, exponent = result.as_tuple()
    if len(digits) > 24 or abs(exponent) > 24:
        raise ValueError("decimal exceeds 24-digit or exponent bounds")
    return result


def amount(value):
    result = number(value)
    if result < 0:
        raise ValueError("budget values must be nonnegative")
    return result


def budget(args, report):
    data = load_structured(args.file)
    require(isinstance(data, dict) and isinstance(data.get("items"), list) and data["items"],
            "budget requires a non-empty items array")
    failures = report["failures"]
    categories, years = defaultdict(Decimal), defaultdict(Decimal)
    base = Decimal(0)
    # Bounds in number() leave room for exact products and sums before indirect rounding.
    with localcontext(prec=192):
        for index, item in enumerate(data["items"], 1):
            require(isinstance(item, dict), f"item {index}: expected an object")
            category, year = item.get("category"), item.get("year")
            require(isinstance(category, str) and bool(category.strip()) and
                    type(year) in (str, int) and bool(str(year).strip()), f"item {index}: missing category or year")
            try:
                units, rate, subtotal = (amount(item.get(key)) for key in ("units", "rate", "subtotal"))
            except ValueError as exc:
                raise ValueError(f"item {index}: {exc}") from exc
            exempt = item.get("indirect_exempt", False)
            require(type(exempt) is bool, f"item {index}: indirect_exempt must be boolean")
            if units * rate != subtotal:
                failures.append(f"item {index}: units × rate differs from subtotal")
            categories[category] += subtotal
            years[str(year)] += subtotal
            if not exempt:
                base += subtotal
        for key, totals in (("category_totals", categories), ("year_totals", years)):
            declared = data.get(key)
            require(isinstance(declared, dict), f"missing or invalid {key}")
            if {label: amount(value) for label, value in declared.items()} != totals:
                failures.append(f"{key} differ from item subtotals")
        direct = sum(categories.values(), Decimal(0))
        indirect = data.get("indirect")
        require(isinstance(indirect, dict), "missing or invalid indirect cost object")
        places = indirect.get("decimal_places", 2)
        require(type(places) is int and 0 <= places <= 12, "invalid indirect decimal_places (0–12)")
        expected = (base * amount(indirect.get("rate"))).quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP)
        total = direct + expected
        for label, actual, stated in (("direct_total", direct, data.get("direct_total")),
                                      ("indirect.base (after exemptions)", base, indirect.get("base")),
                                      ("indirect.amount", expected, indirect.get("amount")),
                                      ("total", total, data.get("total"))):
            if actual != amount(stated):
                failures.append(f"{label} differs from calculated amount")
        if max(total, amount(data.get("total"))) > amount(data.get("ceiling")):
            failures.append("total exceeds award ceiling")
    report["checks"].append({"items": len(data["items"]), "direct": str(direct),
                             "indirect": str(expected), "total": str(total)})
    return True


MARKER = re.compile(r"\[\s*TBD-PI\s*\]|(?<![A-Z0-9_])(?:TODO|FIXME|TBD)(?![A-Z0-9_])|"
                    r"\[\s*(?:draft(?: only)?|placeholder|author note|insert\b[^\]]*)\s*\]|"
                    r"\b(?:draft only|internal draft|stale draft|do not submit|track changes)\b", re.I)
COORD = re.compile(r"(?<![\w.])(?:lat(?:itude)?\s*[:=]\s*)?([+-]?\d{1,3}\.\d{4,})\s*(?:°\s*)?[NSEW]?"
                   r"(?:\s*[,;/，]\s*|\s+)(?:lon(?:gitude)?\s*[:=]\s*)?([+-]?\d{1,3}\.\d{4,})(?![\d.])", re.I)


def scan(path, lines, report):
    for line_no, line in lines:
        if MARKER.search(line):
            report["failures"].append(f"{path}:{line_no}: unresolved marker or draft remnant")
        if any(min(a, b) <= 90 and max(a, b) <= 180 for a, b in
               ((abs(float(m[1])), abs(float(m[2]))) for m in COORD.finditer(line))):
            report["failures"].append(f"{path}:{line_no}: possible high-precision coordinates")


def markdown_lines(text):
    fence = ""
    for index, line in enumerate(text.splitlines(), 1):
        marker = re.match(r" {0,3}(`{3,}|~{3,})(.*)", line)
        if marker:
            if not fence:
                fence = marker[1]
            elif marker[1].startswith(fence) and not marker[2].strip():
                fence = ""
            continue
        yield index, line if not fence else ""


def cells(line):
    return [cell.strip() for cell in re.split(r"(?<!\\)\|", line.strip().removeprefix("|").removesuffix("|"))]


def table_records(lines):
    header = []
    for index, (_, line) in enumerate(lines):
        if "|" not in line:
            header = []
            continue
        row = cells(line)
        if len(row) >= 2 and all(re.fullmatch(r":?-{3,}:?", cell) for cell in row) and index:
            header = [cell.strip("`").lower() for cell in cells(lines[index - 1][1])]
            require(len(set(header)) == len(header) == len(row), "malformed bank table header")
        elif header:
            require(len(row) == len(header), f"line {lines[index][0]}: malformed bank table row")
            yield lines[index][0], dict(zip(header, (cell.strip("`").strip() for cell in row)))


def check_record(record, today, max_age, failures, label):
    require(isinstance(record, dict), f"{label}: expected a record object")
    state = record.get("status")
    if state != "verified":
        status = state if state in ("pending", "superseded") else "missing or invalid"
        failures.append(f"{label}: status {status}")
    stamp = str(record.get("as_of", ""))
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", stamp):
        failures.append(f"{label}: missing or invalid as_of")
        return
    try:
        age = (today - date.fromisoformat(stamp)).days
    except ValueError:
        failures.append(f"{label}: invalid as_of date")
        return
    if age < 0 or age > max_age:
        failures.append(f"{label}: {'future' if age < 0 else 'stale'} as_of")


def hygiene(args, report):
    drafts = args.drafts + args.file
    require(drafts or args.bank, "provide a draft or --bank")
    for path in drafts:
        scan(path, enumerate(path.read_text(encoding="utf-8-sig").splitlines(), 1), report)
    ledgers = records_checked = 0
    if args.bank:
        require(args.bank.is_dir(), "bank directory does not exist")
        today = datetime.now(timezone.utc).date()
        report["not_checked"].append("unstructured bank evidence and event-triggered expiry")
        for path in sorted(args.bank.rglob("*")):
            if not path.is_file() or path.name.lower() == "readme.md":
                continue
            suffix = path.suffix.lower()
            if suffix == ".md":
                lines = list(markdown_lines(path.read_text(encoding="utf-8-sig")))
                records = table_records(lines)
            elif suffix in (".json", ".toml"):
                raw = path.read_bytes()
                records = load_structured(path, raw)
                records = records.get("records") if isinstance(records, dict) else records
                require(isinstance(records, list), f"{path}: expected a records array")
                lines = enumerate(raw.decode("utf-8-sig").splitlines(), 1)
                records = enumerate(records, 1)
            else:
                report["not_checked"].append(f"unsupported bank file: {path.name}")
                continue
            ledgers += 1
            scan(path, lines, report)
            for index, record in records:
                check_record(record, today, args.max_age_days, report["failures"], f"{path}:{index}")
                records_checked += 1
    report["checks"].append({"drafts": len(drafts), "bank_ledgers": ledgers, "bank_records": records_checked})
    if args.bank and not ledgers:
        report["not_checked"].append("bank record status and dates (no supported ledgers found)")
    return (not args.bank or ledgers > 0) and not any(
        entry.startswith("unsupported bank file:") for entry in report["not_checked"]
    )


def require(condition, message):
    if not condition:
        raise ValueError(message)


def shared_value(path, raw, key):
    if path.suffix.lower() in (".json", ".toml"):
        obj = load_structured(path, raw)
        require(isinstance(obj, dict) and key in obj, f"{path.name}: missing key {key}")
        return number(obj[key])
    values = re.findall(rf"(?m)^[ \t]*{re.escape(key)}[ \t]*[:=][ \t]*([^\r\n]+)", raw.decode("utf-8-sig"))
    require(len(values) == 1, f"{path.name}: expected exactly one value for {key}")
    return number(values[0].strip())


def bundle(args, report):
    if args.manifest:
        require(not args.dir and not args.files, "choose --manifest or --dir with --files")
        base, manifest_raw = args.manifest.parent.resolve(), args.manifest.read_bytes()
        data = load_structured(args.manifest, manifest_raw)
        require(isinstance(data, dict), "manifest must be an object")
        files, shared = data.get("files"), data.get("shared_numbers", {})
    else:
        require(args.dir and args.files, "choose --manifest or --dir with --files")
        base, files, shared = args.dir.resolve(), args.files, {}
    require(isinstance(files, list) and bool(files), "files must be a non-empty array")
    require(isinstance(shared, dict), "shared_numbers must be an object")
    lock = args.write_lock or args.verify_lock
    require(not lock or lock.suffix.lower() == ".json", "lock must have a .json extension")
    reserved = {p.resolve() for p in (lock, args.manifest) if p is not None}
    require(not (lock and args.manifest and lock.resolve() == args.manifest.resolve()), "lock overlaps manifest")
    paths = {}
    for name in files:
        require(isinstance(name, str) and bool(name) and not re.search(r"[\\:\x00]", name), "invalid attachment name")
        relative = Path(name)
        require(not relative.is_absolute() and relative.as_posix() == name and ".." not in relative.parts,
                "attachment paths must be canonical relative paths with '/' separators")
        path = (base / relative).resolve()
        require(path.is_relative_to(base) and path not in reserved, f"unsafe or duplicate attachment: {name}")
        require(path.is_file(), f"missing attachment: {name}")
        paths[name] = path
        reserved.add(path)
    snapshots = {}
    for key, refs in shared.items():
        require(key.strip() and isinstance(refs, list) and len(refs) >= 2 and
                all(isinstance(ref, str) and ref in paths for ref in refs) and len(set(refs)) == len(refs),
                "shared number requires a key and at least two distinct listed attachments")
        for ref in refs:
            if ref not in snapshots:
                snapshots[ref] = paths[ref].read_bytes()
        if len({shared_value(paths[ref], snapshots[ref], key) for ref in refs}) != 1:
            report["failures"].append(f"shared number differs across files: {key}")
    if not shared:
        report["not_checked"].append("cross-file numbers (none declared)")
    if lock and not report["failures"]:
        hashes = {}
        for name, path in paths.items():
            if name in snapshots:
                hashes[name] = hashlib.sha256(snapshots[name]).hexdigest()
            else:
                with path.open("rb") as stream:
                    hashes[name] = hashlib.file_digest(stream, "sha256").hexdigest()
        snapshot = {"sha256": hashes, "manifest_sha256": hashlib.sha256(manifest_raw).hexdigest() if args.manifest else None}
        if args.write_lock:
            with lock.open("x", encoding="utf-8", newline="\n") as stream:
                stream.write(json.dumps(snapshot, ensure_ascii=False, sort_keys=True, indent=2) + "\n")
        elif load_structured(lock, lock.read_bytes()) != snapshot:
            report["failures"].append("SHA-256 lock differs from current manifest or attachments")
    elif not lock:
        report["not_checked"].append("SHA-256 lock (none requested)")
    else:
        report["not_checked"].append("SHA-256 lock (shared-number check failed)")
    report["checks"].append({"attachments": len(paths), "shared_numbers": len(shared)})
    return True


class JsonParser(argparse.ArgumentParser):
    def error(self, message):
        raise ValueError(message)


def nonnegative(value):
    parsed = int(value)
    if parsed < 0:
        raise argparse.ArgumentTypeError("expected a nonnegative integer")
    return parsed


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    parser = JsonParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    count_args = commands.add_parser("count")
    count_args.add_argument("--file", required=True)
    count_args.add_argument("--mode", choices=MODES, default="bilingual-units")
    count_args.add_argument("--max", type=nonnegative)
    count_args.add_argument("--brief-check", action="store_true")
    commands.add_parser("budget").add_argument("--file", type=Path, required=True)
    hygiene_args = commands.add_parser("hygiene")
    hygiene_args.add_argument("drafts", nargs="*", type=Path)
    hygiene_args.add_argument("--file", action="append", type=Path, default=[])
    hygiene_args.add_argument("--bank", type=Path)
    hygiene_args.add_argument("--max-age-days", type=nonnegative, default=365)
    bundle_args = commands.add_parser("bundle")
    bundle_args.add_argument("--manifest", type=Path)
    bundle_args.add_argument("--dir", type=Path)
    bundle_args.add_argument("--files", nargs="+")
    locks = bundle_args.add_mutually_exclusive_group()
    locks.add_argument("--write-lock", type=Path)
    locks.add_argument("--verify-lock", type=Path)
    handlers = {"count": count, "budget": budget, "hygiene": hygiene, "bundle": bundle}
    command = argv[0] if argv and argv[0] in handlers else "grant_check"
    report = {"command": command, "status": "UNVERIFIED", "checks": [], "failures": [],
              "not_checked": ["official solicitation currency and terms", "visual PDF pagination and layout",
                              "semantic entailment and policy compliance"]}
    try:
        args = parser.parse_args(argv)
        if handlers[args.command](args, report):
            report["status"] = "PASS"
    except (OSError, ValueError, ArithmeticError, RecursionError) as exc:
        report["failures"].append(str(exc))
        report["not_checked"].append("remaining checks after input error")
    if report["failures"]:
        report["status"] = "FAIL"
    print(json.dumps(report))
    return int(report["status"] == "FAIL")


if __name__ == "__main__":
    raise SystemExit(main())
