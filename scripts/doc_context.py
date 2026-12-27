"""Read-only task guidance. Only the catalog and marked guide paragraphs supply output."""
import argparse
import fnmatch
import hashlib
import json
import re
import sys
from pathlib import Path

# The hook supplies the original absolute path. Avoid resolving the helper again.
ROOT = Path(__file__).absolute().parents[1]
BLOCK = re.compile(r"^<!-- rule:([a-z0-9-]+) -->\n(.+?)\n<!-- /rule -->$", re.M | re.S)


def catalog():
    docs = ROOT / "docs"
    routes = json.loads((docs / "routes.json").read_text(encoding="utf-8"))
    blocks = {}
    for route in routes:
        guide = route["guide"]
        path = (docs / guide).resolve()
        if docs not in path.parents or path.suffix != ".md":
            raise ValueError("Invalid guide location")
        if guide not in blocks:
            blocks[guide] = dict(BLOCK.findall(path.read_text(encoding="utf-8")))
        route["rule"] = " ".join(blocks[guide][route["id"]].split())
    return routes


def fingerprint(routes):
    return hashlib.sha256(json.dumps(routes, sort_keys=True).encode()).hexdigest()


def words(text):
    # StorageKey, storage-key and storage_key are equivalent.
    text = re.sub(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])", " ", text)
    return " " + " ".join(re.findall("[a-z0-9]+", text.lower())) + " "


def relative(path):
    path = path.replace("\\", "/")
    if path.startswith(ROOT.as_posix() + "/"):
        path = path[len(ROOT.as_posix()) + 1:]
    if Path(path).is_absolute() or ".." in Path(path).parts:
        return ""
    return path.removeprefix("./").casefold()


def lookup(routes, task="", paths=()):
    phrase = words(task)
    # File names in a prompt can identify a topic even before the first edit.
    named = re.findall(r"[.a-zA-Z0-9_/-]+\.(?:cs|csproj|razor|md|py|cjs|mjs|js|json|slnx|bicepparam|bicep|ya?ml|ps1|sh)\b", task)
    files = {relative(p) for p in [*paths, *named]} - {""}
    matches = []
    for route in routes:
        terms = [words(term) for term in route["terms"]]
        intent = max((len(t) for t in terms if t in phrase), default=0)
        targets = [f"docs/{route['guide']}", *route["tests"]]
        exact = bool(files.intersection(p.casefold() for p in targets))
        by_path = any(fnmatch.fnmatchcase(p, pat.casefold())
                      for p in files for pat in route["paths"])
        if exact or by_path or intent:
            matches.append((100 if exact else 50 if by_path else intent, route))
    return [route for _, route in sorted(matches, key=lambda pair: -pair[0])]


def render(matches, limit=None):
    if not matches:
        return "No direct match. Consult docs/README.md and verify the closest current guide and tests before editing."
    lines = ["Project design rules. Verify the relevant guide and regression checks before editing."]
    for index, route in enumerate(matches):
        refs = ", ".join(route["tests"])
        entry = (f"{route['title']} [{route['id']}] {route['rule']}\n"
                 f"Read docs/{route['guide']}#rule-{route['id']} | Check {refs}")
        if limit and sum(map(len, lines)) + len(entry) > limit:
            extra = ", ".join(r["id"] for r in matches[index:])
            lines.append(f"Also matched {extra}. Run scripts/doc_context.py with the intended paths for all rules.")
            break
        lines.append(entry)
    return "\n\n".join(lines)


def hook(routes, event):
    name = event.get("hook_event_name")
    if name == "UserPromptSubmit":
        matches = lookup(routes, task=event.get("prompt", ""))
    elif name == "PreToolUse" and event.get("tool_name") == "apply_patch":
        patch = event.get("tool_input", {}).get("command", "")
        paths = re.findall(r"^\*\*\* (?:Add File|Update File|Delete File|Move to): (.+)$", patch, re.M)
        # Relative edits from a nested working directory must match repository paths too.
        cwd = Path(event.get("cwd") or Path.cwd())
        matches = lookup(routes, paths=[str((cwd / p.strip()).resolve()) for p in paths])
    else:
        return {}
    if not matches:
        return {}
    return {"hookSpecificOutput": {"hookEventName": name, "additionalContext": render(matches, 4800)}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--task", default="", help="Short, non-sensitive task description")
    parser.add_argument("paths", nargs="*", help="Repo-relative code, test or guide paths")
    parser.add_argument("--hook", metavar="FINGERPRINT", help=argparse.SUPPRESS)
    args = parser.parse_args()
    routes = catalog()
    if args.hook:
        if fingerprint(routes) != args.hook:
            sys.exit("Guidance changed. Review and regenerate hooks before trusting them.")
        print(json.dumps(hook(routes, json.load(sys.stdin))))
    elif not args.task and not args.paths:
        parser.error("provide --task or paths")
    else:
        print(render(lookup(routes, args.task, args.paths)))


if __name__ == "__main__":
    main()
