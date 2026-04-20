"""API request/response schemas (Pydantic v2).

Grouped by domain (catalog, basket, orders, customers, payments). The
envelope module hosts the universal `OkEnvelope[T]` / `ErrEnvelope`
wrapper that every route returns.
"""
