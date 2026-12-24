# IM-120 working custody after cloud reset

This isolated branch is a source-reconstruction checkpoint, not a merged release or a passing fresh runtime receipt. The prior local actor-based implementation had completed synthetic checks but its scratch files were lost during a cloud executor reset before remote custody. This new implementation is being compiled and tested independently; prior test counts are not asserted for these revised bytes.

The first checkpoint preserves typed captured inputs, separate source and dispatch custody, an exclusive queue route, claim-based processor and synthetic tests. Server composition, actual persisted stores, cloud recovery, dispatcher gate and TEST hosting are still in progress. The shared adapter and AI publication remain separate. No environment or provider activation.
