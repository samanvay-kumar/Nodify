-- Database roles and the integration-test database (ARCHITECTURE §4).
--
-- The Postgres image runs this file once, as the superuser, when the data volume is first
-- initialised. Role passwords come from environment variables that Compose passes in from
-- .env; no password is written here. Tables, table grants, RLS policies and functions are
-- created by Alembic migrations (M1), not here.

\set ON_ERROR_STOP on

-- An unset variable leaves :'name' unexpanded, which is a syntax error, so a missing
-- password stops initialisation instead of creating a role without one.
\getenv wf_owner_password WF_OWNER_PASSWORD
\getenv wf_app_password WF_APP_PASSWORD
\getenv wf_worker_password WF_WORKER_PASSWORD
\getenv wf_platform_password WF_PLATFORM_PASSWORD

-- Owns the schema; Alembic connects as this role.
CREATE ROLE wf_owner LOGIN PASSWORD :'wf_owner_password'
  NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;

-- API tenant routes: DML subject to RLS.
CREATE ROLE wf_app LOGIN PASSWORD :'wf_app_password'
  NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;

-- Worker: same DML as wf_app, plus EXECUTE on claim_next_run() (granted in M1).
CREATE ROLE wf_worker LOGIN PASSWORD :'wf_worker_password'
  NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;

-- Platform routes and login lookup; bypasses RLS and is never used for deletes.
CREATE ROLE wf_platform LOGIN PASSWORD :'wf_platform_password'
  NOSUPERUSER NOCREATEDB NOCREATEROLE BYPASSRLS;

-- Lets migrations (as wf_owner) hand ownership of claim_next_run() to wf_platform.
-- SET only: wf_owner does not inherit wf_platform's privileges, and role attributes
-- such as BYPASSRLS are never inherited.
GRANT wf_platform TO wf_owner WITH INHERIT FALSE, SET TRUE;

ALTER DATABASE workflow_engine OWNER TO wf_owner;
CREATE DATABASE workflow_engine_test OWNER wf_owner;

-- Schema privileges, identical in both databases: wf_owner owns public and can create
-- objects in it; the runtime roles can only use it.
\connect workflow_engine
ALTER SCHEMA public OWNER TO wf_owner;
REVOKE ALL ON SCHEMA public FROM PUBLIC;
GRANT USAGE ON SCHEMA public TO wf_app, wf_worker, wf_platform;

\connect workflow_engine_test
ALTER SCHEMA public OWNER TO wf_owner;
REVOKE ALL ON SCHEMA public FROM PUBLIC;
GRANT USAGE ON SCHEMA public TO wf_app, wf_worker, wf_platform;
