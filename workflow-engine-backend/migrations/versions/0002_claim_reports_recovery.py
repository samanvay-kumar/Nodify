"""claim_next_run() also reports whether it recovered an expired claim.

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-19

The worker logs a recovered claim as a WARNING (CLAUDE.md "Runtime logging"); only the claim
itself can tell, because it overwrites the status and lease it found. A changed result type
needs DROP and CREATE, so the grants are applied again.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_WITH_RECOVERED = """
CREATE FUNCTION public.claim_next_run(lease_seconds int)
RETURNS TABLE (run_id uuid, tenant_id uuid, lease_token uuid, recovered boolean)
LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
  WITH picked AS (
    SELECT wr.id, wr.status = 'running' AS recovered
      FROM public.workflow_runs wr
      JOIN public.tenants t ON t.id = wr.tenant_id AND t.status = 'active'
     WHERE (wr.status = 'queued'  AND wr.next_attempt_at <= now())
        OR (wr.status = 'running' AND wr.locked_until   <  now())
     ORDER BY wr.next_attempt_at
     FOR UPDATE OF wr SKIP LOCKED
     LIMIT 1)
  UPDATE public.workflow_runs r
     SET status = 'running',
         locked_until = now() + make_interval(secs => lease_seconds),
         lease_token = gen_random_uuid()
    FROM picked
   WHERE r.id = picked.id
  RETURNING r.id, r.tenant_id, r.lease_token, picked.recovered;
$$
"""

_ORIGINAL = """
CREATE FUNCTION public.claim_next_run(lease_seconds int)
RETURNS TABLE (run_id uuid, tenant_id uuid, lease_token uuid)
LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
  UPDATE public.workflow_runs r
     SET status = 'running',
         locked_until = now() + make_interval(secs => lease_seconds),
         lease_token = gen_random_uuid()
   WHERE r.id = (
     SELECT wr.id FROM public.workflow_runs wr
       JOIN public.tenants t ON t.id = wr.tenant_id AND t.status = 'active'
      WHERE (wr.status = 'queued'  AND wr.next_attempt_at <= now())
         OR (wr.status = 'running' AND wr.locked_until   <  now())
      ORDER BY wr.next_attempt_at
      FOR UPDATE OF wr SKIP LOCKED
      LIMIT 1)
  RETURNING r.id, r.tenant_id, r.lease_token;
$$
"""


def _replace(definition: str) -> None:
    op.execute("DROP FUNCTION public.claim_next_run(int)")
    op.execute(definition)
    op.execute("REVOKE ALL ON FUNCTION public.claim_next_run(int) FROM PUBLIC")
    op.execute("GRANT EXECUTE ON FUNCTION public.claim_next_run(int) TO wf_worker")


def upgrade() -> None:
    _replace(_WITH_RECOVERED)


def downgrade() -> None:
    _replace(_ORIGINAL)
