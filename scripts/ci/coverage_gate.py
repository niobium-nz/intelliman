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
    rows = ["| Module | Covered lines | Coverage | Required |", "| --- | ---: | ---: | ---: |"]
    for module in modules:
        lines = module.findall("classes/class/lines/line")
        covered = sum(int(line.attrib["hits"]) > 0 for line in lines)
        total = len(lines)
        name = module.attrib["name"]
        if not total:
            raise ValueError(f"{name} has no measured lines")
        rows.append(f"| {name} | {covered}/{total} | {covered / total:.2%} | 80% |")
        if 100 * covered < 80 * total:
            failures.append(f"{name} needs at least 80% line coverage")
        combined_hits += covered
        combined_total += total

    rows.append(f"| Combined | {combined_hits}/{combined_total} | {combined_hits / combined_total:.2%} | 90% |")
    if 100 * combined_hits < 90 * combined_total:
        failures.append("Combined line coverage must be at least 90%")
    if failures:
        raise ValueError("\n".join(rows + failures))
    return "\n".join(rows)


if __name__ == "__main__":
    print(check(ElementTree.parse(sys.argv[1])))
