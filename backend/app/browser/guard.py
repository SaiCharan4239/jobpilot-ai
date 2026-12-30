"""The only way out for the browser: a small proxy on this machine.

Application pages are strangers. Through this proxy they, their scripts and their redirects reach
public addresses only, never the database or anything else on the server's own network. In tests
it is the other way round: only this machine can be reached, so a test never meets an employer.
"""

import ipaddress
import logging
import select
import socket
import threading
from urllib.parse import urlsplit

from app.core.config import get_settings

log = logging.getLogger(__name__)
_IDLE = 120  # seconds


def _allowed(address: str) -> bool:
    ip = ipaddress.ip_address(address.split("%")[0])
    if get_settings().environment == "test":
        return ip.is_loopback
    return ip.is_global and not ip.is_multicast


def _connect(host: str, port: int) -> socket.socket | None:
    """Connect to exactly the address that was checked, so that DNS cannot change in between."""
    if get_settings().environment != "test" and port not in (80, 443):
        return None
    try:
        found = {str(i[4][0]) for i in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)}
        if not found or not all(_allowed(a) for a in found):
            return None
        for address in sorted(found, key=lambda a: ":" in a):  # IPv4 first
            try:
                return socket.create_connection((address, port), timeout=15)
            except OSError:
                continue
    except (OSError, ValueError):
        pass
    return None


def _pipe(a: socket.socket, b: socket.socket) -> None:
    a.settimeout(_IDLE)
    b.settimeout(_IDLE)
    while True:
        ready, _, _ = select.select([a, b], [], [], _IDLE)
        if not ready:
            return
        for source in ready:
            data = source.recv(65536)
            if not data:
                return
            (b if source is a else a).sendall(data)


def _serve(client: socket.socket) -> None:
    remote = None
    try:
        client.settimeout(30)
        head = b""
        while b"\r\n\r\n" not in head:
            chunk = client.recv(65536)
            if not chunk or len(head) > 256 * 1024:
                return
            head += chunk
        line, _, rest = head.partition(b"\r\n")
        method, target, version = line.decode("latin-1").split(" ", 2)
        if method == "CONNECT":
            host, _, port = target.rpartition(":")
            remote = _connect(host.strip("[]"), int(port))
        else:
            parts = urlsplit(target)
            remote = _connect(parts.hostname or "", parts.port or 80)
        if remote is None:
            client.sendall(
                b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\nConnection: close\r\n\r\n"
            )
            return
        if method == "CONNECT":
            client.sendall(b"HTTP/1.1 200 Connection established\r\n\r\n")
        else:
            path = target.split(parts.netloc, 1)[1] or "/"
            fields, _, body = rest.partition(b"\r\n\r\n")
            kept = [
                f
                for f in fields.split(b"\r\n")
                if not f.lower().startswith((b"proxy-", b"connection:"))
            ]
            # One request per connection, as the next one could be for another host.
            first = f"{method} {path} {version}".encode("latin-1")
            remote.sendall(b"\r\n".join([first, *kept, b"Connection: close"]) + b"\r\n\r\n" + body)
        _pipe(client, remote)
    except (OSError, ValueError):
        pass
    finally:
        client.close()
        if remote:
            remote.close()


class Guard:
    """Use as a context manager. `url` is the address of the proxy."""

    def __enter__(self) -> "Guard":
        self._socket = socket.create_server(("127.0.0.1", 0), backlog=128)
        self.url = f"http://127.0.0.1:{self._socket.getsockname()[1]}"
        threading.Thread(target=self._accept, daemon=True).start()
        return self

    def _accept(self) -> None:
        while True:
            try:
                client, _ = self._socket.accept()
            except OSError:
                return
            threading.Thread(target=_serve, args=(client,), daemon=True).start()

    def __exit__(self, *_: object) -> None:
        self._socket.close()
