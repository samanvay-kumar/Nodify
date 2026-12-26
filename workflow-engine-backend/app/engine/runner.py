"""Executes a claimed run against the database, node by node (ARCHITECTURE §7).

Each step reads the run in a short transaction, runs the handler with no transaction open
(a webhook may wait on an external API), then commits the node result, the new context and
the next position in one transaction fenced by the lease token. If the token no longer
matches, another worker owns the run: this one rolls back and drops it. This is the only
engine module that touches the database.
"""

import logging
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.core.audit import Actor, ActorType, audit, set_actor
from app.core.db import WorkerDatabase
from app.core.logging import log_event
from app.engine.graph import Graph, Node, WebhookNode, parse_graph
from app.engine.handlers import execute_node
from app.engine.handlers.webhook import send_with_httpx
from app.engine.steps import NODE_RUN_STATUS, HttpSender, StepEnv, StepKind, StepResult
from app.engine.templates import with_node_output
from app.engine.traversal import RunOutcome, Transition, decide_transition
from app.models import (
    NodeRun,
    Notification,
    Task,
    TaskType,
    Tenant,
    User,
    WorkflowRun,
    WorkflowVersion,
)

logger = logging.getLogger(__name__)

LEASE_SECONDS = 60


@dataclass(frozen=True)
class Claim:
    run_id: uuid.UUID
    tenant_id: uuid.UUID
    lease_token: uuid.UUID
    recovered: bool = False


class LeaseLostError(Exception):
    """The run's lease token changed: another worker reclaimed it after this lease expired."""


@dataclass
class _Snapshot:
    run: WorkflowRun
    graph: Graph | None
    tenant: Tenant
    open_node_run: NodeRun | None


def execute_run(
    db: WorkerDatabase, claim: Claim, http: HttpSender = send_with_httpx
) -> RunOutcome | None:
    """Advance the run until it pauses, waits for a retry or ends.

    Returns how the run stopped, or None when it was dropped (lease lost) or handed back
    (tenant suspended).
    """
    session = db.tenant_session(claim.tenant_id)
    set_actor(session, Actor(ActorType.WORKER))
    with session:
        return _RunExecution(session, claim, http).run()


class _RunExecution:
    def __init__(self, session: Session, claim: Claim, http: HttpSender) -> None:
        self.session = session
        self.claim = claim
        self.http = http
        self.users = _DatabaseUsers(session)
        self.log_fields: dict[str, Any] = {"tenant_id": claim.tenant_id, "run_id": claim.run_id}

    def run(self) -> RunOutcome | None:
        try:
            while True:
                transition = self._step()
                if transition is None:
                    return None
                if transition.outcome is not RunOutcome.CONTINUE:
                    return transition.outcome
        except LeaseLostError:
            self._log(
                logging.WARNING,
                "worker.lease_lost",
                action="dropped the run; another worker holds a newer lease",
            )
            return None

    def _step(self) -> Transition | None:
        with self.session.begin():
            snapshot = self._load()
            if snapshot.tenant.status != "active":
                self._fenced_update({"status": "queued", "locked_until": None, "lease_token": None})
                requeued = True
            else:
                requeued = False
        if requeued:
            self._log(
                logging.INFO,
                "run.requeued",
                reason="tenant_suspended",
                action="resumes when the tenant is reactivated",
            )
            return None

        run = snapshot.run
        node = snapshot.graph.node(run.current_node_id) if snapshot.graph else None
        open_row = snapshot.open_node_run
        attempt = open_row.attempts + 1 if open_row else 1
        result = self._execute(node, run, snapshot.tenant, attempt)
        if snapshot.graph is None:
            transition = Transition(RunOutcome.FAILED)
        else:
            transition = decide_transition(snapshot.graph, run.current_node_id, result)

        with self.session.begin():
            task_type = None
            if transition.outcome is RunOutcome.PAUSED and result.task is not None:
                task_type = self.session.get(TaskType, result.task.task_type_id)
                if task_type is None:
                    result = StepResult(
                        StepKind.FAIL,
                        error={"message": "task type no longer exists"},
                        input=result.input,
                    )
                    transition = Transition(RunOutcome.FAILED)
            task_id = self._commit(snapshot, node, result, transition, task_type)
        self._log_outcome(snapshot, node, result, transition, task_id)
        return transition

    def _load(self) -> _Snapshot:
        run = self.session.get(WorkflowRun, self.claim.run_id, populate_existing=True)
        if run is None or run.lease_token != self.claim.lease_token or run.status != "running":
            raise LeaseLostError
        tenant = self.session.get(Tenant, self.claim.tenant_id, populate_existing=True)
        if tenant is None:
            raise LeaseLostError
        version = self.session.get(WorkflowVersion, run.version_id)
        self.log_fields.update(workflow_id=run.workflow_id, version_id=run.version_id)
        try:
            graph = parse_graph(version.graph) if version else None
        except ValueError:
            # Publishing validates, so this is a damaged version; _execute fails the run.
            graph = None
        open_row = self.session.scalars(
            select(NodeRun)
            .where(
                NodeRun.run_id == run.id,
                NodeRun.node_id == run.current_node_id,
                NodeRun.status == "running",
            )
            .order_by(NodeRun.seq.desc())
            .limit(1)
        ).first()
        return _Snapshot(run, graph, tenant, open_row)

    def _execute(
        self, node: Node | None, run: WorkflowRun, tenant: Tenant, attempt: int
    ) -> StepResult:
        if node is None:
            return StepResult(
                StepKind.FAIL,
                error={"message": f"node {run.current_node_id!r} is not in the run's version"},
            )
        env = StepEnv(run.id, tenant.signing_secret, self.http, self.users, attempt)
        try:
            return execute_node(node, run.context, env)
        except Exception as exc:
            # A handler bug must end the run, not crash the worker and be reclaimed forever.
            self._log(
                logging.ERROR,
                "run.step_crashed",
                node_id=node.id,
                error_type=type(exc).__name__,
                action="failing the run",
            )
            return StepResult(
                StepKind.FAIL,
                error={"message": "internal error while running the node"},
                attempts=attempt,
            )

    def _commit(
        self,
        snapshot: _Snapshot,
        node: Node | None,
        result: StepResult,
        transition: Transition,
        task_type: TaskType | None,
    ) -> uuid.UUID | None:
        run = snapshot.run
        node_id = run.current_node_id
        now: datetime = self.session.execute(select(func.now())).scalar_one()
        context = run.context
        if result.kind not in (StepKind.RETRY, StepKind.PAUSE):
            context = with_node_output(context, node_id, result.output)

        released = {"locked_until": None, "lease_token": None}
        match transition.outcome:
            case RunOutcome.CONTINUE:
                values: dict[str, Any] = {
                    "current_node_id": transition.node_id,
                    "context": context,
                    "locked_until": now + timedelta(seconds=LEASE_SECONDS),
                }
            case RunOutcome.RETRY:
                delay = timedelta(seconds=result.retry_in_seconds or 0)
                values = {"status": "queued", "next_attempt_at": now + delay, **released}
            case RunOutcome.PAUSED:
                values = {"status": "paused", **released}
            case RunOutcome.SUCCEEDED:
                values = {
                    "status": "success",
                    "context": context,
                    "output": result.output,
                    "finished_at": now,
                    **released,
                }
            case RunOutcome.FAILED:
                values = {
                    "status": "failed",
                    "context": context,
                    "output": result.output,
                    "error": result.run_error(node_id),
                    "finished_at": now,
                    **released,
                }
        self._fenced_update(values)

        self._record_node_run(snapshot, node, result, now)
        if transition.outcome is RunOutcome.PAUSED and result.task and task_type:
            return self._create_task(run, node_id, result, task_type)
        return None

    def _fenced_update(self, values: dict[str, Any]) -> None:
        updated = self.session.execute(
            update(WorkflowRun)
            .where(
                WorkflowRun.id == self.claim.run_id,
                WorkflowRun.lease_token == self.claim.lease_token,
                WorkflowRun.status == "running",
            )
            .values(**values)
            .execution_options(synchronize_session=False)
        ).rowcount
        if updated != 1:
            raise LeaseLostError
        audit(
            self.session,
            tenant_id=self.claim.tenant_id,
            action="update",
            entity="workflow_run",
            entity_id=self.claim.run_id,
            changes=values,
        )

    def _record_node_run(
        self, snapshot: _Snapshot, node: Node | None, result: StepResult, now: datetime
    ) -> None:
        row = snapshot.open_node_run
        if row is None:
            last_seq = self.session.scalar(
                select(func.max(NodeRun.seq)).where(NodeRun.run_id == snapshot.run.id)
            )
            row = NodeRun(
                tenant_id=self.claim.tenant_id,
                run_id=snapshot.run.id,
                seq=(last_seq or 0) + 1,
                node_id=snapshot.run.current_node_id,
                node_type=node.type if node else "unknown",
            )
            self.session.add(row)
        row.status = NODE_RUN_STATUS[result.kind]
        row.input = result.input
        row.output = None if result.kind is StepKind.PAUSE else result.output
        row.attempts = result.attempts
        row.error = result.error
        row.finished_at = None if result.kind is StepKind.RETRY else now

    def _create_task(
        self, run: WorkflowRun, node_id: str, result: StepResult, task_type: TaskType
    ) -> uuid.UUID:
        request = result.task
        assert request is not None  # noqa: S101 - only called for a pause with a task
        task = Task(
            id=uuid.uuid4(),
            tenant_id=run.tenant_id,
            run_id=run.id,
            node_id=node_id,
            task_type_id=request.task_type_id,
            assignee_id=request.assignee_id,
            title=request.title,
            instructions=request.instructions,
            context=list(request.context),
            # A snapshot, so editing the task type later never breaks this open task.
            form_schema=task_type.fields,
        )
        self.session.add(task)
        self.session.add(
            Notification(
                tenant_id=run.tenant_id,
                user_id=request.assignee_id,
                message=f"New task: {request.title}",
                link=f"/tasks/{task.id}",
            )
        )
        return task.id

    def _log_outcome(
        self,
        snapshot: _Snapshot,
        node: Node | None,
        result: StepResult,
        transition: Transition,
        task_id: uuid.UUID | None,
    ) -> None:
        node_id = snapshot.run.current_node_id
        http_status = None
        if isinstance(node, WebhookNode) and isinstance(result.output, dict):
            http_status = result.output.get("status_code")
        max_attempts = node.config.max_attempts if isinstance(node, WebhookNode) else None
        reason = (result.error or {}).get("message")

        if transition.outcome is RunOutcome.RETRY:
            self._log(
                logging.WARNING,
                "webhook.retry_scheduled",
                node_id=node_id,
                http_status=http_status,
                reason=reason if http_status is None else None,
                attempt=result.attempts,
                max_attempts=max_attempts,
                retry_in_ms=int((result.retry_in_seconds or 0) * 1000),
            )
        elif transition.failure_branch:
            self._log(
                logging.WARNING,
                "run.failure_branch_taken",
                node_id=node_id,
                http_status=http_status,
                reason=reason,
                attempts=result.attempts,
                action=f"continuing at {transition.node_id}",
            )
        elif node is not None and node.type == "condition":
            self._log(logging.INFO, "run.branch_selected", node_id=node_id, branch=result.handle)
        elif transition.outcome is RunOutcome.PAUSED:
            self._log(logging.INFO, "run.paused", node_id=node_id, task_id=task_id)
        elif transition.outcome is RunOutcome.SUCCEEDED:
            self._log(
                logging.INFO,
                "run.succeeded",
                node_id=node_id,
                http_status=http_status,
                attempt=result.attempts if http_status is not None else None,
                duration_ms=_elapsed_ms(snapshot.run.created_at),
            )
        elif transition.outcome is RunOutcome.FAILED:
            self._log(
                logging.ERROR,
                "run.failed",
                node_id=node_id,
                http_status=http_status,
                reason=reason,
                attempts=result.attempts,
                outcome="run marked failed",
            )

    def _log(self, level: int, event: str, **fields: Any) -> None:
        log_event(logger, level, event, **self.log_fields, **fields)


def _elapsed_ms(since: datetime) -> int:
    return int((datetime.now(since.tzinfo) - since).total_seconds() * 1000)


class _DatabaseUsers:
    """Dynamic assignee lookup, scoped by RLS to the run's tenant."""

    def __init__(self, session: Session) -> None:
        self.session = session

    def find_active_user(self, reference: str) -> uuid.UUID | None:
        try:
            condition = User.id == uuid.UUID(reference)
        except ValueError:
            condition = User.email == reference.strip().lower()
        with self.session.begin():
            return self.session.scalar(select(User.id).where(condition, User.is_active))
