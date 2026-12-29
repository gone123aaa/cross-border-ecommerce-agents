"""利润接口依赖：账号权限、请求级会话和适配器装配、错误脱敏。"""

from collections.abc import Callable, Iterator
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from datetime import date

from fastapi import Depends, Request
from sqlalchemy.orm import Session, sessionmaker

from contexts.profit_recon.application.errors import (
    ProfitReconApplicationError,
    ProfitReconNotFoundError,
)
from contexts.profit_recon.application.service import ProfitReconService
from contexts.profit_recon.domain.models import ProfitDomainError
from contexts.profit_recon.domain.ports import ExplanationLLMPort, ProfitErpReadPort
from contexts.profit_recon.infrastructure.demo_fake_adapter import (
    ProfitReconDemoAdapter,
)
from contexts.profit_recon.infrastructure.erp_adapter import (
    ProfitErpError,
    ProfitErpLimitError,
    ProfitReconErpAdapter,
)
from contexts.profit_recon.infrastructure.explanation_adapter import ProfitExplanationAdapter
from contexts.profit_recon.infrastructure.repositories import SqlProfitAnalysisRepository
from shared.common.exception.base import (
    BadRequestError,
    ForbiddenError,
    InternalError,
    NotFoundError,
)
from shared.infrastructure.config import Settings
from shared.infrastructure.security.auth_service import CurrentUser
from shared.infrastructure.security.dependency import get_current_user

_FINANCE = {"planner", "finance"}
_RUN = _FINANCE | {"buyer"}
_PERMISSIONS = {
    "read": _RUN | {"viewer"},
    "run": _RUN,
    "confirm": _FINANCE,
    "manage_versions": _FINANCE,
    "delete_analysis": {"planner"},
}


def require_permission(permission: str) -> Callable[..., CurrentUser]:
    """构建基于账号库角色的依赖。

    Args:
        permission: 路由要求的权限。
    Returns:
        鉴权依赖，成功后提供真实操作者。
    """
    allowed = _PERMISSIONS[permission]

    def check(user: CurrentUser = Depends(get_current_user)) -> CurrentUser:
        """校验账号角色。

        Args:
            user: 平台认证后的账号。
        Returns:
            已授权账号。
        Raises:
            ForbiddenError: 未授权或未知角色。
        """
        if user.role not in allowed:
            raise ForbiddenError("无权执行此利润与对账操作")
        return user

    return check


@dataclass(frozen=True)
class ProfitReconContainer:
    """保存配置与可选端口；注入离线 ERP 时不自动加载模型。"""

    settings: Settings
    session_factory: sessionmaker[Session]
    erp: ProfitErpReadPort | None = None
    llm: ExplanationLLMPort | None = None
    today: Callable[[], date] = date.today

    @contextmanager
    def service(
        self, *, explain: bool = False, demo_simulation: bool | None = None
    ) -> Iterator[ProfitReconService]:
        """按请求装配服务，只关闭本次创建的资源。

        Args:
            explain: 仅解释操作允许装配模型。
            demo_simulation: 演示模拟数据源开关；None 取全局配置，True/False 为单次请求覆盖。
        Yields:
            绑定独立会话与快照仓储的应用服务。
        Raises:
            NotFoundError: 记录不存在。
            BadRequestError: 输入、数据口径或查询规模不符合约束。
            InternalError: ERP 不可用，不向外传递异常正文。
        """
        cfg = self.settings
        effective_demo = (
            cfg.demo_fake_data_enabled
            if demo_simulation is None
            else bool(demo_simulation)
        )
        try:
            with ExitStack() as stack:
                session = stack.enter_context(self.session_factory())
                erp = self.erp
                demo_mode = False
                if erp is None:
                    if effective_demo:
                        erp = ProfitReconDemoAdapter()
                        demo_mode = True
                    else:
                        erp = ProfitReconErpAdapter(
                            cfg.erp_base_url,
                            cfg.erp_app_id,
                            cfg.erp_app_secret,
                            tls_verify=cfg.erp_tls_verify,
                            timeout_seconds=cfg.profit_query_timeout_seconds,
                            page_size=cfg.profit_page_size,
                            max_pages=cfg.profit_max_pages,
                        )
                    stack.callback(erp.close)
                llm = None
                if explain and cfg.llm_max_calls_per_run > 0:
                    llm = self.llm
                    if (
                        llm is None
                        and self.erp is None
                        and cfg.llm_base_url.strip()
                        and cfg.llm_model.strip()
                        and cfg.llm_api_key.strip()
                    ):
                        llm = ProfitExplanationAdapter(
                            cfg.llm_base_url,
                            cfg.llm_api_key,
                            cfg.llm_model,
                            timeout_seconds=cfg.llm_timeout_seconds,
                        )
                        stack.callback(llm.close)
                yield ProfitReconService(
                    settings=cfg,
                    erp=erp,
                    repository=SqlProfitAnalysisRepository(session),
                    llm=llm,
                    demo_simulation=demo_mode,
                )
        except ProfitReconNotFoundError as exc:
            raise NotFoundError("分析记录不存在") from exc
        except ProfitReconApplicationError as exc:
            raise BadRequestError(str(exc)) from exc
        except ProfitDomainError as exc:
            raise BadRequestError("分析数据不符合计算口径，请核对订单与汇率") from exc
        except ProfitErpLimitError as exc:
            raise BadRequestError("ERP 查询超过上限，请缩小日期范围或按 SKU 分批") from exc
        except ProfitErpError as exc:
            raise InternalError("ERP 查询失败，请检查配置或稍后重试") from exc


def get_container(request: Request) -> ProfitReconContainer:
    """取应用组装的容器。

    Args:
        request: 当前 HTTP 请求。
    Returns:
        利润与对账容器。
    """
    return request.app.state.profit_recon
