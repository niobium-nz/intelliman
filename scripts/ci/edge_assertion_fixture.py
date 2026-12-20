"""Disposable signing fixtures for offline TEST checks. No Azure issuer or accounts."""
import base64
import json
import subprocess
import time


def encode(value):
    return base64.urlsafe_b64encode(value).rstrip(b"=")


def openssl(*args, data=b""):
    return subprocess.run(["openssl", *args], input=data, capture_output=True, check=True, timeout=30).stdout


class DisposableIssuer:
    def __init__(self, parent, *, dedicated=False):
        self.keys = {}
        self.bindings = {}
        self.timestamp = int(time.time()) - 120
        for purpose in ("storage", "publisher"):
            # These test-only keys never enter either workload directory.
            key = parent.parent / ("synthetic-" + purpose + ".key")
            with key.open("xb") as file:
                key.chmod(0o600)
                file.write(openssl("genpkey", "-algorithm", "RSA", "-pkeyopt", "rsa_keygen_bits:2048"))
            self.keys[purpose] = str(key)
            public = parent / (purpose + ".pem")
            public.write_bytes(openssl("pkey", "-in", str(key), "-pubout"))
            public.chmod(0o400)
            url = f"https://issuer.invalid/intelliman-edge-test/{purpose}/" if dedicated else "https://issuer.invalid/TEST/"
            self.bindings[purpose] = {"issuer": url, "subject": "TEST_" + purpose}
        settings = parent / "bindings.json"
        settings.write_text(json.dumps(self.bindings))
        settings.chmod(0o400)

    def issue(self, purpose, *, header=None, raw=None, **override):
        self.timestamp += 1
        config = self.bindings[purpose]
        payload = dict(iss=config["issuer"], sub=config["subject"], aud="api://AzureADTokenExchange",
                       iat=self.timestamp, nbf=self.timestamp, exp=self.timestamp + 1800)
        payload.update(override)
        metadata = json.dumps(header or {"alg": "RS256", "typ": "JWT"}).encode()
        data = encode(metadata) + b"." + encode(raw or json.dumps(payload).encode())
        return data + b"." + encode(openssl("dgst", "-sha256", "-sign", self.keys[purpose], data=data))
