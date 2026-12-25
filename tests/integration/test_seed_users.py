"""演示账号种子集成测试：临时 SQLite 显式迁移，密码由测试显式传入。"""

import os
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest
from alembic.config import Config
from sqlalchemy.orm import Session, sessionmaker

from alembic import command
from contexts.supply_chain.domain.models import Role, User
from contexts.supply_chain.infrastructure.repositories import SqlUserRepository
from shared.infrastructure.db.models.supply_chain import UserModel
from shared.infrastructure.db.seed import DEMO_ACCOUNTS, seed_demo_users
from shared.infrastructure.db.session import create_db_engine, create_session_factory
from shared.infrastructure.security.password import verify_password

REPO_ROOT = Path(__file__).resolve().parents[2]
TEST_PASSWORD = "unit-test-demo-pass"


def _alembic_config(db_url: str) -> Config:
    cfg = Config(str(REPO_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(REPO_ROOT / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    return cfg


@pytest.fixture
def db_url(tmp_path: Path) -> str:
    url = f"sqlite:///{tmp_path / 'seed.db'}"
    command.upgrade(_alembic_config(url), "head")
    return url


@pytest.fixture
def session_factory(db_url: str) -> Iterator[sessionmaker[Session]]:
    engine = create_db_engine(db_url)
    try:
        yield create_session_factory(engine)
    finally:
        engine.dispose()


def test_seed_demo_users_creates_four_accounts_with_hashed_passwords(
    session_factory: sessionmaker[Session],
) -> None:
    with session_factory() as session:
        created = seed_demo_users(session, TEST_PASSWORD)

    assert created == ["planner", "buyer", "viewer", "finance"]
    with session_factory() as session:
        repo = SqlUserRepository(session)
        users = {user.username: user for user in repo.list()}

    assert set(users) == {"planner", "buyer", "viewer", "finance"}
    assert users["planner"].role is Role.PLANNER
    assert users["buyer"].role is Role.BUYER
    assert users["viewer"].role is Role.VIEWER
    assert users["finance"].role is Role.FINANCE
    assert users["finance"].display_name == "财务"
    for user in users.values():
        assert user.password_hash != TEST_PASSWORD
        assert verify_password(TEST_PASSWORD, user.password_hash) is True
        assert user.display_name


def test_seed_demo_users_is_idempotent_and_does_not_overwrite_existing(
    session_factory: sessionmaker[Session],
) -> None:
    with session_factory() as session:
        seed_demo_users(session, TEST_PASSWORD)
    with session_factory() as session:
        planner_before = SqlUserRepository(session).get_by_username("planner")

    with session_factory() as session:
        created_again = seed_demo_users(session, "another-test-pass")

    assert created_again == []
    with session_factory() as session:
        planner_after = SqlUserRepository(session).get_by_username("planner")
    assert planner_after == planner_before
    assert planner_before is not None
    assert verify_password(TEST_PASSWORD, planner_before.password_hash) is True
    assert verify_password("another-test-pass", planner_before.password_hash) is False


def test_seed_demo_users_rejects_blank_password(
    session_factory: sessionmaker[Session],
) -> None:
    with session_factory() as session:
        with pytest.raises(ValueError):
            seed_demo_users(session, "   ")
        assert session.query(UserModel).count() == 0


def test_seed_demo_users_only_fills_missing_accounts(
    session_factory: sessionmaker[Session],
) -> None:
    with session_factory() as session:
        SqlUserRepository(session).insert(
            User(username="buyer", password_hash="existing-hash", role=Role.BUYER)
        )
    with session_factory() as session:
        created = seed_demo_users(session, TEST_PASSWORD)
    assert created == ["planner", "viewer", "finance"]
    with session_factory() as session:
        repo = SqlUserRepository(session)
        assert repo.get_by_username("buyer").password_hash == "existing-hash"  # type: ignore[union-attr]
        assert len(repo.list()) == len(DEMO_ACCOUNTS)


def test_seed_cli_script_writes_accounts(db_url: str) -> None:
    script = REPO_ROOT / "scripts" / "seed_demo_users.py"
    result = subprocess.run(
        [
            sys.executable,
            str(script),
            "--password",
            TEST_PASSWORD,
            "--database-url",
            db_url,
        ],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert "created 4 accounts: planner, buyer, viewer, finance" in result.stdout
    assert TEST_PASSWORD not in result.stdout
    assert TEST_PASSWORD not in result.stderr

    engine = create_db_engine(db_url)
    try:
        with create_session_factory(engine)() as session:
            users = SqlUserRepository(session).list()
    finally:
        engine.dispose()
    assert [u.username for u in users] == ["planner", "buyer", "viewer", "finance"]

    second = subprocess.run(
        [
            sys.executable,
            str(script),
            "--password",
            TEST_PASSWORD,
            "--database-url",
            db_url,
        ],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert second.returncode == 0, second.stderr
    assert "0" in second.stdout

    missing = subprocess.run(
        [sys.executable, str(script), "--database-url", db_url],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
        env={**os.environ, "DEMO_USER_PASSWORD": ""},
    )
    assert missing.returncode != 0


def test_demo_accounts_roles_match_expected() -> None:
    assert [(username, role) for username, role, _ in DEMO_ACCOUNTS] == [
        ("planner", "planner"),
        ("buyer", "buyer"),
        ("viewer", "viewer"),
        ("finance", "finance"),
    ]
