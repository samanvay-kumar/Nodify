import logging
import uuid
from pathlib import Path

import pytest
from sqlalchemy import text

from app.core.db import Database
from app.core.errors import AppError
from app.models import TENANT_SCOPED_TABLES
from app.services.tenant_service import delete_tenant
from tests.integration.conftest import Factory, rendered_logs


def _rows_per_tenant(db: Database, tenant_id: uuid.UUID) -> dict[str, int]:
    with db.tenant_session(tenant_id) as session:
        counts = {
            table: session.execute(text(f"SELECT count(*) FROM {table}")).scalar_one()  # noqa: S608
            for table in ("tenants", *TENANT_SCOPED_TABLES)
        }
    return counts


def test_delete_removes_the_tenant_its_rows_and_files_only(
    make: Factory,
    db: Database,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    acme = make.full_tenant("Acme", tmp_path)
    globex = make.full_tenant("Globex", tmp_path)
    globex_rows = _rows_per_tenant(db, globex.id)
    admin_id = uuid.uuid4()

    with caplog.at_level(logging.INFO):
        delete_tenant(db, acme.id, tmp_path, deleted_by=admin_id)

    assert set(_rows_per_tenant(db, acme.id).values()) == {0}
    assert _rows_per_tenant(db, globex.id) == globex_rows
    assert min(globex_rows.values()) >= 1
    assert not (tmp_path / str(acme.id)).exists()
    assert (tmp_path / str(globex.id) / "evidence.txt").read_text() == "Globex"
    assert f"tenant.deleted tenant_id={acme.id} platform_admin_id={admin_id}" in rendered_logs(
        caplog
    )


def test_unknown_tenant_is_not_found_and_nothing_changes(
    make: Factory, db: Database, tmp_path: Path
) -> None:
    globex = make.full_tenant("Globex", tmp_path)
    globex_rows = _rows_per_tenant(db, globex.id)

    with pytest.raises(AppError) as raised:
        delete_tenant(db, uuid.uuid4(), tmp_path, deleted_by=uuid.uuid4())

    assert raised.value.status_code == 404
    assert _rows_per_tenant(db, globex.id) == globex_rows


def test_tenant_without_files_is_deleted(make: Factory, db: Database, tmp_path: Path) -> None:
    acme = make.tenant("Acme")

    delete_tenant(db, acme.id, tmp_path, deleted_by=uuid.uuid4())

    with db.platform_session() as session:
        assert (
            session.execute(
                text("SELECT count(*) FROM tenants WHERE id = :id"), {"id": acme.id}
            ).scalar_one()
            == 0
        )
