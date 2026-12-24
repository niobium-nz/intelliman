// Output-only disabled projection. No host, queue activation, role or account
// selection from this model; existing InvitationTestState owns inert resources.
// The dedicated runtime requires a real independent consent reader and explicit
// authorized catalog account/group/link/producer bindings first.
output worker object = {
  environment: 'TEST'
  role: 'Dispatcher'
  invitationEnabled: false
  ordinaryRelayEnabled: false
  ordinaryDispatchEnabled: false
  supervisorMode: 'standby'
  supervisorInvitationEnabled: false
  scale: {
    minReplicas: 0
    maxReplicas: 1
    rules: []
  }
  queue: 'invitewhatsappgroupmembercommand'
  auditTable: 'InvitationAudits'
}
