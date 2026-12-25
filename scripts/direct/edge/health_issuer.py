"""TEST native health signer using the existing Ubuntu system Python crypto.

The ordinary local issuer and Node-based legacy paths are unchanged. This
entrypoint invokes only its scoped health-mailbox consumer with the same
local keys, public pins, claim verification and private assertion pipe.
"""
from base64 import urlsafe_b64encode
import hashlib
import importlib.util
import json
from pathlib import Path
import sys

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa

HERE = Path(__file__).resolve().parent


def encode(raw):
    return urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def integer(value):
    if not isinstance(value, int) or value <= 0:
        raise ValueError("Invalid public RSA integer.")
    return encode(value.to_bytes((value.bit_length() + 7) // 8, "big"))


def crypto(**request):
    public = request["publicKey"].encode("ascii")
    key = serialization.load_pem_public_key(public)
    if not isinstance(key, rsa.RSAPublicKey) or key.key_size not in (2048, 3072, 4096):
        raise ValueError("Unexpected public RSA key.")
    pem = key.public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
    if pem != public:
        raise ValueError("Noncanonical public key.")
    spki = key.public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    if request["action"] == "public":
        numbers = key.public_numbers()
        return json.dumps({"kty": "RSA", "n": integer(numbers.n), "e": integer(numbers.e),
                           "kid": encode(hashlib.sha256(spki).digest()), "use": "sig", "alg": "RS256"},
                          separators=(",", ":")).encode("ascii")
    if request["action"] != "sign":
        raise ValueError("Unsupported key operation.")
    private = serialization.load_pem_private_key(request["privateKey"].encode("ascii"), password=None)
    if not isinstance(private, rsa.RSAPrivateKey) or private.public_key().public_numbers() != key.public_numbers():
        raise ValueError("Private key does not match the selected public pin.")
    signature = private.sign(request["data"].encode("ascii"), padding.PKCS1v15(), hashes.SHA256())
    return encode(signature).encode("ascii")


def main():
    if sys.argv[1:] != ["TEST"]:
        raise ValueError("Only the exact TEST health mailbox is supported.")
    spec = importlib.util.spec_from_file_location("intelliman_local_issuer", HERE / "local_issuer.py")
    issuer = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(issuer)
    issuer.crypto = crypto  # exact equivalent backend for this one consumer only
    return issuer.main(["TEST", "health-mailbox"])


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ValueError, TypeError, KeyError, OSError):
        sys.exit("Native TEST health signer unavailable; no assertion was published.")
