from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from sqlalchemy import Engine, inspect, text

from app.core.config import Role
from app.models import TENANT_SCOPED_TABLES, Base


def test_migration_matches_the_models(role_engines: dict[Role, Engine]) -> None:
    with role_engines["wf_owner"].connect() as conn:
        diff = compare_metadata(MigrationContext.configure(conn), Base.metadata)

    assert diff == []


def test_every_tenant_table_forces_rls(role_engines: dict[Role, Engine]) -> None:
    with role_engines["wf_owner"].connect() as conn:
        rows = conn.execute(
            text(
                "SELECT relname, relrowsecurity, relforcerowsecurity FROM pg_class "
                "WHERE relnamespace = 'public'::regnamespace AND relkind = 'r'"
            )
        ).all()
    flags = {name: (enabled, forced) for name, enabled, forced in rows}

    for table in ("tenants", *TENANT_SCOPED_TABLES):
        assert flags[table] == (True, True), table


def test_downgrade_and_upgrade_round_trip(
    alembic_config: Config, role_engines: dict[Role, Engine]
) -> None:
    owner = role_engines["wf_owner"]

    command.downgrade(alembic_config, "base")
    with owner.connect() as conn:
        assert inspect(conn).get_table_names() == ["alembic_version"]
        functions = conn.execute(
            text("SELECT count(*) FROM pg_proc WHERE proname = 'claim_next_run'")
        ).scalar_one()
        assert functions == 0

    command.upgrade(alembic_config, "head")
    with owner.connect() as conn:
        assert set(inspect(conn).get_table_names()) == {*Base.metadata.tables, "alembic_version"}
