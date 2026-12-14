"""Enforce the authored line thresholds on the merged Coverlet report."""

import sys
from xml.etree import ElementTree

MODULES = {"Intelliman." + name for name in ("Contracts", "Core", "Server", "AppHost")}


def check(report):
    modules = report.findall("packages/package")
    if len(modules) != len(MODULES) or {m.get("name") for m in modules} != MODULES:
        raise ValueError("Expected one coverage result for each Intelliman application module")

    combined_hits = combined_total = 0
    failures = []
    for module in modules:
        lines = module.findall("classes/class/lines/line")
        covered = sum(int(line.attrib["hits"]) > 0 for line in lines)
        total = len(lines)
        name = module.attrib["name"]
        print(f"{name} covered {covered}/{total} lines")
        if not total or 100 * covered < 80 * total:
            failures.append(f"{name} needs at least 80% line coverage")
        combined_hits += covered
        combined_total += total

    print(f"Combined coverage {combined_hits}/{combined_total} lines")
    if 100 * combined_hits < 90 * combined_total:
        failures.append("Combined line coverage must be at least 90%")
    if failures:
        raise ValueError("\n".join(failures))


if __name__ == "__main__":
    check(ElementTree.parse(sys.argv[1]))
