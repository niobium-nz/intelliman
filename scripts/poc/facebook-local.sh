#!/usr/bin/env bash
# Preserve the F07 entry point for the reviewed manual workflow.
set -euo pipefail
case ${2:---synthetic} in
    --synthetic|--live) exec bash scripts/poc/edge-local.sh "$@" ;;
    *) echo 'Expected --synthetic or --live' >&2; exit 2 ;;
esac
