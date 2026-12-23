"""IM-111 (#17). Compare the four public environment-specific documents over HTTPS without an assertion or Azure login."""
from contextlib import closing
import http.client
import importlib.util
from ipaddress import ip_address, ip_network
import os
from pathlib import Path
import re
import socket
import ssl
import sys
from urllib.parse import urlsplit

SPEC = importlib.util.spec_from_file_location("local_issuer", Path(__file__).resolve().with_name("local_issuer.py"))
issuer = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(issuer)
require = issuer.require

# Python releases disagree on some IANA entries. Exclude special-purpose
# allocations, including globally routed anycast services, and Azure's platform IP.
SPECIAL = tuple(map(ip_network, (
    "0.0.0.0/8", "10.0.0.0/8", "100.64.0.0/10", "127.0.0.0/8", "168.63.129.16/32", "169.254.0.0/16",
    "172.16.0.0/12", "192.0.0.0/24", "192.0.2.0/24", "192.31.196.0/24", "192.52.193.0/24",
    "192.88.99.0/24", "192.168.0.0/16", "192.175.48.0/24", "198.18.0.0/15", "198.51.100.0/24",
    "203.0.113.0/24", "224.0.0.0/4", "240.0.0.0/4",
    "2001::/23", "2001:db8::/32", "2002::/16", "2620:4f:8000::/48", "3fff::/20",
)))
UNICAST_V6 = ip_network("2000::/3")


def address(host):
    # Resolve once. Pin the same public endpoint for all four requests.
    endpoints = []
    for family, _, _, _, target in socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM):
        ip = ip_address(target[0])
        require(family in (socket.AF_INET, socket.AF_INET6) and target[1] == 443
                and ip.is_global and not ip.is_multicast and not ip.is_reserved
                and not any(ip in block for block in SPECIAL)
                and (ip.version == 4 or (ip in UNICAST_V6 and ip.scope_id is None and not target[3])),
                "Expected public host.")
        endpoints.append((family, target))
    require(endpoints, "No issuer address.")
    return next((row for row in endpoints if row[0] == socket.AF_INET), endpoints[0])


class PinnedConnection(http.client.HTTPSConnection):
    """Connect to the checked address while verifying TLS against the original hostname."""
    def __init__(self, host, endpoint, context):
        super().__init__(host, timeout=10, context=context)
        self.endpoint = endpoint
        self.tls = context

    def connect(self):
        family, target = self.endpoint
        with socket.socket(family, socket.SOCK_STREAM) as raw:
            raw.settimeout(self.timeout)
            raw.connect(target)
            self.sock = self.tls.wrap_socket(raw, server_hostname=self.host)


def compare(response, expected, *, keys):
    require(response.status == 200 and not response.headers.defects, "Unexpected response.")
    types = ["application/json"]
    if keys:
        types.append("application/jwk-set+json")
    media, = response.headers.get_all("Content-Type", [])
    require(media.split(";", 1)[0].strip().lower() in types
            and re.fullmatch(r'[^;]+(?:;\s*charset\s*=\s*(?:utf-8|"utf-8"))?', media.strip(), re.I)
            and not response.headers.get_all("Content-Encoding"), "Expected uncompressed JSON.")
    lengths = response.headers.get_all("Content-Length", [])
    encodings = response.headers.get_all("Transfer-Encoding", [])
    require((not encodings and lengths == [str(len(expected))])
            or (not lengths and len(encodings) == 1 and encodings[0].lower() == "chunked"),
            "Unexpected document framing.")
    require(response.read(len(expected) + 1) == expected, "Unexpected public metadata.")


def verify(root):
    inputs = issuer.load()
    # Both URLs have already passed the local issuer's environment-specific path grammar.
    for role, binding in inputs[1].items():
        require(binding["issuer"] == root + role + "/", "Unexpected issuer root.")
    url = urlsplit(root)
    host = url.hostname
    require(host and not host.endswith((".invalid", ".localhost", ".local", ".test", ".example"))
            and host.split(".")[-1].isalpha(), "Expected an approved public issuer.")
    endpoint = address(host)
    context = ssl.create_default_context()
    require(context.check_hostname and context.verify_mode == ssl.CERT_REQUIRED, "Expected verified HTTPS.")
    for path, expected in issuer.public_files(inputs).items():
        # Never consult a remote jwks_uri, redirect, proxy, cookie jar or ambient login.
        with closing(PinnedConnection(host, endpoint, context)) as client:
            client.request("GET", url.path + path.as_posix(), headers={"Connection": "close", "Cache-Control": "no-cache"})
            with client.getresponse() as response:
                compare(response, expected, keys=path.name == "jwks")
    require(inputs == issuer.load(), "Private bindings or verification keys changed.")


def main(args):
    os.environ.pop("SSLKEYLOGFILE", None)
    os.environ.pop("EDGE_FEDERATION", None)
    try:
        require(len(args) == 2 and args[0] in ("TEST", "PROD") and os.getuid() != 0, "Expected explicit operator environment.")
        with issuer.scope(args[0]):
            verify(args[1])
        print(f"PASS - HTTPS returned the four expected {args[0]} issuer documents. No trust or sign-in attempted.")
        return 0
    except (Exception, KeyboardInterrupt):
        print("STOP - issuer hosting unconfirmed. Check the approved origin and public files privately.",
              file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
