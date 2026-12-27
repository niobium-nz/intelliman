# How intelliman agents find and enforce design rules

Start at [AGENTS.md](../../AGENTS.md) and the [task index](../README.md). Use the same process on a new task, after resuming and when handing work to another agent.

<a id="rule-documentation"></a>

<!-- rule:documentation -->
Keep each current rule in one guide. Route task phrases, symbols, code paths and tests to it. Check the decision and actual implementation before editing. Preserve historical evidence and mark superseded guidance. Add a regression case for a missed decision. Regenerate the index, project declarations and hook fingerprints, then run the documentation tests.
<!-- /rule -->

## 1. Supply guidance before design and edits

Verify the repository, branch, target, revision and working tree. From the repository root use a short description without private values. Include the intended repository-relative paths once known.

```sh
python3 scripts/doc_context.py --task "Change reader and sender accounts"
python3 scripts/doc_context.py tests/Intelliman.Core.Tests/HostProfileTests.cs
```

The Edge reader and Dispatcher sender have separate account ownership. A Page-only Edge has no WAHA dependency. Check role composition and the applicable isolated tests before changing this boundary.

Read the returned sections, trace relevant source and check the named tests. State the rule, affected behavior and regression check in the plan or handoff. Repeat the lookup when paths change. If nothing fits, use the index and improve the route. Keep private records, account details and credentials out of prompts and logs.

On [supported Codex clients](https://developers.openai.com/codex/hooks/), inspect the [hook commands](../../.codex/hooks.json), [lookup](../../scripts/doc_context.py), [catalog](../routes.json) and marked paragraphs. Trust this checkout and approve its two hooks through the normal client controls after review. In the CLI use `/hooks`. The commands use Git, a POSIX shell and Python 3.10 or newer. The prompt hook runs before planning. The patch hook reads file headers from `apply_patch` and supplies newly matched rules. It cannot intercept shell writes. Both hooks are advisory. They use a local lookup, emit only reviewed guide and catalog text, and check the script and rule fingerprints. The approved command reads the helper once, verifies its SHA-256 digest and runs those same bytes. An edit to the helper or routed rules requires a fresh review. Inspect the diff before regenerating the commands and renewing trust.

[Instruction discovery](https://developers.openai.com/codex/guides/agents-md/) depends on the launch directory. In cloud sessions, delegated work or clients without trusted hooks, run the lookup explicitly or pass the results from the launcher. The CLI shows the full match list when a hook truncates it.

## 2. Give each decision one current home

Use [owner decisions](../06_Decisions_and_Conversation_Context.md) for intent, the [engineering index](README.md) and source for implementation, and dated receipts for the exact environment and revision verified. Link the relevant [planning key and issue](../backlog/ISSUE_INDEX.md). A historical test, a generated checklist and an operational authorization have different scopes.

In the owning guide add a stable anchor such as `<a id="rule-example"></a>`. Below it put a short paragraph between a standalone `<!-- rule:example -->` and `<!-- /rule -->`. Add the same unique ID, human title, guide relative to docs, ordinary task phrases and symbols, repo-relative file globs and concrete checks to [routes.json](../routes.json). A star spans directories. Use precise patterns. Avoid blanket matches and unrelated checks. The lookup combines matches across projects. Keep proposals and historical instructions out of active rules.

## 3. Enforce navigation and behavior in CI

[Documentation tests](../../scripts/ci/test_documentation.py) run in [the verification workflow](../../.github/workflows/verify.yml). They check guide ownership, source coverage, relevant matches, relative links, reachability, generated files and the hook command. [Project declarations](project-inventory.md) come from the project XML. Inspect the resolved graph separately. Add an executable regression test to the owning project when changing behavior. A route match cannot establish correctness or permission to operate a live service.

```sh
python3 -B scripts/generate_docs.py
python3 -B -m unittest discover -s scripts/ci -p test_documentation.py
git diff --check
```

[Design checks](../../scripts/ci/test_design_records.py) compare all original tracker numbers, bodies and requirement links with the versioned catalogue. They check dependency cycles, extracted diagrams and JSON examples. Run `python3 -B -m unittest discover -s scripts/ci` to include them. Recheck live issue status independently.

Review the complete diff, including generated commands. Exercise a matching task, a newly touched file and an unrelated request. When a miss occurs, fix the underlying guide or route and preserve the case in the suite. Follow the [review handoff](../pr-approval-handoff.md) for integration.
