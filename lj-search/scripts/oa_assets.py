"""Public object listings and full-text XML rendering helpers."""
from collections import defaultdict
import re
import urllib.parse
import xml.etree.ElementTree as ET
import xml.parsers.expat as expat

PMC_S3 = "https://pmc-oa-opendata.s3.amazonaws.com/"
ARXIV_GCS = "https://storage.googleapis.com/arxiv-dataset"
SAFE_SUPPLEMENT_DATA_EXTS = frozenset({".xlsx", ".csv", ".tsv", ".tab", ".docx", ".zip", ".txt"})
_MAX_BUCKET_XML_ELEMENTS = 100_000
_MAX_BUCKET_XML_DEPTH = 32
_MAX_XML_SECTION_DEPTH = 48


def _safe_parse_bucket_xml(raw: bytes) -> ET.Element:
    elems = 0
    depth = 0

    def _reject(*_a):
        raise ET.ParseError("disallowed DTD/ENTITY")

    def _start(_name, _attrs):
        nonlocal elems, depth
        elems += 1
        depth += 1
        if elems > _MAX_BUCKET_XML_ELEMENTS or depth > _MAX_BUCKET_XML_DEPTH:
            raise ET.ParseError("bucket XML complexity limit exceeded")

    def _end(_name):
        nonlocal depth
        depth = max(0, depth - 1)

    p = expat.ParserCreate()
    p.StartDoctypeDeclHandler = _reject
    p.EntityDeclHandler = _reject
    p.UnparsedEntityDeclHandler = _reject
    p.StartElementHandler = _start
    p.EndElementHandler = _end
    try:
        p.Parse(raw, True)
    except expat.ExpatError as exc:
        raise ET.ParseError(str(exc)) from exc
    return ET.fromstring(raw)


def bucket_keys(base, prefix, read):
    params = {"prefix": prefix}
    if base == PMC_S3:
        params["list-type"] = "2"
    keys = []
    for _ in range(5):
        try:
            root = _safe_parse_bucket_xml(read(base + "?" + urllib.parse.urlencode(params), limit=2*1024*1024))
        except ET.ParseError:
            break
        page = [e.text for e in root.findall(".//{*}Contents/{*}Key") if e.text and e.text.startswith(prefix)]
        keys.extend(page)
        if root.findtext("{*}IsTruncated") != "true":
            break
        token = root.findtext("{*}NextContinuationToken")
        if token:
            params["continuation-token"] = token
        elif page:
            params["marker"] = page[-1]
        else:
            break
    return keys


def arxiv_pdf(arxiv_id, read):
    match = re.fullmatch(r"(?:(?P<archive>[a-zA-Z][a-zA-Z0-9.-]*)/)?(?P<id>\d{4}(?:\.\d{4,5}|\d{3}))(?:v(?P<version>\d+))?", arxiv_id or "")
    if not match or bool(match["archive"]) == ("." in match["id"]):
        return None
    aid, archive = match["id"], match["archive"] or "arxiv"
    prefix = f"arxiv/{archive}/pdf/{aid[:4]}/{aid}"
    options = []
    for key in bucket_keys(ARXIV_GCS, prefix, read):
        version = re.fullmatch(re.escape(prefix) + r"(?:v(\d+))?\.pdf", key)
        if version:
            n = int(version[1] or 0)
            if not match["version"] or n == int(match["version"]):
                options.append((n, key))
    return ARXIV_GCS + "/" + urllib.parse.quote(max(options)[1]) if options else None


def pmc_assets(pmcid, read):
    pmcid = str(pmcid or "").upper()
    if not re.fullmatch(r"PMC\d+", pmcid):
        return {}
    versions = defaultdict(list)
    for key in bucket_keys(PMC_S3, pmcid + ".", read):
        match = re.match(re.escape(pmcid) + r"\.(\d+)/", key)
        if match:
            versions[int(match[1])].append(key)
    if not versions:
        return {}
    version = max(versions)
    stem = f"{pmcid}.{version}"
    pdf, xml = f"{stem}/{stem}.pdf", f"{stem}/{stem}.xml"
    keys = versions[version]
    urls = {k: PMC_S3 + urllib.parse.quote(k) for k in keys}
    supp_pdfs = [urls[k] for k in sorted(keys) if k != pdf and k.lower().endswith(".pdf")]
    supp_data = [
        urls[k]
        for k in sorted(keys)
        if k not in (pdf, xml)
        and any(k.lower().endswith(ext) for ext in SAFE_SUPPLEMENT_DATA_EXTS)
    ]
    return {
        "pdf": urls.get(pdf),
        "xml": urls.get(xml),
        "supplementary_pdfs": supp_pdfs,
        "supplementary_data": supp_data,
    }


def xml_text(el):
    return re.sub(r"\s+", " ", "".join(el.itertext())).strip() if el is not None else ""


def markdown_table(table):
    """Render JATS and Elsevier/CALS cells with a stable rectangular grid."""
    head, body = [], []
    pending = {}
    columns = {c.get("colname"): i for i, c in enumerate(table.findall(".//colspec"))}
    parents = {child: node for node in table.iter() for child in node}
    for row in (e for e in table.iter() if e.tag in {"tr", "row"}):
        owner = parents.get(row)
        while owner is not None and owner.tag not in {"table", "thead"}:
            owner = parents.get(owner)
        cells = [c for c in row if c.tag in {"th", "td", "entry"}]
        if not cells:
            continue
        occupied = {i: "" for i in pending}
        pending = {i: n-1 for i, n in pending.items() if n > 1}
        col = 0
        for cell in cells:
            col = max(col, columns.get(cell.get("namest") or cell.get("colname"), col))
            while col in occupied:
                col += 1
            try:
                span = int(cell.get("colspan") or columns.get(cell.get("nameend"), col) - col + 1)
                down = int(cell.get("rowspan") or int(cell.get("morerows", 0)) + 1) - 1
            except ValueError:
                span, down = 1, 0
            text = xml_text(cell).replace("|", "\\|")
            for i in range(col, col + max(1, min(100, span))):
                occupied[i] = text if i == col else ""
                if down > 0:
                    pending[i] = down
            col += max(1, min(100, span))
        values = [occupied.get(i, "") for i in range(max(occupied, default=-1)+1)]
        (head if (owner is not None and owner.tag == "thead") or all(c.tag == "th" for c in cells) else body).append(values)
    width = min(100, max((len(row) for row in head + body), default=0))
    if not width or width * (len(head) + len(body)) > 50_000:
        return ""

    def line(cells):
        clipped = cells[:width]
        return "| " + " | ".join(clipped + [""]*(width-len(clipped))) + " |"

    header = ["<br>".join(row[i] for row in head if i < len(row) and row[i]) for i in range(width)]
    return "\n".join([line(header), line(["---"]*width), *(line(row) for row in body)])


def xml_sections(root):
    for el in root.iter():
        el.tag = el.tag.rsplit("}", 1)[-1]
    target = root if root.tag in {"article", "full-text-retrieval-response"} else root.find(".//article")
    if target is None:
        return []
    sections = []
    abstract = xml_text(target.find(".//abstract"))
    if abstract:
        sections.append(("sec:abstract", "Abstract", abstract))
    body = target.find(".//body")
    if body is None:
        body = target.find(".//sections")
    if body is None:
        return []

    def render(nodes, parts, depth=0):
        if depth > _MAX_XML_SECTION_DEPTH:
            return
        for child in nodes:
            tag = child.tag
            if tag in {"sec", "section"}:
                heading = (xml_text(child.find("title")) or xml_text(child.find("section-title"))) or f"Section {len(sections)+1}"
                nested = []
                start = len(sections)
                sections.append(None)
                render(child, nested, depth + 1)
                label = re.sub(r"[^a-z0-9_-]+", "-", heading.lower()).strip("-")[:32] or "section"
                sections[start] = (f"sec:{start+1}-{label}", heading, "\n\n".join(nested))
            elif tag in {"p", "para", "simple-para"}:
                if xml_text(child):
                    parts.append(xml_text(child))
                render((e for e in child if e.tag in {"table-wrap", "table", "fig"}), parts, depth + 1)
            elif tag in {"table", "table-wrap"}:
                caption = xml_text(child.find("caption"))
                if caption:
                    parts.append("**Table** " + caption)
                table = child if tag == "table" else child.find("table")
                if table is not None and (grid := markdown_table(table)):
                    parts.append(grid)
                if foot := xml_text(child.find("table-wrap-foot")):
                    parts.append(foot)
            elif tag == "fig":
                if caption := xml_text(child.find("caption")):
                    parts.append("**Figure** " + caption)
            elif tag not in {"title", "section-title", "label"}:
                if len(child):
                    render(child, parts, depth + 1)
                elif xml_text(child):
                    parts.append(xml_text(child))

    intro = []
    render(body, intro)
    if intro:
        sections.insert(1 if abstract else 0, ("sec:body", "Full text", "\n\n".join(intro)))
    if not any(a != "sec:abstract" and text for a, _, text in sections):
        return []
    return [(a, h, t) for a, h, t in sections if t]


def _tei_local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def extract_tei_header(raw_xml: bytes) -> dict[str, str]:
    """Parse ONLY `<teiHeader>` from a Grobid TEI XML document using bounded Expat guards.

    Never scans `<listBibl>` / references so bibliography DOIs cannot spoof article identity.
    """
    root = _safe_parse_bucket_xml(raw_xml)
    if _tei_local(root.tag) != "TEI":
        raise ET.ParseError(f"Expected <TEI> root, got <{_tei_local(root.tag)}>")
    header = None
    for child in list(root):
        if _tei_local(child.tag) == "teiHeader":
            header = child
            break
    if header is None:
        raise ET.ParseError("Missing <teiHeader>")

    # Restrict strictly to <fileDesc>/<titleStmt> and <fileDesc>/<sourceDesc>/<biblStruct>/<analytic>
    # NEVER descend into <monogr>, <publicationStmt>, <notesStmt>, <back>, or <listBibl>
    title = ""
    doi = ""
    first_surname = ""

    file_desc = next((ch for ch in list(header) if _tei_local(ch.tag) == "fileDesc"), None)
    if file_desc is None:
        return {"title": "", "doi": "", "first_surname": ""}

    # 1. Title from <titleStmt>/<title>
    title_stmt = next((ch for ch in list(file_desc) if _tei_local(ch.tag) == "titleStmt"), None)
    if title_stmt is not None:
        for ch in list(title_stmt):
            if _tei_local(ch.tag) == "title" and not title:
                ttype = (ch.attrib.get("type") or "").lower()
                if ttype == "main" or not ttype:
                    cand = xml_text(ch)
                    if cand:
                        title = cand

    # 2. Analytic article metadata ONLY (<sourceDesc>/<biblStruct>/<analytic>)
    src_desc = next((ch for ch in list(file_desc) if _tei_local(ch.tag) == "sourceDesc"), None)
    bibl = next((ch for ch in list(src_desc) if _tei_local(ch.tag) == "biblStruct"), None) if src_desc is not None else None
    analytic = next((ch for ch in list(bibl) if _tei_local(ch.tag) == "analytic"), None) if bibl is not None else None
    if analytic is not None:
        for ch in list(analytic):
            t = _tei_local(ch.tag)
            if t == "title" and not title:
                cand = xml_text(ch)
                if cand:
                    title = cand
            elif t == "idno" and not doi:
                if (ch.attrib.get("type") or "").upper() == "DOI":
                    cand = xml_text(ch).strip()
                    if cand:
                        doi = cand
            elif t == "author" and not first_surname:
                for sub in ch.iter():
                    if _tei_local(sub.tag) == "surname":
                        cand = xml_text(sub).strip()
                        if cand:
                            first_surname = cand
                            break
    return {"title": title, "doi": doi, "first_surname": first_surname}


def _norm_tokens(text: str) -> set[str]:
    stop = {"the", "and", "for", "with", "from", "that", "this", "into", "over", "under", "using", "study", "analysis"}
    return {tok for tok in re.findall(r"[a-z0-9]{3,}", (text or "").lower()) if tok not in stop}


def validate_tei_identity(
    header: dict[str, str],
    *,
    expected_doi: str = "",
    expected_title: str = "",
    expected_authors_year: str = "",
) -> tuple[bool, str]:
    """Strict header-only identity check for Grobid TEI XML; refuses to pass on any mismatch or doubt."""
    exp_doi = re.sub(r"^https?://(?:dx\.)?doi\.org/", "", (expected_doi or "").strip(), flags=re.I).lower()
    hdr_doi = re.sub(r"^https?://(?:dx\.)?doi\.org/", "", (header.get("doi") or "").strip(), flags=re.I).lower()
    if exp_doi and hdr_doi:
        if exp_doi != hdr_doi:
            return False, f"tei_header_doi_mismatch:{hdr_doi}!={exp_doi}"
        # Even when DOI matches, reject if both titles exist and share zero meaningful tokens
        if expected_title and header.get("title"):
            et, ht = _norm_tokens(expected_title), _norm_tokens(header["title"])
            if et and ht and (len(et & ht) / max(1, min(len(et), len(ht)))) < 0.35:
                return False, "tei_header_title_conflict_despite_doi"
        return True, "tei_header_doi_verified"

    # No header DOI (common in Grobid): REQUIRE both title overlap >= 0.65 AND matching first author surname!
    if not expected_title or not header.get("title"):
        return False, "tei_missing_title_for_identity"
    et, ht = _norm_tokens(expected_title), _norm_tokens(header["title"])
    if not et or not ht:
        return False, "tei_empty_title_tokens"
    overlap = len(et & ht) / max(1, min(len(et), len(ht)))
    if overlap < 0.65:
        return False, f"tei_title_overlap_too_low:{overlap:.2f}"
    exp_surname = ""
    if expected_authors_year:
        m = re.match(r"\s*([A-Za-z][A-Za-z'\-]{1,})", expected_authors_year)
        if m:
            exp_surname = m.group(1).lower()
    hdr_surname = (header.get("first_surname") or "").strip().lower()
    if not exp_surname or not hdr_surname or exp_surname != hdr_surname:
        return False, f"tei_first_author_mismatch:{hdr_surname or 'missing'}!={exp_surname or 'missing'}"
    return True, "tei_title_and_author_verified"


def tei_sections(raw_xml: bytes) -> list[tuple[str, str, str]]:
    """Extract clean section-anchored prose + heuristic tables from Grobid TEI XML (`tei-sec:` anchors)."""
    root = _safe_parse_bucket_xml(raw_xml)
    for el in root.iter():
        el.tag = _tei_local(el.tag)
    if root.tag != "TEI":
        return []
    sections: list[tuple[str, str, str]] = []
    abstract = xml_text(root.find(".//teiHeader/profileDesc/abstract"))
    if abstract:
        sections.append(("tei-sec:abstract", "Abstract", abstract))
    body = root.find(".//text/body")
    if body is None:
        return sections

    def _tei_table_md(table_el: ET.Element) -> str:
        rows_out = []
        for r_el in table_el.findall(".//row"):
            cells = [xml_text(c).replace("|", "\\|") for c in r_el.findall("cell")]
            if cells:
                rows_out.append(cells)
        if not rows_out:
            return ""
        width = min(100, max(len(r) for r in rows_out))
        if width <= 0 or width * len(rows_out) > 50_000:
            return ""
        def _fmt(r):
            c = r[:width]
            return "| " + " | ".join(c + [""] * (width - len(c))) + " |"
        return "\n".join([_fmt(rows_out[0]), _fmt(["---"] * width), *(_fmt(r) for r in rows_out[1:])])

    div_idx = 0

    def _walk_body(node: ET.Element, parts: list[str], depth: int = 0) -> None:
        nonlocal div_idx
        if depth > _MAX_XML_SECTION_DEPTH:
            return
        for child in list(node):
            tag = child.tag
            if tag == "div":
                div_idx += 1
                heading = xml_text(child.find("head")) or f"Section {div_idx}"
                nested: list[str] = []
                slot = len(sections)
                sections.append(("", "", ""))
                _walk_body(child, nested, depth + 1)
                slug_h = re.sub(r"[^a-z0-9_-]+", "-", heading.lower()).strip("-")[:32] or "section"
                sections[slot] = (f"tei-sec:{div_idx}-{slug_h}", heading, "\n\n".join(nested))
            elif tag == "p":
                txt = xml_text(child)
                if txt:
                    parts.append(txt)
            elif tag == "figure" and (child.attrib.get("type") or "").lower() == "table":
                cap = xml_text(child.find("head")) or xml_text(child.find("figDesc"))
                if cap:
                    parts.append("**[Heuristic Grobid Table — verify cells against PDF]** " + cap)
                tbl = child.find("table")
                if tbl is not None:
                    grid = _tei_table_md(tbl)
                    if grid:
                        parts.append(grid)

    intro: list[str] = []
    _walk_body(body, intro)
    if intro:
        sections.insert(1 if abstract else 0, ("tei-sec:body", "Body", "\n\n".join(intro)))
    return [(a, h, t) for a, h, t in sections if a and t]
