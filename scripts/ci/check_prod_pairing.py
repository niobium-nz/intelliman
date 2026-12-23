"""IM-111/112. Validate a first PROD pairing candidate offline without contacting any service."""
import json
from pathlib import Path
import sys

from check_direct_model import check_pairing
import check_worker_parameters as bindings
import prod_standby
import standby_candidate as standby


LIMIT = 1024 * 1024


def model_bytes(path):
    with Path(path).open("rb") as stream:
        raw = stream.read(LIMIT + 1)
    bindings.require(0 < len(raw) <= LIMIT, "model size")
    return raw


def compare(standby_model, pairing_model, parameters, version):
    baseline, image = prod_standby.template(standby_model)
    candidate = json.loads(pairing_model, object_pairs_hook=bindings.unique)
    check_pairing(baseline.arm, candidate)
    bindings.check_prod_pairing(parameters, image=image, version=version)
    return {"environment": "PROD", "mode": "bootstrap", "image": image,
            "standbyTemplateSha256": standby.sha(standby_model),
            "pairingTemplateSha256": standby.sha(pairing_model), "operation": "offline-check"}


def main(args, stream, out, error):
    try:
        checked, candidate, version = args
        parameters = bindings.read(stream)
        result = compare(model_bytes(checked), model_bytes(candidate), parameters, version)
    except Exception:
        print("STOP - first PROD pairing inputs or model did not match. No operation was requested.", file=error)
        return 1
    print(standby.canonical(result), file=out)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:], sys.stdin.buffer, sys.stdout, sys.stderr))
