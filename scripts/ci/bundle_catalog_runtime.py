"""Bundle the reviewed local CommonJS modules for Azure's private eval-based sidecar."""
from pathlib import Path
import sys

DIRECT = Path(__file__).resolve().parents[1] / "direct"
SENDER_VERSION = DIRECT.parent / "poc" / "sender-version.cjs"
MODULES = {"./guard.cjs": DIRECT / "guard.cjs", "../poc/sender-version.cjs": SENDER_VERSION,
           "./catalog-claim.cjs": DIRECT / "catalog-claim.cjs",
           "./catalog-worker.cjs": DIRECT / "catalog-worker.cjs",
           "./catalog-target-history.cjs": DIRECT / "catalog-target-history.cjs",
           "./group-admin-catalog.cjs": DIRECT / "group-admin-catalog.cjs",
           "./catalog-invitation.cjs": DIRECT / "catalog-invitation.cjs",
           "./catalog-worker-runtime.cjs": DIRECT / "catalog-worker-runtime.cjs",
           "./catalog-operator-runtime.cjs": DIRECT / "catalog-operator-runtime.cjs",
           "./catalog-pause-observer.cjs": DIRECT / "catalog-pause-observer.cjs"}


def bundle(entry):
    # Fixed source list, no external module downloads or caller-controlled JS evaluation.
    dependencies = ["./catalog-claim.cjs","./catalog-pause-observer.cjs",entry] if entry.endswith("operator-runtime.cjs") else [
        k for k in MODULES if not k.endswith(("operator-runtime.cjs","pause-observer.cjs"))]
    bodies = ["'use strict';", "const modules = new Map();", "const cache = new Map();"]
    for name in dependencies:
        bodies += [f"modules.set({name!r}, (module, require) => {{", MODULES[name].read_text(), "});"]
    bodies += [f"const entry = {{exports: {{}}}}; cache.set({entry!r}, entry);",
               "const load = name => { if (!modules.has(name)) return require(name);",
               "  if (!cache.has(name)) { const m = {exports: {}}; cache.set(name, m); modules.get(name)(m, load); }",
               "  return cache.get(name).exports; }; load.main = entry;",
               f"modules.get({entry!r})(entry, load);"]
    return "\n".join(bodies) + "\n"


def main(out):
    target = Path(out)
    target.mkdir(parents=True, exist_ok=True)
    for role in ("operator", "worker"):
        (target / f"catalog-{role}-bundle.cjs").write_text(bundle(f"./catalog-{role}-runtime.cjs"))


if __name__ == "__main__":
    main(sys.argv[1])
