"""Create the database roles and databases on Neon as the project owner (ARCHITECTURE §4).

    uv run python -m scripts.db_bootstrap check    # what the owner can do; changes nothing
    uv run python -m scripts.db_bootstrap apply    # create or re-password roles, create databases
    uv run python -m scripts.db_bootstrap verify   # every role logs in to both databases

Connects as the owner from DATABASE_URL. Role URLs come from app.core.config, so apply sets
exactly the passwords the API will use; re-run it after rotating the owner password.
Passwords are sent as SCRAM-SHA-256 verifiers, so the plain text never appears in SQL that
the server may log. Neon is the exception: its control plane accepts only plaintext role
passwords (over the TLS connection) and stores them as SCRAM itself. No URL, host or password
is ever printed.
"""

import base64
import hashlib
import hmac
import secrets
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass

import psycopg
from psycopg import sql
from pydantic import SecretStr, ValidationError
from sqlalchemy.engine import make_url

from app.core.config import DEV_DATABASE, ROLES, TEST_DATABASE, DatabaseSettings, Role


@dataclass(frozen=True)
class DbUrl:
    source: str
    user: str
    password: str
    host: str
    database: str
    sslmode: str
    conninfo: str

    @classmethod
    def from_secret(cls, source: str, secret: SecretStr) -> "DbUrl":
        url = make_url(secret.get_secret_value())
        return cls(
            source=source,
            user=url.username or "",
            password=url.password or "",
            host=url.host or "",
            database=url.database or "",
            sslmode=str(url.query.get("sslmode", "")),
            conninfo=url.set(drivername="postgresql").render_as_string(hide_password=False),
        )

    def for_database(self, database: str) -> str:
        return make_url(self.conninfo).set(database=database).render_as_string(hide_password=False)


RoleUrls = dict[tuple[Role, bool], DbUrl]


class Report:
    def __init__(self) -> None:
        self.failures = 0
        self._hide: list[str] = []

    def hide(self, values: list[str]) -> None:
        """Never print these, even when a driver error message quotes them."""
        self._hide = sorted({v for v in values if v}, key=len, reverse=True)

    def line(self, status: str, item: str, detail: str = "") -> None:
        if status == "FAIL":
            self.failures += 1
        for secret in self._hide:
            detail = detail.replace(secret, "***")
        print(f"{status:<4} {item}{': ' + detail if detail else ''}")

    def check(self, ok: bool, item: str, detail: str = "") -> None:
        self.line("PASS" if ok else "FAIL", item, detail)

    def error(self, item: str, exc: BaseException) -> None:
        sqlstate = getattr(exc, "sqlstate", None)
        first_line = (str(exc).strip().splitlines() or [""])[0]
        code = f" [{sqlstate}]" if sqlstate else ""
        self.line("FAIL", item, f"{type(exc).__name__}{code} {first_line}")


def scram_verifier(password: str, iterations: int = 4096) -> str:
    """The SCRAM-SHA-256 verifier Postgres stores for a password (RFC 5802 / 7677)."""
    salt = secrets.token_bytes(16)
    salted = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, iterations)
    client_key = hmac.new(salted, b"Client Key", hashlib.sha256).digest()
    stored_key = hashlib.sha256(client_key).digest()
    server_key = hmac.new(salted, b"Server Key", hashlib.sha256).digest()

    def b64(raw: bytes) -> str:
        return base64.b64encode(raw).decode()

    return f"SCRAM-SHA-256${iterations}:{b64(salt)}${b64(stored_key)}:{b64(server_key)}"


def set_role_password(
    role: str, password: str, *, exists: bool, plaintext: bool = False
) -> sql.Composed:
    return sql.SQL("{} ROLE {} LOGIN PASSWORD {}").format(
        sql.SQL("ALTER" if exists else "CREATE"),
        sql.Identifier(role),
        sql.Literal(password if plaintext else scram_verifier(password)),
    )


def is_neon(url: DbUrl) -> bool:
    return url.host.endswith(".neon.tech")


def one_row(conn: psycopg.Connection, query: str) -> tuple:
    row = conn.execute(query).fetchone()
    if row is None:
        raise RuntimeError("query returned no row")
    return row


@contextmanager
def connect(
    report: Report, url: DbUrl, *, database: str | None = None, autocommit: bool = False
) -> Iterator[psycopg.Connection | None]:
    target = database or url.database
    try:
        conn = psycopg.connect(url.for_database(target), autocommit=autocommit, connect_timeout=15)
    except psycopg.Error as exc:
        report.error(f"connect as {url.user} to {target}", exc)
        yield None
        return
    with conn:
        yield conn


def load(report: Report) -> tuple[DbUrl, RoleUrls] | None:
    try:
        settings = DatabaseSettings()
    except ValidationError as exc:  # hide_input_in_errors: messages carry no values
        for error in exc.errors():
            field = ".".join(str(part) for part in error["loc"]).upper() or ".env"
            message = error["msg"].removeprefix("Value error, ")
            report.line("FAIL", field, message)
        return None
    if settings.pooler_host_replaced:
        report.line("INFO", "DATABASE_URL uses a -pooler host", "using the direct host instead")
    admin = DbUrl.from_secret("DATABASE_URL", settings.database_url)
    roles: RoleUrls = {
        (role, test): DbUrl.from_secret(
            settings.role_url_source(role, test=test), settings.role_url(role, test=test)
        )
        for role in ROLES
        for test in (False, True)
    }
    report.hide([v for u in [admin, *roles.values()] for v in (u.password, u.host, u.conninfo)])
    return admin, roles


def check_urls(report: Report, admin: DbUrl, roles: RoleUrls) -> None:
    """Overrides, if any, must still describe the right role, database and password."""
    report.check(admin.sslmode == "require", "DATABASE_URL has sslmode=require", admin.sslmode)
    for (role, test), url in roles.items():
        database = TEST_DATABASE if test else DEV_DATABASE
        ok = url.user == role and url.database == database
        detail = "" if ok else f"targets {url.user}@{url.database}"
        report.check(ok, f"{role}@{database} ({url.source})", detail)
        if test:
            dev = roles[(role, False)]
            same = (url.password, url.host) == (dev.password, dev.host)
            detail = "" if same else "roles are shared by both databases: same password and host"
            report.check(same, f"{role} test URL matches its dev URL", detail)


def check_owner(report: Report, admin: DbUrl, roles: RoleUrls) -> None:
    with connect(report, admin) as conn:
        if conn is None:
            return
        report.line("PASS", f"connect as {admin.user} to {admin.database}")
        user, version, major, createrole, createdb, superuser, bypass = one_row(
            conn,
            "SELECT current_user, current_setting('server_version'), "
            "current_setting('server_version_num')::int / 10000, "
            "rolcreaterole, rolcreatedb, rolsuper, rolbypassrls "
            "FROM pg_roles WHERE rolname = current_user",
        )
        report.line("INFO", "server version", f"PostgreSQL {version} (major {major})")
        report.check(user == "neondb_owner", "current_user is neondb_owner", user)
        # Checked on the client side: behind Neon's pooler, pg_stat_ssl describes the
        # pooler-to-server hop, which reports no TLS even though this connection uses it.
        report.check(conn.pgconn.ssl_in_use, "connection uses TLS")
        report.check(createrole, "owner has CREATEROLE")
        report.check(createdb, "owner has CREATEDB")
        report.line("INFO", "owner attributes", f"superuser={superuser} bypassrls={bypass}")

        existing = dict(
            conn.execute(
                "SELECT rolname, format('login=%%s superuser=%%s bypassrls=%%s',"
                " rolcanlogin, rolsuper, rolbypassrls) FROM pg_roles WHERE rolname = ANY(%s)",
                (list(ROLES),),
            ).fetchall()
        )
        for role in ROLES:
            report.line("INFO", f"role {role}", existing.get(role, "does not exist yet"))
        databases = dict(
            conn.execute(
                "SELECT datname, pg_get_userbyid(datdba) FROM pg_database WHERE datname = ANY(%s)",
                ([DEV_DATABASE, TEST_DATABASE],),
            ).fetchall()
        )
        for name in (DEV_DATABASE, TEST_DATABASE):
            owner = databases.get(name)
            report.line(
                "INFO", f"database {name}", f"owner {owner}" if owner else "not created yet"
            )

        for role in ROLES:
            exists = role in existing
            verb = "ALTER" if exists else "CREATE"
            try:
                with conn.transaction(force_rollback=True):
                    conn.execute(
                        set_role_password(role, roles[(role, False)].password, exists=exists)
                    )
                report.line("PASS", f"can {verb} ROLE {role} (rolled back)")
            except psycopg.Error as exc:
                report.error(f"{verb} ROLE {role}", exc)

        check_schema_grantable(report, conn, admin.database)

    # CREATE DATABASE cannot run inside a transaction, so prove it with a throwaway database.
    probe = f"wf_probe_{secrets.token_hex(4)}"
    with connect(report, admin, autocommit=True) as conn:
        if conn is None:
            return
        try:
            conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(probe)))
            report.line("PASS", f"can CREATE DATABASE ({probe})")
        except psycopg.Error as exc:
            report.error("CREATE DATABASE", exc)
            return
        try:
            conn.execute(sql.SQL("DROP DATABASE {}").format(sql.Identifier(probe)))
            report.line("PASS", f"dropped {probe}")
        except psycopg.Error as exc:
            report.error(f"DROP DATABASE {probe} (drop it by hand)", exc)


def check_schema_grantable(report: Report, conn: psycopg.Connection, database: str) -> None:
    schema_owner, db_owner = one_row(
        conn,
        "SELECT pg_get_userbyid(n.nspowner), pg_get_userbyid(d.datdba) "
        "FROM pg_namespace n, pg_database d "
        "WHERE n.nspname = 'public' AND d.datname = current_database()",
    )
    effective = db_owner if schema_owner == "pg_database_owner" else schema_owner
    report.check(
        effective == "neondb_owner",
        f"owner can grant on {database}.public",
        f"schema owner {schema_owner}, database owner {db_owner}",
    )


def apply(report: Report, admin: DbUrl, roles: RoleUrls) -> None:
    with connect(report, admin, autocommit=True) as conn:
        if conn is None:
            return
        existing_roles = {
            row[0]
            for row in conn.execute(
                "SELECT rolname FROM pg_roles WHERE rolname = ANY(%s)", (list(ROLES),)
            )
        }
        for role in ROLES:
            exists = role in existing_roles
            password = roles[(role, False)].password
            conn.execute(set_role_password(role, password, exists=exists, plaintext=is_neon(admin)))
            report.line("DONE", f"{'re-passworded' if exists else 'created'} role {role}")
        existing_dbs = {
            row[0]
            for row in conn.execute(
                "SELECT datname FROM pg_database WHERE datname = ANY(%s)",
                ([DEV_DATABASE, TEST_DATABASE],),
            )
        }
        for database in (DEV_DATABASE, TEST_DATABASE):
            if database in existing_dbs:
                report.line("SKIP", f"database {database} exists")
            else:
                conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(database)))
                report.line("DONE", f"created database {database}")

    for database in (DEV_DATABASE, TEST_DATABASE):
        with connect(report, admin, database=database) as conn:
            if conn is None:
                return
            check_schema_grantable(report, conn, database)
            conn.execute("REVOKE CREATE ON SCHEMA public FROM PUBLIC")
            conn.execute("GRANT USAGE, CREATE ON SCHEMA public TO wf_owner")
            conn.execute("GRANT USAGE ON SCHEMA public TO wf_app, wf_worker, wf_platform")
            conn.execute(
                sql.SQL("GRANT CONNECT ON DATABASE {} TO {}").format(
                    sql.Identifier(database), sql.SQL(", ").join(map(sql.Identifier, ROLES))
                )
            )
            report.line("DONE", f"{database}: schema public privileges")

    verify(report, admin, roles)


def verify(report: Report, admin: DbUrl, roles: RoleUrls) -> None:
    """Each role logs in with its own URL; only wf_owner may create objects in public."""
    for (role, _test), url in roles.items():
        with connect(report, url) as conn:
            if conn is None:
                continue
            user, database, usage, create, superuser, bypass = one_row(
                conn,
                "SELECT current_user, current_database(), "
                "has_schema_privilege('public', 'USAGE'), "
                "has_schema_privilege('public', 'CREATE'), "
                "rolsuper, rolbypassrls FROM pg_roles WHERE rolname = current_user",
            )
            ok = (
                user == role
                and usage
                and create == (role == "wf_owner")
                and not superuser
                and not bypass
            )
            report.check(
                ok,
                f"login {role}@{database}",
                f"usage={usage} create={create} superuser={superuser} bypassrls={bypass}",
            )


def check(report: Report, admin: DbUrl, roles: RoleUrls) -> None:
    check_urls(report, admin, roles)
    check_owner(report, admin, roles)


COMMANDS = {"check": check, "apply": apply, "verify": verify}


def main(argv: list[str]) -> int:
    if len(argv) != 1 or argv[0] not in COMMANDS:
        print(f"usage: python -m scripts.db_bootstrap {{{'|'.join(COMMANDS)}}}", file=sys.stderr)
        return 2
    report = Report()
    loaded = load(report)
    if loaded is None:
        return 1
    admin, roles = loaded
    if argv[0] == "apply":
        check_urls(report, admin, roles)
        if report.failures:
            print("\nFix the URLs before applying.")
            return 1
    COMMANDS[argv[0]](report, admin, roles)
    print("\nOK" if not report.failures else f"\n{report.failures} check(s) failed")
    return 1 if report.failures else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
