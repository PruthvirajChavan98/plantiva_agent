"""Database access layer.

Load-bearing invariant (`CLAUDE.md`): ``sqlalchemy`` imports live only
in this package. ``app/api/``, ``app/core/``, ``app/main.py`` depend on
the repository classes re-exported here (and in `app.db.repositories`),
never on SQLAlchemy directly. Enforced by a grep guard in the
verification gate.
"""
