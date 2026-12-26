# Intelliman PR review and completion

The implementation agent owns delivery through review, fixes, merge and verification of the merged commit, within the user's authorization. A draft-only request or an explicit stop takes precedence. [IM-111 (#17)](https://github.com/niobium-nz/intelliman/issues/17) tracks CI and the later deployment work.

## Deliver a change

1. Start from current `main` on a `feature/<description>` branch. Check existing work and the workflow triggers. Link the actual GitHub issue and planning key. For normal delivery, push the feature branch and monitor [Intelliman verification](../.github/workflows/verify.yml) on that commit. A separate independent review must be conducted on every pushed PR head, including documentation, draft updates and fixes; repeat checks and review at every new SHA.
2. Create or reuse a ready PR into `main`. Record head SHA, test run, coverage and limits. Request `5he11` as reviewer using the explicitly authorized independent reviewer arrangement; verify assignment, eligibility and that the reviewer is not the implementation author. Never use the implementation agent to impersonate this reviewer.
3. Explicitly assign a separate independent [`pr_approver` agent](../.codex/agents/pr_approver.toml) for **exhaustive code review and exhaustive security review** of every exact pushed PR head, whether draft or ready. A draft review can identify findings; final approval requires a ready current head. Preferred configured/review model is `gpt-6.2-astra`, reasoning effort `ultra`; disclose the **actual** model and effort used, not a guessed or unverified name. If unavailable, record the real supported selection and reason before review. The independent reviewer receives PR URL, exact head and base, relevant diff/source, test runs and coverage/limitations, optional native findings, and outstanding concerns. It examines every changed file, matches the change to the user/issue intent, traces affected callers/dependencies and control-plane/data-plane paths across the repository, and independently validates evidence. Review coverage includes correctness/contracts, input and resource validation, observable behavior, failure/cancellation/retry/concurrency, durable ownership/recovery, API/authentication/authorization, credentials/secrets, trust boundaries, data privacy/integrity, dependency/security and supply-chain implications, permissions/workflows, deployment/rollback, tests and negative cases. Execute safe relevant tests when useful in isolated unprivileged review context; never use reviewer credentials to run candidate code. Document the actual reviewed scope, reproducible findings and any blind spots; exhaustive effort is not a guarantee no defect exists. OpenAI’s [code-review description](https://openai.com/index/introducing-upgrades-to-codex/) emphasizes repository context, dependency reasoning and behavioral validation; its [security review guidance](https://developers.openai.com/blog/building-security-review-into-your-sdlc-with-codex-security) emphasizes repository context and explicit threat-model boundaries. These guide the independent agent review; native execution is not required. A reviewer request or automated bot summary alone is not this review. Native automated Codex reviews are supplementary when present; do not require them to start or complete. Consider and resolve any actual findings from all reviewers, including native results.
4. The independent agent verifies the genuine separately authorized `5he11` identity via GitHub and records `APPROVE` or `REQUEST_CHANGES` against the exact inspected head only when justified. The formal approval body must disclose agent review, actual model and reasoning effort, evidence, code/security conclusions and remaining limitations. An approval is appropriate only after both code/security review pass with no unresolved concerns and the relevant CI checks are green. Include the structured receipt below; the implementation agent never submits its own review or reuses an approval on changed head. Verify resulting GitHub review author, state, commit and review URL.
5. Fix actionable findings and respond to threads. Every push changes the relevant reviewed head and restarts exhaustive review and verification, even when a PR is still draft or the push is only a fix. Do not rely on a previous review for a new head. Reuse a valid approval only on the unchanged reviewed head. Keep working while checks or reviews are pending. If a service, permission or decision blocks progress, record the attempted handoff, exact failure and remaining action.
6. Before merging, refresh the PR, reviewer eligibility, all required checks, current approval and resolved threads. Verify that current `main` is an ancestor of the tested head and that GitHub's proposed merge tree matches the tested tree. Respect the active rules, including any stricter ones. Squash merge through GitHub with the expected head SHA once authorized and all checks pass. Never push directly to `main`, bypass protections or fabricate status.
7. Verify the merged tree and monitor the `main` workflow at the resulting commit to a terminal result. Investigate failures through the same PR process. Report the PR, commit, checks and remaining limitations. Keep partially completed issues open.

## Independent review receipt and evidence

Use this versioned footer in the **formal** review body after substantive findings/evidence, replacing placeholders with the true reviewed head and actual executor details:

```text
<!-- intelliman-independent-review:v1 {"head_sha":"<exact 40 hex SHA>","model":"<actual model identifier>","reasoning_effort":"<actual effort>","review_depth":"exhaustive","code_review":"pass","security_review":"pass","unresolved_findings":0} -->
```

The required reviewer is the independent authorized `5he11` connection. The receipt is only evidence supplied by that actual reviewer; a PR comment, copied footer, author review, status claim, native bot review, stale or dismissed decision cannot substitute. Do not manufacture model/evidence. A reviewer who finds an issue requests changes, reports concrete evidence and never reports pass until the corrected exact head has been independently reviewed. This process was updated by owner direction on 26 December 2026; previous direct-push/no-review exceptions are withdrawn.

From a trusted checkout with an authenticated GitHub CLI:

```sh
python3 scripts/ci/check_reviews.py "$PR_NUMBER"
gh pr checks "$PR_NUMBER" --repo niobium-nz/intelliman
```

The checker reads exact current-head formal 5he11 review metadata and reports the disclosed model/effort. It does not independently prove the executor, permission, completeness of inspection, hidden security findings, resolved threads, CI or eligibility; the implementation agent still verifies those with the independent reviewer and GitHub. Optional `--supplementary-native` reports native automated evidence without making missing native receipts block delivery. Actual unresolved findings still block merge.

For local reproduction use the [pinned SDK and Aspire CLI](development/build-and-run.md), Coverlet console 10.1.1 on `PATH` and Python 3. The same commands run in Actions.

```sh
python3 -B -m unittest discover -s scripts/ci
bash scripts/ci/verify.sh
```

CI restores the locked graph, builds Release and runs the solution tests. Coverlet runs each suite again and merges results across Contracts, Core, Server and AppHost. Each module must reach 80% authored line coverage and the combined total must reach 90%. The job summary shows the tested commit, tree and per-module coverage. The artifact also includes the TRX files and merged coverage reports. Feature pushes test the actual head. PR events test GitHub's proposed merge. The main push checks the resulting commit.

## Repository settings and activation

- Native [Codex code-review settings](https://chatgpt.com/settings/code-review) may provide supplementary findings; native execution is no longer the required reviewer. No branch protection, credential or reviewer assignment override is authorized by this documentation. The independent agent review is mandatory on each exact ready head.
- After the **Verify Intelliman** job has run, an administrator can import [main.json](../.github/rulesets/main.json) in [GitHub Rulesets](https://github.com/niobium-nz/intelliman/settings/rules). Check existing rules first. The file targets `main`, prevents deletion and force pushes, requires linear history, squash PRs, one approval with stale dismissal, resolved threads and an up-to-date GitHub Actions check. It grants no bypass. Verify the active rules on GitHub. A committed JSON file alone changes no settings.
- Confirm the independent reviewer has sufficient repository permission before relying on a protected approval. Keep **Allow GitHub Actions to create and approve pull requests** disabled. The workflow has read-only contents permission and no approval, merge, cloud login or deployment step.
- The initial workflow requires independent review of the definition and the actual candidate results. Subsequent changes to these controls require the same scrutiny. The scaffold has no trusted deployed TEST check or PROD deployment. IM-111 adds those after the hosting prerequisites and reviewed activation. Keep the deployment checks distinct from this build.

The [Niobium framework](https://github.com/niobium-nz/Niobium/blob/6bf3005b73926acd6fc238ee62537134fe6596c4/docs/pr-approval-handoff.md) and [Invoicing](https://github.com/niobium-nz/Niobium.Invoicing/blob/974a435e3ac07896a0452df20d1731d50b137c53/docs/pr-approval-handoff.md) describe the shared review process.
