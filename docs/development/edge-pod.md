# Stage the on-prem message monitor pod

<a id="rule-edge"></a>

<!-- rule:edge -->
Stage the stopped on-prem message monitor using only its own approved sources, existing publisher/media/storage scope, independently qualified role/environment-specific monitor image pin and local reader session if needed. No sender release, recipients, routing revision, deployment-configuration Blob or sender reference is required. Preserve the private settings identity and never start or replace an uncertain graph. Historical legacy staging is distinct.
<!-- /rule -->

**Implementation**  [stage_edge.py](../../scripts/direct/edge/stage_edge.py), [project_identity.py](../../scripts/direct/edge/project_identity.py), [EdgeIssuer.bicep](../../src/Intelliman.AppHost/EdgeIssuer.bicep)

**Checks**  [test_edge_staging.py](../../scripts/ci/test_edge_staging.py), [test_edge_projection.py](../../scripts/ci/test_edge_projection.py), [test_common_edge_issuer.py](../../scripts/ci/test_common_edge_issuer.py), [EdgeIdentityCommandTests.cs](../../tests/Intelliman.Server.Tests/EdgeIdentityCommandTests.cs)

[IM-111 (#17)](https://github.com/niobium-nz/intelliman/issues/17) covers this on-premises deployment. The [staging command](../../scripts/direct/edge/stage_edge.py) creates a stopped pod. Only the Server watches sources. Dapr publishes to the Basic queue. The optional reader owns its local authentication volume. There is no cloud sender account on Edge.

Begin with the [independent monitor and sender design](independent-roles.md). Historical combined private deployment preparation is retired. Existing outbox/history/preprocessing settings remain legacy-only until independently adapted; see the [historical durable TEST projection](edge-durable-staging.md). The identity and Mac procedures below do not confer native installation authority.

## Before staging

Use a dedicated rootless Linux amd64 Podman user per environment. Keep the user, [secrets](https://docs.podman.io/en/latest/markdown/podman-run.1.html), volumes and networking separate. Use a current Podman with pasta, [secret inspection](https://docs.podman.io/en/latest/markdown/podman-secret-inspect.1.html), absolute secret mount targets and the `nocreate` named volume option. No ports are published. Restrict access to the Podman socket, pod network, process environments and secret store to the privileged operator. Local administration of this pod grants access to its credentials.

1. Check out the reviewed release in an owner-controlled directory. Install the [pinned Linux daprd](build-and-run.md#isolated-dapr-transport-probe) in its own trusted location with mode 0755. Allow container reads of this binary and the selected component file under the host security policy. Preserve their paths while the pod exists.
2. Preload the independently qualified monitor `docker.io/niobiumnz/intelliman@sha256:...` release into the local image store. New `SourcePublicationV3` staging requires its selected protected role-local `scripts/ci/monitor-release-test.json` or `scripts/ci/monitor-release-prod.json`. The exact reviewed record has `role="monitor"`, matching `environment` (TEST or PROD), `queueContract="SourcePublicationV3"`, and the existing `source`, `run`, `attempt`, `image`, `image_id` release identity fields. A genuine independent checked-image publication and reviewed monitor pin must supply these records; this source change does **not** invent a qualified pin. Missing or mismatched record refuses before any host create. No fallback to the sender catalog or generic historical release. The stager [inspects the local image](https://docs.podman.io/en/latest/markdown/podman-image-inspect.1.html) for the recorded image ID, Linux amd64 platform and independent-publication capability before private settings. Only explicitly historical v1/v2 staging without the new contract continues its previous [legacy TEST record](../../scripts/ci/direct-release.json) / [catalog](../../scripts/ci/catalog-release.json) validation. A matching record alone does not authorize deployment. For reader profiles also preload the exact NOWEB 2026.11.1 digest in the staging command. Verify the pod infrastructure image is installed.
3. For base Direct, verify the environment's two [application tables and media container](direct-storage.md) and the existing `dispatchpostcommand` queue. Give the Edge storage identity scoped data access for Table reads and writes and media uploads. For this base profile give a separate Dapr identity Data Sender on that queue only. Review the [additional queue scope](edge-durable-staging.md) separately for preprocessing. Do not reuse a deployment, dispatcher or PoC identity.
4. Check the selected [TEST](../../scripts/direct/edge/test/queues.yaml) or [PROD](../../scripts/direct/edge/prod/queues.yaml) component. These [Service Bus settings](https://docs.dapr.io/reference/components-reference/supported-pubsub/setup-azure-servicebus-queues/) scope the publisher to the matching app ID and queue. Entity management is disabled. The component explicitly selects the [workload identity provider](https://github.com/dapr/components-contrib/blob/v1.19.3/common/authentication/azure/auth.go).
5. For a reader, verify the existing, dedicated, local named volume and account. Its name is `intelliman-edge-test-reader-auth` or `intelliman-edge-prod-reader-auth`. It must support local file locking. Confirm there is no other owner. Do not attach an experimental volume, automatically create a missing volume or copy a session between environments. Only a new installation needs [offline reader preparation](reader-capture.md#prepare-a-new-stopped-reader) before staging.

## Private inputs

Provision Podman secrets privately under the exact prefix `intelliman-edge-test-` or `intelliman-edge-prod-`. Use a protected source on stdin, without shell tracing, command-line values or trailing newlines. Verify each binding and its contents privately before starting. Staging checks that all required secrets exist. It reads only the settings payload into memory for the route check. It never prints that payload. Keep command tracing off.

| Suffix | Required by | Contents |
| --- | --- | --- |
| `settings` | Server | Private JSON with an `Intelliman` section for the selected monitor sources and explicit queue contract only |
| `storage-tenant`, `storage-client` | Server | Storage workload tenant ID and client ID |
| `bus-tenant`, `bus-client` | Dapr | Publisher workload tenant ID and client ID |
| `pages-key` | Pages | ScrapeCreators API key |
| `reader-key`, `reader-key-hash` | Reader | Private API key for Server and its matching `sha512:` prefixed hex digest for WAHA |
| `reader-hook`, `reader-operator` | Reader | Shared webhook HMAC key and a separate Server-only operator credential |

Use the [independent monitor example](../examples/mvp-edge-settings.illustrative.json), with one top-level `Intelliman` section and `Relay:QueueContract=SourcePublicationV3`. Supply the selected owned source identities and own Page or WhatsApp reader settings only. Do not supply sender routes, shared routing revision or sender references. Keep account IDs, watched group addresses and source settings out of shell history. Use one webhook path, with session-specific hooks and the NOWEB message store disabled.

Use ordinary nested JSON with ASCII keys, one spelling per field and no colon in a key. The check rejects duplicate paths including case variants. The monitor stager validates selected source settings and the new independent-publication capability marker of the independently reviewed image. It mounts the inspected private settings by full Podman secret ID and rechecks its identity. This mode never calls the old `ROUTING_REFERENCES` reader. An earlier installed v1/v2 configuration remains an explicitly separate historical compatibility path; do not use or replace it to sidestep its existing acceptance or custody gates.

The **pure prospective TEST logical roster projection** in [stage_edge.py](../../scripts/direct/edge/stage_edge.py) can derive only one case-preserving Facebook Page logical source key and one WhatsApp reader logical source key from already independently supplied and allowed bounded original owner-private monitor settings. It reuses the existing independent monitor physical-source validator, exact externally selected TEST/both profile and separately selected owning reader identity, rejects extra/ambiguous source keys, historical trial/legacy/sender settings or incompatible .NET paths, and exposes no raw Page ID, reader account/group address, settings body or credentials. This private candidate records no actual role ownership, settings custody, currentness, approval, provider membership or authorization. It does not change the actual `checked_settings`/native stopped-stage route or establish a new private settings read/export. Current actual logical roster remains unavailable: only independently allowed current owning-role metadata or the existing genuinely admitted native stage may later supply it, independently of any sender installation or operation. The separately decided TEST sender destination mapping belongs to the sender, not this monitor projection.

## Prepare the Edge identities

The [AppHost template](../../src/Intelliman.AppHost/EdgeIdentities.bicep) separates storage from publishing in each environment. To review the TEST definition locally, export into a new empty directory.

```sh
dotnet run --project src/Intelliman.AppHost -- --export-azure-model "$PWD/artifacts/edge-identities-test" \
  --environment TEST --prefix intelliman --location westus2 --include-edge-identities
```

This export contains only the identity template and its model description. It creates no Azure resources. A separate PROD export uses different names. There is no PROD operation in the [TEST services workflow](../../.github/workflows/azure-test-services.yml).

Run the workflow on protected main and leave the queue run blank. The environment is fixed to TEST. The [bootstrap](../../scripts/ci/azure_edge_identities.py) pins the Linux Bicep output and verifies the subscription, group and region.

1. Run `validate-identities`. For a new pair, require a successful provider validation and a preview of exactly two creates. An existing matching pair is a read-only result. A partial pair, unexpected purpose or existing federation stops this bootstrap.
2. Only for the two expected creates, run `provision-identities` once. It repeats validation, checks for a prior deployment and inventories again before submitting one incremental deployment. It verifies distinct client and principal identifiers in the expected tenant and checks both federation lists. No identifiers are printed.
3. If a response is lost or the result is unclear, use only `check-identities` and inspect deployment history. Never retry a write to resolve uncertainty. Check permissions separately in Azure before configuring access.

The template defines no role assignment, client secret or federated credential. Use the [separate administrator preview](deployment-inputs.md#preview-the-missing-test-role-assignments) to check the missing TEST data roles. Use the [TEST federation preview](deployment-inputs.md#preview-the-two-test-edge-bindings) before establishing the two trusts. After trust is configured, use the issuer and access checks below. The bootstrap intentionally rejects already federated identities. Never remove a trust relationship to make this check pass.

## Project the two Azure identities

Use an approved host issuer that can supply and refresh two short-lived workload assertions. Each identity needs its own [federation binding](https://learn.microsoft.com/en-us/entra/workload-id/workload-identity-federation-considerations) with the intended issuer, exact workload subject and Azure token exchange audience. Use distinct subjects per role and environment. Keep GitHub deployment credentials out of both containers. The issuer, trust configuration and role assignments are external prerequisites. Use the [private Edge binding check](deployment-inputs.md#check-private-edge-bindings) to compare both intended identities with the TEST inventory before changing any credential. No live issuer or data access has been verified by the staging checks.

Set `INTELLIMAN_EDGE_IDENTITY_ROOT` to a trusted, absolute, canonical path on a private runtime filesystem. If unset, staging uses `XDG_RUNTIME_DIR`. The root must survive for the life of the pod. Use a private directory named for the pod beneath it, owned by the rootless Podman user with mode `0700`. For TEST the paths relative to the root are listed below. For PROD use `intelliman-edge-prod` on its separate host account.

| Path | Only consumer | Azure permission scope |
| --- | --- | --- |
| `intelliman-edge-test/storage/token` | Server | The two application tables and private media container |
| `intelliman-edge-test/bus/token` | Dapr | Publish only to `dispatchpostcommand` |

1. Have the same host user create the two leaf directories with mode `0711` or `0755`. Keep only the corresponding `token` file in each at staging. The private parent prevents access by other host users. Neither directory is mounted into the reader.
2. Configure the issuer to install each assertion as a regular file with mode `0400`, owned by UID 1654 **inside** the [rootless user namespace](https://docs.podman.io/en/latest/markdown/podman-unshare.1.html). Use the same Podman user and UID mapping that will run the pod. Check ownership and permissions with `podman --remote=false unshare stat -c '%u:%a' "$file"`. Expect `1654:400`. Never print the assertion or pass it in an argument.
3. Refresh before expiry by atomically renaming a prepared replacement file onto `token` on the same filesystem. Preserve the directories, UID and mode. Each process sees just its own directory mounted read-only at `/run/intelliman-identity`. The SDK can reopen the path on refresh. Replacing a whole directory would leave the existing bind mount pointing at the old directory.
4. Each container gets its own `AZURE_TENANT_ID`, `AZURE_CLIENT_ID` and `AZURE_FEDERATED_TOKEN_FILE`. The Server constrains [Azure.Identity](https://learn.microsoft.com/en-us/dotnet/azure/sdk/authentication/credential-chains) to `WorkloadIdentityCredential`. The Dapr component selects only `workloadidentity`. Staging no longer consumes `bus-key` or `storage-key`. It checks file metadata without reading the assertions. Verify actual token exchange, renewal and scoped access separately before activating an approved source.

### Optional local TEST issuer

For [IM-111 (#17)](https://github.com/niobium-nz/intelliman/issues/17), the [local issuer](../../scripts/direct/edge/local_issuer.py) can supply the host assertions on the operator Mac or on a dedicated Linux host. An existing approved issuer can continue to use the private pipe directly. The local option requires Python 3.11 or later, Node.js 22 or later, OpenSSL 3 or later and a trusted checkout and executable search path. Use the non-root operator account. Keep all mounts, inputs and temporary files on a private host. The operator account controls both roles. Separate keys limit the trust associated with each key, but cannot protect one role from a compromised host.

#### Prepare and compare the public files offline

1. Set up the private parent with `bindings.json`, `storage.pem` and `publisher.pem` as described under [assertion installation](#install-or-refresh-a-test-assertion). Choose separate subjects. For this option use a single controlled HTTPS origin with two distinct paths ending in `/intelliman-edge-test/storage/` and `/intelliman-edge-test/publisher/`. Keep the trailing slash in each binding. For an offline rehearsal use `https://issuer.invalid/intelliman-edge-test/storage/` and its publisher counterpart with disposable keys.
2. Use two different RSA public keys in canonical SPKI PEM form with LF endings. The [key helper](../../scripts/direct/edge/issuer-key.cjs) accepts 2048, 3072 or 4096 bits. Confirm both pins independently. The public document step can run without access to either private key.
3. Set `METADATA_DIR` to a new, empty, absolute, canonical, operator-owned directory with mode `0700` outside the checkout, credential directories, federation receipts and runtime mounts. Keep its root dedicated to the single public tree. Even a hidden sibling file fails comparison. Run the following commands from the repository root.

```sh
python3 -I -B scripts/direct/edge/local_issuer.py TEST prepare "$METADATA_DIR"
python3 -I -B scripts/direct/edge/local_issuer.py TEST compare "$METADATA_DIR"
```

Preparation creates a new `intelliman-edge-test` tree and refuses to overwrite it. Each role has one [discovery document](https://azure.github.io/azure-workload-identity/docs/installation/self-managed-clusters/oidc-issuer/discovery-document.html) at `.well-known/openid-configuration` and one public key set at `openid/v1/jwks`. Each key set contains only that role's verification key. The subject stays private. Comparison checks the exact tree and bytes. Preserve any incomplete tree privately and reconcile before preparing a fresh one.

#### Dedicated Azure TEST hosting

[IM-111 (#17)](https://github.com/niobium-nz/intelliman/issues/17) can use a separate HTTPS Blob account instead of changing the application media account or registering a domain. The [AppHost definition](../../src/Intelliman.AppHost/TestIssuer.bicep) has no credentials and defines no permissions or trust. Export it alone, into a new empty directory:

```sh
dotnet run --project src/Intelliman.AppHost -- --export-azure-model "$MODEL" --environment TEST --prefix intelliman --location westus2 --include-test-issuer
```

Provisioning is off unless explicitly enabled in `rg-intelliman-test`, West US 2. The name starts with `imtedgeoidc` and is derived from that group's resource ID. Require an empty default preview and a provision-enabled provider preview with exactly two creates: a new dedicated Standard LRS account and its `intelliman-edge-test` container. Do not repurpose an existing account or deploy if the plan includes a modification, deletion or any other resource. Use the account's Azure-reported HTTPS Blob endpoint, not a guessed hostname. The container allows anonymous GET of a known document, not anonymous listing or writes. Shared key authorization is off. No application queues, media containers, WhatsApp sessions or production resources belong here.

The only blobs to publish, after preparing and comparing the four approved public bytes, are `storage/.well-known/openid-configuration`, `storage/openid/v1/jwks`, `publisher/.well-known/openid-configuration` and `publisher/openid/v1/jwks`. Use Entra authorization, create-only uploads, `application/json` without compression, and check each readback before establishing trust. Do not upload an entire directory, replace existing blobs, open the application storage account, or upload private keys, subjects, bindings, tokens, QR codes, logs or media. Stop and inspect privately on an unexpected existing blob or uncertain upload. Check exclusive administrative control separately. The direct application stays paused until the independent checks below pass.

#### Verify the hosted TEST issuer

A real issuer requires approval for the HTTPS location and exclusive administrative control of all four public documents. Never make the application storage account, private media or any credential directory public. Publishing and [establishing trust](deployment-inputs.md#install-the-first-test-edge-trust-pair) are separate operations.

After authorized hosting, take `TEST_ISSUER_ROOT` from the approved inventory. Use the full public HTTPS prefix ending in `/intelliman-edge-test/`, including the trailing slash. Leave off the role and file name. Use the same private parent, bindings and public pins as for offline comparison. The [host check](../../scripts/direct/edge/check_issuer_host.py) needs no signing keys, token or Azure login.

```sh
python3 -I -B scripts/direct/edge/check_issuer_host.py TEST "$TEST_ISSUER_ROOT"
```

The check first compares both local issuer URLs with the supplied prefix. It resolves the host once and uses one public address for the four requests. The entire lookup fails if any answer is private, falls within a special-purpose [IPv4](https://www.iana.org/assignments/iana-ipv4-special-registry/) or [IPv6](https://www.iana.org/assignments/iana-ipv6-special-registry/) allocation or targets the [Azure platform address](https://learn.microsoft.com/en-us/azure/virtual-network/what-is-ip-address-168-63-129-16). It checks the [TLS certificate and hostname](https://docs.python.org/3/library/ssl.html#ssl.create_default_context) on each connection. It uses direct HTTPS on port 443 without cookies, credentials, redirects or a proxy.

Require four HTTP 200 responses with the exact exported bytes. Serve uncompressed `application/json` with a content length or chunked transfer. Key sets may also use `application/jwk-set+json`. The checker builds each path locally and ignores URLs in remote responses. It rechecks the local bindings and pins after reading the last file.

On failure, keep the workloads stopped. Check the approved prefix, certificate, response format and both published key sets privately. For independent download, retrieve only the four approved paths over verified HTTPS without redirects. Use a separate private tree with mode `0700` directories and `0600` or `0400` files, then run `compare` on it.

A pass covers one endpoint from this host at the time of the check. Verify administrative control, identity trust, Entra exchange and renewal separately. The command makes no changes to the issuer, the local files or Azure.

#### Check signing and supply a single assertion

Use this option only on an approved signing host. Keep one dedicated operator-owned `$HOME/.intelliman-test-issuer` directory at mode `0700`, separate from the checkout, metadata tree and runtime parent. The files `storage.key` and `publisher.key` are the corresponding single-link RSA private PEM keys with mode `0400` or `0600`. The helper expects software keys it can open without an interactive passphrase. Keep them on encrypted private storage. Never copy signing keys into the pod. If the host cannot protect both signing keys, use the external issuer path.

```sh
python3 -I -B scripts/direct/edge/local_issuer.py TEST check
```

This offline check signs and discards a fresh ten-minute assertion for each role. The host verifies the [RS256 signature](https://learn.microsoft.com/en-us/entra/workload-id/workload-identity-federation-considerations), audience, lifetime, issuer and subject. The tool passes assertions directly to the projection code or through private standard input to the listed helpers. Use one operation at a time after satisfying the linked prerequisites.

| Arguments after `local_issuer.py TEST` | Existing operation |
| --- | --- |
| `project ROLE install` or `project ROLE refresh` | [Linux projection](#install-or-refresh-a-test-assertion) for `storage` or `publisher`. Run one projection at a time. |
| `maintain` | [Foreground renewal on Linux](#renew-both-test-assertions-on-linux) for two installed assertions |
| `signin ROLE CHECK_SHA256` | [Mac sign-in](#check-test-edge-sign-in-on-the-operator-mac) for one role after verified trust and access |
| `verify-storage CHECK_SHA256` | [Mac storage trial](#check-the-same-test-storage-from-the-operator-mac) with conditional writes, only in the approved window |
| `inspect-storage CHECK_SHA256 RUN_ID` | Read-only reconciliation of a prior storage trial. Preserve the original ID and never repeat an uncertain write. |

The local profile trusts one key per role. Plan a separate coordinated rollover before changing pins, public files or bindings. Offline success provides no evidence of Azure sign-in, SDK renewal or message delivery.

### Renew both TEST assertions on Linux

Use this optional command with the local TEST signing keys on the same [rootless Linux host](#install-or-refresh-a-test-assertion). Keep both workloads stopped while starting renewal. Install both assertions first with `project storage install` and `project publisher install`. Allow at least one second after the later issuance so each replacement has a newer timestamp.

```sh
python3 -I -B scripts/direct/edge/local_issuer.py TEST maintain
```

Wait for `PASS - both TEST assertions refreshed locally. Azure exchange unverified.` before any separately authorized startup. Start Dapr as a fresh process after that first successful renewal so it cannot retain a setup assertion. Keep the command running in the foreground under observation. It holds the projection lock, signs both assertions immediately and repeats every three minutes on a fixed schedule. It starts no workloads and contacts no cloud service. Each cycle has a one-minute budget. A change of five seconds or more between wall and monotonic clocks, a missed deadline, changes to the bindings or mounts, or an unconfirmed replacement stop renewal. The command checks deadlines during the cycle. A slow system call can delay detection.

**Stop both workloads if the command exits or a cycle misses its deadline.** Each file replacement is atomic, but the pair can be partially updated. Inspect both files' metadata and the signing configuration privately before further action. Never automatically restart after a failure. For planned shutdown, stop both workloads first and then interrupt the command. An interruption exits unsuccessfully and preserves the projected files.

Foreground storage assertions last ten minutes. Only the foreground publisher gets fifteen minutes. The pinned Dapr 1.19.3 binary includes [components-contrib 1.19.3](https://github.com/dapr/components-contrib/blob/v1.19.3/common/authentication/azure/auth.go) and [azidentity 1.13.1](https://github.com/Azure/azure-sdk-for-go/blob/sdk/azidentity/v1.13.1/sdk/azidentity/workload_identity.go). The Go workload credential caches an assertion for ten minutes from the file read. A three-minute refresh interval plus a one-minute cycle budget leaves roughly one minute of margin after that cache window. Keep the ten-minute one-shot publisher assertions for setup and individual checks only. Recheck both SDKs when changing versions.

The three-minute schedule leaves time for cached assertions. In a disconnected rehearsal of the pinned Server image, two long-lived .NET workload credentials used the original assertions at 5 and 155 seconds after replacement and the new ones by 310 seconds. The test forced exchanges through an in-memory handler using disposable assertions and short-lived synthetic access tokens. These samples give no maximum cache duration. Verify renewal separately with actual storage access and the Dapr queue client before relying on the issuer.

### Install or refresh a TEST assertion

Use the [projection command](../../scripts/direct/edge/project_identity.py) on the native Linux amd64 host as the same rootless Podman user. It needs Python 3.11 or later, [OpenSSL 3](https://docs.openssl.org/3.5/man1/openssl-dgst/) and [`renameat2` with `RENAME_NOREPLACE`](https://man7.org/linux/man-pages/man2/rename.2.html) in libc and on the runtime filesystem. Keep the host clock synchronized.

Before the first installation, create both empty leaf directories as above. Place these three regular, single-link files directly inside the private `intelliman-edge-test` parent, outside both mounts. The same host user must own them with mode `0400` or `0600`.

- `bindings.json` contains the approved storage and publisher pair used for the [private binding check](deployment-inputs.md#check-private-edge-bindings).
- `storage.pem` and `publisher.pem` each contain one independently verified issuer RSA public key in PEM format (`BEGIN PUBLIC KEY`). Confirm each key with the approved issuer before installation or rollover. Never accept keys from a submitted assertion. Keep private signing keys off this path.

Configure the trusted issuer to invoke each command below separately, feeding one fresh compact RS256 assertion through a private pipe to standard input. Allow at most 32 KiB plus an optional final LF. Keep values out of arguments, environment variables, terminal input and logs.

```sh
python3 -I -B scripts/direct/edge/project_identity.py TEST storage install
python3 -I -B scripts/direct/edge/project_identity.py TEST publisher install
```

The command drops any inherited `EDGE_FEDERATION` setting before running Podman or OpenSSL. It verifies the signature, exact issuer and subject, single Azure exchange audience, integer issuance and expiry times, and any not-before time. It installs `storage/token` for Server or `bus/token` for Dapr with namespace ownership `1654:1654` and mode `0400`. Installation requires an empty leaf. The host keeps the issuance time as the file modification time.

For an external issuer, schedule the same invocations with `refresh` in place of `install` well before expiry, allowing for client caches. Serialize both roles. The command takes a nonblocking lock on the private parent and swaps only the selected file after checking that its issuance time is strictly newer, by at least one second. Preserve the modification times and mount directories. On failure, inspect ownership, mode and modification time privately before taking further action. After rename, the command rechecks ownership, file identity, issuance time and validity, including any not-before time. A failure at that point can leave the new file installed. Stop the affected workload if renewal cannot be confirmed in time. The issuer owns scheduling and key rollover. The command works offline and cannot confirm Azure exchange or SDK renewal.

## Check TEST Edge sign-in on the operator Mac

Run the [Mac sign-in check](../../scripts/ci/check_edge_signin.py) separately for each approved workload after the [TEST access inspection](deployment-inputs.md#inspect-access-before-the-first-direct-cutover) reports `MATCHED`. Keep all sources and workers stopped. This check needs network access to Azure for the management inventory and sign-in. The offline [Mac relay](direct-dispatch.md#rehearse-the-released-worker-on-an-apple-silicon-mac) uses synthetic credentials instead.

Use the non-root operator account on Apple Silicon with Rosetta, Apple Container, the cached [release image](../../scripts/ci/direct-release.json) for Linux amd64, Python 3.11 or later, OpenSSL 3 and Azure CLI signed into the reviewed TEST subscription. Export the independently verified `EXPECTED_TENANT` and `EXPECTED_SUBSCRIPTION` privately. Set `RESOURCE_GROUP=rg-intelliman-test`, `LOCATION=westus2` and `AZURE_RESOURCE_PREFIX=intelliman` in the environment. Set `INTELLIMAN_EDGE_IDENTITY_ROOT` to a canonical absolute path on the Mac. Under it, create the operator-owned `intelliman-edge-test` directory with mode `0700` and the [same three private input files](#install-or-refresh-a-test-assertion). The Mac check needs only the approved bindings and two pinned public keys. It skips Podman and the Linux token directories.

Build the standalone check from a clean, reviewed checkout using the repository SDK and locked packages. Retain the trusted SHA-256 as `CHECK_SHA256`.

```sh
project=scripts/direct/edge/storage
dll="$project/bin/Release/net10.0/Intelliman.EdgeStorageCheck.dll"
dotnet restore "$project" --locked-mode &&
  dotnet build "$project" -c Release --no-restore &&
  chmod 444 "$dll" &&
  shasum -a 256 "$dll"
```

Have the approved issuer invoke one command at a time, supplying one fresh role-specific assertion over a private pipe and closing the pipe. Use the same input limits and clock checks as for Linux projection. Never paste the assertion or put it in arguments, environment variables, logs or files on the Mac.

```sh
python3 -B -E -s scripts/ci/check_edge_signin.py TEST storage "$CHECK_SHA256"
python3 -B -E -s scripts/ci/check_edge_signin.py TEST publisher "$CHECK_SHA256"
```

The command checks both trusts and the full role inventory before reading input, verifies the signature and checks the inventory again before exchange and after success. It accepts only a pipe and passes the signature to OpenSSL through a separate private descriptor. The command checks the stopped guest's image index, single pinned variant, platform, command and mounts. Only then does the read-only guest receive the selected workload's assertion through standard input. It stores that assertion temporarily in a private directory on memory-backed `/tmp`. The released [WorkloadIdentityCredential](https://learn.microsoft.com/en-us/dotnet/api/azure.identity.workloadidentitycredential) makes one [token request](https://learn.microsoft.com/en-us/entra/identity-platform/v2-oauth2-client-creds-grant-flow) for [Storage](https://learn.microsoft.com/en-us/rest/api/storageservices/authorize-with-azure-active-directory) or [Service Bus](https://learn.microsoft.com/en-us/azure/service-bus-messaging/authenticate-application). The check discards the access token and reports only the role and stage. On any failure, stop and reconcile the reported stage privately before proceeding. A timeout can leave the outcome unknown.

A verified sign-in establishes one exchange for that workload. Storage access, Dapr publication, renewal and message delivery each require separate evidence.

## Verify TEST Edge storage

On Linux, use the [storage command](../../scripts/direct/edge/check_storage.py) only after the [TEST access inspection](deployment-inputs.md#inspect-access-before-the-first-direct-cutover) matches, the storage principal and projection have been independently checked, and the TEST storage writes are authorized. Keep all sources and the worker stopped. Use the same dedicated TEST host user, reviewed release image and separate identity directories as staging. Keep the release, token directories and Podman secrets under that user's control. Do not change the secret bindings during verification.

Build the [standalone check](../../scripts/direct/edge/storage/Intelliman.EdgeStorageCheck.csproj) in a clean, reviewed checkout with the repository SDK and locked restore. Record the SHA-256 of this trusted build as `CHECK_SHA256`. On the host the DLL must be a regular file in that location, mode `0444` or `0644`. If copying from another machine, install just that DLL. Keep the expected digest from the trusted build.

```sh
project=scripts/direct/edge/storage
dotnet restore "$project" --locked-mode &&
  dotnet build "$project" -c Release --no-restore &&
  sha256sum "$project/bin/Release/net10.0/Intelliman.EdgeStorageCheck.dll"
```

Run once in the authorized window. Save the run ID printed before the container starts.

```sh
python3 -I -B scripts/direct/edge/check_storage.py verify "$CHECK_SHA256"
```

The temporary rootless container uses the pinned Server runtime and a private read-only copy of the exact DLL bytes that passed the digest check. Only the TEST storage identity goes into the container. The [entry point](../../scripts/direct/edge/storage/Program.cs) uses [WorkloadIdentityCredential](https://learn.microsoft.com/en-us/dotnet/api/azure.identity.workloadidentitycredential?view=azure-dotnet) and fixed TEST endpoints with SDK retries disabled. Both the Linux and Mac storage checks stop on HTTP 401 before the [Blob authentication policy](https://github.com/Azure/azure-sdk-for-net/blob/Azure.Storage.Blobs_12.29.2/sdk/storage/Azure.Storage.Common/src/Shared/StorageBearerTokenChallengeAuthorizationPolicy.cs#L94-L112) can trigger a [second request](https://github.com/Azure/azure-sdk-for-net/blob/Azure.Core_1.62.0/sdk/core/Azure.Core/src/Pipeline/BearerTokenAuthenticationPolicy.cs#L212-L228). Writes use HTTP/1.1 without a continue handshake and deletes carry explicit zero-length content. This avoids an automatic [transport retry on a lost response](https://github.com/dotnet/runtime/blob/v10.0.0/src/libraries/System.Net.Http/src/System/Net/Http/SocketsHttpHandler/HttpConnection.cs#L581-L590). It never starts the application, Dapr or WAHA. It cannot provision tables, containers or permissions.

The [check](../../scripts/direct/edge/storage/StorageCheck.cs) uses partition `TEST_EDGE_<run ID>` and row `probe` in both tables, then blob `TEST_EDGE_<run ID>/probe` in the private media container. It checks absence, [inserts](https://learn.microsoft.com/en-us/rest/api/storageservices/insert-entity) a random marker or uploads 32 random bytes, compares the contents and version, conditionally removes only that version and checks absence again. [Table deletion](https://learn.microsoft.com/en-us/rest/api/storageservices/delete-entity1) and [Blob conditions](https://learn.microsoft.com/en-us/azure/storage/blobs/concurrency-manage) protect concurrent changes. Storage retention rules still apply.

Require exit zero and all three results in order, `SourceObservations verified`, `FacebookPollProgress verified` and `media verified`. This proves the tested operations at that time. Check identity renewal, least privilege, Dispatcher reads, queue access and live relay behavior separately.

If interrupted or unsuccessful, stop. Do not repeat the write or delete a leftover by hand. Once the container has stopped, use only this read-only operation with the original ID.

```sh
python3 -I -B scripts/direct/edge/check_storage.py inspect "$CHECK_SHA256" "$RUN_ID"
```

Inspection reports only presence or absence at those three keys. Even three absent results cannot prove a successful check. Keep the cutover blocked and reconcile any uncertainty or remaining records privately with the storage owner.

### Check the same TEST storage from the operator Mac

Use the [Mac storage command](../../scripts/ci/check_mac_storage.py) when the operator has Apple Container. This is a separate operation from [checking sign-in](#check-test-edge-sign-in-on-the-operator-mac). Use the same reviewed assembly digest, environment, bindings, pinned public keys and cached release. Keep sources and workers stopped. Verify the TEST access inventory, complete the storage sign-in check and confirm authorization for the synthetic writes before running `verify`. Use one host for the trial.

Have the issuer invoke this command once through a private pipe with a fresh storage assertion. Allow time for the management checks and leave more than 60 seconds on the assertion and exchanged token for the guest operation. A publisher assertion cannot authorize storage.

```sh
python3 -B -E -s scripts/ci/check_mac_storage.py TEST verify "$CHECK_SHA256"
```

The command checks the stopped guest, prints a fresh run ID before starting it and uses one storage exchange for both tables and the media container. Save that ID. The guest runs the same conditional create, readback and cleanup checks as the Linux command. Require all three `verified` results after the final inventory and guest removal. No watcher, sender, queue or messaging client participates.

If the result is uncertain, never repeat the write. Supply the printed ID and a fresh storage assertion to the following read-only command. A timeout during guest creation can leave a stopped guest with no assertion. Check any remaining `im111-signin-` guest privately and confirm ownership before cleanup.

```sh
python3 -B -E -s scripts/ci/check_mac_storage.py TEST inspect "$CHECK_SHA256" "$RUN_ID"
```

Inspection reports only `present` or `absent` for each key. It never deletes a record or confirms the earlier write. Keep any unexplained result for private reconciliation.

### Check the three storage grants inside Azure TEST

[IM-111 (#17)](https://github.com/niobium-nz/intelliman/issues/17) can check the existing storage identity separately from the [Mac exchange](#check-the-same-test-storage-from-the-operator-mac). The [manual job](../../src/Intelliman.AppHost/TestStorageJob.bicep) has only the TEST storage identity, one container, no volumes and no queue connection. It uses [managed identity](https://learn.microsoft.com/azure/container-apps/managed-identity) inside Azure. This does not verify external federation, Edge networking, application polling or Dispatcher access. The Mac and Linux gates above still apply before using Edge. Keep all sources, the sender and PoC consumers idle.

Use only a protected, verified commit and matching [release](../../scripts/ci/direct-release.json). Stage in a new absolute private directory. The [preparation script](../../scripts/ci/prepare_storage_job.sh) builds the separate [job entry point](../../scripts/direct/edge/storage/HostedStorage.cs) with locked dependencies. Compile the staged Bicep with the Linux compiler and digest in [verification](../../.github/workflows/verify.yml).

```sh
bash scripts/ci/prepare_storage_job.sh "$JOB_DIR"
"$BICEP" build "$JOB_DIR/TestStorageJob.bicep" --no-restore
```

The compiled template contains the compressed verification DLL and its digest. The container checks it and runs unprivileged with the released Server dependencies. The digest checks transfer integrity. Verify the complete compiled input independently against the trusted build before deployment. Do not substitute an uploaded template. [CI](../../scripts/direct/local/storage-job.cjs) uses synthetic identity and storage endpoints inside a disconnected guest and cannot launch an Azure job.

For an authorized synthetic TEST run, keep the administrator session exclusive through removal.

1. Verify tenant, subscription, TEST group, region, released image, existing environment, tables and private media container. Verify the storage identity has only its two scoped Table grants and one Blob grant. Require no existing job of this name. Review inherited and local [job permissions](https://learn.microsoft.com/azure/container-apps/jobs#permissions). A starter can override the command and use the identity. Do not expose it to anyone who cannot already assign it and deploy the job.
2. Save a new version 4 UUID as 32 lower-case hex digits privately before deployment. Use this `trial` with `operation=verify` for one provider validation and change preview. Require exactly one job creation. Recheck the scope, identity, template and absence immediately before submitting one incremental deployment. Keep the deployment and execution receipts private.
3. Read back the one manual Consumption job in West US 2. Match its environment, sole user-assigned identity and client ID, trial and operation tags, single pinned image, complete shell command and arguments, 120-second limit, single replica and zero retries. Reject additional containers, secrets, mounts, triggers or prior executions. Require no configured environment variables or startup overrides on both the deployed container and its execution record. Compare the image and full argument array on both records against the trusted inputs. Record intent before starting exactly once with no overrides. Require a single successful execution matching this template. The [probe](../../scripts/direct/edge/storage/StorageCheck.cs) uses only fresh synthetic keys. Success requires conditional create, readback, version-matched deletion and confirmation of absence for both tables and the Blob.
4. Never repeat an uncertain write, deployment, start or deletion. Reconcile using management reads. After terminal execution, recheck ownership and configuration, remove only this disposable job and verify absence. Preserve the identity, all grants and storage resources. If cleanup of the synthetic objects needs checking, stage a separate read-only `inspect` job with the same trial under the same controls after removing the first job. Inspection succeeds only if all three objects are absent. It cannot certify a prior write or delete a leftover. Stop and reconcile conflicting evidence privately.

### Verify Page progress and an album in TEST storage

For [IM-109 (#15)](https://github.com/niobium-nz/intelliman/issues/15) follow the same [job controls](#check-the-three-storage-grants-inside-azure-test) with a fresh trial and `operation=page`. Select this operation explicitly in validation, the change preview and deployment. Keep the storage-only identity and zero retries. Do not enable a real source, broker or sender. No Page credential or destination file is needed.

The [Page job](../../scripts/direct/edge/storage/HostedPage.cs) uses the released Page reader and poller with synthetic HTTP responses. It follows a cursor, skips an older post and captures an album at the inclusive UTC start. A fresh service provider reads the persisted observation and checkpoint. The second poll must skip the known album without fetching another photo or cursor. A third provider checks the advanced checkpoint. These providers share one process. One in-memory command must round-trip with the caption and two ordered, digest-verified PNGs.

The [Table adapter](../../scripts/direct/edge/storage/HostedTables.cs) restricts the Niobium repositories to a trial-specific source and two model keys. It translates initial upserts to inserts and binds the checkpoint update to the prior version. The [file adapter](../../scripts/direct/edge/storage/HostedAlbum.cs) embeds the trial in both PNGs and permits create-only uploads at their content addresses. Require all four objects absent before writing and after version-matched cleanup. These constraints are specific to the check. Success establishes neither a real provider album nor the normal Blob overwrite path, external Edge sign-in or queue delivery.

If a result is uncertain, preserve the trial and stop all writes. After reconciling the execution and removing the job, use only `operation=inspect-page` with that same trial to check for leftovers under the same controls. It reads both rows and both Blob paths. Any remaining object or inconclusive read fails the check and needs private reconciliation. Never repeat the Page operation to clean up.

## Stage and check

The checked public queue YAML must be readable by the unprivileged Dapr container user. A fresh checkout created with a restrictive umask can leave the file at `600`, which lets the sidecar start without loading the queue. Use `0444` (or `0644`) on only the selected environment's non-secret `queues.yaml`. Staging rejects an unreadable component before creating the pod. Do not change the permissions on tokens, provider credentials, account files, or other secrets.


The following example applies only after independent TEST monitor release qualification and the real role-local pin. Supply its exact verified digest reference in `SERVER_IMAGE` and the absolute binary path in `DAPRD`. Select exactly one profile: `pages` for Facebook only, `reader` for WhatsApp only or `both`. Explicitly choose the independent queue contract; the private settings must match. No current qualifying record or actual staging is implied by the example.

```sh
python3 -I -B scripts/direct/edge/stage_edge.py TEST pages "$SERVER_IMAGE" "$DAPRD" --queue-contract SourcePublicationV3
podman pod ps --filter name=intelliman-edge-test
podman ps --all --pod --filter pod=intelliman-edge-test
```

If the image check fails, verify the reviewed checkout and local image store. For an authorized rollback, use the earlier verified release and its matching configuration. Never edit the release record on the host to accept a different image.

The historical TEST-only `pages-trial` profile is retired from the current product. Current `stage_edge.py` refuses it before any host operation and refuses retained one-post settings on a continuous Page profile. See [the historical trial boundary and migration](page-polling.md#select-one-public-post-for-a-test-trial). Use ordinary continuous product settings only for an explicitly selected and approved source scope.

Confirm that the containers are stopped. A timeout or error can leave partial state. Inspect names, images, mounts and state privately before any further action. Do not repeat staging blindly or remove the authentication volume. There is no automatic replacement or restart.

## Native staging verification

The existing [native staging workflow](../../.github/workflows/edge-staging.yml) keeps the historical pinned staging fixtures on a disposable Linux amd64 GitHub runner. Its ordinary push and default manual runs remain historical; they do not qualify the new independent monitor. The separate explicitly selected `independent_monitor=true` first-attempt protected-main dispatch (`operator_engine=false`) checks the actual reviewed TEST monitor release record, exact tracked bytes and original compatible Server build inputs before any fixture setup. It refuses if that genuine record is absent, changed, stale or unconfirmed; it never selects a legacy or sender release. This source-only addition does not create the record or claim an actual independent fixture run. The [inspection script](../../scripts/ci/native_edge.py) uses the same bounded, authenticated protected-record bytes directly, retains the complete role/source/run/attempt/image identity and byte digest, rechecks that exact record before and after each independent stage, and binds the stager to the selected digest before any creation. It verifies the exact own stopped graph. The normal independently reviewed release record and its native checks remain separate.

The first step requires a GitHub-hosted runner before checkout or installation. The runner builds [Podman 6.2.1](https://github.com/podman-container-tools/podman/tree/3471162efb28760529d852706c493c29245def6d) using the upstream vendored dependencies. It installs the binary at the packaged Podman path on the disposable VM, leaves the host security policy in force and runs all Podman commands as the unprivileged runner. Keep the `nocreate` protection on the reader volume. A missing volume must stop staging before any attempt to use new authentication storage.

Separate jobs exercise blank and prepared reader volumes. Only the prepared job uses the offline initialization command on its fresh volume. Each job verifies that both Podman storage paths point into a private temporary directory. It starts with an empty rootless store and creates synthetic secrets only. The fixture installs two assertions signed by disposable test keys through the same projection command used by the host. The first phase checks the normal network configuration. The historical fixture retains the stale-version and case-mismatched destination refusals. The independent fixture supplies its own invented source-only settings and refuses historical sender reference inputs, with no old route or destination setting. Both inspect the Pages pod before fetching the reader image, then stage a reader pod and a combined pod using one disposable volume. All three remain stopped. The runner removes the inspected fixtures by ID between profiles. The independent path does not need the historical reader trial fixture.

For each staged profile, the runner reads the pod inventory before and after inspecting individual members by full container ID. Both reads must identify the same pod, infrastructure container and expected roles. Every member must still be in Podman's initial `created` state with no process, previous start or published ports. The infrastructure container must have no user mounts. Only the reader can mount the writable authentication volume. The server and Dapr each receive their own read-only assertion directory. The offline rehearsal uses the same IDs that passed these checks.

### Offline pod rehearsal

The second phase builds separate TEST pods with Podman networking set to `none`. Only these offline fixtures set `DAPR_HOST_IP=127.0.0.1` because there is no outbound address to discover. The CLI for deployment has no start operation. Before any start, the rehearsal checks the infrastructure container's network mode and each application's attachment to its network namespace. It uses the inspected container IDs. A missing or inconsistent binding stops the check.

1. Start Dapr with synthetic identities. Verify the outbound health endpoint, Edge application ID and Service Bus queue component from within the pod.
2. For reader profiles, require the pinned NOWEB version. The blank job expects an empty list. The prepared job requires exactly one stopped default session with the NOWEB store disabled. A second file lock must fail. The reader fixture writes an inert marker under the synthetic mount. The combined fixture must find it after recreation.
3. Start Server with the mounted settings. In the independent fixture, verify the hash of the exact invented source-only settings from the mounted file, without returning its contents. Check liveness, reader route availability and Dapr metadata through shared loopback. Pages must be ready without reader credentials. Both reader profiles must report unavailable. Check the [private status command](reader-capture.md#control-an-existing-reader-session) inside Server before and after container recreation. Require `Missing` in the blank job and `Stopped` in the prepared job. Confirm the same state through WAHA. Check the prepared volume for the configuration and absence of credentials.
4. Refresh each signed assertion twice through the host command. After every refresh, reject an assertion from the wrong workload. Confirm both processes can read their latest assertion and neither can write its file. This verifies file visibility during rotation. The final combined pod receives a one-time refresh through the local TEST issuer and two rounds of foreground renewal three minutes apart. An [independent check](../../scripts/ci/check_issuer_assertion.cjs) verifies the mounted assertions against the two disposable public key sets. Token exchange and SDK cache refresh require separate evidence.
5. Stop the optional reader, Server and Dapr before removing the disposable pod. An error ends the rehearsal and the hosted VM is discarded. There is no automatic repeat of an uncertain start.

Only the isolated initialization step creates a stopped configuration. No rehearsal starts a WhatsApp session, requests a QR, contacts a provider or sends a message. The marker and the separate stopped configuration check verify volume reuse across recreation. Real login persistence, data access and delivery require separate evidence.

## Activation and recovery

Keep the independent monitor pod stopped until its own checked release, owned source list, local reader session where needed, environment-scoped publisher/media/state access and authorized scope for publication into its existing Service Bus queue are verified. Starting Server can immediately publish real posts. The monitor does not wait for the presence, startup, destination membership, receiver configuration or readiness of the Azure WhatsApp sender. The sender owns those decisions independently. The historical legacy release still requires its historical explicit route/recipient compatibility evidence; it is not the new monitor startup procedure. Never use a previous authorization for a different run.

For an approved window, use the matching environment and follow this order.

1. Start only the `-dapr` container. From the pod network check the outbound health endpoint on loopback port 3500 and the queue component in Dapr metadata. Component initialization alone cannot verify Azure access. Check the monitor's own scoped permissions and native broker publication prerequisites independently.
2. For a reader profile, start the `-reader` container with the WhatsApp session stopped. It takes a nonblocking exclusive lock on the volume before starting WAHA. Exit 73 means stop and reconcile ownership. Automatic session restart is disabled. Verify privately that the session is still stopped. Keep it stopped until Server can receive events.
3. Start `-server`. Both `pages` and `both` begin Page polling immediately, even if the reader is unavailable. Verify loopback `/alive` on port 8080 inside the pod. For a reader, check the [authenticated status endpoint](reader-capture.md) and confirm that GET on `/events/whatsapp/reader` returns 405 with POST allowed. An unsigned local JSON POST with an empty object must return 404. A 404 alone cannot establish that the listener is present. An unlinked reader should keep `/health` unavailable.
4. Only after the listener is ready, use the [private reader command](reader-capture.md#control-an-existing-reader-session) to resume the stopped session during a separately authorized capture window. Use the same procedure to pause before shutdown. The webhook has zero retries. Verify working status and `/health`, then check the first approved observation, media, queue and receiving outcome. No readiness endpoint proves that a Page poll succeeded. Keep the reader API and operator endpoint private.

For shutdown, quiesce the reader session first and confirm that outstanding webhook requests have finished. Stop the reader container while Server is still available. For Page polling, choose a quiet interval after a completed poll. Stop Server gracefully with Dapr running until Server exits. Stop Dapr last. Preserve the reader volume. After an ambiguous publication, reconcile the monitor's own queue publication, Table observations and media evidence before replay; the sender's readiness is not required for ordinary independent restart. Never automatically replay a source. For a release or secret change, stop and reconcile the old pod before creating its replacement. Keep the previous monitor image digest and its own local configuration together for rollback.

Run `python3 -B -m unittest discover -s scripts/ci -p 'test_edge_*.py'` to check command construction, signed assertion handling and failure paths without contacting a provider. These tests do not start Podman or prove a deployed delivery.
