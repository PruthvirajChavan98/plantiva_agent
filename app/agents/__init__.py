"""LangGraph agent layer — supervisor, specialists, tools, state.

Load-bearing invariants (`CLAUDE.md`):
- Graph state is minimal — only `messages`, `customer_phone`, `channel`.
  Business data lives in Postgres; tools read/write it.
- Customer identity flows via `RunnableConfig.configurable`, not sub-agent state.
- Each specialist is a `langchain.agents.create_agent` with a focused tool set.
"""
