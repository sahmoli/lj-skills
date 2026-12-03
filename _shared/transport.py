"""Host-aware metadata transport. Each network slot represents one active attempt."""
import asyncio
import concurrent.futures
import datetime as dt
import email.utils
import http.client
import io
import queue
import ssl
import threading
import urllib.error
import urllib.parse
import urllib.request
import urllib.response


def retry_after(value, now=None):
    try:
        if str(value).strip().isdigit():
            return float(int(value))
        deadline = email.utils.parsedate_to_datetime(value)
        return max(0, (deadline - (now or dt.datetime.now(dt.timezone.utc))).total_seconds())
    except (TypeError, ValueError, OverflowError, AttributeError):
        return 0.0


class Connections:
    """Reuse standard-library connections, including the configured HTTPS proxy tunnel."""
    def __init__(self):
        self.pools = {}
        self.lock = threading.Lock()
        self.tls = ssl.create_default_context()

    def open(self, request):
        tls = request.type == "https"
        headers = dict(request.header_items())
        key = (request.type, request.host, request._tunnel_host, request.timeout)
        with self.lock:
            pool = self.pools.setdefault(key, queue.LifoQueue(4))
        try:
            conn = pool.get_nowait()
        except queue.Empty:
            cls = http.client.HTTPSConnection if tls else http.client.HTTPConnection
            kwargs = {"context": self.tls} if tls else {}
            conn = cls(request.host, timeout=request.timeout, **kwargs)
            if request._tunnel_host:
                auth = headers.pop("Proxy-authorization", None)
                conn.set_tunnel(request._tunnel_host, headers={"Proxy-Authorization": auth} if auth else {})
        if request._tunnel_host:
            headers.pop("Proxy-authorization", None)
        try:
            conn.request(request.get_method(), request.selector, request.data, headers)
            response = conn.getresponse()
            body = response.read()
            if not response.will_close:
                try:
                    pool.put_nowait(conn)
                    conn = None
                except queue.Full:
                    pass
            result = urllib.response.addinfourl(io.BytesIO(body), response.headers, request.full_url, response.status)
            result.msg = response.reason
            return result
        finally:
            if conn:
                conn.close()


class PooledHTTP(urllib.request.HTTPHandler):
    def __init__(self, pool):
        super().__init__()
        self.http_open = pool.open


class PooledHTTPS(urllib.request.HTTPSHandler):
    def __init__(self, pool):
        super().__init__()
        self.https_open = pool.open


class SafeRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        target = super().redirect_request(req, fp, code, msg, headers, newurl)
        if target and urllib.parse.urlsplit(req.full_url).netloc != urllib.parse.urlsplit(newurl).netloc:
            for key in tuple(target.headers):
                if key.lower() not in {"user-agent", "accept", "accept-language"}:
                    target.remove_header(key)
        return target


class Transport:
    def __init__(self):
        pool = Connections()
        self.opener = urllib.request.build_opener(PooledHTTP(pool), PooledHTTPS(pool), SafeRedirect())
        self.workers = concurrent.futures.ThreadPoolExecutor(12, thread_name_prefix="lj-http")
        self.loop = asyncio.new_event_loop()
        self.hosts = {}
        self.thread = threading.Thread(target=self.loop.run_forever, daemon=True, name="lj-scheduler")
        self.thread.start()

    def attempt(self, req, timeout):
        try:
            with self.opener.open(req, timeout=timeout) as response:
                return response.status, response.read(), 0
        except urllib.error.HTTPError as exc:
            with exc:
                return exc.code, None, retry_after(exc.headers.get("Retry-After"))
        except (OSError, http.client.HTTPException):
            return 0, None, 0

    async def request(self, url, *, headers, timeout, retries, interval, data):
        host = urllib.parse.urlsplit(url).hostname
        state = self.hosts.setdefault(host, {"ready": 0., "failures": 0, "until": 0., "cooldown": 0., "probe": False,
                                             "slots": asyncio.Semaphore(2)})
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
                    status, body, wait = await self.loop.run_in_executor(self.workers, self.attempt, req, timeout)
                finally:
                    state["probe"] = False
                if status and status not in (408, 425, 429) and status < 500:
                    state.update(failures=0, until=0.)
                    return status, body, None if status == 200 else f"HTTP {status}"
                state["failures"] += 1
                wait = wait or min(8., 1.8 * (attempt + 1))
                state["cooldown"] = max(state["cooldown"], self.loop.time() + wait)
                if state["failures"] >= 3:
                    state["until"] = self.loop.time() + max(10., wait)
                if wait > timeout or attempt >= retries or state["until"] > self.loop.time():
                    return status, None, "deferred"
        return 0, None, "deferred"

    def get(self, url, *, headers=None, timeout=25, retries=2, interval=.15, data=None):
        task = self.request(url, headers=headers or {}, timeout=timeout, retries=retries, interval=interval, data=data)
        return asyncio.run_coroutine_threadsafe(task, self.loop).result()


_transport = None
_lock = threading.Lock()


def transport():
    global _transport
    with _lock:
        if _transport is None:
            _transport = Transport()
    return _transport
