# Fresh private Edge foundation owner binding (design only)

Status: the old management-only preview is retired for installation. This
design is an independent source/fictional contract; no protected workflow
invokes it, no secret is created or read by it, and no preview, grant or
resource operation is authorized by this document.

## Custody and expiry

Use the existing protected GitHub environment and its ordinary eligible
reviewer gate. Do not create another account, identity, credential, role,
storage destination, or permission. One separately authorized temporary
environment secret, `EDGE_HANDOFF_OWNER_BINDING`, may contain **one 64-character
lowercase SHA-256 digest only**. It is an identity fingerprint, not a bearer,
key or capability. It is never printed, exported, included in an artifact,
summary, log, public run-name or issue, or recovered from secret storage.
Do not use a repository/organization secret or a public identity commitment.
The current PROD application configuration is unchanged.

The digest binds one fresh, exact native bound-preview run ID and first
attempt, its immutable reviewed source and model hashes, its verified UTC
creation time, immutable public repository ID/name, and its exact selected
owning environment name and native environment ID. It also binds the exact
canonical owning application storage/Edge identity paths and the private
tenant/subscription, deployment application client and service-principal
object, existing Edge managed identity client and principal, and the native
Edge identity creation timestamp. It contains no account/recipient, route,
provider token, or role credential. Canonical identity paths and IDs are
derived from checked native evidence, never public dispatch strings. Exact
current Azure authorization is independently verified by the existing
protected context; digest equality is not authorization.

A fresh exact private metadata observation, under separately scoped
authorization and an already eligible owner session, is the source of the
approved recipients. An exact accepted management request binds the existing
deployment token to its own tenant, app and object claims. The existing
managed identity's management resource read must establish its full
path, tenant, client and principal and exact creation timestamp. Same-name
recreation is not continuity: Azure documents that a recreated managed
identity has a different principal ID
([Azure RBAC troubleshooting](https://learn.microsoft.com/en-us/azure/role-based-access-control/troubleshooting)).
The native UAMI GET includes `systemData` in its schema
([User Assigned Identities GET](https://learn.microsoft.com/en-us/rest/api/managedidentity/user-assigned-identities/get?view=rest-managedidentity-2024-11-30)).
A missing or precision-lost creation timestamp, unverified deployment object,
or evidence of deletion/recovery/recreation or changed lifetime is a hold.
No additional Microsoft Graph directory scope is requested. The same
service-principal object ID and accepted native token prove identity
continuity, not an uninterrupted lifetime or all effective permissions;
the eligible private reviewer must hold on conflicting or unavailable
lifetime evidence. If the existing authorized private path cannot supply
the exact observations, stop.

GitHub documents that an environment secret is read when its job starts
([secrets reference](https://docs.github.com/en/actions/reference/security/secrets)).
Therefore the new bound preview would be dispatched to the existing
environment and held at its genuine native review gate; only then could
the exact approved digest be set privately for that run. The separately
verified before/after native secret metadata must establish absent-before
setup, a single new creation (created == updated), creation no earlier
than the verified preview run and strictly before its protected job starts,
and matching metadata in distinct private observations before job start,
after job completion and immediately before installation approval (the last
observation within two minutes). The absence observation must itself bind
the same native repository ID/name, selected environment name/ID, and
exact secret name, precede the creation timestamp, and follow the verified
preview queue time. Native timestamps have limited precision: matching
creation/update values are an observation, not proof of a single creation,
secret-value immutability, or uninterrupted custody between observations.
A same-second or otherwise unobservable replacement cannot be excluded
from these metadata values alone. The API exposes metadata, not
the secret value
([environment secrets REST](https://docs.github.com/en/rest/actions/secrets#get-an-environment-secret)).
An already eligible native owner/reviewer can perform the exact private
metadata comparison; the current workflow's standard Actions read token
must not be given extra environment-secret privileges for this purpose.
The pure contract does not authenticate supplied native observations.
Only genuine independently reopened private metadata qualifies. Additionally
the eligible independent reviewer must preserve the exact separately
approved current recipient identity in authorized private custody, recheck
that same current identity at each native decision, and hold on exposure,
possible override, mismatch, changed privilege or uncertain provenance.
Only the exact protected workflow can consume the private expected digest;
observational metadata equality and this digest are not a replacement for
that independent current authority and owner-approved recipient check.
A missing/different/recreated/updated secret, unverifiable native approval
or job start, stale preview, or uncertain origin is a hold, not permission
to create a replacement binding. A new run requires a new exact scoped
decision. Do not use the old preview's result or a recovered digest.

Admission expires 60 minutes after the exact native preview run was queued.
The source/model, run ID, first attempt, stage, secret custody and expected
recipient match must be reopened before any preview or write; a changed
main/source, failed/ambiguous preview, or expiration never permits a write.
After a previously accepted write, independent read-only reconciliation may
still compare the original admitted fingerprint to determine the exact
outcome; this does not extend write eligibility or permit retries. Retire
the one temporary protected secret after exact stopped reconciliation, or
on expiry/cancellation/ambiguity when safe, and verify its metadata absence.
No raw key, identity or fingerprint is included in the evidence.

## Future protected execution (not implemented or authorized here)

1. An exact fresh reviewed protected read-only bound-preview workflow,
   selected environment only, first run attempt and current reviewed main.
   The actual native owning identity and stopped/empty app state are
   independently verified. Match the private fingerprint before the fixed
   management-only what-if. Retain only a generic typed success/unconfirmed
   receipt, never identifiers, fingerprint, grant/network details or
   ciphertext. It must be a new contract/run, not the historical generic
   preview.
2. After verified exact preview, a separate scoped installation decision
   tied to this exact run and binding custody, through genuine native
   approval. Independently reread the original run/job/receipt and actual
   secret metadata using the already eligible private owner route. Re-read
   current exact existing identity, storage and stopped state, same
   fingerprint, pinned Bicep and exactly two private containers/four
   container-only bindings in fresh pre-write what-if and ordinary write
   validation. No grants outside those six resources. Write once; on
   uncertainty do not repeat.
3. Independently compare stopped state, the exact existing identity and
   four direct container bindings/two containers after the write. Retire
   the temporary secret only after reconciliation. No data-plane retry,
   broader role, account, source/destination/route, broker/poller, worker,
   provider operation or live activation follows from this design.

If actual private setup, metadata custody, native review or immutable
binding cannot be established through supported existing eligible access,
the foundation remains held. The same configuration/run contract is
environment-neutral in source. Actual protected PROD binding setup,
fresh preview, and application each require their own concrete scoped
authorization; no automation or operator script is enabled by this design.
