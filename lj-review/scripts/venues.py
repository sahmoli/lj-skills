#!/usr/bin/env python3
"""Find venues and dated calls in a local catalog. No network or writes."""
from __future__ import annotations

import argparse
from datetime import date
import hashlib
import json
import os
from pathlib import Path
import re
import sys
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from _lj.jsonio import loads

CARDS = Path(__file__).resolve().parents[1] / "journals"
SLUG = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
BRIEF = "id name_en name_zh issn track"
DETAIL = ("publisher_en homepage guidelines_url rules_source rules_verified article_types_list "
          "review_model review_note_zh oa_mode zero_fee_path apc_display_zh fee_caveat_zh "
          "fit_zh mismatch_zh desk_rejects_zh caps_zh data_policy_zh jif_val jif_year jcr_q cas_short_zh")


def pick(row, fields):
    return {k: row[k] for k in fields.split() if k in row}


def iso(text):
    if not isinstance(text, str) or not re.fullmatch(r"\d{4}-\d\d-\d\d", text):
        raise ValueError("expected YYYY-MM-DD")
    return date.fromisoformat(text)


def link(value):
    if isinstance(value, str) and not re.search(r"[\s\\\x00-\x1f\x7f]", value):
        u = urlsplit(value)
        if u.scheme == "https" and u.hostname and u.username is None and u.port in (None, 443):
            return value
    raise ValueError("expected a public HTTPS link without credentials")


def rows(value):
    if not isinstance(value, list) or any(not isinstance(v, dict) for v in value):
        raise ValueError("expected a list of records")
    return value


def read_catalog(path):
    if path is None:
        return {}, [], {"mode": "cards", "calls_available": False}
    with path.open("rb") as handle:
        raw = handle.read((8 << 20) + 1)
    if len(raw) > 8 << 20:
        raise ValueError("catalog exceeds 8 MiB")
    obj = loads(raw)
    if not isinstance(obj, dict) or obj.get("schema") != "lj-venues/v1":
        raise ValueError("expected lj-venues/v1")
    source = obj.get("source", {})
    meta = obj.get("meta", {})
    if not isinstance(source, dict) or not isinstance(meta, dict):
        raise ValueError("invalid catalog metadata")
    info = {"mode": "catalog", "sha256": hashlib.sha256(raw).hexdigest(),
            "checked_at": iso(obj.get("checked_at")).isoformat(),
            "calls_available": "open_cfps" in meta,
            "source": pick(source, "url generation_id kind catalog_sha256 health sources_ok sources_total")}
    if "url" in info["source"]:
        link(info["source"]["url"])
    venues = {}
    for item in rows(obj.get("items")):
        slug = item.get("id")
        if not isinstance(slug, str) or not SLUG.fullmatch(slug) or slug in venues:
            raise ValueError("invalid or duplicate journal id")
        if item.get("rules_verified") and iso(item["rules_verified"]).isoformat() > info["checked_at"]:
            raise ValueError("rule date follows catalog date")
        for key in ("homepage", "rules_source", "guidelines_url"):
            if item.get(key):
                link(item[key])
        venues[slug] = item
    calls, seen = [], set()
    for call in rows(meta.get("open_cfps", [])):
        url = link(call.get("url"))
        if url in seen:
            raise ValueError("duplicate call URL")
        seen.add(url)
        journal = call.get("journal_id")
        if journal is not None and (not isinstance(journal, str) or journal not in venues):
            raise ValueError("unknown journal_id")
        scope = call.get("scope", "journal" if journal else "unlinked")
        if scope not in ("journal", "collection", "unlinked") or (scope == "journal") != bool(journal):
            raise ValueError("ambiguous call scope")
        if not any(isinstance(call.get(k), str) and call[k].strip() for k in ("topic_en", "topic_zh")):
            raise ValueError("missing call topic")
        if call.get("due") is not None:
            iso(call["due"])
        calls.append({**pick(call, "topic_en topic_zh journal_en journal_zh url"),
                      "scope": scope, "journal_id": journal, "due": call.get("due")})
    return venues, calls, info


def card_details(slug, article_type):
    path = CARDS / (slug + ".yaml")
    raw = path.read_bytes()
    result = {"sha256": hashlib.sha256(raw).hexdigest()}
    try:
        import yaml
    except ImportError:
        if article_type:
            raise ValueError("article filters need PyYAML. Read the card directly instead.") from None
        return {**result, "status": "read_card_directly"}
    try:
        card = yaml.safe_load(raw)
    except yaml.YAMLError:
        raise ValueError("invalid journal YAML") from None
    if not isinstance(card, dict) or card.get("slug") != slug:
        raise ValueError("card identity mismatch")
    # Never emit local notes or merge different evidence into one undated rule.
    def dated(row):
        if not isinstance(row, dict):
            return None
        result = pick(row, "value confidence last_verified source_url enforced_at excludes note conflict_note")
        if result.get("last_verified") is not None:
            result["last_verified"] = iso(str(result["last_verified"])).isoformat()
        return result

    result.update({key: dated(card.get(key)) for key in ("open_access", "apc_usd", "review_model")})
    caps = card.get("caps") or {}
    if not isinstance(caps, dict):
        raise ValueError("invalid card article types")
    result["article_types"] = list(caps)
    if article_type:
        chosen = [name for name in caps if str(name).casefold() == article_type.casefold()]
        if len(chosen) != 1 or not isinstance(caps[chosen[0]], dict):
            raise ValueError("unknown or ambiguous article type. List the journal first.")
        result["article_type"] = chosen[0]
        result["limits"] = {key: dated(item) for key, item in caps[chosen[0]].items()
                            if key in ("words", "figs_tables", "refs", "abstract", "structure")}
    return result


def lookup(args):
    venues, calls, info = read_catalog(args.catalog)
    cards = {p.stem for p in CARDS.glob("*.yaml") if SLUG.fullmatch(p.stem)
             and p.is_file() and not p.is_symlink()}
    today = args.as_of
    if info.get("checked_at"):
        info["age_days"] = (today - iso(info["checked_at"])).days
        if info["age_days"] < 0:
            raise ValueError("catalog postdates the requested as-of date")
    if args.journal and args.journal not in cards | venues.keys():
        raise ValueError("unknown journal id")
    if args.article_type and (not args.journal or args.journal not in cards or args.calls):
        raise ValueError("--article-type requires a single journal with a card")
    if args.include_closed and not (args.journal or args.calls):
        raise ValueError("--include-closed requires --calls or --journal")
    query = (args.query or "").casefold().strip()

    def matches(row, fields):
        return not query or any(query in str(row.get(k) or "").casefold() for k in fields.split())

    result = {"as_of": today.isoformat(), "catalog": info}
    if not args.calls:
        selected = []
        for slug in sorted(cards | venues.keys()):
            venue = venues.get(slug, {"id": slug})
            if (not args.journal or args.journal == slug) and matches(venue, BRIEF + " fit_zh"):
                record = pick(venue, BRIEF + " " + DETAIL if args.journal else BRIEF)
                record["card"] = f"journals/{slug}.yaml" if slug in cards else None
                if args.journal:
                    if slug in cards:
                        record["card_observations"] = card_details(slug, args.article_type)
                    crossref = venue.get("live_crossref")
                    if isinstance(crossref, dict):
                        record["crossref_observed_at"] = crossref.get("observed_at")
                    record["ai_disclosure"] = venue.get("ai_disclosure", {}).get("zh") if isinstance(
                        venue.get("ai_disclosure"), dict) else None
                selected.append(record)
        result.update(journal_count=len(selected), journals=selected[:args.limit])
    if args.calls or args.journal:
        current = []
        for row in calls:
            if args.journal and args.journal != row["journal_id"]:
                continue
            if not matches(row, "topic_en topic_zh journal_en journal_zh journal_id"):
                continue
            left = (iso(row["due"]) - today).days if row["due"] else None
            if left is not None and left < 0 and not args.include_closed:
                continue
            state = "undated" if left is None else "closed" if left < 0 else "due_today" if not left else "upcoming"
            current.append({**row, "days": left, "status": state})
        current.sort(key=lambda c: (c["due"] or "9999-12-31", c["url"]))
        result.update(call_count=len(current), calls=current[:args.limit])
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalog", type=Path, default=os.getenv("LJ_JOURNAL_CATALOG") or None)
    parser.add_argument("--journal", help="exact id for dated details and attached calls")
    parser.add_argument("--article-type", help="one exact type from the card, ignoring case (PyYAML)")
    parser.add_argument("--query", help="text filter (use --calls for topic search)")
    parser.add_argument("--calls", action="store_true", help="show calls only, including unlinked collections")
    parser.add_argument("--include-closed", action="store_true")
    parser.add_argument("--as-of", type=iso, default=date.today(), help="YYYY-MM-DD, default local date")
    parser.add_argument("--limit", type=int, default=20)
    args = parser.parse_args(argv)
    try:
        if not 1 <= args.limit <= 500:
            raise ValueError("limit must be between 1 and 500")
        if args.journal and args.query and not args.calls:
            raise ValueError("use --calls when filtering a journal by topic")
        result = lookup(args)
    except (ValueError, OSError) as exc:
        print(json.dumps({"error": str(exc) if isinstance(exc, ValueError) else type(exc).__name__}),
              file=sys.stderr)
        return 2
    try:
        encoded = json.dumps(result, ensure_ascii=True, allow_nan=False)
    except (TypeError, ValueError, OverflowError):
        print('{"error": "invalid venue value"}', file=sys.stderr)
        return 2
    print(encoded)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
