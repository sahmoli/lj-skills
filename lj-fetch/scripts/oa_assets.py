"""Public object listings and full-text XML rendering helpers."""
from collections import defaultdict
import re
import urllib.parse
import xml.etree.ElementTree as ET

PMC_S3 = "https://pmc-oa-opendata.s3.amazonaws.com/"
ARXIV_GCS = "https://storage.googleapis.com/arxiv-dataset"


def bucket_keys(base, prefix, read):
    params = {"prefix": prefix}
    if base == PMC_S3:
        params["list-type"] = "2"
    keys = []
    for _ in range(5):
        try:
            root = ET.fromstring(read(base + "?" + urllib.parse.urlencode(params), limit=2*1024*1024))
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
    return {"pdf": urls.get(pdf), "xml": urls.get(xml),
            "supplementary_pdfs": [urls[k] for k in sorted(keys) if k != pdf and k.lower().endswith(".pdf")]}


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
    width = max((len(row) for row in head + body), default=0)
    if not width:
        return ""

    def line(cells):
        return "| " + " | ".join(cells + [""]*(width-len(cells))) + " |"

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

    def render(nodes, parts):
        for child in nodes:
            tag = child.tag
            if tag in {"sec", "section"}:
                heading = (xml_text(child.find("title")) or xml_text(child.find("section-title"))) or f"Section {len(sections)+1}"
                nested = []
                start = len(sections)
                sections.append(None)
                render(child, nested)
                label = re.sub(r"[^a-z0-9_-]+", "-", heading.lower()).strip("-")[:32] or "section"
                sections[start] = (f"sec:{start+1}-{label}", heading, "\n\n".join(nested))
            elif tag in {"p", "para", "simple-para"}:
                if xml_text(child):
                    parts.append(xml_text(child))
                render((e for e in child if e.tag in {"table-wrap", "table", "fig"}), parts)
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
                    render(child, parts)
                elif xml_text(child):
                    parts.append(xml_text(child))

    intro = []
    render(body, intro)
    if intro:
        sections.insert(1 if abstract else 0, ("sec:body", "Full text", "\n\n".join(intro)))
    if not any(a != "sec:abstract" and text for a, _, text in sections):
        return []
    return [(a, h, t) for a, h, t in sections if t]
