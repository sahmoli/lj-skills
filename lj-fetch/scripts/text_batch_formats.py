"""Text-only format and locality checks for reviewed batch manifests."""
from __future__ import annotations

import html
import re
import unicodedata
from urllib.parse import unquote
from xml.etree import ElementTree

from _lj.policy import check_agent_source
from corpus_schema import clean_doi
from oa_assets import xml_text


FORMATS = {"txt": ".txt", "md": ".md", "jats": ".xml", "vtt": ".vtt", "srt": ".srt"}
MAX_BYTES = 8 * 1024 * 1024
NUMBER = r"[-+−]?\d{1,3}(?:[.,]\d+)?"
DECIMAL = r"[-+−]?\d{1,3}\.\d{2,}"
CARDINAL = r"(?:(?:north|south|east|west|[NSEW])(?![a-z])|[北南][纬緯]|[东西東西][经經])"
DEGREE = r"(?:[°º˚∘◦度]|deg(?:rees?)?\.?(?![a-z]))"
MINUTE = r"""\d{1,2}(?:[.,]\d+)?\s*(?:['′’ʹ″分秒]|(?:min(?:utes?)?|sec(?:onds?)?)\.?(?![a-z]))"""
COORDINATES = re.compile(
    rf"""(?<![\w.]){DECIMAL}(?:\s*[,;/，；]\s*|\s+){DECIMAL}(?![\w.])"""
    rf"""|(?<![A-Za-z]){CARDINAL}\s*{DECIMAL}(?![\w.])|(?<![\w.]){DECIMAL}\s*{CARDINAL}"""
    rf"""|(?<![\d.]){NUMBER}\s*{DEGREE}\s*(?:{MINUTE}|{CARDINAL})"""
    rf"""|(?<![\d.]){DECIMAL}\s*{DEGREE}(?:\s*[,;/，；]\s*|\s+){DECIMAL}\s*{DEGREE}"""
    rf"""|(?<![A-Za-z]){CARDINAL}\s*{NUMBER}\s*{DEGREE}"""
    rf"""|\b(?:latitude|longitude|decimal(?:Latitude|Longitude)|lat|lon|lng)\s*["']?\s*[:=]\s*["']?\s*{NUMBER}(?![\d.])"""
    rf"""|\b\d{{1,2}}[C-X]\s+\d{{6}}\s*[Ee]?[ ,;]+\d{{6,7}}\s*[Nn]?\b"""
    rf"""|(?<![A-Za-z0-9])\d{{1,2}}[C-HJ-NP-X][\s_-]*[A-HJ-NP-Z]{{2}}[\s_-]*"""
    rf"""(?:\d{{3,5}}[\s_-]+\d{{3,5}}|\d{{6,10}})(?![A-Za-z0-9])""",
    re.I,
)
NATIVE_ANCHOR = re.compile(r"<!--\s*(?:pdf-p\d{4}|jats-[a-z0-9_.:-]+|para-\d+)\s*-->", re.I)
ABSTRACT = re.compile(r"^(?:abstract|summary|synopsis|摘要|内容提要|内容簡介|概要)(?:\s|[:：.]|$)", re.I)
GUIDE = re.compile(r"^(?:reading guide|episode guide|field guide to the text|导读|導讀)(?:\s|[:：.]|$)", re.I)
MAIN_SECTION = re.compile(
    r"^(?:introduction|methods|materials and methods|results|discussion|"
    r"引言|绪论|方法|材料与方法|结果|讨论)\s*[:：]?$", re.I
)
MARKDOWN_HEADING = re.compile(r"^\s*(#{1,6})\s+(.+?)\s*#*\s*$")
HTML_HEADING = re.compile(r"^\s*<h([1-6])(?:\s[^>]*)?>(.*?)</h\1>\s*$", re.I)
INLINE_TITLE_MARKUP = re.compile(r"</?(?:b|strong|em|i|span|p)\b[^>]*>|[`*_]", re.I)
EXECUTABLE_HTML = re.compile(r"<!DOCTYPE\s+html|<\s*(?:html|script|iframe|audio|video|source)\b", re.I)
INTERSTITIAL = re.compile(
    r"^(?:please (?:log|sign) in|access denied|just a moment|verify you are human|"
    r"enable javascript|subscribe to continue|captcha)(?:\s|[!.:…]|$)", re.I
)
VTT_TIME = r"(?:\d{2,}:)?[0-5]\d:[0-5]\d\.\d{3}"
SRT_TIME = r"\d{2,}:[0-5]\d:[0-5]\d,\d{3}"
TIME_LINE = re.compile(rf"(?m)^[ \t]*(?:{VTT_TIME}|{SRT_TIME})[ \t]+-->[ \t]+(?:{VTT_TIME}|{SRT_TIME})")
CAPTION_ENTITY = re.compile(r"&(?:amp|lt|gt|nbsp|lrm|rlm|#\d+|#x[0-9a-fA-F]+);")
VTT_TAG = re.compile(r"<v(?:\.[^ \t<>]+)*[ \t]+([^<>]+)>|</?(?:c|v|lang|b|i|u|ruby|rt)"
                     r"(?:\.[^ \t<>]+)*(?:[ \t]+[^<>]+)?>")
SRT_TAG = re.compile(r"</?(?:b|i|u)>|</?font(?:[ \t]+[^<>]+)?>", re.I)
CC_URL = re.compile(r"https?://creativecommons\.org/(licenses|publicdomain)/([\w-]+)/(\d+\.\d+)", re.I)
RIGHTS_RESTRICTION = re.compile(
    r"\ball rights reserved\b|\b(?:no|prohibits?) (?:re-?use|redistribution|reproduction)\b|"
    r"\b(?:re-?use|redistribution|reproduction) (?:is|are) (?:not permitted|prohibited)\b|"
    r"\bpermission (?:is )?required\b", re.I,
)


class Held(ValueError):
    """A stable, content-free reason code suitable for a local receipt."""


def has_coordinates(value: str) -> bool:
    # Preserve the distinction between the degree sign and the NFKC-folded º.
    value = html.unescape(unquote(value)).replace("º", "°")
    value = unicodedata.normalize("NFKC", value).replace("\u200b", "").replace("\ufeff", "")
    return bool(COORDINATES.search(value))


def plain(value: str) -> str:
    """Render literal source prose without active markup or media embeds."""
    value = html.escape(value, quote=False)
    return re.sub(r"([\\`*_[\]#!|~])", r"\\\1", value)


def fingerprint(text: str) -> str:
    return " ".join(unicodedata.normalize("NFC", text).split())


def matches_body_anchor(text: str, anchor: str) -> bool:
    literal = fingerprint(anchor)
    if not literal:
        return False
    target = re.escape(literal)
    if literal[0].isascii() and literal[0].isalnum():
        target = r"(?<![A-Za-z0-9])" + target
    if literal[-1].isascii() and literal[-1].isalnum():
        target += r"(?![A-Za-z0-9])"
    return bool(re.search(target, fingerprint(text)))


def decode_text(raw: bytes, source_format: str) -> str:
    encoding = "utf-16" if source_format == "srt" and raw.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig"
    try:
        text = raw.decode(encoding).replace("\r\n", "\n").replace("\r", "\n")
    except UnicodeError as exc:
        raise Held("unsupported-text-encoding") from exc
    if not text.strip() or re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", text):
        raise Held("empty-or-binary")
    screened = TIME_LINE.sub("", text) if source_format in {"srt", "vtt"} else text
    if has_coordinates(screened):
        raise Held("coordinate-review")
    return text


def heading_label(line: str) -> tuple[str, int]:
    if heading := MARKDOWN_HEADING.fullmatch(line):
        label, level = heading[2], len(heading[1])
    elif heading := HTML_HEADING.fullmatch(line):
        label, level = heading[2], int(heading[1])
    else:
        label, level = line.strip().lstrip("> ").strip(), 0
    return INLINE_TITLE_MARKUP.sub("", html.unescape(label)).strip(), level


def prose_role(text: str, role: str, body_anchor: str) -> tuple[str, str]:
    """Treat headings subordinate to an Abstract as part of that abstract."""
    lines = text.split("\n")
    headings = [heading_label(line) for line in lines]
    starts = []
    for i, (label, level) in enumerate(headings):
        if ABSTRACT.match(label):
            starts.append((i, level))
        elif role == "body" and i < 4 and GUIDE.match(label):
            return "guide", text
    if starts and role in {"body", "abstract"}:
        i, level = starts[0]
        peers = [(index, label) for index, (label, depth) in enumerate(headings)
                 if index > i and depth and (level == 0 or depth <= level)]
        if role == "body":
            for (start, heading), (end, _) in zip(peers, peers[1:] + [(len(lines), "")]):
                if MAIN_SECTION.fullmatch(heading):
                    block = "\n".join(lines[index] for index in range(start + 1, end) if not headings[index][1])
                    if matches_body_anchor(block, body_anchor):
                        return "body", text
        end = peers[0][0] if peers else len(lines)
        return "abstract", "\n".join(lines[:end])
    if role == "body" and not matches_body_anchor(text, body_anchor):
        raise Held("unconfirmed-text-body")
    return role, text


def prose(text: str, role: str, body_anchor: str) -> tuple[str, str, str]:
    if EXECUTABLE_HTML.search(text):
        raise Held("html-or-media-markup")
    check_agent_source(text)
    if text.lstrip().startswith("---\n"):
        _, metadata, text = re.split(r"(?m)^---[ \t]*$", text.lstrip(), maxsplit=2)
        declared = re.findall(r"""(?im)^(?:text_role|role|status)\s*:\s*["']?(abstract|guide|catalog)\b""", metadata)
        if "catalog" in declared:
            raise Held("source-catalog-only")
        if role == "body" and declared:
            role = declared[0]
    if has_coordinates(html.unescape(re.sub(r"<[^>\n]+>", "", text))):
        raise Held("coordinate-review")
    lines = [re.sub(r"^\s*(?:#+|>)\s*", "", line).strip() for line in text.splitlines()]
    lines = [line for line in lines if line and not NATIVE_ANCHOR.fullmatch(line)]
    if (not lines or any(INTERSTITIAL.match(line) for line in lines[:3])
            or re.match(r'\s*(?:\{\s*"[^"]+"\s*:|\[\s*\{)', text)):
        raise Held("missing-body-or-interstitial")
    role, text = prose_role(text, role, body_anchor)
    chunks = []
    last = 0
    for marker in NATIVE_ANCHOR.finditer(text):
        chunks.extend(block.strip() for block in re.split(r"\n[ \t]*\n", text[last:marker.start()]) if block.strip())
        chunks.append(marker[0])
        last = marker.end()
    chunks.extend(block.strip() for block in re.split(r"\n[ \t]*\n", text[last:]) if block.strip())
    parts = []
    body = []
    for chunk in chunks:
        if NATIVE_ANCHOR.fullmatch(chunk):
            parts.append(chunk)
        else:
            body.append(chunk)
            parts.append(f"<!-- text-para:{len(body):04d} -->\n{plain(chunk)}")
    if not body:
        raise Held("missing-body-or-interstitial")
    return role, "\n\n".join(parts), fingerprint(" ".join(body))


def milliseconds(stamp: str) -> int:
    time, fraction = re.split(r"[.,]", stamp)
    return sum(int(unit) * factor for unit, factor in zip(reversed(time.split(":")), (1000, 60000, 3600000))) + int(fraction)


def captions(text: str, fmt: str) -> tuple[str, str, str]:
    blocks = re.split(r"\n[ \t]*\n", text.strip("\n"))
    time = VTT_TIME if fmt == "vtt" else SRT_TIME
    timing = re.compile(rf"({time})[ \t]+-->[ \t]+({time})(?:[ \t]+[^\n]*)?" if fmt == "vtt"
                        else rf"({time})[ \t]+-->[ \t]+({time})")
    if fmt == "vtt":
        header = blocks.pop(0)
        if ("-->" in header or "X-TIMESTAMP-MAP" in header.upper() or
                not re.fullmatch(r"WEBVTT(?:[ \t][^\n]*)?(?:\n[\s\S]*)?", header)):
            raise Held("invalid-caption-header")
    cues, identity = [], []
    previous = -1
    for block in blocks:
        lines = block.splitlines()
        if not lines:
            continue
        offset = 0 if fmt == "vtt" and timing.fullmatch(lines[0]) else 1
        match = timing.fullmatch(lines[offset]) if len(lines) > offset + 1 else None
        if fmt == "vtt" and not match and re.match(r"(?:NOTE(?:[ \t\n]|$)|(?:STYLE|REGION)(?:\n|$))", block):
            if any("-->" in line for line in lines):
                raise Held("ambiguous-caption-control")
            continue
        if not match or (fmt == "srt" and not lines[0].strip().isdigit()) or (offset and "-->" in lines[0]):
            raise Held("invalid-caption-cue")
        start, end = map(milliseconds, match.groups())
        if start < previous or end <= start:
            raise Held("invalid-caption-time")
        previous = start
        body = "\n".join(lines[offset + 1:]).strip()
        if fmt == "vtt":
            readable = VTT_TAG.sub(lambda tag: f"{tag[1]}: " if tag[1] else "", body)
        else:
            readable = SRT_TAG.sub("", body)
        readable = CAPTION_ENTITY.sub(lambda entity: html.unescape(entity[0]), readable)
        if not readable.strip() or "-->" in body:
            raise Held("invalid-caption-payload")
        if has_coordinates(readable):
            raise Held("coordinate-review")
        cue_id = f"\nSource cue ID: {plain(lines[0])}" if offset else ""
        cues.append(f"<!-- text-cue:{len(cues) + 1:04d} -->\n"
                    f"`{match[1]} --> {match[2]}`{cue_id}\n\n{plain(readable)}")
        cue_key = fingerprint(lines[0]) if offset else ""
        identity.append(f"{start}-{end} {cue_key!r} {match[0]!r} {fingerprint(body)!r}")
    if not cues:
        raise Held("no-caption-cues")
    return "body", "\n\n".join(cues), "\n".join(identity)


JATS_COMPONENTS = {"abstract", "sub-article", "ref-list", "supplementary-material", "fig", "fig-group",
                   "table", "table-wrap", "table-wrap-group", "caption", "graphic", "media", "boxed-text",
                   "permissions", "def-list"}


def excluded_jats(element) -> bool:
    return (element.tag in JATS_COMPONENTS or element.find("./permissions") is not None or
            (element.tag == "sec" and (re.match(r"(?:abstract|summary|synopsis)\b",
                                               element.get("sec-type", ""), re.I)
                                       or ABSTRACT.match(xml_text(element.find("./title"))))))


def scoped_xml_text(element, *, include_root=False) -> str:
    parts = []
    stack = [element]
    while stack:
        item = stack.pop()
        if isinstance(item, str):
            parts.append(item)
        elif (include_root and item is element) or not excluded_jats(item):
            parts.append(item.text or "")
            for child in reversed(item):
                stack.extend((child.tail or "", child))
    return fingerprint("".join(parts))


def check_jats_rights(meta, license_name: str) -> None:
    if license_name == "documented-permission":
        # This admission represents a separately reviewed grant of local retention.
        return
    for permissions in meta.findall("./permissions"):
        for node in (permissions, *permissions):
            statement = xml_text(node)
            if RIGHTS_RESTRICTION.search(statement) or (license_name == "public-domain" and
                    re.search(r"\bnot in (?:the )?public domain\b", statement, re.I)):
                raise Held("jats-license-unresolved")
        for element in permissions.findall("./license"):
            if element.get("license-type", "").casefold() in {"closed", "restricted", "proprietary"}:
                raise Held("jats-license-unresolved")
            statement = xml_text(element)
            links = [statement] + [value for child in element.iter() for value in child.attrib.values()]
            known = {
                "CC0-1.0" if (family.lower(), code.lower()) == ("publicdomain", "zero")
                else f"CC-{code.upper()}-{version}"
                for value in links for family, code, version in CC_URL.findall(value)
            }
            if not known and re.fullmatch(r"(?:this (?:work|article) is in the )?public domain\.?", statement, re.I):
                known.add("public-domain")
            if not known:
                raise Held("jats-license-unresolved")
            if known != {license_name}:
                raise Held("jats-license-mismatch")


def jats(text: str, role: str, doi: str, license_name: str) -> tuple[str, str, str]:
    if re.search(r"<!ENTITY\s|<!DOCTYPE[^>]*\[", text, re.I):
        raise Held("xml-entities")
    try:
        root = ElementTree.fromstring(text)
    except ElementTree.ParseError as exc:
        raise Held("invalid-jats") from exc
    for element in root.iter():
        element.tag = element.tag.rsplit("}", 1)[-1]
    if root.tag != "article" or root.get("article-type", "").lower() in {
        "correction", "retraction", "addendum", "peer-review", "reply", "expression-of-concern"
    }:
        raise Held("unexpected-jats-article")
    meta = root.find("./front/article-meta")
    if meta is None:
        raise Held("missing-jats-metadata")
    dois = {clean_doi(xml_text(element)).lower()
            for element in meta.findall("./article-id") if element.get("pub-id-type") == "doi"}
    if not doi or dois != {doi}:
        raise Held("jats-doi-mismatch")
    check_jats_rights(meta, license_name)
    abstract = [value for el in meta.findall("./abstract") if el.find("./permissions") is None
                and (value := scoped_xml_text(el, include_root=True))]
    body = root.find("./body")
    units = []
    if body is not None:
        # Article-level rights govern the admitted main prose. Components such as
        # figures or tables can carry independent rights and stay outside intake.
        stack = [(body, "")]
        while stack:
            element, locator = stack.pop()
            if excluded_jats(element):
                continue
            locator = element.get("id", locator)
            if element.tag in {"p", "title"}:
                if value := scoped_xml_text(element):
                    units.append((element.tag, locator, value))
            else:
                stack.extend((child, locator) for child in reversed(element))
    paragraphs = [value for tag, _, value in units if tag == "p"]
    # An API may repeat the abstract in a body wrapper. Headings alone are
    # insufficient. Compare prose with the abstract after whitespace folding.
    def words(value):
        return " ".join(re.findall(r"\w+", value.casefold()))

    abstract_key = words(" ".join(abstract))
    body_key = words(" ".join(paragraphs))
    if not paragraphs or (abstract_key and (body_key in abstract_key or
            all(words(p) in abstract_key for p in paragraphs))):
        units = [("abstract", "", value) for value in abstract]
        role = "abstract" if role == "body" else role
    elif role == "abstract":
        units = [("abstract", "", value) for value in abstract]
    if not units:
        raise Held("no-jats-text-in-role")
    if has_coordinates(" ".join(value for _, _, value in units)):
        raise Held("coordinate-review")
    rendered = []
    for _, locator, value in units:
        upstream = f"\nSource XML id: `{plain(locator)}`\n" if locator else ""
        rendered.append(f"<!-- jats-sec:{len(rendered) + 1:04d} -->{upstream}\n{plain(value)}")
    return role, "\n\n".join(rendered), fingerprint(" ".join(value for _, _, value in units))


def parse_source(raw: bytes, row: dict) -> tuple[str, str, str]:
    fmt = row["format"]
    text = decode_text(raw, fmt)
    if fmt in {"srt", "vtt"}:
        return captions(text, fmt)
    if fmt == "jats":
        return jats(text, row["role"], row["doi"], row["license"])
    return prose(text, row["role"], row["body_anchor"])
