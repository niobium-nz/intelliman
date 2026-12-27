# Exact combined source-draft authored coverage receipt

> **Historical record.** [Build the solution and check role startup](build-and-run.md). Check the [dated acceptance record](current-engineering-status.md) before relying on earlier status or running a procedure.

Source commit `8ebb2d22b2b6440baece3669dac267427ef6a693` · tree `883c570e9fffb2bd13db575804896d623e6e6c43`.

The independently rerun standard authored coverage gate passed, using .NET SDK 10.0.405, Aspire 17.0.1+81f56a6 and Coverlet 10.1.1.1+a84a5a9; original `scripts/ci/verify.sh` and `coverage_gate.py` byte hashes matched the remote source. No threshold or application behavior was changed. Core/Server used exact staged Niobium 91c778f1e0bcf6 and Niobium.AI 1127d058a2ec2ae source references with regenerated **local-only** audited locks; AppHost used its unchanged committed lock and no irrelevant source overrides. All three Release builds reported 0 warnings, 0 errors.

| Suite | Passed | Failed | Skipped |
| --- | ---: | ---: | ---: |
| Core | 150 | 0 | 0 |
| Server | 483 | 0 | 0 |
| AppHost | 56 | 0 | 0 |
| Total | 689 | 0 | 0 |

| Authored module | Covered / total | Coverage | Required |
| --- | --- | ---: | ---: |
| AppHost | 472 / 476 | 99.16% | 80% |
| Contracts | 355 / 362 | 98.07% | 80% |
| Core | 2984 / 3267 | 91.34% | 80% |
| Server | 4931 / 5490 | 89.82% | 80% |
| **Combined** | **8742 / 9595** | **91.11%** | **90%** |

Standard three-suite Coverlet merge and existing gate exited 0. Before substantive additional recovery, typed preprocessor, administrative and session-notice fixtures, independently measured combined baseline was 8450/9595 (88.07%). New coverage is meaningful tested behavior, not exclusion of authored lines or lower thresholds. The ordinary Direct build without optional AI source inclusion independently passed the entire unchanged gate as well. The AppHost lock remained committed; Core/Server used exact staged Niobium 91c778 only, with zero Niobium.AI entries in their asset graphs. All Release builds reported 0 warnings and 0 errors; 150/150 Core, 481/481 Server and 56/56 AppHost passed (687 total).

| Direct authored module | Covered / total | Coverage |
| --- | ---: | ---: |
| AppHost | 472 / 476 | 99.16% |
| Contracts | 355 / 362 | 98.07% |
| Core | 2984 / 3267 | 91.34% |
| Server | 4874 / 5444 | 89.53% |
| **Combined** | **8685 / 9549** | **90.95%** |

The same 90% combined and 80% per-module authored thresholds passed with no AI dependency, no altered exclusions and no local restore/package artifacts committed.

This proves synthetic source integration and the authored coverage criteria, not published-package locked hosted CI, a signed package/image, real broker/live controlled source acceptance or production promotion. No provider calls, data-plane Azure calls, memberships, messages or deployment by this verification. Main Direct compatibility patch separately passed hosted verification [51628026808](https://github.com/niobium-nz/intelliman/actions/runs/51628026808). Package locks and generated reports were not committed; only source and sanitized receipt are retained.
