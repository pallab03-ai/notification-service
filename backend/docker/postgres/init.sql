-- =============================================================================
-- PostgreSQL 16 - first-boot initialization
-- Runs automatically on first container startup (mounted into
-- /docker-entrypoint-initdb.d/ by the official postgres image).
-- =============================================================================

\set ON_ERROR_STOP on

-- Timezone-aware, deterministic timestamps
SET TIME ZONE 'UTC';

-- Required by the application for UUID generation and cryptographic helpers
CREATE EXTENSION IF NOT EXISTS pgcrypto;

-- Application database (idempotent)
SELECT 'CREATE DATABASE push_notifications'
WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = 'push_notifications')\gexec

\connect push_notifications

CREATE EXTENSION IF NOT EXISTS pgcrypto;

ALTER ROLE postgres SET timezone TO 'UTC';
ALTER ROLE postgres SET statement_timeout = '60s';
ALTER ROLE postgres SET idle_in_transaction_session_timeout = '60s';
ALTER ROLE postgres SET client_encoding TO 'UTF8';
