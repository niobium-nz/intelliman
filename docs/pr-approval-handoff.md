# Intelliman PR review and completion

The implementation agent owns delivery through review, fixes, merge and verification of the merged commit, within the user's authorization. A draft-only request or an explicit stop takes precedence. [IM-111 (#17)](https://github.com/niobium-nz/intelliman/issues/17) tracks CI and the later deployment work.

## Deliver a change

1. Start from current `main` on a `feature/<description>` branch. Check existing work and the workflow triggers. Link the actual GitHub issue and planning key. For normal delivery, push the feature branch and monitor [Intelliman verification](../.github/workflows/verify.yml) on that commit. Investigate failures and repeat on each new head, including documentation pushes.
2. Create or reuse a ready PR into `main`. Record the head SHA, test run, coverage and limits in the PR. Request `niobium-nz` for review, or the owner-designated independent reviewer when `niobium-nz` is the author, using the authorized reviewer arrangement. Check the assignment and repository permission. Only an eligible reviewer can satisfy protected approval.
3. Inspect the native Codex code and security reviews, human reviews, inline threads and conversation comments. Confirm both native reviews completed on the current head. Investigate missing or failed receipts. If an automatic run is missing, use the authorized manual Codex review triggers and record that distinction. Inspect actual findings even when the public summary hides security details.
4. When a valid current approval is absent, explicitly invoke a separate [`pr_approver` agent](../.codex/agents/pr_approver.toml) for an independent decision. A reviewer request alone does not start that agent. Supply the PR URL, exact head and base SHAs, diff, run and artifact links, native receipts and outstanding concerns. The reviewer verifies its own authorized identity, inspects the evidence, then records `APPROVE` or `REQUEST_CHANGES` against that SHA when justified. The author must never switch accounts to review their own implementation. Verify the resulting GitHub author, state and commit.
5. Fix actionable findings and respond to threads. A changed head restarts verification and review. Reuse a valid approval on an unchanged head. Keep working while checks or reviews are pending. If a service, permission or decision blocks progress, record the attempted handoff, exact failure and remaining action.
6. Before merging, refresh the PR, reviewer eligibility, all required checks, current approval and resolved threads. Verify that current `main` is an ancestor of the tested head and that GitHub's proposed merge tree matches the tested tree. Respect the active rules, including any stricter ones. Squash merge through GitHub with the expected head SHA once authorized and all checks pass. Never push directly to `main`, bypass protections or fabricate status.
7. Verify the merged tree and monitor the `main` workflow at the resulting commit to a terminal result. Investigate failures through the same PR process. Report the PR, commit, checks and remaining limitations. Keep partially completed issues open.

## Inspect evidence

Run these commands from a trusted checkout with GitHub CLI authenticated. The first reads bot receipts and formal reviews. It fails on missing or stale evidence. It cannot establish permissions, hidden security findings, thread resolution, CI success or merge eligibility by itself.

```sh
python3 scripts/ci/check_reviews.py "$PR_NUMBER"
gh pr checks "$PR_NUMBER" --repo niobium-nz/intelliman
```

For local reproduction use the [pinned SDK and Aspire CLI](development/build-and-run.md), Coverlet console 10.1.1 on `PATH` and Python 3. The same commands run in Actions.

```sh
python3 -B -m unittest discover -s scripts/ci
bash scripts/ci/verify.sh
```

CI restores the locked graph, builds Release and runs the solution tests. Coverlet runs each suite again and merges results across Contracts, Core, Server and AppHost. Each module must reach 80% authored line coverage and the combined total must reach 90%. The job summary shows the tested commit, tree and per-module coverage. The artifact also includes the TRX files and merged coverage reports. Feature pushes test the actual head. PR events test GitHub's proposed merge. The main push checks the resulting commit.

## Repository settings and activation

- In [Codex code review settings](https://chatgpt.com/settings/code-review), select `niobium-nz/intelliman`, **All PRs** and **Every push**. Set security review to **All PRs** and **Whenever code review runs**. Verify both automatic receipts on a ready PR and again after a push. A manual run only verifies that specific request.
- After the **Verify Intelliman** job has run, an administrator can import [main.json](../.github/rulesets/main.json) in [GitHub Rulesets](https://github.com/niobium-nz/intelliman/settings/rules). Check existing rules first. The file targets `main`, prevents deletion and force pushes, requires linear history, squash PRs, one approval with stale dismissal, resolved threads and an up-to-date GitHub Actions check. It grants no bypass. Verify the active rules on GitHub. A committed JSON file alone changes no settings.
- Confirm the independent reviewer has sufficient repository permission before relying on a protected approval. Keep **Allow GitHub Actions to create and approve pull requests** disabled. The workflow has read-only contents permission and no approval, merge, cloud login or deployment step.
- The initial workflow requires independent review of the definition and the actual candidate results. Subsequent changes to these controls require the same scrutiny. The scaffold has no trusted deployed TEST check or PROD deployment. IM-111 adds those after the hosting prerequisites and reviewed activation. Keep the deployment checks distinct from this build.

The [Niobium framework](https://github.com/niobium-nz/Niobium/blob/6bf3005b73926acd6fc238ee62537134fe6596c4/docs/pr-approval-handoff.md) and [Invoicing](https://github.com/niobium-nz/Niobium.Invoicing/blob/974a435e3ac07896a0452df20d1731d50b137c53/docs/pr-approval-handoff.md) describe the shared review process.
