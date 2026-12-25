"""TEST native health signer using the existing Ubuntu system Python crypto.

The ordinary local issuer and Node-based legacy paths are unchanged. This
entrypoint invokes only its scoped health-mailbox consumer with the same
local keys, public pins, claim verification and private assertion pipe.
"""
from base64 import urlsafe_b64encode
import hashlib
import importlib.util
import json
import os
import re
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


def verify_controller(request):
    # One fixed read-only local check. No signer, assertion exchange, mailbox,
    # staged source activation, account, message or provider is touched.
    if not isinstance(request,str) or not re.fullmatch(r"g-[a-f0-9]{64}",request) or sys.platform!="linux" or os.getuid()==0:
        raise ValueError("Unexpected native TEST controller proof.")
    home=Path.home()
    if home!=Path("/home/intelliman-test"):
        raise ValueError("Unexpected native TEST owner.")
    ci=HERE.parents[1]/"ci"
    sys.path.insert(0,str(ci));sys.path.insert(0,str(HERE))
    from package_native_health import current_controller
    from native_edge_health import inspect
    from edge_control import checked_health
    root=home/".local/share/intelliman-native-health"
    controller=current_controller(root,HERE.parents[2])
    health=checked_health(inspect("TEST"),"TEST")
    if not health["allOwnedPodsStopped"] or health["additionalPodCount"]!=0 or health["graphFreeBytes"]<12_500_000_000:
        raise ValueError("Native TEST stopped health unconfirmed.")
    if current_controller(root,HERE.parents[2])!=controller:
        raise ValueError("Native TEST controller changed during self-check.")
    print(json.dumps({"schema":1,"requestId":request,"source":controller["source"],"manifestSha256":controller["manifestSha256"],
                      "health":health,"readOnly":True,"providerContact":False,"mutations":0},sort_keys=True),flush=True)
    return 0


def main():
    if len(sys.argv)==4 and sys.argv[1:3]==["TEST","--verify-controller"]:
        return verify_controller(sys.argv[3])
    guardian=sys.argv[1:]==["TEST","--guardian-mailbox"]
    if sys.argv[1:] != ["TEST"] and not guardian:
        raise ValueError("Only the exact TEST health mailbox is supported.")
    spec = importlib.util.spec_from_file_location("intelliman_local_issuer", HERE / "local_issuer.py")
    issuer = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(issuer)
    issuer.crypto = crypto  # exact equivalent backend for this one consumer only
    return issuer.main(["TEST", "guardian-mailbox" if guardian else "health-mailbox"])


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ValueError, TypeError, KeyError, OSError):
        sys.exit("Native TEST health signer unavailable; no assertion was published.")
