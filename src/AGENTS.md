# Implementing intelliman

Use [the root procedure](../AGENTS.md) and [task lookup](../docs/development/agent-guidance.md).
Run `python3 ../scripts/doc_context.py --task "short description"` here and include repository-relative paths. Check current [role and queue boundaries](../docs/01_Architecture.md#rule-design), [account ownership](../docs/06_Decisions_and_Conversation_Context.md#rule-accounts) and the relevant [work area](../docs/development/README.md). Preserve tier isolation, typed queues and durable evidence of uncertain sends. Trace the actual enabled composition and the matching tests.
