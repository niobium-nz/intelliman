# Operational queue-presence reporting

> **Supporting reference.** [Inspect operational health and compare inventory](operations-health-comparison.md).

The [Inspect Intelliman operational metadata](https://github.com/niobium-nz/intelliman/actions/workflows/operations-health.yml) workflow is read-only. Select the existing deployment environment and whether standby is expected; the scheduled TEST report uses the same collector. It does not start workloads, contact providers or read queue messages.

Queue observations now distinguish:

- **Present:** the exact fixed-scope point resource was verified. Status/count fields still report `null` if unavailable instead of inventing zero.
- **VerifiedAbsent:** only for the optional preprocessing queue, when its point request did not complete and a complete, same-namespace list positively omits it. An exact mandatory dispatch point and matching list row, plus a complete matching app collection, are required. Its status and counts remain null; an installed preprocessor without the queue is an actionable fault.
- **Unknown:** a malformed successful point response, denied/unavailable or incomplete listing, duplicate/foreign resource, or conflicting point/list observation. Unknown is not absent.

An observed optional absence without an installed preprocessor describes installed resource metadata only. It is not proof of private route readiness, healthy zero work, a source provider account, or permission to activate. Explicitly authorized route deployment uses its independently selected route and the stricter stopped sender/queue checks.

The historical report comparator accepts both the old receipt shape and the new consistent presence fields. It never interprets a newly verified absence as zero messages or a new dead-letter count; resolved unknown findings are retained in its redacted comparison instead of generating an unnecessary new alert.

The existing stricter fixture, retention and guardian operations continue using the historical two-queue receipt and admission contracts. No new resource, permission, optional queue, secret, provider or worker action is implied.

