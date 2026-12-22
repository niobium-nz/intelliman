"""IM-112 (#18): a one-attempt TEST-only guard layered over the reviewed sender."""
from dataclasses import dataclass
import json
import re
import time


# The production and ordinary TEST guard remain byte-identical. Refuse to operate
# if their reviewed call site changes rather than inserting at an ambiguous point.
ANCHOR = "            const result = await (await vendor(path, 'POST', body, signal)).json();"
VALUE = re.compile(r"[a-f0-9]{64}\Z")
FIELD = {"selection", "caption", "photo", "expires"}


@dataclass(frozen=True)
class Trial:
    selection: str
    caption: str
    photo: str
    expires: int


def unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("Duplicate trial field.")
    return result


def parse(raw, operation, aliases, now=time.time):
    if not raw:
        return None
    if len(raw) > 512 or operation not in ("enable-worker-mode", "disable-worker-mode") or len(aliases) != 1:
        raise ValueError("Use one private TEST destination in an explicit trial transition.")
    data = json.loads(raw, object_pairs_hook=unique)
    if (not isinstance(data, dict) or data.keys() != FIELD or type(data["expires"]) is not int
            or not 0 < data["expires"] <= 4102444800
            or any(not isinstance(data[key], str) or not VALUE.fullmatch(data[key])
                   for key in ("selection", "caption", "photo"))):
        raise ValueError("Invalid TEST trial specification.")
    # Disable may reconcile an expired trial. Enable must have time for the
    # existing worker rollout but never arm a sender indefinitely.
    if operation == "enable-worker-mode" and not 60 <= data["expires"] - now() <= 1200:
        raise ValueError("TEST trial deadline outside its bounded window.")
    return Trial(**data)


def worker_model(model, trial):
    if trial is None:
        return model
    script = model["script"]
    if script.count(ANCHOR) != 1:
        raise ValueError("Reviewed sender call site changed.")
    addition = f"""
            const trialDigest = input => require('node:crypto').createHash('sha256').update(input).digest('hex');
            const trialUntil = {trial.expires} * 1000;
            if (path !== '/api/sendImage' || Date.now() >= trialUntil
                || trialDigest(body.caption) !== '{trial.caption}'
                || trialDigest(Buffer.from(body.file.data, 'base64')) !== '{trial.photo}') return fail(422);
            // The sender already owns this private Azure Files share exclusively.
            // Write and read back a durable reservation before the vendor request.
            // Keep it even if the vendor response or broker acknowledgment is lost.
            await exclusive('/mnt/sender/.page-trial-{trial.selection}', 'attempted');
            await owned();
            if (Date.now() >= trialUntil) return fail(422);
"""
    return {**model, "script": script.replace(ANCHOR, addition + ANCHOR)}
