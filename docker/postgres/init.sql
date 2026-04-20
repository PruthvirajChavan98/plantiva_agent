-- pgcrypto provides gen_random_uuid() which is used by every UUID PK
-- default in the schema (customers.id, basket_items.id, order_items.id,
-- payments.id). This init script runs only on first boot of an empty
-- data volume; subsequent boots are no-ops. Alembic migration
-- 0001_initial.py also issues CREATE EXTENSION IF NOT EXISTS pgcrypto
-- for belt-and-braces when the volume already exists but the extension
-- was somehow dropped.
CREATE EXTENSION IF NOT EXISTS pgcrypto;
