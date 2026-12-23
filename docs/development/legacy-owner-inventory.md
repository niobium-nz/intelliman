# Legacy owner inventory checkpoint (#171)

The existing Sender guard can answer one exact local, authenticated metadata
request when explicitly enabled in its TEST operator mode and already owning a
running session. It never starts a session for this read and doesn't expose it
in worker or bootstrap mode. The request verifies the same account before and
after the bounded group/count read. The companion Server client reuses the
normal group eligibility filters; contact and group addresses remain inside
the owning runtime.

This is **source-only**. No old app or credential mount was updated, no account
started, and no sends. The next step is to bind this verified inventory to the
legacy alias form and role-scoped TEST catalog while retaining the owning
runtime. The new private operator's historical view must not stand in for a
current inventory until that integration is verified. Do not copy or remount
the existing authentication volume in the new standalone operator.
