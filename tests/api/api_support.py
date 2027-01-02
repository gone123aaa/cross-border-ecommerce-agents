"""API 层测试支撑：临时 SQLite + Alembic、显式测试账号与令牌、假 ERP 数据。

测试不读取本机 `.env`，不访问真实网络；所有配置、口令与密钥都在用例内显式构造。
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import Engine
from sqlalchemy.orm import Session, sessionmaker

from alembic import command
from api.main import create_app
from contexts.ads_operations.infrastructure.fake_ad_adapter import FakeAdTrafficRepository
from contexts.ads_operations.interface.dependencies import (
    build_ads_operations_container,
)
from contexts.cs_operations.interface.dependencies import (
    build_cs_operations_container,
)
from contexts.product_research.infrastructure.fake_data_adapters import (
    FakeAmazonProductAdapter,
    FakeCategoryAdapter,
    FakeKeywordAdapter,
    FakeReviewAdapter,
    FakeSupplierAdapter,
    FakeTrendAdapter,
)
from contexts.product_research.infrastructure.fake_llm_adapter import FakeLLMAdapter
from contexts.product_research.interface.dependencies import (
    build_product_research_container,
)
from contexts.supply_chain.application.services import SupplyChainService
from contexts.supply_chain.infrastructure.fake_erp_write import FakeErpWriteAdapter
from contexts.supply_chain.interface.dependencies import build_supply_chain_container
from shared.infrastructure.config import Settings
from shared.infrastructure.db.seed import seed_demo_users
from shared.infrastructure.db.session import create_db_engine, create_session_factory
from shared.infrastructure.security.token import create_access_token
from tests.integration.orchestration_support import FakeMasterData

REPO_ROOT = Path(__file__).resolve().parents[2]
TEST_JWT_SECRET = "api-test-only-jwt-secret-0123456789abcdef"
TEST_PASSWORD = "api-test-only-pass"


def _alembic_config(db_url: str) -> Config:
    """构造指向临时数据库的 Alembic 配置。"""
    cfg = Config(str(REPO_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(REPO_ROOT / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    return cfg


def make_settings(tmp_path: Path, **overrides: object) -> Settings:
    """显式构造测试配置，允许按用例覆盖字段。"""
    params: dict[str, object] = {
        "database_url": f"sqlite:///{tmp_path / 'api.db'}",
        "jwt_secret": TEST_JWT_SECRET,
        "replenishment_scheduler_enabled": False,
        # N4：测试配置显式不读取本机 .env（CLAUDE.md §5.1）
        "_env_file": None,
    }
    params.update(overrides)
    return Settings(**params)


def prepare_session_factory(db_url: str) -> tuple[Engine, sessionmaker[Session]]:
    """对临时 SQLite 执行迁移并返回引擎与会话工厂。"""
    command.upgrade(_alembic_config(db_url), "head")
    engine = create_db_engine(db_url)
    return engine, create_session_factory(engine)


class ApiHarness:
    """一个 API 测试实例：可复用的临时库、测试账号、令牌与 TestClient。"""

    def __init__(
        self,
        tmp_path: Path,
        *,
        seed: bool = True,
        master_data: Any | None = None,
        erp: Any | None = None,
        supply_chain_explainer: Any | None = None,
        product_research: Any | None = None,
        llm: Any | None = None,
        amazon: Any | None = None,
        trend: Any | None = None,
        category: Any | None = None,
        review: Any | None = None,
        keyword: Any | None = None,
        supplier: Any | None = None,
        okdata: Any | None = None,
        ads_traffic: Any | None = None,
        ads_explainer: Any | None = None,
        cs_operations: Any | None = None,
        cs_model: Any | None = None,
        **settings_overrides: object,
    ) -> None:
        self.settings = make_settings(tmp_path, **settings_overrides)
        self.engine, self.session_factory = prepare_session_factory(self.settings.database_url)
        if seed:
            with self.session_factory() as session:
                seed_demo_users(session, TEST_PASSWORD)
        self.master = master_data if master_data is not None else FakeMasterData()
        self.erp = erp if erp is not None else FakeErpWriteAdapter()
        self.supply_chain = build_supply_chain_container(
            self.settings,
            self.session_factory,
            master_data=self.master,
            erp=self.erp,
            explainer=supply_chain_explainer,
        )
        self.ads_traffic = (
            ads_traffic if ads_traffic is not None else FakeAdTrafficRepository()
        )
        self.ads_operations = build_ads_operations_container(
            self.settings,
            self.session_factory,
            traffic=self.ads_traffic,
            explainer=ads_explainer,
        )
        self.cs_operations = (
            cs_operations
            if cs_operations is not None
            else build_cs_operations_container(
                self.settings, self.session_factory, model=cs_model
            )
        )
        self.product_research = (
            product_research
            if product_research is not None
            else build_product_research_container(
                self.settings,
                self.session_factory,
                llm=llm if llm is not None else FakeLLMAdapter(),
                amazon=amazon if amazon is not None else FakeAmazonProductAdapter(),
                trend=trend if trend is not None else FakeTrendAdapter(),
                category=category if category is not None else FakeCategoryAdapter(),
                review=review if review is not None else FakeReviewAdapter(),
                keyword=keyword if keyword is not None else FakeKeywordAdapter(),
                supplier=supplier if supplier is not None else FakeSupplierAdapter(),
                okdata=okdata,
            )
        )
        self.app = create_app(
            self.settings,
            session_factory=self.session_factory,
            supply_chain=self.supply_chain,
            product_research=self.product_research,
            ads_operations=self.ads_operations,
            cs_operations=self.cs_operations,
        )
        self.client = TestClient(self.app)

    @contextmanager
    def service(self) -> Iterator[SupplyChainService]:
        """提供一个绑定独立会话的应用服务，供用例构造业务数据。"""
        with self.session_factory() as session:
            yield self.supply_chain.service(session)

    def token(self, username: str, *, role: str | None = None, **kwargs: object) -> str:
        """用测试密钥显式签发令牌（可指定过期时间、签发时间、角色声明与密钥）。"""
        return create_access_token(
            username,
            role if role is not None else username,
            secret=str(kwargs.pop("secret", self.settings.jwt_secret)),
            **kwargs,
        )

    def auth_headers(self, username: str, **kwargs: object) -> dict[str, str]:
        """返回显式签发令牌组成的 Bearer 请求头。"""
        return {"Authorization": f"Bearer {self.token(username, **kwargs)}"}

    def login(self, username: str, password: str = TEST_PASSWORD) -> dict:
        """调用登录接口并断言成功，返回 data 部分。"""
        resp = self.client.post(
            "/api/v1/auth/login", json={"username": username, "password": password}
        )
        assert resp.status_code == 200, resp.text
        return resp.json()["data"]

    def login_headers(self, username: str, password: str = TEST_PASSWORD) -> dict[str, str]:
        """通过真实登录接口取得 Bearer 请求头。"""
        token = self.login(username, password)["token"]
        return {"Authorization": f"Bearer {token}"}

    def close(self) -> None:
        """关闭测试客户端与数据库引擎。"""
        self.client.close()
        self.engine.dispose()


def utc_now() -> datetime:
    """返回当前 UTC 时间，供过期令牌用例显式计算时间。"""
    return datetime.now(UTC)
