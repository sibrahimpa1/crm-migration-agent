"""Posting to a URL somebody typed into the settings. The host must resolve to public addresses only,
the connection goes to the address that was checked (so a second DNS answer can't redirect it), and
redirects are refused rather than followed."""
import http.client
import ipaddress
import socket
import ssl
from urllib.parse import urlsplit

from .jobs import Permanent

PRIVATE_NAMES = ("localhost", ".localhost", ".local", ".internal", ".lan", ".home.arpa")


def public(ip):
    a = ipaddress.ip_address(ip)
    a = getattr(a, "ipv4_mapped", None) or a
    return a.is_global and not a.is_multicast


def check_url(url):
    """(host, path) of an https URL that may be posted to, or ValueError saying what is wrong."""
    if not isinstance(url, str) or len(url) > 2000 or any(c <= " " or c == "\\" for c in url):
        raise ValueError("The URL has characters that aren't allowed.")
    try:
        u = urlsplit(url)
        port = u.port
    except ValueError:
        raise ValueError("The URL can't be read.")
    host = (u.hostname or "").rstrip(".")
    if u.scheme != "https" or not host:
        raise ValueError("The URL must start with https://.")
    if u.username is not None or u.password is not None:
        raise ValueError("Leave the user name and password out of the URL.")
    if port not in (None, 443):
        raise ValueError("Only port 443 is allowed.")
    try:
        literal = ipaddress.ip_address(host)
    except ValueError:
        # digits, hex and octal forms of an address (2130706433, 0x7f.1) are not names
        if "." not in host or host.endswith(PRIVATE_NAMES) or host.rsplit(".", 1)[1].isdigit() or host.rsplit(".", 1)[1].startswith("0x"):
            raise ValueError("The URL must point to a public host.")
    else:
        if not public(str(literal)):
            raise ValueError("The URL must point to a public host.")
    return host, (u.path or "/") + ("?" + u.query if u.query else "")


def resolve(host, lookup=socket.getaddrinfo):
    """One address to connect to. Every address the name has must be public."""
    try:
        found = [a[4][0] for a in lookup(host, 443, type=socket.SOCK_STREAM)]
    except OSError as e:
        raise ConnectionError(f"{host} doesn't resolve: {e}")
    if not found or not all(public(ip) for ip in found):
        raise Permanent(f"{host} resolves to an address that isn't public.")
    return found[0]


class _Pinned(http.client.HTTPSConnection):
    def __init__(self, host, ip, timeout):
        super().__init__(host, 443, timeout=timeout, context=ssl.create_default_context())
        self.ip = ip

    def connect(self):
        self.sock = self._context.wrap_socket(socket.create_connection((self.ip, 443), self.timeout), server_hostname=self.host)


def post(url, body, headers, timeout=10.0, lookup=socket.getaddrinfo, connect=_Pinned):
    """POST once. A timeout, 408, 429 or 5xx raises ConnectionError (worth a retry), anything else Permanent."""
    host, path = check_url(url)
    conn = connect(host, resolve(host, lookup), timeout)
    try:
        conn.request("POST", path, body=body, headers=dict(headers, **{"Content-Type": "application/json", "User-Agent": "ferry"}))
        status = conn.getresponse().status
    except (OSError, http.client.HTTPException) as e:
        raise ConnectionError(f"{host}: {type(e).__name__}")
    finally:
        conn.close()
    if 200 <= status < 300:
        return {"status": status}
    if status in (408, 429) or status >= 500:
        raise ConnectionError(f"{host} answered {status}")
    raise Permanent(f"{host} answered {status}" + ("; redirects aren't followed" if 300 <= status < 400 else ""))
