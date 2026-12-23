# Legacy owner inventory checkpoint (#171)

The existing Sender guard can answer one exact local, authenticated metadata
request when explicitly enabled in its TEST operator mode and already owning a
running session. It never starts a session for this read and doesn't expose it
in worker or bootstrap mode. The request verifies the same account before and
after the bounded group/count read. The companion Server client reuses the
normal group eligibility filters; contact and group addresses remain inside
the owning runtime.

When the original private operator explicitly enables it, the authenticated
local endpoints under `/operator/whatsapp/{alias}/legacy-catalog/groups` can list
eligible groups and save an alias to the TEST sender catalog after a fresh
group and account check and durable readback. The original configured aliases
cannot be overwritten. No QR, login transfer, route enablement, queue operation,
or test post is part of this path.

This branch is **source-only**. No old app or credential mount was updated, no
account started, and no sends. Wiring the console's legacy account action to
the known owning operator is separate; the current historical view is not
proof of current access. Do not copy or remount the existing authentication
volume in the new standalone operator.
