# Intelliman · One-time project handoff to the operator Mac

18 December 2026 · [Project tracker](https://github.com/niobium-nz/intelliman/issues/1) · [IM-102](https://github.com/niobium-nz/intelliman/issues/8) · [IM-103](https://github.com/niobium-nz/intelliman/issues/9) · [IM-104](https://github.com/niobium-nz/intelliman/issues/10)

Take ownership of the project here. Work directly with the owner on this Mac. Keep the task, tests, GitHub work, live observations, cleanup and issue updates together. No return trip to the earlier cloud agent is needed. Start by checking the outstanding temporary grant. Work through routine engineering decisions yourself. Involve the owner only for a genuine blocker, a private operator action or a release decision. The owner declined another round of relaying instructions. This handoff grants no new WhatsApp approval.

## Establish the current state

- This is a dated checkpoint. Base future changes on current protected `main`. Keep this handoff branch separate. Preserve any local edits and use a fresh clone or worktree if needed. Check the signed-in GitHub identity without displaying tokens. Use the signed-in GitHub CLI and Azure CLI. Terminal and browser work can stay on this Mac. Read [AGENTS.md](../AGENTS.md), the [documentation index](README.md), [PoC evidence](evidence/core-poc.md), [release gates](05_Feature_Development_Plan.md) and [PR procedure](pr-approval-handoff.md).
- The last verified implementation is [`cf7d3db7f92d8fcdfb4354546851f9ec886753b7`](https://github.com/niobium-nz/intelliman/commit/cf7d3db7f92d8fcdfb4354546851f9ec886753b7). [Main CI](https://github.com/niobium-nz/intelliman/actions/runs/50261049307) passed 155 Python, 33 Node and 217 application tests with 99.73% authored line coverage. Compare newer commits, issues, recent workflow runs and live state before acting.
- Seven bounded checks passed. F01 covered the scaffold. F02 delivered one text and one captioned photo without duplicates. F03 recovered the linked sender. F04 covered the bounded ownership scenarios. F06 isolated the cloud roles. F07 selected ScrapeCreatorsPublic for CheckpointNZ. F08 validated local Reader B capture. **F05 is unproven. The MVP gate remains No-Go.** Never replay the completed posts or the synthetic F06 publication.
- Azure owns Sender A and its persistent session. Keep Reader B paused. Local Edge credentials from a different computer are not in Git. Do not copy private state, open a second sender process, re-pair either account, change group membership or wake the sender with health checks. Keep destination files, private receipts, approval data, QR codes, operator URLs, raw logs, identities and credentials out of GitHub and chat.
- Use the same Mac user, signed-in Azure CLI and Microsoft operator browser. The TEST scope is `rg-intelliman-test` in `westus2` in the Niobium subscription. GitHub uses environment `test` and OIDC on protected `main`. No client secrets, role expansion or billing changes. Prefer local tests, including for on-premises Edge. Actual Azure queue activation requires TEST. Leave PROD untouched.

Run these read-only checks first. Inspect the private Mac context and the [latest issue evidence](https://github.com/niobium-nz/intelliman/issues/9) before any writes. Never assume that this snapshot is still current.

```bash
repo=niobium-nz/intelliman
gh api user --jq .login
gh api "repos/$repo/branches/main" --jq '[.protected,.commit.sha]'
gh issue list -R "$repo" --state open --limit 100
gh pr list -R "$repo" --state open
gh run list -R "$repo" --branch main --limit 20 --json databaseId,workflowName,createdAt,status,conclusion
gh run list -R "$repo" --workflow azure-test-direct.yml --branch main --limit 100 --json databaseId,displayTitle,status,conclusion
```

## Close the first window before doing anything else in Azure

The [first approval](evidence/core-poc.md#first-live-queue-handoff) expired and was cancelled before any command or WhatsApp send. Detaching web ingress woke one replica with no scaler. [PR #89](https://github.com/niobium-nz/intelliman/pull/89) added guarded resumption. [PR #90](https://github.com/niobium-nz/intelliman/pull/90) allowed an isolated intermediate to stop. [Recovery](https://github.com/niobium-nz/intelliman/actions/runs/50259315127/job/155014060485) restored the observer and [it scaled down](https://github.com/niobium-nz/intelliman/actions/runs/50260522384/job/155017770375). [PR #91](https://github.com/niobium-nz/intelliman/pull/91) added conditional stop and read-only polling. Its combined path has only offline coverage.

**The first Azure Service Bus Data Sender grant has no automatic expiry.** [Preparation](https://github.com/niobium-nz/intelliman/actions/runs/50260625660/job/155018446991) still found send permission at 08:52:54 UTC. Only the original receipt-bound assignment on `intelliman-sb-test/dispatchpostcommand` for `intelliman-github-test` is in scope. Preserve the original group Contributor role, receiver, identity and both local receipts. The application approval and Azure permission are separate.

If a newer trial, second receipt, another operator or an uncertain prior write is present, reconcile that exact state first. Do not delete a grant by role name. The following block verifies the original local tools and **reads** the retirement plan. It performs no change.

```bash
(
  set -eu
  cd "$HOME/Downloads/Intelliman-TEST-F05-Window"
  printf '%s  SHA256SUMS\n' 6d0bffc1cf8ad07314ce02c4328fe1a7d2d6dc8e4bdc2aa33e016381af962ba8 | shasum -a 256 -c -
  shasum -a 256 -c SHA256SUMS
  /bin/bash run.sh plan-retire
)
```

If these checks pass and the first grant is still PRESENT for the cancelled trial, run this once. Skip it if already absent or removal was already requested. For an uncertain result use only the read-only check below. If the receipt is missing or anything differs, investigate locally without guessing or creating a replacement. The two private receipts are separate files under `~/Library/Application Support/Intelliman-TEST/`. Never print them.

```bash
cd "$HOME/Downloads/Intelliman-TEST-F05-Window" &&
  /bin/bash window.sh remove
```

```bash
cd "$HOME/Downloads/Intelliman-TEST-F05-Window" &&
  /bin/bash window.sh check-removed
```

Require **F05 GRANT REMOVED** before a new grant. If the original folder is missing, look for its original ZIP in Downloads or Trash and verify SHA-256 `29851ed6cdd453e1f9ff5a07bcad28ba0806b1aa85cb85a1fe7b095f1dc38121` before extracting privately. Never reconstruct a missing receipt. Do not leave the first grant active while waiting for the next trial.

## Prepare the Mac privately, without asking for another download

The original window helper and the working v3 sign-in folder should already be on this Mac. If only the first window helper is installed, the following **offline** block reproduces the five tested second-window executable and test files from those original files. It pins both the inputs and outputs. It only creates a new folder under Downloads and runs 23 mocked tests. It neither touches the receipts nor calls Azure. Use Bash with Python 3.9 or newer.

```bash
(
  set -eu
  umask 077
  cd "$HOME/Downloads"
  python3 -I -B - <<'PY'
from pathlib import Path
from hashlib import sha256
import stat

first = Path("Intelliman-TEST-F05-Window")
second = Path("Intelliman-TEST-F05-Window2")
original = {
    "queue_access.py": "045ea665df5cf0170d392127154a22fdf1b92f5739c878fc2f90b1803d71648d",
    "test_queue_access.py": "e0e457bec2f2a40401d93278e38dce0c51145b837a839cc9248445ab7d1b35e6",
    "run.sh": "ce0c016682cc50d61a1f12392f99bbe0653a91fb5f2c509e52670ba76654e767",
    "window.sh": "95019babf119854feafdb47f45f022deecbd5cacf2b8c657f20af33737a16668",
}
expected = {
    "prior_receipt.py": original["queue_access.py"],
    "queue_access.py": "eda1a3a3e21ea1bd51f7e7e5c7df8f5b6a41022c423882ea014613a1cd8c8216",
    "test_queue_access.py": original["test_queue_access.py"],
    "run.sh": "248d1c25d1bc4857c6dcf232e7ae409cf29f4aebbb6f7ae64f0053ed64845cd1",
    "window.sh": "f7cc3dd0639179d9af09533c58d7863f7b76d8de9591ce08c524212dcacb5ba8",
}

def checked(folder, hashes):
    if not stat.S_ISDIR(folder.lstat().st_mode):
        raise SystemExit("STOP unexpected folder")
    files = {}
    for name, digest in hashes.items():
        p = folder / name
        if not stat.S_ISREG(p.lstat().st_mode) or sha256(p.read_bytes()).hexdigest() != digest:
            raise SystemExit("STOP local helper mismatch")
        files[name] = p.read_bytes()
    return files

files = checked(first, original)
files["prior_receipt.py"] = files["queue_access.py"]
files["queue_access.py"] = files["queue_access.py"].replace(
    b"f05-publisher.json", b"f05-publisher-second.json")
marker = b'exec "$python" -B -I queue_access.py'
files["run.sh"] = files["run.sh"].replace(marker,
    b'if [ "$1" = "previous" ]; then\n    exec "$python" -B -I prior_receipt.py check-retired\nfi\n' + marker)
marker = b'        /bin/bash run.sh apply'
files["window.sh"] = files["window.sh"].replace(marker,
    b'        /bin/bash run.sh previous\n' + marker)
if {name: sha256(data).hexdigest() for name, data in files.items()} != expected:
    raise SystemExit("STOP second helper mismatch")
if not second.exists():
    second.mkdir(mode=0o700)
    for name, data in files.items():
        with (second / name).open("xb") as f:
            f.write(data)
    with (second / "SHA256SUMS").open("x") as f:
        for name, digest in expected.items():
            f.write(f"{digest}  {name}\n")
checked(second, expected)
PY
  cd Intelliman-TEST-F05-Window2
  shasum -a 256 -c SHA256SUMS
  /bin/bash run.sh test
)
```

If the second folder exists the block checks it without overwriting it. Never delete or rename a receipt to repeat a grant. Keep the helper folders outside the repository. Keep the prior sign-in setup and original `intelliman-test-destination.txt` private.

## Resume IM-103 F05 from this Mac

[Second preparation](https://github.com/niobium-nz/intelliman/actions/runs/50260625660/job/155018446991) verified the new approval page, both F06 consumers stopped, empty queues, scoped Dapr component, HTTPS, anonymous denials and the Microsoft challenge. It did **not** authorize, subscribe or send. The prepared public run is `a12c06fd-9ba6-45df-a4ca-9d301cf7fc71`. No Direct publication workflow appeared in the Actions history at transfer. Confirm again.

Read the [exact transition rules](development/apphost.md#switch-the-approved-run-to-the-private-worker), [publication procedure](development/apphost.md#observe-a-single-direct-publication) and [broker verification](development/apphost.md#check-broker-completion-independently). Run each action separately. Check protected main, the exact commit, the new run ID, first attempt, terminal status and sanitized job evidence before proceeding. A successful dispatch only submits the job. Do not rerun a workflow to determine what happened. If a result is unclear, inspect state and reconcile before another write.

Use this command pattern for **read-only** checks. For subsequent rows choose the named workflow and operation, including `-f queue_run="$trial"` only where indicated. Run `gh run watch "$run_id" -R "$repo" --exit-status` after identifying the exact run and setting `run_id`. Keep the shell variables in scope or set them again. Do not blindly execute a batch.

```bash
repo=niobium-nz/intelliman
trial=a12c06fd-9ba6-45df-a4ca-9d301cf7fc71
gh workflow run azure-test-activation.yml -R "$repo" --ref main -f operation=inspect-sender-replicas
```

Expect `queue approval`, that exact UUID and a running app. Use `inspect-sender` in the same workflow for queue settings, permission and empty-queue checks. Check for other clients, subscribers and active operations. If the mode or UUID differs, investigate before continuing. For a detached state use `inspect-paired-worker` with the corresponding public run. Do not prepare again over an active or uncertain trial.

### Private operator step

1. Verify the tooling and plan the timed steps before opening the page. Work directly with the owner if phone control, a Microsoft sign-in or the one-message decision requires them. The owner may defer. Keep both grants absent if they do. No generic request for permission to keep working is needed.
2. Wait until the owner intends to run this single TEST trial, can verify the destination and has a receiving phone available. Then run `/bin/bash window.sh grant` once in `~/Downloads/Intelliman-TEST-F05-Window2`. Require **F05 GRANT VERIFIED**. If propagation is pending, use only `/bin/bash window.sh check`. Verify the workflow's effective send permission with `inspect-sender`. A role assignment alone cannot establish delivery.
3. Use the working v3 opener below once. It verifies the helper files and checks the destination file format privately. If the folder is missing, look for the original `Intelliman-TEST-Sender-SignIn-v3.zip` with SHA-256 `54426e13c9906f65dec6a41c474b84355bb8652e913db3374f853a8fa3edca26`. Do not rerun setup.

```bash
(
  set -eu
  cd "$HOME/Downloads/Intelliman-TEST-Sender-SignIn-v3"
  printf '%s  SHA256SUMS\n' 28b91c4b6150263488385670e1987381ad63bcfaeee23ae08d03e3178459f838 | shasum -a 256 -c -
  shasum -a 256 -c SHA256SUMS
  python3 -I -B - <<'PY'
from pathlib import Path
import re, sys
p = Path.home() / "Downloads" / "intelliman-test-destination.txt"
try:
    if p.is_symlink() or not p.is_file():
        sys.exit("STOP - original destination file missing or linked")
    with p.open("rb") as f:
        data = f.read(83)
    if len(data) > 82 or not re.fullmatch(rb"test-sender-v1\.[0-9a-f]{64}", data.strip()):
        sys.exit("STOP - destination file format mismatch")
except OSError:
    sys.exit("STOP - destination file unreadable")
print("FILE FORMAT OK")
PY
  python3 -I -B sender_signin.py open
)
```

4. On **Sender A queue approval**, wait for linked status. Stop on a QR code, group picker, other mode or failed sign-in. Use the original destination file and select **Preview queued text**. In private, check the intended TEST group, member count, creation date if shown, actual membership, two owner-controlled admins and Sender A posting rights. Never guess who controls an account. The preview lasts two minutes. Require these exact two lines for the prepared run.

```text
Intelliman TEST · a12c06fd-9ba6-45df-a4ca-9d301cf7fc71
Kia ora 🌿
```

5. Only with fresh operator authorization for exactly that message and audience, use **Authorize one queued text** once. Wait for **Queue approval saved. No text sent by this page.** Record the click time in UTC. Immediately close the tab and keep it closed. The permit lasts 30 minutes from the click. A previous approval, preview, grant or this handoff never supplies that consent. On uncertainty, close the tab and reconcile without resubmitting.

### Complete the live check without sending instructions back to another agent

Use the [services](../.github/workflows/azure-test-services.yml), [activation](../.github/workflows/azure-test-activation.yml) and [Direct](../.github/workflows/azure-test-direct.yml) workflows on protected main. Keep unrelated senders and consumers stopped. Keep sufficient permit time for rollout, automatic scale-down, rechecks and actual delivery. Do not extend the permit or publish against an expired or cancelled run.

| Order | Workflow and operation | Input and required observation |
| --- | --- | --- |
| 1 | Activation · `inspect-sender-replicas` | No run input. Wait for the matching approval page to scale to zero. The first window took about 8½ minutes. Use management reads only. |
| 2 | Services · `detach-approval-worker` | `queue_run=$trial`. Verify removal of ingress and any conditional stop. This does not install the worker. |
| 3 | Services · `inspect-paired-worker` | Same run. Require offline approval, verified zero, no draining replicas. On conflicting reads, wait and inspect again. Never replay the previous write. |
| 4 | Services · `resume-offline-worker` | Same run. Only if approval is still valid and time remains. Verify the isolated private worker. Check it separately with `inspect-paired-worker`. The worker must be running and scale to zero automatically. A manual stop cannot prove this. |
| 5 | Direct · `inspect` | Same run. Require an enabled worker at zero, no ingress, correct receiver, Dapr and scaler, both F06 apps stopped, empty queues and correct publisher access. Never use operator HTTP as a wake-up. |
| 6 | Direct · `publish` | Same run. Only after all previous checks, valid private approval, time remaining and no prior attempt for the run. Dispatch **once**. Record exact run ID, UTC interval, callback and outcome. Never repeat even if a job fails, times out or loses logs. |
| 7 | Activation · `inspect-broker` | No run input. Set `window_start` to the UTC minute before publication, formatted `YYYY-MM-DDTHH:MMZ`. Wait for ten complete minutes. Repeat only the read for delayed metrics. |

**Cleanup is independent of metrics delay.** Promptly run `/bin/bash window.sh remove` in the **second** folder when publishing checks finish, the trial is cancelled or the permit expires. Verify `/bin/bash window.sh check-removed` using the same receipt. Report unresolved grants. If cancellation occurs before any publication, follow the documented recovery for the observed mode. Use `cancel-offline-worker` only for confirmed offline approval at zero. After a publication attempt, preserve the worker for reconciliation until work is accounted for. Once settled and automatically idle, follow `retire-paired-worker` and verify the read-only observer. The [recovery table](development/apphost.md#switch-the-approved-run-to-the-private-worker) specifies which observer operations require a blank input.

Capture versions, image pins, role isolation, zero-replica timestamps, ownership, reconnect, callback, delivery count, readiness wait, initial lock time, handoff, SUCCESS decision and actual settlement. The last settings were Dapr 1.16.4-msft.18, 60-second lock, 10 deliveries maximum, one handler, 60-second handler timeout and 20-second configured renewal. Remeasure them. A setting cannot prove renewal. Inspect renewal independently if processing reaches initial expiry. Correlate one incoming, outgoing and completed message, no abandonment or conflicting traffic, and a receiving phone showing exactly one correct copy. Empty queues or an accepted send alone are insufficient. Document any missing observations and keep F05 open if evidence is incomplete.

## Carry the project forward

- Record sanitized evidence, exact commits and links in [core PoC evidence](evidence/core-poc.md) and #9, #8, #10 and #1. Keep the first cancelled attempt separate. Close only satisfied criteria. Review Go, an explicitly approved narrower scope, or No-Go with the release owner in #10. Neither the current handoff nor passing CI unlocks MVP implementation or deployment.
- After an accepted Go, follow the [issue index](backlog/ISSUE_INDEX.md) and [dependency catalogue](backlog/intelliman_issue_catalogue.json). M1 is #11–#18. Keep reliability #19–#24, optional AI #25–#27, group administration #28–#30 and operations #31–#32 in their planned stages. Work through the authorized open issues, updating evidence and dependencies as you go. Keep production release and external membership changes separate.
- Keep public images on `docker.io/niobiumnz/intelliman`, with digest pins and no private configuration in layers. Keep TEST settings in the GitHub environment, shared constants at workflow level and the existing provider key in Actions secrets. Eight ScrapeCreators requests were recorded against the 100-credit allowance. F07 already passed. Avoid further credits unless a new proof requires them.
- Follow the [build guide](development/build-and-run.md), [verification workflow](../.github/workflows/verify.yml) and [AppHost guide](development/apphost.md). Check the SDK and tool pins on current main. At transfer the baseline was .NET 10.0.405, Aspire CLI 17.0.1 and Coverlet console 10.1.1. Keep restore locked. Run the Python and Node suites in the workflow and `bash scripts/ci/verify.sh` for code changes.
- For implementation use a fresh `feature/...` branch from current main and a ready PR. Check current-head CI, native code and security reviews and all threads. For author `niobium-nz`, request eligible reviewer `5he11` and invoke the separate `pr_approver` per repository rules. The Mac may lack the independent reviewer connection. Never self-approve or switch identities to bypass review. Report that specific limitation if it arises. Use a protected squash merge bound to the approved head, then verify merged tree and terminal main CI. Keep a concise project log so the owner never has to relay work between agents.
