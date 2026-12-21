#!/usr/bin/env python3
"""Official DeepSeek Unified Application API client (`lj-skills`, Python stdlib only).

Supports three DeepSeek endpoints backed by `DEEPSEEK_API_KEY` (`https://api.deepseek.com`):
  1. Raw Search API (`POST /v1/tools/search`): deterministic JSON search backed by DeepSeek's
     self-developed search engine (1-128 Unicode char query, 1-50 results flat pricing, 100 QPS).
  2. Raw Fetch API (`POST /v1/tools/fetch`): single public URL -> clean Markdown text (25 QPS).
     Strictly for public web essays/interviews or institutional repository HTML landing pages
     (to extract legal `.pdf` links) — NEVER as a PDF binary replacement or paywall bypass.
  3. Server-Side Web Tools (`POST /chat/completions`): native thinking-mode
     `deepseek_web_search` (search / open_page / find_in_page) and `deepseek_read_url`.

Security & Privacy Invariants:
  - Reads `DEEPSEEK_API_KEY` strictly from environment (never hardcoded, never logged).
  - Refuses known piracy / unauthorized-mirror domains on Fetch and filters them from Search.
  - Enforces DeepSeek's hard 128 Unicode-character cap on `query` / `ori_question` before send.
  - Retries ONLY read-only transient errors (408, 429, 500, 502, 503, 504, socket timeouts);
    never retries 400/401/402/403/404.
"""
from __future__ import annotations

import json
import os
import re
import socket
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

DEEPSEEK_API_BASE = os.environ.get("DEEPSEEK_API_BASE", "https://api.deepseek.com").rstrip("/")
DEEPSEEK_DEFAULT_MODEL = os.environ.get("LJ_DEEPSEEK_MODEL", "")
MAX_QUERY_CHARS = 128
MAX_URL_CHARS = 8192

RETRYABLE_HTTP_CODES = {408, 429, 500, 502, 503, 504}

FORBIDDEN_DOMAINS = (
    "sci-hub",
    "libgen",
    "annas-archive",
    "z-lib",
    "zlibrary",
    "scribd.com",
    "researchgate.net",
)

# Hosts that are typically legal institutional repositories / faculty / NGO / gov pages
# where fetching HTML Markdown can expose a direct legal `.pdf` or `/bitstreams/` link.
REPO_LANDING_HOST_HINTS = (
    ".edu",
    ".ac.",
    ".gov",
    ".org",
    "ora.ox.ac.uk",
    "irgrid.ac.cn",
    "hal.",
    "dspace",
    "eprints",
    "pure.",
    "scholarworks",
    "dash.harvard.edu",
    "escholarship.org",
    "zenodo.org",
    "osf.io",
    "repository",
    "handle",
    "archive.org",
    "biorxiv.org",
    "medrxiv.org",
    "arxiv.org",
    "ncbi.nlm.nih.gov",
    "europepmc.org",
)

# Publisher domains whose HTML pages are almost always paywalled or WAF-gated
PAYWALL_OR_WAF_HOST_HINTS = (
    "sciencedirect.com",
    "onlinelibrary.wiley.com",
    "tandfonline.com",
    "springer.com",
    "link.springer.com",
    "nature.com",
    "science.org",
    "jstor.org",
    "journals.sagepub.com",
    "academic.oup.com",
    "cambridge.org",
    "cell.com",
    "elsevier.com",
    "ieeexplore.ieee.org",
    "dl.acm.org",
    "cnki.net",
    "wanfangdata.com.cn",
)

_STOPWORDS_EN = {
    "a", "an", "the", "of", "in", "on", "for", "to", "with", "and", "or",
    "from", "by", "at", "as", "into", "between", "through", "across", "during",
    "under", "over", "about", "its", "their", "our", "using", "based", "toward", "towards",
}


def get_deepseek_api_key(explicit_key: str | None = None) -> str:
    """Return official DeepSeek API key from explicit arg or `DEEPSEEK_API_KEY` env var."""
    if explicit_key is not None:
        return explicit_key.strip()
    return (os.environ.get("DEEPSEEK_API_KEY") or "").strip()


def has_deepseek_api_key(explicit_key: str | None = None) -> bool:
    return bool(get_deepseek_api_key(explicit_key))


def is_forbidden_url(url: str) -> bool:
    if not url:
        return True
    try:
        parsed = urllib.parse.urlparse(url)
    except Exception:
        return True
    if parsed.scheme.lower() not in ("http", "https") or not parsed.hostname:
        return True
    host = parsed.hostname.lower()
    from url_policy import scholar_host
    return scholar_host(host) or any(bad in host for bad in FORBIDDEN_DOMAINS)


def is_candidate_repo_landing(url: str) -> bool:
    """True when URL looks like an open institutional repo / NGO / gov HTML landing page."""
    if is_forbidden_url(url):
        return False
    low = url.lower()
    if low.endswith(".pdf") or ".pdf?" in low or "/bitstreams/" in low:
        return False
    host = (urllib.parse.urlparse(url).hostname or "").lower()
    if any(p in host for p in PAYWALL_OR_WAF_HOST_HINTS):
        return False
    return any(h in host or h in low for h in REPO_LANDING_HOST_HINTS)


def compress_search_query(query: str, *, max_chars: int = MAX_QUERY_CHARS) -> str:
    """Normalize and safely compress a DeepSeek Search query to `1..max_chars` Unicode chars.

    - Strips unsupported `filetype:pdf` operator (replacing with plain `pdf` if absent).
    - Preserves official operators (`site:`, `-site:`, `lang:`, `after:`, `before:`).
    - Never leaves dangling unmatched quotes when truncating.
    """
    q = re.sub(r"[\r\n\t\x00-\x1f]+", " ", (query or "")).strip()
    if not q:
        return ""
    # Replace undocumented `filetype:pdf` with plain `pdf`
    if re.search(r"\bfiletype\s*:\s*pdf\b", q, re.I):
        q = re.sub(r"\bfiletype\s*:\s*pdf\b", "pdf", q, flags=re.I)
    q = re.sub(r"\s+", " ", q).strip()
    if len(q) <= max_chars:
        return q

    # Preserve trailing structured operators (site:, -site:, lang:, after:, before:)
    op_re = re.compile(r"(?:^|\s)((?:-?site|lang|after|before):[^\s]+)", re.I)
    ops = [m.group(1) for m in op_re.finditer(q)]
    core = op_re.sub(" ", q)
    core = re.sub(r"\s+", " ", core).strip()

    # Keep only operators that fit comfortably while leaving >= 28 chars for core terms
    kept_ops: list[str] = []
    ops_len = 0
    for op in ops:
        add_len = len(op) + 1
        if max_chars - (ops_len + add_len) >= 28:
            kept_ops.append(op)
            ops_len += add_len

    budget = max_chars - ops_len
    if len(core) > budget:
        # Remove enclosing quotes if they cause awkward mid-phrase truncation
        unquoted = core.replace('"', "").strip()
        if len(unquoted) <= budget:
            core = unquoted
        else:
            cut = unquoted[:budget]
            if " " in cut and not re.search(r"[\u4e00-\u9fff]{6,}", cut):
                cut = cut.rsplit(" ", 1)[0]
            core = cut.strip()

    out = f"{core} {' '.join(kept_ops)}".strip() if kept_ops else core
    out = re.sub(r"\s+", " ", out).strip()
    if len(out) > max_chars:
        out = out[:max_chars].strip()
    # Balance unmatched double quotes if any remain
    if out.count('"') % 2 == 1:
        out = out.replace('"', "").strip()
    return out[:max_chars].strip()


def _extract_surname(authors_year: str) -> str:
    txt = re.sub(r"\b(18|19|20)\d{2}\b", "", authors_year or "").strip()
    txt = re.sub(r"\bet\s+al\.?", "", txt, flags=re.I).strip(" ,.;:()（）")
    if not txt:
        return ""
    first = re.split(r"[,;&、/]|(?:\band\b)", txt, maxsplit=1)[0].strip()
    if re.search(r"[\u4e00-\u9fff]", first):
        return first[:8]
    toks = [t for t in re.findall(r"[A-Za-zÀ-ÖØ-öø-ÿ'-]+", first) if len(t) >= 2]
    return toks[-1] if toks else ""


def build_paper_search_query(
    title: str,
    authors_year: str = "",
    doi: str = "",
    *,
    exclude_piracy: bool = True,
    max_chars: int = MAX_QUERY_CHARS,
) -> str:
    """Build a high-SNR <=128-char legal OA search query for `POST /v1/tools/search`."""
    raw_title = re.sub(r"[\r\n\x00-\x1f]+", " ", (title or "")).strip()
    raw_title = re.sub(r"\s+", " ", raw_title)
    surname = _extract_surname(authors_year)
    yr_m = re.search(r"\b(19\d{2}|20[0-2]\d)\b", authors_year or "")
    yr = yr_m.group(1) if yr_m else ""

    suffix_parts = ["pdf"]
    if exclude_piracy:
        suffix_parts.extend(["-site:researchgate.net", "-site:scribd.com"])
    suffix = " ".join(suffix_parts)

    # Trim subtitle after colon if title is long so exact phrase stays tight
    short_title = raw_title
    if len(short_title) > 76 and ":" in short_title:
        head = short_title.split(":", 1)[0].strip()
        if len(head) >= 18:
            short_title = head

    # Try exact quoted title + surname + suffix first
    has_cjk = bool(re.search(r"[\u4e00-\u9fff]", short_title))
    title_tok = f'"{short_title}"' if (not has_cjk and len(short_title) <= 68) else short_title
    parts = [title_tok]
    if surname and surname.lower() not in short_title.lower():
        parts.append(surname)
    elif yr and yr not in short_title:
        parts.append(yr)
    parts.append(suffix)
    cand = " ".join(p for p in parts if p)
    if len(cand) <= max_chars:
        return compress_search_query(cand, max_chars=max_chars)

    # Compact fallback: drop English stopwords if needed to preserve distinctive nouns + surname
    if not has_cjk:
        words = [w for w in re.findall(r"[A-Za-z0-9'-]+", short_title) if w.lower() not in _STOPWORDS_EN]
        compact_title = " ".join(words[:9]) or short_title[:64]
    else:
        compact_title = short_title[:48]

    parts2 = [compact_title]
    if surname:
        parts2.append(surname)
    if yr and len(" ".join(parts2)) + len(yr) + len(suffix) + 2 <= max_chars:
        parts2.append(yr)
    parts2.append(suffix)
    return compress_search_query(" ".join(parts2), max_chars=max_chars)


def _post_json(
    endpoint: str,
    payload: dict[str, Any],
    *,
    api_key: str,
    timeout: int = 30,
    retries: int = 2,
) -> tuple[int, dict[str, Any] | None, str, float]:
    """Perform a JSON POST with read-only retry on transient 408/429/5xx errors."""
    url = f"{DEEPSEEK_API_BASE}{endpoint}"
    body_bytes = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
        "Accept": "application/json",
    }
    t0 = time.monotonic()
    last_code = 0
    last_err = ""
    for attempt in range(max(1, retries + 1)):
        req = urllib.request.Request(url, data=body_bytes, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read().decode("utf-8", errors="replace")
                data = json.loads(raw) if raw.strip() else {}
                return int(getattr(resp, "status", 200)), data, "", round(time.monotonic() - t0, 2)
        except urllib.error.HTTPError as exc:
            last_code = int(exc.code)
            err_body = ""
            try:
                err_body = exc.read().decode("utf-8", errors="replace")[:300]
            except Exception:
                pass
            # Never expose bearer token; surface concise API error message
            last_err = f"HTTP {last_code}: {err_body}".strip()
            if last_code in RETRYABLE_HTTP_CODES and attempt < retries:
                ra = exc.headers.get("Retry-After") if exc.headers else None
                wait_s = min(6.0, float(ra)) if (ra and ra.isdigit()) else min(4.0, 0.8 * (2 ** attempt))
                time.sleep(wait_s)
                continue
            return last_code, None, last_err, round(time.monotonic() - t0, 2)
        except (urllib.error.URLError, TimeoutError, socket.timeout) as exc:
            last_code = 0
            last_err = f"network/timeout: {exc}"[:240]
            if attempt < retries:
                time.sleep(min(3.0, 0.7 * (2 ** attempt)))
                continue
            return 0, None, last_err, round(time.monotonic() - t0, 2)
        except Exception as exc:
            return 0, None, str(exc)[:240], round(time.monotonic() - t0, 2)
    return last_code, None, last_err, round(time.monotonic() - t0, 2)


def _clean_result_url(url: str) -> str:
    """Strip DeepSeek Search internal numeric passage fragments (e.g. `#4#8#4`, `#1`)."""
    return re.sub(r"#\d+(?:#\d+)*$", "", (url or "").strip())


def deepseek_search(
    query: str,
    *,
    count: int = 10,
    ori_question: str | None = None,
    localization: str = "",
    need_content: bool = False,
    timeout: int = 25,
    retries: int = 2,
    api_key: str | None = None,
) -> dict[str, Any]:
    """Call `POST /v1/tools/search` and return normalized results."""
    key = get_deepseek_api_key(api_key)
    if not key:
        return {
            "ok": False,
            "status": "unavailable",
            "http_status": 0,
            "query_sent": "",
            "results": [],
            "elapsed_sec": 0.0,
            "error": "DEEPSEEK_API_KEY not set",
        }

    q_clean = compress_search_query(query, max_chars=MAX_QUERY_CHARS)
    if not q_clean:
        return {
            "ok": False,
            "status": "error",
            "http_status": 400,
            "query_sent": "",
            "results": [],
            "elapsed_sec": 0.0,
            "error": "empty query",
        }

    payload: dict[str, Any] = {
        "query": q_clean,
        "count": max(1, min(50, int(count))),
        "need_content": bool(need_content),
    }
    if ori_question and ori_question.strip():
        payload["ori_question"] = re.sub(r"\s+", " ", ori_question.strip())[:MAX_QUERY_CHARS]
    if localization and localization.strip():
        payload["localization"] = localization.strip()

    code, data, err, elapsed = _post_json("/v1/tools/search", payload, api_key=key, timeout=timeout, retries=retries)
    if code == 200 and isinstance(data, dict):
        raw_results = data.get("results") or []
        safe_results: list[dict[str, Any]] = []
        seen_urls: set[str] = set()
        for r in raw_results:
            if not isinstance(r, dict) or not r.get("url"):
                continue
            cu = _clean_result_url(str(r.get("url")))
            if not cu or cu in seen_urls or is_forbidden_url(cu):
                continue
            seen_urls.add(cu)
            cleaned_row = dict(r)
            cleaned_row["url"] = cu
            safe_results.append(cleaned_row)
        return {
            "ok": True,
            "status": "ok",
            "http_status": 200,
            "query_sent": q_clean,
            "results": safe_results,
            "elapsed_sec": elapsed,
            "error": "",
        }

    status = (
        "quota" if code == 402
        else ("rate_limited" if code == 429
              else ("timeout" if code in (0, 408, 504) and "timeout" in err.lower()
                    else "error"))
    )
    return {
        "ok": False,
        "status": status,
        "http_status": code,
        "query_sent": q_clean,
        "results": [],
        "elapsed_sec": elapsed,
        "error": err,
    }


def deepseek_fetch(
    url: str,
    *,
    timeout: int = 35,
    retries: int = 2,
    api_key: str | None = None,
) -> dict[str, Any]:
    """Call `POST /v1/tools/fetch` on a legal public HTTP/HTTPS URL and return Markdown."""
    key = get_deepseek_api_key(api_key)
    if not key:
        return {
            "ok": False,
            "status": "unavailable",
            "http_status": 0,
            "title": "",
            "content": "",
            "elapsed_sec": 0.0,
            "error": "DEEPSEEK_API_KEY not set",
        }
    clean_u = (url or "").strip()
    if not clean_u or len(clean_u) > MAX_URL_CHARS or is_forbidden_url(clean_u):
        return {
            "ok": False,
            "status": "blocked",
            "http_status": 400,
            "title": "",
            "content": "",
            "elapsed_sec": 0.0,
            "error": "invalid or forbidden URL",
        }
    # Reject URLs embedding credentials (`user:pass@host`) per API contract
    parsed = urllib.parse.urlparse(clean_u)
    if parsed.username or parsed.password:
        return {
            "ok": False,
            "status": "blocked",
            "http_status": 400,
            "title": "",
            "content": "",
            "elapsed_sec": 0.0,
            "error": "URL must not contain credentials",
        }

    code, data, err, elapsed = _post_json("/v1/tools/fetch", {"url": clean_u}, api_key=key, timeout=timeout, retries=retries)
    if code == 200 and isinstance(data, dict):
        return {
            "ok": True,
            "status": "ok",
            "http_status": 200,
            "title": str(data.get("title") or "").strip(),
            "content": str(data.get("content") or ""),
            "elapsed_sec": elapsed,
            "error": "",
        }
    status = "quota" if code == 402 else ("rate_limited" if code == 429 else ("not_found" if code in (403, 404) else "error"))
    return {
        "ok": False,
        "status": status,
        "http_status": code,
        "title": "",
        "content": "",
        "elapsed_sec": elapsed,
        "error": err,
    }


def extract_pdf_links_from_markdown(markdown_text: str, base_url: str = "") -> list[str]:
    """Extract legal direct `.pdf` / repository bitstream URLs from fetched Markdown."""
    if not markdown_text:
        return []
    raw_links: list[str] = []
    # Markdown links [label](href)
    for m in re.finditer(r"\[([^\]]{0,160})\]\(([^)\s]+)\)", markdown_text):
        label, href = m.group(1), m.group(2).strip("<>\"'")
        if href.startswith(("#", "mailto:", "javascript:")):
            continue
        full = urllib.parse.urljoin(base_url, href) if base_url else href
        low_u = full.lower()
        low_l = label.lower()
        if (
            ".pdf" in low_u
            or "/bitstream" in low_u
            or "/download" in low_u
            or "/pdfdirect/" in low_u
            or "type=printable" in low_u
            or ("pdf" in low_l and any(k in low_u for k in ("download", "file", "content", "article", "fulltext", "object", "handle")))
        ):
            raw_links.append(full)

    # Bare URLs ending in .pdf or bitstream paths
    for u in re.findall(r"https?://[^\s\"'<>\]\)]+", markdown_text):
        cu = u.rstrip(".,;)\"']")
        low = cu.lower()
        if ".pdf" in low or "/bitstreams/" in low or "/bitstream/" in low:
            raw_links.append(cu)

    dedup: list[str] = []
    seen: set[str] = set()
    for u in raw_links:
        if u in seen or is_forbidden_url(u):
            continue
        seen.add(u)
        dedup.append(u)
    dedup.sort(key=lambda u: (0 if (".pdf" in u.lower() or "/bitstreams/" in u.lower()) else 1))
    return dedup[:8]


def deepseek_web_chat(
    prompt: str,
    *,
    system: str = "",
    model: str = DEEPSEEK_DEFAULT_MODEL,
    thinking: bool = True,
    web_search: bool = True,
    read_url: bool = False,
    max_tokens: int = 4096,
    timeout: int = 110,
    retries: int = 1,
    api_key: str | None = None,
) -> dict[str, Any]:
    """Call `POST /chat/completions` with native server-side web tools.

    Note: Per DeepSeek docs, when `thinking=True` AND `web_search=True`, the model enters
    deep-thinking search (`search` / `open_page` / `find_in_page`) and does not invoke
    separate `deepseek_read_url` in the same turn.
    """
    key = get_deepseek_api_key(api_key)
    if not key or not model:
        return {
            "ok": False,
            "status": "unavailable",
            "http_status": 0,
            "text": "",
            "reasoning": "",
            "annotations": [],
            "usage": {},
            "elapsed_sec": 0.0,
            "error": "API key or model not configured",
        }

    messages: list[dict[str, str]] = []
    if system and system.strip():
        messages.append({"role": "system", "content": system.strip()})
    messages.append({"role": "user", "content": prompt})

    tools: list[dict[str, str]] = []
    if web_search:
        tools.append({"type": "deepseek_web_search"})
    if read_url and not (thinking and web_search):
        tools.append({"type": "deepseek_read_url"})

    payload: dict[str, Any] = {
        "model": model or DEEPSEEK_DEFAULT_MODEL,
        "messages": messages,
        "max_tokens": max(256, int(max_tokens)),
        "thinking": {"type": "enabled" if thinking else "disabled"},
    }
    if tools:
        payload["tools"] = tools

    code, data, err, elapsed = _post_json("/chat/completions", payload, api_key=key, timeout=timeout, retries=retries)
    if code == 200 and isinstance(data, dict):
        choices = data.get("choices") or []
        msg = (choices[0].get("message") or {}) if choices else {}
        text = str(msg.get("content") or "").strip()
        if text:
            return {
                "ok": True,
                "status": "ok",
                "http_status": 200,
                "text": text,
                "reasoning": str(msg.get("reasoning_content") or ""),
                "annotations": list(msg.get("annotations") or []),
                "usage": dict(data.get("usage") or {}),
                "elapsed_sec": elapsed,
                "error": "",
            }
        return {
            "ok": False,
            "status": "error",
            "http_status": 200,
            "text": "",
            "reasoning": str(msg.get("reasoning_content") or ""),
            "annotations": [],
            "usage": dict(data.get("usage") or {}),
            "elapsed_sec": elapsed,
            "error": "empty assistant content",
        }

    status = "quota" if code == 402 else ("rate_limited" if code == 429 else ("timeout" if code in (0, 408, 504) else "error"))
    return {
        "ok": False,
        "status": status,
        "http_status": code,
        "text": "",
        "reasoning": "",
        "annotations": [],
        "usage": {},
        "elapsed_sec": elapsed,
        "error": err,
    }

class JSONChatError(RuntimeError):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


def _json_chat(url, headers, payload, extract, timeout, retries):
    from transport import transport

    status, raw, _ = transport().get(
        url, headers={"Content-Type": "application/json", **headers},
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        timeout=timeout, retries=retries,
    )
    if status != 200:
        raise JSONChatError(status, f"JSON chat failed (HTTP {status})")
    try:
        result = json.loads(extract(json.loads(raw)))
        if isinstance(result, dict):
            return result
    except (ValueError, KeyError, IndexError, TypeError):
        pass
    raise JSONChatError(status, "JSON chat returned no valid object")


def _chat_key(name, explicit):
    key = (explicit or os.environ.get(name) or "").strip()
    if not key:
        raise JSONChatError(401, f"{name} not configured")
    return key


def _chat_payload(model, system_prompt, user_prompt):
    if not model:
        raise JSONChatError(400, "model not configured")
    return {"model": model, "response_format": {"type": "json_object"},
            "messages": [{"role": "system", "content": system_prompt},
                         {"role": "user", "content": user_prompt}]}


def _chat_content(body):
    return body["choices"][0]["message"]["content"]


def deepseek_json_chat(system_prompt, user_prompt, *, model=DEEPSEEK_DEFAULT_MODEL,
                       thinking=False, reasoning_effort=None, max_tokens=1024,
                       timeout=30, retries=2, api_key=None):
    key = _chat_key("DEEPSEEK_API_KEY", api_key)
    body = _chat_payload(model, system_prompt, user_prompt)
    body.update(max_tokens=max_tokens, thinking={"type": "enabled" if thinking else "disabled"})
    if not thinking:
        body["temperature"] = 0
    elif reasoning_effort:
        body["reasoning_effort"] = reasoning_effort
    return _json_chat("https://api.deepseek.com/chat/completions", {"Authorization": f"Bearer {key}"},
                      body, _chat_content, timeout, retries)


def openai_json_chat(system_prompt, user_prompt, *, model,
                     max_tokens=1024, timeout=30, retries=2, api_key=None):
    key = _chat_key("OPENAI_API_KEY", api_key)
    body = _chat_payload(model, system_prompt, user_prompt)
    body["max_completion_tokens"] = max_tokens
    return _json_chat("https://api.openai.com/v1/chat/completions", {"Authorization": f"Bearer {key}"},
                      body, _chat_content, timeout, retries)


def gemini_json_chat(system_prompt, user_prompt, *, model,
                     max_tokens=1024, timeout=30, retries=2, api_key=None):
    from urllib.parse import quote

    if not model:
        raise JSONChatError(400, "model not configured")
    key = _chat_key("GEMINI_API_KEY", api_key)
    body = {"systemInstruction": {"parts": [{"text": system_prompt}]},
            "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
            "generationConfig": {"responseMimeType": "application/json",
                                 "maxOutputTokens": max_tokens, "temperature": 0}}
    url = "https://generativelanguage.googleapis.com/v1beta/models/" + quote(model, safe="") + ":generateContent"
    return _json_chat(url, {"x-goog-api-key": key}, body,
                      lambda response: "".join(p.get("text", "") for p in
                                               response["candidates"][0]["content"]["parts"]
                                               if not p.get("thought")),
                      timeout, retries)


def grok_json_chat(system_prompt, user_prompt, *, model,
                   max_tokens=1024, timeout=30, retries=2, api_key=None):
    key = _chat_key("XAI_API_KEY", api_key)
    body = {"model": model, "input": _chat_payload(model, system_prompt, user_prompt)["messages"],
            "text": {"format": {"type": "json_object"}}, "max_output_tokens": max_tokens,
            "store": False}
    return _json_chat("https://api.x.ai/v1/responses", {"Authorization": f"Bearer {key}"}, body,
                      lambda response: "".join(part["text"] for item in response["output"]
                                               if item.get("type") == "message"
                                               for part in item["content"] if part.get("type") == "output_text"),
                      timeout, retries)
