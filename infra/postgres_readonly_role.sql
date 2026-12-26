-- PostgreSQL zero-trust read-only service role setup (PRD Section 5)
-- Run as a database administrator against your analytical read-replica.

CREATE ROLE text2sql_readonly WITH LOGIN PASSWORD 'CHANGE_ME_VIA_SECRETS_MANAGER';

GRANT CONNECT ON DATABASE analytics TO text2sql_readonly;
GRANT USAGE ON SCHEMA public TO text2sql_readonly;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO text2sql_readonly;

ALTER DEFAULT PRIVILEGES IN SCHEMA public
  GRANT SELECT ON TABLES TO text2sql_readonly;

-- Enforce read-only transactions and hard 15s statement timeout at role level.
ALTER ROLE text2sql_readonly SET default_transaction_read_only = on;
ALTER ROLE text2sql_readonly SET statement_timeout = '15s';
