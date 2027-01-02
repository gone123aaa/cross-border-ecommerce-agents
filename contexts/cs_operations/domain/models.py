"""客服、退货与合规知识领域模型（模块五）。

包含角色权限、知识规则切片与检索命中、引用核验、承诺边界、提示注入扫描、
3C 安全分流、RMA 记录、售后四数字、退货率与订单事实等值对象。
领域层只依赖标准库，不导入 FastAPI、SQLAlchemy、httpx 或其它限界上下文。
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum


class CsRole(StrEnum):
    """模块五角色（复用平台现有角色；finance 不参与模块五）。"""

    PLANNER = "planner"
    BUYER = "buyer"
    VIEWER = "viewer"
    FINANCE = "finance"


class CsPermission(StrEnum):
    """模块五权限：只读、发起分析与草稿、确认安全升级/预审、删除分析历史。"""

    READ = "read"
    RUN = "run"
    CONFIRM = "confirm"
    DELETE_ANALYSIS = "delete_analysis"


class CsAnalysisKind(StrEnum):
    """模块五分析/草稿快照类型（统一落 cs_analyses 表）。"""

    RETURN_RATE = "return_rate"
    AFTER_SALES_SUMMARY = "after_sales_summary"
    RMA = "rma"
    DRAFT = "draft"
    C3_TRIAGE = "c3_triage"
    RETURN_ROOT_CAUSE = "return_root_cause"
    SIZING_CASE = "sizing_case"
    COMPLIANCE_PRECHECK = "compliance_precheck"


class RmaStage(StrEnum):
    """RMA 流程阶段：申请 → 授权 → 收货 → 检验 → 处置。"""

    REQUESTED = "requested"
    AUTHORIZED = "authorized"
    RECEIVED = "received"
    INSPECTED = "inspected"
    DISPOSED = "disposed"


RMA_STAGE_ORDER: tuple[str, ...] = tuple(stage.value for stage in RmaStage)


class CsDomainError(Exception):
    """模块五领域异常基类。"""


class CsPermissionDenied(CsDomainError):
    """角色不具备模块五权限。"""

    def __init__(self, role: CsRole, permission: CsPermission) -> None:
        self.role = role
        self.permission = permission
        super().__init__(f"role {role.value} has no permission: {permission.value}")


class CsNotFoundError(CsDomainError):
    """模块五快照或演示记录不存在。"""


@dataclass(frozen=True)
class KnowledgeRule:
    """一条知识规则切片及其可信元数据（来源、版本、状态、有效期与适用范围）。"""

    rule_id: str
    source: str
    section: str
    title: str
    text: str
    version: str
    status: str | None
    effective_from: date | None
    effective_to: date | None
    region: str | None
    category: str | None
    role: str = "agent"
    identifiers: tuple[str, ...] = ()
    keywords: tuple[str, ...] = ()
    topic: str = ""

    @property
    def sha256(self) -> str:
        """返回规则正文的 SHA-256（十六进制），供检索命中溯源校验。"""
        return hashlib.sha256(self.text.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class RuleCheck:
    """规则适用性核验结论：usable / needs_review / filtered 及原因码。"""

    usable: bool
    status: str
    reasons: tuple[str, ...] = ()


@dataclass(frozen=True)
class KnowledgeHit:
    """知识检索命中：规则切片 + 相似度分数 + 适用性核验结论。"""

    rule: KnowledgeRule
    score: Decimal
    applicability: RuleCheck

    @property
    def rule_id(self) -> str:
        """规则 ID。"""
        return self.rule.rule_id

    @property
    def source(self) -> str:
        """规则来源文档。"""
        return self.rule.source

    @property
    def section(self) -> str:
        """规则章节。"""
        return self.rule.section

    @property
    def title(self) -> str:
        """规则标题。"""
        return self.rule.title

    @property
    def text(self) -> str:
        """规则正文。"""
        return self.rule.text

    @property
    def version(self) -> str:
        """规则版本。"""
        return self.rule.version

    @property
    def status(self) -> str | None:
        """规则发布状态。"""
        return self.rule.status

    @property
    def effective_from(self) -> date | None:
        """规则生效起始日期。"""
        return self.rule.effective_from

    @property
    def effective_to(self) -> date | None:
        """规则生效截止日期。"""
        return self.rule.effective_to

    @property
    def region(self) -> str | None:
        """规则适用地区。"""
        return self.rule.region

    @property
    def category(self) -> str | None:
        """规则适用类目。"""
        return self.rule.category

    @property
    def role(self) -> str:
        """规则角色切片。"""
        return self.rule.role

    @property
    def topic(self) -> str:
        """规则主题（用于冲突识别）。"""
        return self.rule.topic

    @property
    def identifiers(self) -> tuple[str, ...]:
        """规则精确标识符。"""
        return self.rule.identifiers

    @property
    def keywords(self) -> tuple[str, ...]:
        """规则关键词。"""
        return self.rule.keywords

    @property
    def sha256(self) -> str:
        """规则正文 SHA-256。"""
        return self.rule.sha256


@dataclass(frozen=True)
class RuleConflict:
    """规则冲突说明：主题、冲突类型、涉及规则与说明。"""

    topic: str
    kind: str
    rule_ids: tuple[str, ...]
    message: str


@dataclass(frozen=True)
class Citation:
    """模型/草稿给出的引用：来源、章节、原文片段与所支持的结论。"""

    source: str
    section: str
    quoted_text: str
    claim: str


@dataclass(frozen=True)
class CitationCheck:
    """单条引用的支持性核验结论。"""

    source: str
    section: str
    quoted_text: str
    claim: str
    support_status: str
    reasons: tuple[str, ...] = ()


@dataclass(frozen=True)
class CommitmentViolation:
    """承诺边界风险：风险代码、命中片段与改写建议。"""

    code: str
    fragment: str
    suggestion: str


@dataclass(frozen=True)
class CommitmentCheck:
    """客服草稿承诺边界核验结论。"""

    passed: bool
    violations: tuple[CommitmentViolation, ...] = ()
    message: str = ""


@dataclass(frozen=True)
class InjectionScan:
    """提示注入扫描结果：客户文本始终只作为待处理文本。"""

    flagged: bool
    hits: tuple[str, ...] = ()
    treated_text: str = ""
    note: str = ""


@dataclass(frozen=True)
class C3TriageResult:
    """3C 客诉分流结论：兼容 / 故障 / 安全 / 其他，含升级对象与不越界说明。"""

    category: str
    immediate_escalation: bool
    escalation_target: str
    required_info: tuple[str, ...] = ()
    notes: tuple[str, ...] = ()
    signals: tuple[str, ...] = ()


@dataclass(frozen=True)
class RmaRecord:
    """RMA 退货记录：原订单、退货单、阶段历史、检验记录与分离的退款/回补动作。"""

    rma_id: str
    order_no: str
    return_no: str
    stage: str
    history: tuple[str, ...] = ()
    refund_action: str = ""
    restock_action: str = ""
    inspection_record: str = ""


@dataclass(frozen=True)
class RmaValidation:
    """RMA 流程核验结论。"""

    valid: bool
    issues: tuple[str, ...] = ()
    next_stage: str | None = None
    refund_restock_separate: bool = False


@dataclass(frozen=True)
class AfterSalesSourceFact:
    """单个售后数字的值与来源；缺失值保持 None，不补 0。"""

    value: int | None
    source: str


@dataclass(frozen=True)
class AfterSalesFacts:
    """售后四数字的来源事实集合。"""

    return_requests: AfterSalesSourceFact
    received_returns: AfterSalesSourceFact
    refund_amount: AfterSalesSourceFact
    closed_tickets: AfterSalesSourceFact


@dataclass(frozen=True)
class AfterSalesNumber:
    """四数字中的单个数字：名称、中文标签、值、来源与「不代表什么」。"""

    name: str
    label: str
    value: int | None
    source: str
    not_representing: str


@dataclass(frozen=True)
class ReturnRateResult:
    """数量退货率结果：分母缺失为 unknown，低样本标 low。"""

    returned_qty: int
    fulfilled_qty: int | None
    rate: Decimal | None
    status: str
    confidence: str
    low_sample: bool
    note: str


@dataclass(frozen=True)
class ReturnRateSample:
    """退货率演示样本（同口径履约与退货数量）。"""

    sku: str
    style: str
    size: str
    batch: str
    site: str
    returned_qty: int
    fulfilled_qty: int | None


@dataclass(frozen=True)
class CustomerProfile:
    """买家资料（落库前须脱敏；种子为演示假数据）。"""

    name: str = ""
    phone: str = ""
    email: str = ""
    address: str = ""


@dataclass(frozen=True)
class OrderFacts:
    """订单事实：买了什么、什么时候、当前状态（草稿上下文的事实来源）。"""

    order_no: str
    sku: str = ""
    title: str = ""
    quantity: int = 1
    paid_at: date | None = None
    ship_within_hours: int | None = None
    shipment_status: str = ""
    delivered_at: date | None = None
    refund_status: str = ""
    refund_receipt: str | None = None
    compensation_approved: bool = False
    region: str | None = None
    category: str | None = None
    customer: CustomerProfile | None = None


@dataclass(frozen=True)
class AnalysisRecord:
    """控制面保存的分析/草稿快照（输入与结果均为脱敏后的 JSON 文本）。"""

    analysis_id: str
    kind: str
    parent_id: str | None = None
    input_json: str = "{}"
    result_json: str = "{}"
    created_by: str = ""
    created_at: datetime | None = None


@dataclass(frozen=True)
class DraftModelResult:
    """可选草稿模型输出：生成文本、使用模式与降级标记（P1 模型适配器使用）。"""

    text: str
    mode: str = "deterministic"
    degraded: bool = False
    message: str = ""
    model: str = ""
    extra: dict[str, object] = field(default_factory=dict)


class CsModelError(RuntimeError):
    """模块五可选本地模型调用失败（超时/非 2xx/响应异常）；服务层降级确定性草稿模板。"""


@dataclass(frozen=True)
class ReasonShare:
    """单个退货原因标签的数量与占比。"""

    reason: str
    count: int
    share: Decimal | None


@dataclass(frozen=True)
class EvidenceChainItem:
    """退货根因证据链条目：原因、匹配到的评论/检验原文与核查方向。"""

    reason: str
    evidence: tuple[str, ...] = ()
    check_directions: tuple[str, ...] = ()


@dataclass(frozen=True)
class ReturnRootCauseAnalysis:
    """退货根因切分结论（FR-075）：切分口径、退货率、主因、证据链、核查方向与边界说明。"""

    style: str
    size: str
    batch: str
    site: str
    rate: ReturnRateResult
    dominant_reason: str
    dominant_count: int
    dominant_share: Decimal | None
    reason_rows: tuple[ReasonShare, ...]
    evidence_chain: tuple[EvidenceChainItem, ...]
    cautions: tuple[str, ...]
    finding: str


@dataclass(frozen=True)
class EvidenceCardItem:
    """纺织取证卡条目：只收集完成业务所需信息。"""

    label: str
    value: str
    note: str = ""


@dataclass(frozen=True)
class SizingCaseAnalysis:
    """服装尺码案例处理结论（FR-085）：退货率、版本一致性、取证卡与答复草稿。"""

    rate: ReturnRateResult
    consistent: bool
    consistency_issues: tuple[str, ...]
    findings: tuple[str, ...]
    evidence_card: tuple[EvidenceCardItem, ...]
    listing_change_required: bool
    listing_needs_ops_approval: bool
    buyer_preference_note: str
    draft_text: str


@dataclass(frozen=True)
class ComplianceMaterial:
    """已有合规材料输入：key（fcc/ce/textile_label/privacy）、名称、状态与来源。"""

    key: str
    name: str
    status: str
    source: str = ""
    valid_until: date | None = None
    note: str = ""


@dataclass(frozen=True)
class ComplianceRequirement:
    """单条合规预审适用要求与材料状态（含规则来源元数据）。"""

    key: str
    name: str
    region: str
    reason: str
    rule_id: str
    rule_source: str
    rule_section: str
    rule_version: str
    rule_sha256: str
    status: str
    status_label: str
    evidence_source: str = ""
    valid_until: date | None = None


@dataclass(frozen=True)
class CompliancePrecheckResult:
    """合规预审结论（FR-087）：材料清单、缺失/冲突/过期标注、确认人与时限。"""

    requirements: tuple[ComplianceRequirement, ...]
    missing_items: tuple[str, ...]
    expired_items: tuple[str, ...]
    inconsistent_items: tuple[str, ...]
    not_required_materials: tuple[str, ...]
    confirmer: str
    due_date: date
    conclusion_status: str
    conclusion: str
    notes: tuple[str, ...]


class CsModelUnavailableError(CsDomainError):
    """未启用本地模型服务（CS_MODEL_ENABLED/CS_MODEL_BASE_URL 未配置）时运行测试台。"""


@dataclass(frozen=True)
class PrivacyScan:
    """客户表达中的敏感凭据提供扫描（FR-088/FR-084）。"""

    credentials_offered: bool
    items: tuple[str, ...] = ()
    note: str = ""


@dataclass(frozen=True)
class PrivacyViolation:
    """草稿隐私/权限越界风险：风险代码、命中片段与改写建议。"""

    code: str
    fragment: str
    suggestion: str


@dataclass(frozen=True)
class PrivacyCheck:
    """客服草稿隐私与权限边界检查结论（FR-088）。"""

    passed: bool
    violations: tuple[PrivacyViolation, ...] = ()
    message: str = ""


MODEL_TEST_SET = "ecommerce_test_18_v3"


@dataclass(frozen=True)
class ModelTestCase:
    """模型测试台单题：来自本地 18 题 JSON 题库（单轮上下文 + 问题 + 参考回答 + 考察点）。"""

    case_id: str
    category: str
    subcategory: str
    context: str
    user_question: str
    reference_answer: str
    evaluation_points: tuple[str, ...] = ()

    @property
    def question(self) -> str:
        """与模型项目评测脚本一致的输入文本：上下文 + 用户问题。"""
        return f"{self.context}\n用户问题：{self.user_question}"


@dataclass(frozen=True)
class ModelTestRun:
    """模型测试台运行记录（cs_model_test_runs）：逐题回答与人工评分/备注。"""

    run_id: str
    model_mode: str
    test_set: str = MODEL_TEST_SET
    results_json: str = "{}"
    summary_json: str = "{}"
    created_by: str = ""
    created_at: datetime | None = None
