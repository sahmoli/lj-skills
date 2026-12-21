"""Host-aware metadata transport. Each network slot represents one active attempt."""
import asyncio
import concurrent.futures
import datetime as dt
import email.utils
import http.client
import http.cookiejar
import importlib
import importlib.util
import ipaddress
import os
import random
import time
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
import io
import queue
import socket
import ssl
import threading
import urllib.error
import urllib.parse
import urllib.request
import urllib.response


from cpu_guard import recommended_io_workers
from pdf_facts import PdfFacts, scan_stream
from url_policy import canonical_url, scholar_host


HOST_POLICIES = {
    **dict.fromkeys(("pmc-oa-opendata.s3.amazonaws.com", "storage.googleapis.com"), (12, .02)),
    **dict.fromkeys(("api.openalex.org", "content.openalex.org"), (8, .04)),
    "api.deepseek.com": (16, .02),
    **dict.fromkeys(("api.crossref.org", "www.ebi.ac.uk", "api.openaire.eu",
                    "api.archives-ouvertes.fr"), (6, .08)),
    **dict.fromkeys(("pmc.ncbi.nlm.nih.gov", "eutils.ncbi.nlm.nih.gov"), (6, .11)),
    "api.semanticscholar.org": (1, 1.1),
    "export.arxiv.org": (1, 3.1),
    "arxiv.org": (1, 3.1),
    "web.archive.org": (1, 1.5),
}


def host_policy(host):
    if host in ("api.openalex.org", "content.openalex.org") and not os.getenv("OPENALEX_API_KEY"):
        return 4, .12
    if host in ("pmc.ncbi.nlm.nih.gov", "eutils.ncbi.nlm.nih.gov") and not os.getenv("NCBI_API_KEY"):
        return 3, .35
    return HOST_POLICIES.get(host, (2, .15))


class PublisherCircuitBreaker:
    """Track cooldowns by legacy string key or (origin, service class)."""
    def __init__(self, cooldown=1800, threshold=3):
        self.cooldown = cooldown
        self.threshold = threshold
        self._states = {}
        self._lock = threading.Lock()

    def wait_hint(self, key: str | tuple[str, str]):
        with self._lock:
            return max(0., self._states.get(key, (0, 0.))[1] - time.monotonic())

    def available(self, key: str | tuple[str, str]):
        return self.wait_hint(key) == 0.

    def record(self, key: str | tuple[str, str], status, is_primary=True):
        if not is_primary:
            return
        with self._lock:
            failures, until = self._states.get(key, (0, 0.))
            now = time.monotonic()
            if until > now:
                return
            if status not in (403, 429, "waf", "waf-html", "waf_blocked", "rate-limited"):
                self._states.pop(key, None)
                return
            failures = (0 if until else failures) + 1
            self._states[key] = (failures, now + self.cooldown if failures >= self.threshold else 0.)


@dataclass
class StreamResult:
    status: int = 0
    url: str = ""
    headers: object = None
    facts: PdfFacts | None = None
    preview: bytes = b""
    error: str = ""


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def retry_after(value, now=None):
    try:
        if str(value).strip().isdigit():
            return float(int(value))
        deadline = email.utils.parsedate_to_datetime(value)
        return max(0, (deadline - (now or dt.datetime.now(dt.timezone.utc))).total_seconds())
    except (TypeError, ValueError, OverflowError, AttributeError):
        return 0.0


def retry_after_header(headers):
    return next((retry_after(v) for k, v in (headers or {}).items() if k.lower() == "retry-after"), 0.0)


def compute_retry_delay(attempt, retry_after_s=0.0, base_delay=0.5, max_delay=30.0):
    """Apply full jitter to the capped backoff, then honor the server minimum."""
    ceiling = min(max_delay, base_delay * 2 ** min(30, max(0, attempt - 1)))
    return max(retry_after_s, random.uniform(0.0, ceiling))


def public_ip_address(value):
    try:
        address = ipaddress.ip_address(value)
    except ValueError:
        return False
    if isinstance(address, ipaddress.IPv6Address):
        if address.is_site_local or address.scope_id is not None:
            return False
        if address.ipv4_mapped is not None:
            return public_ip_address(address.ipv4_mapped)
    return address.is_global and not (address.is_multicast or address.is_reserved or address.is_loopback
                                      or address.is_link_local or address.is_private)


def denial_outcome(status, headers, preview=b""):
    """Classify a bounded challenge or paywall signal before selecting retries."""
    low = preview[:16000].decode("utf-8", "replace").lower() if isinstance(preview, bytes) else preview[:16000].lower()
    header = str(headers or "")[:16000].lower()
    if any(key.lower() == "cf-mitigated" and str(value).lower() == "challenge"
           for key, value in getattr(headers, "items", lambda: ())()):
        return "waf-html"
    if any(marker in low or marker in header for marker in (
        "anubis", "making sure you're not a bot", "making sure you&#39;re not a bot",
        "making sure you&rsquo;re not a bot", "cf-mitigated: challenge", "challenge-platform",
    )) or any(marker in low for marker in (
        "cf-mitigated", "just a moment", "enable javascript and cookies", "attention required",
        "captcha", "slider verification", "滑块验证", "安全验证",
    )) or (status in (403, 503) and "cloudflare" in low):
        return "waf-html"
    if status in (401, 402) or any(marker in low for marker in (
        "institutional login", "sign in to access", "purchase pdf", "subscribe to read",
        "buy this article", "access through your institution", "get access",
    )):
        return "paywall-html"
    return "waf-html" if status == 403 else ""


def resolve_public_addresses(url):
    """Return only wholly public DNS answers, suitable for direct DNS pinning."""
    try:
        parts = urllib.parse.urlsplit(url)
        if parts.scheme not in {"https", "http"} or not parts.hostname or parts.username is not None:
            return ()
        port = parts.port or (443 if parts.scheme == "https" else 80)
        infos = socket.getaddrinfo(parts.hostname, port, type=socket.SOCK_STREAM)
        addresses = tuple(dict.fromkeys(info[4][0] for info in infos))
    except socket.gaierror as exc:
        if exc.errno in {socket.EAI_NONAME, 11001}:
            raise
        return ()
    except (OSError, ValueError, UnicodeError):
        return ()
    return addresses if all(map(public_ip_address, addresses)) else ()


class Connections:
    """Reuse standard-library connections, including the configured HTTPS proxy tunnel."""
    def __init__(self):
        self.pools = {}
        self.lock = threading.Lock()
        self.tls = ssl.create_default_context()

    @contextmanager
    def response(self, request):
        tls = request.type == "https"
        headers = dict(request.header_items())
        tunnel = getattr(request, "_tunnel_host", None)
        auth = headers.pop("Proxy-authorization", None) if tunnel else None
        addresses = () if tunnel or request.has_proxy() else getattr(request, "_lj_addresses", ())
        key = (request.type, request.host, tunnel, auth, request.timeout, addresses)
        with self.lock:
            pool = self.pools.get(key)
            if pool is None:
                if len(self.pools) >= 48:
                    old = self.pools.pop(next(iter(self.pools)))
                    while not old.empty():
                        try:
                            old.get_nowait().close()
                        except queue.Empty:
                            break
                pool = self.pools.setdefault(key, queue.LifoQueue(4))

        def connect():
            cls = http.client.HTTPSConnection if tls else http.client.HTTPConnection
            kwargs = {"context": self.tls} if tls else {}
            conn = cls(request.host, timeout=request.timeout, **kwargs)
            if tunnel:
                conn.set_tunnel(tunnel, headers={"Proxy-Authorization": auth} if auth else {})
            elif addresses:
                # Pin direct connections to the DNS answers the caller
                # validated. HTTP Host and the TLS certificate/SNI still use
                # the original host name.
                def connect_address(target, timeout, source_address):
                    last = None
                    for address in addresses:
                        try:
                            return socket.create_connection((address, target[1]), timeout, source_address)
                        except OSError as exc:
                            last = exc
                    raise last
                conn._create_connection = connect_address
            return conn

        try:
            conn = pool.get_nowait()
            reused = True
        except queue.Empty:
            conn, reused = connect(), False
        try:
            def begin():
                conn.request(request.get_method(), request.selector, request.data, headers)
                return conn.getresponse()

            try:
                response = begin()
            except (http.client.RemoteDisconnected, ConnectionResetError):
                replayable = request.get_method() in {"GET", "HEAD"} or (
                    request.host == "api.semanticscholar.org" and request.selector.startswith("/graph/v1/paper/batch?"))
                if not reused or not replayable or getattr(request, "_lj_no_replay", False):
                    raise
                conn.close()
                conn = connect()
                response = begin()
            try:
                yield response
            finally:
                if response.isclosed() and not response.will_close:
                    with self.lock:
                        if self.pools.get(key) is pool:
                            try:
                                pool.put_nowait(conn)
                                conn = None
                            except queue.Full:
                                pass
                response.close()
        finally:
            if conn:
                conn.close()

    def open(self, request):
        if getattr(request, "_lj_stream", False):
            manager = self.response(request)
            response = manager.__enter__()
            # addinfourl closes its file object, not the connection pool.
            result = urllib.response.addinfourl(response, response.headers, request.full_url, response.status)
            result.close = lambda: manager.__exit__(None, None, None)
            result.msg = response.reason
            return result
        with self.response(request) as response:
            limit = 32 * 1024 * 1024 if response.status < 400 else 65536
            body = response.read(limit + (response.status < 400))
            if len(body) > 32 * 1024 * 1024:
                raise OSError("Metadata response exceeds size limit")
            result = urllib.response.addinfourl(io.BytesIO(body), response.headers, request.full_url, response.status)
            result.msg = response.reason
            return result


class PooledHTTP(urllib.request.HTTPHandler):
    def __init__(self, pool):
        super().__init__()
        self.http_open = pool.open


class PooledHTTPS(urllib.request.HTTPSHandler):
    def __init__(self, pool):
        super().__init__()
        self.https_open = pool.open


def _blocked_metadata_redirect_host(host):
    host = (host or "").rstrip(".").lower()
    return scholar_host(host) or any(host == name or host.endswith("." + name)
                                     for name in ("localhost", "local", "internal", "web.archive.org", "wayback.archive.org"))


class _MetadataProxyHandler(urllib.request.ProxyHandler):
    def proxy_open(self, req, proxy, type):
        if getattr(req, "_lj_addresses", ()):
            return None
        return super().proxy_open(req, proxy, type)


class SafeRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        validator = getattr(req, "_lj_redirect_validator", None)
        allowed = False
        try:
            old, new = map(urllib.parse.urlsplit, (req.full_url, newurl))
            host = (new.hostname or "").rstrip(".").lower()
            same_origin = (old.hostname == new.hostname and (443 if old.port is None else old.port)
                           == (443 if new.port is None else new.port))
            allowed = (
                old.scheme == new.scheme == "https" and same_origin and new.username is None and bool(host)
                and not _blocked_metadata_redirect_host(host)
                and (validator is None or validator(newurl))
            )
            addresses = resolve_public_addresses(newurl) if allowed else ()
        except (OSError, ValueError):
            addresses = ()
        if not addresses:
            raise urllib.error.HTTPError(req.full_url, 403, "Blocked redirect", {}, None)
        target = super().redirect_request(req, fp, code, msg, headers, newurl)
        if target:
            # The follow-up is pinned and direct, so proxy credentials have no destination here.
            target.remove_header("Proxy-authorization")
            target._lj_redirect_validator = validator
            target._lj_no_replay = getattr(req, "_lj_no_replay", False)
            target._lj_addresses = addresses
        return target


class Transport:
    def __init__(self):
        pool = Connections()
        self.opener = urllib.request.build_opener(_MetadataProxyHandler(), PooledHTTP(pool), PooledHTTPS(pool), SafeRedirect())
        self.stream_opener = urllib.request.build_opener(PooledHTTP(pool), PooledHTTPS(pool), _NoRedirect())
        self.public_stream_opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({}), PooledHTTP(pool), PooledHTTPS(pool), _NoRedirect())
        self.pacing_lock = threading.Lock()
        self.stream_hosts = {}
        self._http2_checked = False
        self._http2 = None
        self.workers = concurrent.futures.ThreadPoolExecutor(recommended_io_workers(default_cap=20), thread_name_prefix="lj-http")
        self.loop = asyncio.new_event_loop()
        self.hosts = {}
        self.thread = threading.Thread(target=self.loop.run_forever, daemon=True, name="lj-scheduler")
        self.thread.start()

    def attempt(self, req, timeout):
        try:
            with self.opener.open(req, timeout=timeout) as response:
                req._lj_response_headers = response.headers
                return response.status, response.read(), 0
        except urllib.error.HTTPError as exc:
            with exc:
                req._lj_response_headers = exc.headers
                try:
                    preview = exc.read(16000) if exc.fp is not None else b""
                except (OSError, http.client.HTTPException):
                    preview = b""
                req._lj_denial = denial_outcome(exc.code, exc.headers, preview)
                return exc.code, None, retry_after(exc.headers.get("Retry-After"))
        except (OSError, http.client.HTTPException):
            return 0, None, 0

    async def request(self, url, *, headers, timeout, retries, interval, data, response_headers=None,
                      redirect_validator=None):
        host = urllib.parse.urlsplit(url).hostname
        if _blocked_metadata_redirect_host(host) or (redirect_validator and not redirect_validator(url)):
            return 403, None, "forbidden-redirect"
        slots, default_interval = host_policy(host)
        interval = default_interval if interval is None else interval
        state = self.hosts.setdefault(host, {"ready": 0., "failures": 0, "until": 0., "cooldown": 0., "probe": False,
                                             "slots": asyncio.Semaphore(slots)})
        for attempt in range(retries + 1):
            async with state["slots"]:
                now = self.loop.time()
                if state["until"] > now or state["probe"]:
                    return 503, None, "deferred"
                while True:
                    now = self.loop.time()
                    if state["until"] > now or state["probe"]:
                        return 503, None, "deferred"
                    delay = max(state["ready"], state["cooldown"]) - now
                    if delay <= 0:
                        state["ready"] = now + interval
                        break
                    if delay > timeout:
                        return 429, None, "deferred"
                    await asyncio.sleep(delay)
                if state["failures"] >= 3:
                    state["probe"] = True
                try:
                    req = urllib.request.Request(url, data=data, headers=headers)
                    req._lj_no_replay = retries == 0
                    req._lj_redirect_validator = redirect_validator
                    status, body, wait = await self.loop.run_in_executor(self.workers, self.attempt, req, timeout)
                finally:
                    state["probe"] = False
                if response_headers is not None:
                    response_headers.update({k.lower(): v for k, v in getattr(req, "_lj_response_headers", {}).items()})
                if denial := getattr(req, "_lj_denial", ""):
                    return status, None, denial
                if status and status not in (408, 425, 429) and status < 500:
                    state.update(failures=0, until=0.)
                    return status, body, None if status == 200 else f"HTTP {status}"
                state["failures"] += 1
                wait = wait or min(8., 1.8 * (attempt + 1))
                state["cooldown"] = max(state["cooldown"], self.loop.time() + wait)
                if state["failures"] >= 3:
                    state["until"] = self.loop.time() + max(10., wait)
                non_idempotent_ambiguous = data is not None and status in (0, 504)
                if non_idempotent_ambiguous or wait > timeout or attempt >= retries or state["until"] > self.loop.time():
                    return status, None, "deferred"
        return 0, None, "deferred"

    def get(self, url, *, headers=None, timeout=25, retries=2, interval=None, data=None, response_headers=None,
            redirect_validator=None):
        task = self.request(url, headers=headers or {}, timeout=timeout, retries=retries, interval=interval,
                            data=data, response_headers=response_headers, redirect_validator=redirect_validator)
        return asyncio.run_coroutine_threadsafe(task, self.loop).result()

    @contextmanager
    def pace(self, url, interval=None, timeout=35):
        host = urllib.parse.urlsplit(url).hostname
        slots, default_interval = host_policy(host)
        interval = default_interval if interval is None else interval
        if host == "api.wiley.com":
            slots, interval = 1, max(interval, 1.)
        with self.pacing_lock:
            if host not in self.stream_hosts:
                self.stream_hosts[host] = [threading.BoundedSemaphore(slots), 0.]
            state = self.stream_hosts[host]
        deadline = time.monotonic() + timeout
        if not state[0].acquire(timeout=timeout):
            raise TimeoutError("host busy")
        try:
            while True:
                with self.pacing_lock:
                    now = time.monotonic()
                    delay = state[1] - now
                    if now + max(0., delay) >= deadline:
                        raise TimeoutError("host cooldown")
                    if delay <= 0:
                        state[1] = now + interval
                        break
                time.sleep(delay)
            yield
        finally:
            state[0].release()

    @contextmanager
    def _stream_response(self, req, timeout):
        # Use a private low-level pool so there is no global HTTPX cookie jar.
        # Configured proxies keep using the stdlib proxy manager and TLS tunnel.
        known_api = req.host in {"content.openalex.org", "api.elsevier.com", "api.wiley.com", "api.springernature.com"}
        strict_public = getattr(req, "_lj_strict_public", False)
        use_http2 = (not strict_public and (known_api or not getattr(req, "_lj_addresses", ()))
                     and req.host not in {"pmc-oa-opendata.s3.amazonaws.com", "storage.googleapis.com"})
        with self.pacing_lock:
            if use_http2 and not self._http2_checked:
                self._http2_checked = True
                if not any(k != "no" for k in urllib.request.getproxies()):
                    try:
                        mod = importlib.import_module("httpx")
                        if importlib.util.find_spec("h2"):
                            self._http2 = (mod, mod.HTTPTransport(http2=True))
                    except (ImportError, OSError, ValueError, RuntimeError):
                        pass
        # Keep DNS pinning for arbitrary repository/publisher URLs. Optional
        # HTTP/2 is useful on fixed API endpoints, but not needed for buckets.
        if use_http2 and self._http2 is not None:
            mod, pool = self._http2
            try:
                request = mod.Request("GET", req.full_url, headers=dict(req.header_items()),
                                      extensions={"timeout": dict.fromkeys(("connect", "read", "write", "pool"), timeout)})
                response = pool.handle_request(request)
            except (mod.HTTPError, ValueError) as exc:
                raise OSError("HTTP/2 stream failed") from exc
            else:
                from email.message import Message
                headers = Message()
                for key, value in response.headers.multi_items():
                    headers[key] = value
                raw = _ChunkReader(response.iter_bytes(chunk_size=65536), mod.HTTPError)
                try:
                    yield response.status_code, headers, raw
                finally:
                    response.close()
                return
        req._lj_stream = True
        try:
            opener = self.public_stream_opener if strict_public else self.stream_opener
            response = opener.open(req, timeout=timeout)
        except urllib.error.HTTPError as exc:
            response = exc
        with response:
            yield response.code, response.headers, response

    def download_stream(self, url, *, dest_path=None, headers=None, timeout=35,
                        max_bytes=80*1024*1024, url_validator=None, max_redirects=6, strict_public=False,
                        cooldown_checker=None, accept_headers=None):
        """Stream a bounded response, with a separate ephemeral cookie jar per call.

        A validator returns True or vetted IPs for allowed URLs, before each hop.
        The cooldown checker can defer a validated hop before any HTTP request.
        An optional header gate rejects non-target representations before reading
        their bodies and disables redirect/error body previews.
        The result retains only a bounded preview and the streaming content facts.
        """
        jar = None if strict_public else http.cookiejar.CookieJar()
        outgoing = dict(headers or {})
        outgoing.setdefault("Accept-Encoding", "identity")
        deadline = time.monotonic() + timeout
        dest = Path(dest_path) if dest_path is not None else None
        wrote = False
        try:
            for _ in range(max_redirects + 1):
                if not canonical_url(url):
                    return StreamResult(error="forbidden-redirect")
                parsed = urllib.parse.urlsplit(url)
                if scholar_host(parsed.hostname):
                    return StreamResult(url=url, error="forbidden-redirect")
                allowed = url_validator(url) if url_validator is not None else True
                if not allowed:
                    return StreamResult(url=url, error="forbidden-redirect")
                if strict_public:
                    try:
                        allowed = resolve_public_addresses(url)
                    except socket.gaierror:
                        return StreamResult(url=url, error="dns-not-found")
                    if not allowed:
                        return StreamResult(url=url, error="forbidden-redirect")
                if cooldown_checker is not None and cooldown_checker(url):
                    return StreamResult(url=url, error="cooldown")
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError
                req = urllib.request.Request(url, headers=outgoing)
                req._lj_strict_public = strict_public
                req._lj_no_replay = True
                if isinstance(allowed, tuple):
                    req._lj_addresses = allowed
                if jar is not None:
                    jar.add_cookie_header(req)
                with self.pace(url, timeout=remaining), self._stream_response(req, remaining) as (status, hdrs, raw):
                    if jar is not None:
                        jar.extract_cookies(urllib.response.addinfourl(io.BytesIO(), hdrs, url), req)
                    if status in {301, 302, 303, 307, 308} and hdrs.get("Location"):
                        try:
                            target = urllib.parse.urljoin(url, hdrs["Location"])
                            next_hop = urllib.parse.urlsplit(target)
                        except ValueError:
                            return StreamResult(error="forbidden-redirect")
                        if (parsed.scheme, parsed.netloc) != (next_hop.scheme, next_hop.netloc):
                            outgoing = {k: v for k, v in outgoing.items()
                                        if k.lower() in {"user-agent", "accept", "accept-language", "accept-encoding"}}
                            if parsed.hostname == "content.openalex.org":
                                query = urllib.parse.parse_qsl(next_hop.query, keep_blank_values=True)
                                if any(k.lower() == "api_key" for k, _ in query):
                                    target = urllib.parse.urlunsplit(next_hop._replace(query=urllib.parse.urlencode(
                                        [(k, v) for k, v in query if k.lower() != "api_key"])))
                        length = hdrs.get("Content-Length", "")
                        if accept_headers is None and length.isdigit() and int(length) <= 8192:
                            try:
                                raw.read(8192)
                            except (OSError, http.client.HTTPException):
                                pass
                        url = target
                        continue
                    if status == 429:
                        wait = retry_after(hdrs.get("Retry-After")) or 2.
                        with self.pacing_lock:
                            state = self.stream_hosts[parsed.hostname]
                            state[1] = max(state[1], time.monotonic() + wait)
                    if status != 200:
                        # Keep explicit HTTP denials even if their body is truncated.
                        preview = b""
                        if accept_headers is None:
                            try:
                                preview = raw.read(min(max_bytes, 65536))
                            except (OSError, http.client.HTTPException):
                                pass
                        return StreamResult(status, url, hdrs, preview=preview)
                    if accept_headers is not None and not accept_headers(hdrs):
                        return StreamResult(status, url, hdrs, error="response-type-rejected")
                    length = hdrs.get("Content-Length", "")
                    if length.isdigit() and int(length) > max_bytes:
                        raise ValueError
                    preview = raw.read(min(max_bytes, 65536))
                    source = _DeadlineReader(raw, deadline)
                    if dest is None:
                        facts = scan_stream(source, limit=max_bytes, initial=preview)
                    else:
                        with dest.open("wb") as out:
                            wrote = True
                            facts = scan_stream(source, out, max_bytes, initial=preview)
                    encoding = hdrs.get("Content-Encoding", "").strip().lower()
                    if length.isdigit() and encoding in {"", "identity"} and facts.size != int(length):
                        raise OSError("incomplete transfer")
                    return StreamResult(status, url, hdrs, facts, preview)
            return StreamResult(url=url, error="forbidden-redirect")
        except (ValueError, UnicodeError):
            error = "size-limit-or-invalid-url"
        except TimeoutError:
            error = "timeout"
        except (ssl.SSLError, urllib.error.URLError) as exc:
            reason = getattr(exc, "reason", exc)
            # Do not retry failed certification with another client.
            error = ("tls" if isinstance(reason, ssl.SSLError) and not isinstance(reason, ssl.SSLCertVerificationError)
                     else "timeout" if isinstance(reason, TimeoutError) else "network")
        except (OSError, http.client.HTTPException):
            error = "network"
        if wrote:
            dest.unlink(missing_ok=True)
        return StreamResult(url=url, error=error)


class _ChunkReader:
    """Adapt decoded HTTPX chunks to the bounded file-like streaming contract."""
    def __init__(self, chunks, error_type):
        self.chunks = chunks
        self.error_type = error_type
        self.pending = b""

    def read(self, n):
        try:
            while len(self.pending) < n:
                chunk = next(self.chunks, b"")
                if not chunk:
                    break
                self.pending += chunk
        except self.error_type as exc:
            raise OSError("incomplete transfer") from exc
        chunk, self.pending = self.pending[:n], self.pending[n:]
        return chunk


class _DeadlineReader:
    def __init__(self, source, deadline):
        self.source = source
        self.deadline = deadline

    def read(self, n):
        if time.monotonic() >= self.deadline:
            raise TimeoutError
        return getattr(self.source, "read1", self.source.read)(n)


_transport = None
_lock = threading.Lock()


def transport():
    global _transport
    with _lock:
        if _transport is None:
            _transport = Transport()
    return _transport
