"""SSRF-hardened Client ID Metadata Documents (CIMD) and RFC 8252 redirect URI checks.

Defends OAuth 2.1 metadata discovery against SSRF and DNS rebinding:
- HTTPS-only URLs with hostname (no IP literals), non-root path, no userinfo/fragment/dot-segments.
- Single DNS resolve; rejects if ANY returned IP is private, loopback, link-local, CGNAT, or reserved.
- Connects directly to the vetted IP with TLS SNI + certificate verification for the hostname.
- One wall-clock deadline across DNS, connect, TLS, headers, and body; no redirects; 64 KB cap.
"""

from __future__ import annotations

import contextlib
import http.client
import ipaddress
import json
import re
import socket
import ssl
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

TIMEOUT = 3.0
MAX_BYTES = 64 * 1024
CACHE_SECONDS = 300
FAIL_SECONDS = 60
CACHE_MAX = 256
MAX_URL = 2000
MAX_REDIRECT_URIS = 10
NAME_MAX = 100
TOO_SLOW = "The client metadata document took too long"

LOOPBACK_HOSTS = ("localhost", "127.0.0.1", "::1")
_BAD_SCHEMES = frozenset(
    {
        "javascript",
        "data",
        "file",
        "vbscript",
        "about",
        "blob",
        "filesystem",
        "ftp",
        "ws",
        "wss",
        "chrome",
        "chrome-extension",
        "view-source",
        "intent",
        "mailto",
        "tel",
        "sms",
        "jar",
    }
)
_SCHEME_RE = re.compile(r"^[a-z][a-z0-9+.-]{1,62}$")


class CimdError(Exception):
    """Safe-to-display metadata validation error."""


@dataclass(frozen=True)
class ClientMetadata:
    client_id: str
    client_name: str
    redirect_uris: tuple[str, ...]
    kind: str  # "cimd" | "dcr"
    client_uri: str | None = None


def _plain(uri: Any) -> bool:
    return (
        isinstance(uri, str)
        and 0 < len(uri) <= MAX_URL
        and all(0x21 <= ord(c) <= 0x7E for c in uri)
        and "\\" not in uri
        and "#" not in uri
    )


def _split(uri: str) -> Any:
    try:
        parts = urlsplit(uri)
        _ = parts.port
    except ValueError:
        return None
    return parts


def is_loopback(uri: str) -> bool:
    if not _plain(uri):
        return False
    parts = _split(uri)
    if parts is None or parts.scheme != "http" or parts.fragment:
        return False
    netloc = parts.netloc.lower()
    if "@" in netloc or "%" in netloc:
        return False
    host = parts.hostname or ""
    if host not in LOOPBACK_HOSTS:
        return False
    shown = "[::1]" if host == "::1" else host
    return netloc == (shown if parts.port is None else f"{shown}:{parts.port}")


def redirect_uri_ok(uri: Any) -> bool:
    if not _plain(uri):
        return False
    parts = _split(uri)
    if parts is None or parts.fragment or "@" in parts.netloc or "%" in parts.netloc:
        return False
    if parts.scheme == "https":
        return bool(parts.hostname)
    if parts.scheme == "http":
        return is_loopback(uri)
    return (
        bool(_SCHEME_RE.match(parts.scheme)) and parts.scheme not in _BAD_SCHEMES and "://" in uri
    )


def _loopback_key(uri: str) -> tuple[str, str, str, str] | None:
    if not is_loopback(uri):
        return None
    p = urlsplit(uri)
    return (p.scheme, p.hostname or "", p.path or "/", p.query)


def match_redirect(requested: str, registered: tuple[str, ...] | list[str]) -> bool:
    if not redirect_uri_ok(requested):
        return False
    valid = [r for r in registered if redirect_uri_ok(r)]
    if requested in valid:
        return True
    key = _loopback_key(requested)
    return key is not None and any(_loopback_key(r) == key for r in valid)


def check_url(url: str) -> tuple[str, int, str]:
    if not isinstance(url, str) or len(url) > MAX_URL or any(c.isspace() for c in url):
        raise CimdError("The client_id is not a usable URL")
    try:
        parts = urlsplit(url)
        port = parts.port or 443
    except ValueError:
        raise CimdError("The client_id is not a usable URL") from None
    if parts.scheme != "https":
        raise CimdError("A client_id URL must use https")
    if "@" in parts.netloc or parts.username or parts.password:
        raise CimdError("A client_id URL may not carry userinfo")
    if parts.fragment or "#" in url:
        raise CimdError("A client_id URL may not have a fragment")
    host = (parts.hostname or "").lower()
    if not host or "%" in host:
        raise CimdError("The client_id URL has no host")
    try:
        ipaddress.ip_address(host.strip("[]"))
        raise CimdError("A client_id URL must name a host, not an IP address")
    except ValueError:
        pass
    if host == "localhost" or host.endswith((".localhost", ".local", ".internal", ".lan")):
        raise CimdError("The client_id URL points inside a private network")
    if not parts.path or parts.path == "/":
        raise CimdError("A client_id URL needs a non-root path")
    if any(seg in (".", "..") for seg in parts.path.split("/")):
        raise CimdError("A client_id URL may not contain dot segments")
    return host, port, parts.path + (f"?{parts.query}" if parts.query else "")


def address_ok(ip: str) -> bool:
    try:
        addr = ipaddress.ip_address(ip.split("%", 1)[0])
    except ValueError:
        return False
    if isinstance(addr, ipaddress.IPv6Address):
        inner = addr.ipv4_mapped or addr.sixtofour
        if inner is not None:
            addr = inner
        elif addr.teredo is not None:
            return False
    if addr in ipaddress.ip_network("100.64.0.0/10"):
        return False
    if addr in ipaddress.ip_network("169.254.0.0/16"):
        return False
    return bool(
        addr.is_global
        and not (
            addr.is_private
            or addr.is_loopback
            or addr.is_link_local
            or addr.is_multicast
            or addr.is_reserved
            or addr.is_unspecified
        )
    )


def _getaddrinfo(host: str, port: int) -> list[str]:
    infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM, proto=socket.IPPROTO_TCP)
    return list(dict.fromkeys(str(i[4][0]) for i in infos))


resolve: Callable[[str, int], list[str]] = _getaddrinfo
_now: Callable[[], float] = time.monotonic
_resolvers = threading.BoundedSemaphore(8)


class _Watch:
    def __init__(self, seconds: float) -> None:
        self.deadline = time.monotonic() + seconds
        self.fired = False
        self._lock = threading.Lock()
        self._done = False
        self._sock: socket.socket | None = None
        self._timer = threading.Timer(seconds, self._fire)
        self._timer.daemon = True
        self._timer.start()

    def remaining(self) -> float:
        left = self.deadline - time.monotonic()
        if left <= 0 or self.fired:
            raise CimdError(TOO_SLOW)
        return left

    def arm(self, sock: Any) -> None:
        if not isinstance(sock, socket.socket):
            return
        with self._lock:
            self._sock = sock
        sock.settimeout(self.remaining())

    def tick(self, sock: Any) -> None:
        if isinstance(sock, socket.socket) and sock.fileno() != -1:
            sock.settimeout(self.remaining())

    def _fire(self) -> None:
        with self._lock:
            if self._done:
                return
            self.fired = True
            if self._sock is not None:
                with contextlib.suppress(OSError):
                    socket.socket.shutdown(self._sock, socket.SHUT_RDWR)

    def cancel(self) -> None:
        with self._lock:
            self._done = True
            self._sock = None
        self._timer.cancel()


class _PinnedHTTPS(http.client.HTTPSConnection):
    def __init__(self, ip: str, host: str, port: int, timeout: float) -> None:
        super().__init__(host, port, timeout=timeout, context=ssl.create_default_context())
        self._ip = ip
        self._sd_watch: _Watch | None = None

    def connect(self) -> None:
        watch = self._sd_watch
        sock = socket.create_connection(
            (self._ip, self.port), watch.remaining() if watch else self.timeout
        )
        try:
            ssock = self._context.wrap_socket(  # type: ignore[attr-defined]
                sock, server_hostname=self.host, do_handshake_on_connect=False
            )
        except BaseException:
            sock.close()
            raise
        self.sock = ssock
        if watch is not None:
            watch.arm(ssock)
        ssock.do_handshake()


def _connect(ip: str, host: str, port: int, timeout: float) -> Any:
    return _PinnedHTTPS(ip, host, port, timeout)


connect: Callable[[str, str, int, float], Any] = _connect
_cache: dict[str, tuple[float, ClientMetadata]] = {}
_failures: dict[str, tuple[float, str]] = {}


def clear_cache() -> None:
    _cache.clear()
    _failures.clear()


def _resolve_within(host: str, port: int, watch: _Watch) -> list[str]:
    if not _resolvers.acquire(blocking=False):
        raise CimdError("Too many client checks at once")
    box: dict[str, Any] = {}
    done = threading.Event()

    def _run() -> None:
        try:
            box["ok"] = resolve(host, port)
        except BaseException as exc:
            box["err"] = exc
        finally:
            _resolvers.release()
            done.set()

    threading.Thread(target=_run, daemon=True, name="cimd-resolve").start()
    if not done.wait(max(0.0, watch.deadline - time.monotonic())):
        raise CimdError(TOO_SLOW)
    if "err" in box:
        if isinstance(box["err"], OSError):
            raise CimdError("The client_id host could not be found") from None
        raise box["err"]
    return list(box["ok"] or [])


def _download(url: str) -> bytes:
    host, port, target = check_url(url)
    watch = _Watch(TIMEOUT)
    conn: Any = None
    try:
        addresses = _resolve_within(host, port, watch)
        if not addresses:
            raise CimdError("The client_id host could not be found")
        if not all(address_ok(a) for a in addresses):
            raise CimdError("The client_id URL points inside a private network")
        conn = connect(addresses[0], host, port, watch.remaining())
        if hasattr(conn, "_sd_watch"):
            conn._sd_watch = watch
        if hasattr(conn, "connect") and getattr(conn, "sock", None) is None:
            conn.connect()
        sock = getattr(conn, "sock", None)
        watch.arm(sock)
        conn.request(
            "GET",
            target,
            headers={
                "Host": host if port == 443 else f"{host}:{port}",
                "Accept": "application/json",
                "User-Agent": "Sourdough-OAuth/1",
                "Accept-Encoding": "identity",
                "Connection": "close",
            },
        )
        watch.tick(sock)
        resp = conn.getresponse()
        if watch.fired:
            raise CimdError(TOO_SLOW)
        if 300 <= resp.status < 400:
            raise CimdError("Redirects are not followed for client metadata")
        if resp.status != 200:
            raise CimdError(f"The client metadata document answered {resp.status}")
        ctype = (resp.getheader("content-type") or "").split(";", 1)[0].strip().lower()
        if ctype != "application/json" and not ctype.endswith("+json"):
            raise CimdError("The client metadata document is not JSON")
        read = getattr(resp, "read1", None) or resp.read
        chunks: list[bytes] = []
        total = 0
        while True:
            watch.tick(sock)
            chunk = read(8192)
            if watch.fired:
                raise CimdError(TOO_SLOW)
            if not chunk:
                break
            total += len(chunk)
            if total > MAX_BYTES:
                raise CimdError("The client metadata document is too large")
            chunks.append(chunk)
        return b"".join(chunks)
    except (OSError, http.client.HTTPException, ssl.SSLError):
        if watch.fired or time.monotonic() >= watch.deadline:
            raise CimdError(TOO_SLOW) from None
        raise CimdError("The client metadata document could not be fetched") from None
    finally:
        watch.cancel()
        if conn is not None:
            with contextlib.suppress(Exception):
                conn.close()


def parse(url: str, raw: bytes) -> ClientMetadata:
    try:
        doc = json.loads(raw)
    except (ValueError, RecursionError):
        raise CimdError("The client metadata document is not valid JSON") from None
    if not isinstance(doc, dict) or doc.get("client_id") != url:
        raise CimdError("The client metadata document client_id mismatch")
    if "client_secret" in doc or "client_secret_expires_at" in doc:
        raise CimdError("A client metadata document may not carry a client secret")
    uris = doc.get("redirect_uris")
    if not isinstance(uris, list) or not uris or len(uris) > MAX_REDIRECT_URIS:
        raise CimdError("The client metadata document lists no usable redirect_uris")
    if not all(redirect_uri_ok(u) for u in uris):
        raise CimdError("The client metadata document lists a disallowed redirect URI")
    raw_name = doc.get("client_name")
    name = raw_name.strip()[:NAME_MAX] if isinstance(raw_name, str) and raw_name.strip() else ""
    client_uri = doc.get("client_uri") if isinstance(doc.get("client_uri"), str) else None
    return ClientMetadata(
        client_id=url,
        client_name=name or (urlsplit(url).hostname or "MCP Client"),
        redirect_uris=tuple(uris),
        kind="cimd",
        client_uri=client_uri if client_uri and client_uri.startswith("https://") else None,
    )


def _bounded(cache: dict[str, Any], now: float) -> None:
    if len(cache) < CACHE_MAX:
        return
    for key in [k for k, v in cache.items() if v[0] <= now]:
        del cache[key]
    while len(cache) >= CACHE_MAX:
        del cache[next(iter(cache))]


def fetch(url: str) -> ClientMetadata:
    now = _now()
    hit = _cache.get(url)
    if hit is not None and hit[0] > now:
        return hit[1]
    failed = _failures.get(url)
    if failed is not None and failed[0] > now:
        raise CimdError(failed[1])
    try:
        client = parse(url, _download(url))
    except CimdError as exc:
        _bounded(_failures, now)
        _failures[url] = (now + FAIL_SECONDS, str(exc))
        raise
    _failures.pop(url, None)
    _bounded(_cache, now)
    _cache[url] = (now + CACHE_SECONDS, client)
    return client


def is_metadata_url(client_id: str) -> bool:
    return isinstance(client_id, str) and client_id.startswith("https://")
