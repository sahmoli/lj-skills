# Batch intake of public source text

Use this entry after discovery and item-level review. Give each source lane its own
UTF-8 JSONL manifest and SQLite receipt file. Run `collect` for each lane and
`merge` once for the selected receipts. A snapshot includes every candidate
disposition. Index its `corpus/` when the task needs source bodies and official
transcripts. `reference/` contains separately searchable guides and abstracts.

## Candidate review

- Verify the exact identity, publication, document role and rights at the
  source. Record the credited author or institution, the item-level rights
  link and which text it covers. A listing, preview, paywall, unverified
  role, unavailable source, or uncertain text permission stays in the catalog
  or the exception ledger. Count works, caption tracks and candidates separately
  from independent observations.
- Record one of `catalog`, `guide`, `abstract`, or `body`. For a publisher
  synopsis or abstract use `abstract`, including when it is the only available
  text. For a reading guide use `guide`, even if it discusses a source in detail.
  For an official timed track, verify the landing page declares a caption or
  subtitle resource and record that exact asset. An official untimed transcript
  can enter as a reviewed `txt` or `md` body with an explicit transcript basis.
  Caption times refer to the publisher’s text track and media review stays false.
- Preserve third-party exclusions. In particular, NC, ND and SA conditions stay
  in the receipt, and `documented-permission` needs item-specific evidence and
  the exact scope for local text retention. All emitted documents are for local
  retrieval. Publishing or releasing an edited or redacted derivative needs
  its own review and authorization.
- Screen precise decimal, degree/minute/second, cardinal, UTM and MGRS
  locations before collecting. A machine match holds the whole record and
  omits the candidate's metadata and body from the receipt. Review names,
  map links, alternate coordinate formats and inferable sites manually. For a
  genuinely eligible sanitized edition, review the changed text and rights,
  cite its derivation and use a fresh manifest. Keep held originals isolated.

## Manifest and commands

Every row needs `id` (unique within its lane), `title`, HTTPS
`source_url`, `privacy` (`published` or authorized `public-candidate`) and
`role`. For text retention, add `language`, `credit`, `role_basis`,
`license`, `rights_url`, `rights_basis` and `format`. License labels are
`public-domain`, `documented-permission`, `CC0-1.0`, or a supported CC 4.0
license such as `CC-BY-4.0`, `CC-BY-NC-4.0` or `CC-BY-ND-4.0`. Other labels
stay in the catalog. `role_basis` records the source-specific reason for the
classification. `rights_basis` records the permission and exclusions.

| Format | Additional fields and representation |
|---|---|
| `txt`, `md` | For a `body`, supply `body_anchor`, a literal phrase from verified main text. Known abstract/guide headings and metadata can downgrade a body declaration. A body anchor corroborates a human role and completeness check. Paragraph anchors are generated, and recognized native PDF/JATS/paragraph markers are retained. |
| `jats` | Supply the DOI. The article must identify itself with that DOI. Main-body paragraphs are required for `body`; an abstract-only response stays an abstract. Unresolved or conflicting explicit license terms hold the record. A separate `documented-permission` basis must cover retention despite underlying restrictions. The output covers main prose. Consult the XML for separately scoped captions, figures and tables, and for formatting, structure and cross-links. |
| `vtt`, `srt` | Supply the official `asset_url` even for local text. Cue start/end values, supplied cue IDs and WebVTT voice labels are retained. MD cue anchors give one point of return per cue. Use complete single-clock UTF-8 tracks or UTF-16 BOM SRT. |

For local input, give a relative `filename` beneath the manifest directory and
the lowercase SHA-256 of the supplied file in `sha256`. Use the existing
[web](../scripts/fetch_web.py) or [PDF](fetch-protocol.md) workflow to extract
reviewed HTML or PDF text before batching, and carry forward the source
locators. This batch reads the supplied text formats only.

For explicitly authorized online input, omit `filename` and its hash. Use
`--online --privacy published` or `--online --privacy public-candidate` and
specify an HTTPS `asset_url` for the exact text artifact. Direct requests accept
query-free format-specific URLs or the Europe PMC `fullTextXML` path, bounded
to 8 MiB per item, with a matching text MIME type. Redirect targets are checked
before the request. Authentication, generic HTML extraction, media discovery,
audio/video, media-player URLs, and automatic transcription are outside this
entry. Only the asset URL is sent.

One JSONL row for a catalog candidate:

```json
{"id":"guide-listing","title":"Site index","source_url":"https://example.org/list","privacy":"published","role":"catalog"}
```

```sh
python -B lj-search/scripts/fetch_text_batch.py collect --manifest run/north.jsonl --lane run/north.sqlite
python -B lj-search/scripts/fetch_text_batch.py collect --manifest run/south.jsonl --lane run/south.sqlite
python -B lj-search/scripts/fetch_text_batch.py merge --lane run/north.sqlite --lane run/south.sqlite --out run/merged
python -B lj-search/scripts/fetch_text_batch.py verify --out run/merged
python -B lj-search/scripts/fetch_text_batch.py verify --out run/merged --query "seasonal migration" --expect-id example-doc
```

Rerun a lane with the same manifest after interruption. Finished items are
reused, deferred remote items become eligible when that invocation explicitly
goes online, and `--retry-failed` retries transient failures. Authorization or
manifest changes belong to a new lane. If multiple workers run concurrently,
give each one a distinct lane path. Merge a sealed lane set into its own output
directory. A repeated merge reuses the identical snapshot. Changed lane results
need a fresh output directory. The merger distinguishes coincident manifest IDs
across lanes using a stable suffix where needed. A different or edited destination yields a CAS
409 (exit 49). Catalog, held, failed, deferred, duplicate and conflict rows are
visible in `batch.json`; successful CLI execution can include these outcomes.

Within a role and language, the merger checks DOI, exact source URL or official
track URL, and a whitespace-normalized text fingerprint. Different text, DOIs
or licenses within a matched group produce a conflict for review. Captions
include timing in the fingerprint. Exact copies share one document and retain
their separate receipt entries. For cross-run deduplication, supply the prior
eligible lane receipts alongside the new ones. Related studies, editions,
partial or translated documents, and independent events call for human review.

The UTF-8 Markdown contains source and asset URLs, credit, rights and role
bases, the input and normalized text hashes, retrieval time and an anchor in
each paragraph or cue. Use `verify` to recompute each document digest and
check for unexpected files. For an exact source replay use `--query`, `--expect-id`
and, when useful, a literal `--expect-anchor '<!-- text-cue:0001 -->'`. Add
`--reference` only for a guide or abstract probe. A missed expected hit fails
the check. For an approved QMD target, index the selected sealed directory,
replay a lexical hit and compare an exact URI readback to the Markdown and its
source locator. The batch entry uses the isolated local search path and never
updates a shared index.

## Public caption example

The [USGS landing page](https://www.usgs.gov/media/videos/polar-bears-film-their-own-sea-ice-world)
identifies this item as public domain and declares an English VTT track. Use the
landing page for `source_url` and `rights_url`, and the [caption file](https://d9-wret.s3.us-west-2.amazonaws.com/assets/palladium/production/s3fs-public/4o4ushDqiQIvUs_y4u7V27myRBCnVA5Z.vtt)
for `asset_url`. Set `role` to `body`, `format` to `vtt`, `language` to
`en`, `credit` to `USGS Office of Communications`, and `license` to
`public-domain`. Cite the public-domain notice and official English track in
`rights_basis` and `role_basis`. With id `usgs-polar-bear-sea-ice`, verify
`polar bear energy expenditure` at `<!-- text-cue:0003 -->`. The tested
edition has 26 cues. The third cue spans 00:00:20.270 to 00:00:26.660.

## Source standards

- [Scrapy persistent runs and isolated job directories](https://docs.scrapy.org/en/latest/topics/jobs.html)
- [Trafilatura's separation of URL discovery and article extraction](https://github.com/adbar/trafilatura/blob/master/docs/usage-python.rst)
- [PMC Open Access Subset and article rights](https://pmc.ncbi.nlm.nih.gov/tools/openftlist/)
- [JATS article metadata and body](https://jats.nlm.nih.gov/articleauthoring/tag-library/1.3/chapter/set-intro.html)
- [WebVTT](https://www.w3.org/TR/webvtt/) and [SubRip](https://www.loc.gov/preservation/digital/formats/fdd/fdd000569.shtml)
- [GBIF sensitive occurrence data guidance](https://docs.gbif.org/sensitive-species-best-practices/en/)
