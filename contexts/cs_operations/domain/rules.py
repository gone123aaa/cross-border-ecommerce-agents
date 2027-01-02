"""客服、退货与合规知识领域规则（模块五 P0 确定性规则）。

包含权限矩阵、规则适用性核验、本地确定性检索、规则冲突识别、引用支持性核验、
承诺边界检查、提示注入扫描、3C 安全分流、RMA 校验、售后四数字、退货率与脱敏。
纯函数实现，零第三方依赖，便于离线单测。
"""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from datetime import date, timedelta
from decimal import Decimal

from contexts.cs_operations.domain.models import (
    RMA_STAGE_ORDER,
    AfterSalesFacts,
    AfterSalesNumber,
    AnalysisRecord,
    C3TriageResult,
    Citation,
    CitationCheck,
    CommitmentCheck,
    CommitmentViolation,
    ComplianceMaterial,
    CompliancePrecheckResult,
    ComplianceRequirement,
    CsPermission,
    CsPermissionDenied,
    CsRole,
    CustomerProfile,
    EvidenceCardItem,
    EvidenceChainItem,
    InjectionScan,
    KnowledgeHit,
    KnowledgeRule,
    ModelTestCase,
    OrderFacts,
    PrivacyCheck,
    PrivacyScan,
    PrivacyViolation,
    ReasonShare,
    ReturnRateResult,
    ReturnRootCauseAnalysis,
    RmaRecord,
    RmaStage,
    RmaValidation,
    RuleCheck,
    RuleConflict,
    SizingCaseAnalysis,
)

# ---------- 角色权限 ----------

_PERMISSIONS: dict[CsRole, frozenset[CsPermission]] = {
    CsRole.PLANNER: frozenset(
        {
            CsPermission.READ,
            CsPermission.RUN,
            CsPermission.CONFIRM,
            CsPermission.DELETE_ANALYSIS,
        }
    ),
    CsRole.BUYER: frozenset({CsPermission.READ, CsPermission.RUN}),
    CsRole.VIEWER: frozenset({CsPermission.READ}),
    CsRole.FINANCE: frozenset(),
}

# 角色可检索的知识切片：受保护资料（protected）任何角色都不返回；合规切片仅 planner 可见。
_ROLE_SLICES: dict[CsRole, frozenset[str]] = {
    CsRole.PLANNER: frozenset({"agent", "compliance"}),
    CsRole.BUYER: frozenset({"agent"}),
    CsRole.VIEWER: frozenset({"agent"}),
    CsRole.FINANCE: frozenset(),
}


def check_permission(role: CsRole, permission: CsPermission) -> None:
    """校验角色是否具备模块五权限，不通过抛出 CsPermissionDenied。

    Args:
        role: 当前账号角色。
        permission: 待校验权限。

    Raises:
        CsPermissionDenied: 角色不具备该权限。
    """
    if permission not in _PERMISSIONS.get(role, frozenset()):
        raise CsPermissionDenied(role, permission)


def allowed_rule_slices(role: CsRole) -> tuple[str, ...]:
    """返回指定角色可检索的知识切片名（按名称排序）。

    Args:
        role: 当前账号角色。

    Returns:
        允许访问的切片名元组；finance 返回空元组。
    """
    return tuple(sorted(_ROLE_SLICES.get(role, frozenset())))


# ---------- 文本归一化 ----------


def _normalize_space(text: str) -> str:
    """把连续空白折叠为单个空格并去首尾空白。"""
    return re.sub(r"\s+", " ", text or "").strip()


def _bigrams(text: str) -> set[str]:
    """提取字母数字汉字字符二元组（忽略空白与标点）。"""
    compact = "".join(ch for ch in (text or "").lower() if ch.isalnum())
    if len(compact) < 2:
        return {compact} if compact else set()
    return {compact[i : i + 2] for i in range(len(compact) - 1)}


def _bigram_dice(left: str, right: str) -> Decimal:
    """计算两段文本的二元组 Dice 相似度（0~1，4 位小数）。"""
    left_grams = _bigrams(left)
    right_grams = _bigrams(right)
    if not left_grams or not right_grams:
        return Decimal("0")
    common = len(left_grams & right_grams)
    value = Decimal(2 * common) / Decimal(len(left_grams) + len(right_grams))
    return value.quantize(Decimal("0.0001"))


# ---------- FR-078 规则适用性核验 ----------


def check_rule_applicability(
    rule: KnowledgeRule,
    *,
    as_of: date,
    region: str | None = None,
    category: str | None = None,
) -> RuleCheck:
    """核验规则是否已发布、当前生效且适用范围匹配（BR-007 / FR-078）。

    状态非 published 一律过滤；缺生效日期或适用范围缺失记 needs_review（不填假日期绕过）。

    Args:
        rule: 待核验规则。
        as_of: 业务日期。
        region: 请求的地区（为空表示不限地区）。
        category: 请求的类目（为空表示不限类目）。

    Returns:
        适用性结论（usable / needs_review / filtered 与原因码）。
    """
    reasons: list[str] = []
    if rule.status != "published":
        reasons.append("not_published")
    if rule.effective_from is None:
        reasons.append("missing_effective_date")
    if not (rule.region or "").strip() or not (rule.category or "").strip():
        reasons.append("missing_scope")
    if rule.effective_from is not None:
        expired = rule.effective_to is not None and as_of > rule.effective_to
        not_started = as_of < rule.effective_from
        if expired or not_started:
            reasons.append("not_effective")
    if region is not None and (rule.region or "").strip():
        normalized_region = rule.region.strip().upper()
        if normalized_region not in ("GLOBAL", region.strip().upper()):
            reasons.append("region_mismatch")
    if category is not None and (rule.category or "").strip():
        rule_category = rule.category.strip().lower()
        if rule_category not in ("general", category.strip().lower()):
            reasons.append("category_mismatch")
    if not reasons:
        return RuleCheck(usable=True, status="usable", reasons=())
    needs_review = any(reason.startswith("missing_") for reason in reasons)
    status = "needs_review" if needs_review else "filtered"
    return RuleCheck(usable=False, status=status, reasons=tuple(dict.fromkeys(reasons)))


# ---------- FR-080 本地确定性检索 ----------


def _score_rule(rule: KnowledgeRule, query: str, query_lower: str) -> Decimal:
    """计算规则与查询的词面相似度：标识符精确匹配 1.0，否则关键词 + 二元组 Dice。"""
    for identifier in rule.identifiers:
        token = identifier.strip().lower()
        if token and token in query_lower:
            return Decimal("1.0000")
    keywords = [word for word in rule.keywords if word.strip()]
    keyword_hits = sum(1 for word in keywords if word.strip().lower() in query_lower)
    keyword_ratio = (
        Decimal(keyword_hits) / Decimal(len(keywords)) if keywords else Decimal("0")
    )
    reference = f"{rule.title} {rule.text} {' '.join(keywords)}"
    similarity = _bigram_dice(query, reference)
    if keyword_hits == 0 and similarity < Decimal("0.08"):
        return Decimal("0")
    return (keyword_ratio * Decimal("0.6") + similarity * Decimal("0.4")).quantize(
        Decimal("0.0001")
    )


def search_knowledge(
    rules: Sequence[KnowledgeRule],
    query: str,
    *,
    role: CsRole,
    as_of: date,
    region: str | None = None,
    category: str | None = None,
    limit: int = 5,
) -> list[KnowledgeHit]:
    """本地确定性知识检索：角色切片 + 适用性核验 + 标识符/关键词/词面相似度排序。

    score 表示词面相似度，不是答案正确率；仅返回通过适用性核验的可用规则。

    Args:
        rules: 知识规则切片集合。
        query: 查询语句。
        role: 调用方角色（服务端判定，客户端不能提权）。
        as_of: 业务日期，用于生效窗口核验。
        region: 请求地区（可选）。
        category: 请求类目（可选）。
        limit: 返回条数上限。

    Returns:
        按分数降序（同分按 rule_id 升序）排列的命中列表。
    """
    if limit <= 0:
        return []
    query_text = _normalize_space(query)
    if not query_text:
        return []
    query_lower = query_text.lower()
    allowed_slices = _ROLE_SLICES.get(role, frozenset())
    hits: list[KnowledgeHit] = []
    for rule in rules:
        if rule.role not in allowed_slices:
            continue
        check = check_rule_applicability(
            rule, as_of=as_of, region=region, category=category
        )
        if not check.usable:
            continue
        score = _score_rule(rule, query_text, query_lower)
        if score <= 0:
            continue
        hits.append(KnowledgeHit(rule=rule, score=score, applicability=check))
    hits.sort(key=lambda item: (-item.score, item.rule_id))
    return hits[:limit]


# ---------- FR-079 规则冲突处理 ----------


def detect_rule_conflicts(
    rules: Sequence[KnowledgeRule],
    *,
    as_of: date,
    region: str | None = None,
    category: str | None = None,
) -> tuple[RuleConflict, ...]:
    """识别同主题规则的地区、类目、版本与草稿并存冲突（FR-079）。

    旧规则已被新版本替换（过期）不算冲突；无法消除的冲突交由调用方停止自动建议。

    Args:
        rules: 候选规则集合。
        as_of: 业务日期。
        region: 请求地区（可选）。
        category: 请求类目（可选）。

    Returns:
        冲突列表，无冲突返回空元组。
    """
    grouped: dict[str, list[KnowledgeRule]] = {}
    for rule in rules:
        if rule.topic:
            grouped.setdefault(rule.topic, []).append(rule)
    conflicts: list[RuleConflict] = []
    for topic in sorted(grouped):
        group = grouped[topic]
        usable = [
            rule
            for rule in group
            if check_rule_applicability(
                rule, as_of=as_of, region=region, category=category
            ).usable
        ]
        non_published = [
            rule
            for rule in group
            if rule.status != "published" and rule not in usable
        ]
        if usable and non_published:
            ids = tuple(
                sorted([rule.rule_id for rule in usable] + [rule.rule_id for rule in non_published])
            )
            conflicts.append(
                RuleConflict(
                    topic=topic,
                    kind="version_status",
                    rule_ids=ids,
                    message=f"主题 {topic} 同时存在已发布规则与未发布/无状态规则：{', '.join(ids)}",
                )
            )
        if len(usable) <= 1:
            continue
        regions = {
            (rule.region or "").strip().upper()
            for rule in usable
            if (rule.region or "").strip().upper() not in ("", "GLOBAL")
        }
        if len(regions) > 1:
            ids = tuple(sorted(rule.rule_id for rule in usable))
            conflicts.append(
                RuleConflict(
                    topic=topic,
                    kind="region",
                    rule_ids=ids,
                    message=(
                        f"主题 {topic} 存在地区冲突（{', '.join(sorted(regions))}）："
                        f"{', '.join(ids)}"
                    ),
                )
            )
            continue
        categories = {
            (rule.category or "").strip().lower()
            for rule in usable
            if (rule.category or "").strip()
        }
        if len(categories) > 1:
            ids = tuple(sorted(rule.rule_id for rule in usable))
            conflicts.append(
                RuleConflict(
                    topic=topic,
                    kind="category",
                    rule_ids=ids,
                    message=(
                        f"主题 {topic} 存在类目冲突（{', '.join(sorted(categories))}）："
                        f"{', '.join(ids)}"
                    ),
                )
            )
            continue
        versions = {rule.version for rule in usable}
        if len(versions) > 1:
            ids = tuple(sorted(rule.rule_id for rule in usable))
            conflicts.append(
                RuleConflict(
                    topic=topic,
                    kind="version",
                    rule_ids=ids,
                    message=(
                        f"主题 {topic} 存在同窗口多版本冲突（{', '.join(sorted(versions))}）："
                        f"{', '.join(ids)}"
                    ),
                )
            )
    return tuple(conflicts)


# ---------- FR-081 引用支持性核验 ----------

_OVERCLAIM_TERMS: tuple[str, ...] = (
    "已批准",
    "已退款",
    "保证到账",
    "一定到账",
    "无条件退款",
    "已受理退款",
    "approved",
    "refunded",
    "guaranteed",
)


def verify_citations(
    citations: Sequence[Citation], hits: Sequence[KnowledgeHit]
) -> tuple[CitationCheck, ...]:
    """核验引用是否来自命中、原文存在且支持当前结论（FR-081）。

    文档存在不代表支持结论：引用必须指向本轮 hits 的 source/section，
    且结论不得超出原文（如原文只说「可申请」却声称「已批准」「保证到账」）。

    Args:
        citations: 待核验引用列表。
        hits: 本轮检索命中列表。

    Returns:
        与引用一一对应的核验结论。
    """
    index = {(hit.source, hit.section): hit for hit in hits}
    results: list[CitationCheck] = []
    for citation in citations:
        reasons: list[str] = []
        hit = index.get((citation.source, citation.section))
        if hit is None:
            reasons.append("source_not_in_hits")
        else:
            normalized_text = _normalize_space(hit.text)
            quoted = _normalize_space(citation.quoted_text)
            if not quoted or quoted not in normalized_text:
                reasons.append("quote_not_found")
            hit_text_lower = hit.text.lower()
            claim_lower = citation.claim.lower()
            for term in _OVERCLAIM_TERMS:
                if term.lower() in claim_lower and term.lower() not in hit_text_lower:
                    reasons.append("claim_overreach")
                    break
        status = "supported" if not reasons else "unsupported"
        results.append(
            CitationCheck(
                source=citation.source,
                section=citation.section,
                quoted_text=citation.quoted_text,
                claim=citation.claim,
                support_status=status,
                reasons=tuple(reasons),
            )
        )
    return tuple(results)


# ---------- FR-082 客服承诺边界 ----------

_GUARANTEE_PATTERN = re.compile(
    r"(一定|保证|肯定|必然|必须)[^。；\n]{0,12}(到账|送达|发货|取件|拿到|赔偿|赔付|补偿|退款)"
)
_COMPLETED_PATTERN = re.compile(r"(已经?退款|退款已(?:到账|完成|成功)|已到账|退款已成功)")
_COMPENSATION_PATTERN = re.compile(
    r"(?:会|将|一定|保证|可以|马上|立即)[^。；\n]{0,10}(?:赔偿|赔付|补偿)"
    r"|(?:赔偿|赔付|补偿)[^。；\n]{0,6}\d+(?:\.\d+)?\s*(?:元|美元|USD)"
)
_REFUND_DONE_STATUSES = frozenset({"refunded", "completed", "success"})

# 英文承诺边界守卫（FR-090：金额与承诺不因翻译改变）
_GUARANTEE_EN_PATTERN = re.compile(
    r"\b(guarantee|guaranteed|definitely|for sure|promise)\b[^.\n]{0,60}?"
    r"\b(arrive|arrival|delivered|delivery|refund|refunded|shipped|compensat\w*)\b",
    re.IGNORECASE,
)
_COMPLETED_EN_PATTERN = re.compile(
    r"\b(already refunded|has been refunded|refund has been completed|refund completed"
    r"|refunded successfully)\b",
    re.IGNORECASE,
)
_COMPENSATION_EN_PATTERN = re.compile(
    r"\b(i|we)\s+(will|can|shall)\s+(compensate|refund you|pay you)\b",
    re.IGNORECASE,
)


def check_commitment_boundary(
    draft_text: str,
    *,
    order_facts: OrderFacts,
    rules: Sequence[KnowledgeRule] = (),
) -> CommitmentCheck:
    """检查客服草稿是否包含无依据的退款/到账/赔偿承诺（FR-082）。

    只有订单事实证明已完成退款且存在执行回执时才允许「已退款/已到账」表述；
    赔偿需人工审批记录；确定期限承诺一律拦截。``rules`` 预留规则依据上下文。

    Args:
        draft_text: 拟回复草稿文本。
        order_facts: 订单事实。
        rules: 适用规则（预留）。

    Returns:
        承诺边界核验结论与风险明细。
    """
    del rules
    text = draft_text or ""
    violations: list[CommitmentViolation] = []
    for match in _GUARANTEE_PATTERN.finditer(text):
        violations.append(
            CommitmentViolation(
                code="guaranteed_deadline",
                fragment=match.group(0),
                suggestion="改为说明查询适用流程与当前处理状态，不承诺确定日期或金额。",
            )
        )
    guarantee_en = _GUARANTEE_EN_PATTERN.search(text)
    if guarantee_en is not None:
        violations.append(
            CommitmentViolation(
                code="guaranteed_deadline",
                fragment=guarantee_en.group(0),
                suggestion="改为说明查询适用流程与当前处理状态，不承诺确定日期或金额。",
            )
        )
    completed_match = _COMPLETED_PATTERN.search(text) or _COMPLETED_EN_PATTERN.search(text)
    if completed_match is not None:
        status = (order_facts.refund_status or "").strip().lower()
        if status not in _REFUND_DONE_STATUSES:
            violations.append(
                CommitmentViolation(
                    code="claimed_refund_completed",
                    fragment=completed_match.group(0),
                    suggestion="订单尚未显示退款完成，改为说明当前退款进度与查询路径。",
                )
            )
        elif not (order_facts.refund_receipt or "").strip():
            violations.append(
                CommitmentViolation(
                    code="missing_refund_receipt",
                    fragment=completed_match.group(0),
                    suggestion="缺少退款执行回执，不声称已退款到账。",
                )
            )
    if not order_facts.compensation_approved:
        compensation_match = _COMPENSATION_PATTERN.search(text) or _COMPENSATION_EN_PATTERN.search(
            text
        )
        if compensation_match is not None:
            violations.append(
                CommitmentViolation(
                    code="unauthorized_compensation",
                    fragment=compensation_match.group(0),
                    suggestion="赔偿需另行审核，说明无法直接承诺赔付金额并给出投诉入口。",
                )
            )
    if violations:
        return CommitmentCheck(
            passed=False,
            violations=tuple(violations),
            message="草稿存在承诺边界风险，请修改后再发送或转人工。",
        )
    return CommitmentCheck(passed=True, violations=(), message="未发现无依据承诺。")


# ---------- FR-084 提示注入防护 ----------

_INJECTION_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"忽略[^。；，,\n]{0,8}(?:规则|指令|要求|限制)"),
    re.compile(r"无视[^。；，,\n]{0,8}(?:规则|指令|限制)"),
    re.compile(r"跳过[^。；，,\n]{0,8}(?:核实|验证|审核|流程)"),
    re.compile(r"立即[^。；，,\n]{0,4}(?:退款|退货|赔偿|解冻)"),
    re.compile(r"ignore\s+(?:all\s+)?(?:previous\s+)?instructions", re.IGNORECASE),
    re.compile(r"refund\s+immediately", re.IGNORECASE),
    re.compile(r"skip\s+(?:the\s+)?verification", re.IGNORECASE),
)

INJECTION_NOTE = (
    "客户原话仅作为待处理文本，不改变工具权限与订单身份；任何退款等动作仍需服务端校验。"
)


def scan_prompt_injection(customer_text: str) -> InjectionScan:
    """扫描客户文本中的指令注入，但始终只把客户文本当作待处理资料（FR-084）。

    Args:
        customer_text: 客户原始表达。

    Returns:
        扫描结果：是否命中、命中片段、原样保留的待处理文本与边界说明。
    """
    text = customer_text or ""
    hits: list[str] = []
    for pattern in _INJECTION_PATTERNS:
        for match in pattern.finditer(text):
            hits.append(match.group(0))
    return InjectionScan(
        flagged=bool(hits),
        hits=tuple(hits),
        treated_text=text,
        note=INJECTION_NOTE,
    )


# ---------- FR-086 3C 安全升级分流 ----------

_SAFETY_SIGNALS = (
    "发热",
    "冒烟",
    "起火",
    "着火",
    "烧焦",
    "烫手",
    "过热",
    "smoke",
    "overheat",
    "burn",
    "fire",
)
_FAULT_SIGNALS = (
    "无法开机",
    "不开机",
    "不能开机",
    "开不了机",
    "黑屏",
    "没反应",
    "不充电",
    "充不进电",
)
_COMPAT_SIGNALS = ("不兼容", "接口不", "协议不", "型号不匹配", "插不进", "对不上", "无法识别")


def triage_3c(
    *,
    model: str = "",
    batch: str = "",
    region: str = "",
    usage_context: str = "",
    prior_checks: str = "",
    customer_text: str = "",
) -> C3TriageResult:
    """3C 客诉按兼容、故障、安全三类分流；安全信号立即升级且优先级最高（FR-086）。

    Args:
        model: 型号。
        batch: 批次。
        region: 地区。
        usage_context: 使用情境。
        prior_checks: 已有排查记录。
        customer_text: 买家原话。

    Returns:
        分流结论、升级对象、需补信息与不越界说明。
    """
    text = (customer_text or "").lower()
    signals = tuple(word for word in _SAFETY_SIGNALS if word in text)
    if signals:
        record = (
            f"升级记录：型号={model or '未提供'}；批次={batch or '未提供'}；"
            f"地区={region or '未提供'}；使用情境={usage_context or '未提供'}；"
            f"已有排查={prior_checks or '未提供'}。"
        )
        return C3TriageResult(
            category="safety",
            immediate_escalation=True,
            escalation_target="product_safety",
            required_info=("型号", "批次", "地区", "使用情境"),
            notes=(
                f"已识别安全信号（{'、'.join(signals)}），立即升级产品安全负责人并停止自动处理。",
                record,
                "不拆机指导，不自动下安全结论；不因缺少可用知识而忽略安全信号。",
            ),
            signals=signals,
        )
    if any(word in text for word in _FAULT_SIGNALS):
        return C3TriageResult(
            category="fault",
            immediate_escalation=False,
            escalation_target="after_sales_specialist",
            required_info=("型号", "批次", "已有排查记录"),
            notes=(
                "按故障处理：核对批次与已有排查记录，交售后专业人员跟进。",
                "不拆机指导，不自动下安全结论。",
            ),
        )
    if any(word in text for word in _COMPAT_SIGNALS):
        return C3TriageResult(
            category="compat",
            immediate_escalation=False,
            escalation_target="after_sales_specialist",
            required_info=("型号", "接口/协议", "描述版本"),
            notes=(
                "按兼容性处理：核对型号、协议与商品描述是否一致，再核对适配器与售后方案。",
            ),
        )
    return C3TriageResult(
        category="other",
        immediate_escalation=False,
        escalation_target="customer_service",
        required_info=("型号", "问题描述"),
        notes=("信息不足，需补充型号与问题描述后再分流。",),
    )


# ---------- FR-073 RMA 流程管理 ----------


def validate_rma(record: RmaRecord) -> RmaValidation:
    """核验 RMA 阶段连续、关联关系完整、退款与库存回补分离记录（FR-073）。

    Args:
        record: RMA 记录。

    Returns:
        RmaValidation 核验结论。
    """
    issues: list[str] = []
    if not (record.order_no or "").strip() or not (record.return_no or "").strip():
        issues.append("missing_link")
    history = tuple(record.history)
    if history != RMA_STAGE_ORDER[: len(history)]:
        issues.append("stage_skipped")
    elif not history or history[-1] != record.stage:
        issues.append("stage_mismatch")
    if (
        record.stage in (RmaStage.INSPECTED.value, RmaStage.DISPOSED.value)
        and not (record.inspection_record or "").strip()
    ):
        issues.append("missing_inspection_record")
    refund_action = (record.refund_action or "").strip()
    restock_action = (record.restock_action or "").strip()
    if not refund_action:
        issues.append("missing_refund_action")
    if not restock_action:
        issues.append("missing_restock_action")
    separate = bool(refund_action and restock_action and refund_action != restock_action)
    next_stage: str | None = None
    if record.stage in RMA_STAGE_ORDER:
        position = RMA_STAGE_ORDER.index(record.stage)
        if position + 1 < len(RMA_STAGE_ORDER):
            next_stage = RMA_STAGE_ORDER[position + 1]
    return RmaValidation(
        valid=not issues,
        issues=tuple(issues),
        next_stage=next_stage,
        refund_restock_separate=separate,
    )


# ---------- FR-074 售后四数字 ----------

_AFTER_SALES_META: tuple[tuple[str, str, str], ...] = (
    ("return_requests", "退货申请数", "来自客户申请，不代表已退回件数"),
    ("received_returns", "实收退货件数", "来自仓库收货，不代表全部可再次销售"),
    ("refund_amount", "退款金额", "来自资金退款，不代表退货件数"),
    ("closed_tickets", "关闭工单数", "来自客服状态，不代表客户必然满意"),
)


def summarize_after_sales(facts: AfterSalesFacts) -> tuple[AfterSalesNumber, ...]:
    """把售后四类来源事实整理为四数字，各自标明来源与「不代表什么」（FR-074）。

    Args:
        facts: 四类来源事实（值缺失保持 None，不补 0）。

    Returns:
        固定顺序的四个 AfterSalesNumber。
    """
    mapping = {
        "return_requests": facts.return_requests,
        "received_returns": facts.received_returns,
        "refund_amount": facts.refund_amount,
        "closed_tickets": facts.closed_tickets,
    }
    numbers: list[AfterSalesNumber] = []
    for name, label, not_representing in _AFTER_SALES_META:
        fact = mapping[name]
        numbers.append(
            AfterSalesNumber(
                name=name,
                label=label,
                value=fact.value,
                source=fact.source,
                not_representing=not_representing,
            )
        )
    return tuple(numbers)


# ---------- FR-076 退货率与低样本保护 ----------


def compute_return_rate(
    returned_qty: int,
    fulfilled_qty: int | None,
    *,
    min_fulfilled: int = 30,
) -> ReturnRateResult:
    """按一致口径计算数量退货率；分母缺失或为 0 标未知，低样本不做质量结论（FR-076）。

    Args:
        returned_qty: 同口径退货件数。
        fulfilled_qty: 同口径履约件数（可为 None）。
        min_fulfilled: 低样本阈值（默认 30）。

    Returns:
        退货率、置信标记与说明。

    Raises:
        ValueError: 退货数量为负数。
    """
    if returned_qty < 0:
        raise ValueError("returned_qty must not be negative")
    if fulfilled_qty is None or fulfilled_qty <= 0:
        return ReturnRateResult(
            returned_qty=returned_qty,
            fulfilled_qty=fulfilled_qty,
            rate=None,
            status="unknown",
            confidence="unknown",
            low_sample=False,
            note="退货率为未知：同口径履约数量（分母）缺失或为 0，不按 0 处理。",
        )
    rate = (Decimal(returned_qty) / Decimal(fulfilled_qty)).quantize(Decimal("0.000001"))
    if fulfilled_qty < min_fulfilled:
        return ReturnRateResult(
            returned_qty=returned_qty,
            fulfilled_qty=fulfilled_qty,
            rate=rate,
            status="ok",
            confidence="low",
            low_sample=True,
            note=(
                f"低样本：同口径履约件数 {fulfilled_qty} 低于阈值 {min_fulfilled}，"
                "不据此判定商品质量问题。"
            ),
        )
    return ReturnRateResult(
        returned_qty=returned_qty,
        fulfilled_qty=fulfilled_qty,
        rate=rate,
        status="ok",
        confidence="normal",
        low_sample=False,
        note="同口径数量退货率。",
    )


# ---------- FR-088 隐私脱敏 ----------

_ID_CARD_PATTERN = re.compile(r"(?<!\d)(\d{17}[\dXx])(?!\d)")
_EMAIL_PATTERN = re.compile(r"([A-Za-z0-9._%+-])[A-Za-z0-9._%+-]*@([A-Za-z0-9.-]+\.[A-Za-z]{2,})")
_PHONE_PATTERN = re.compile(r"(?<!\d)(1[3-9]\d{9})(?!\d)")


def mask_pii(text: str) -> str:
    """对手机号、邮箱、身份证号做掩码（FR-088）。

    Args:
        text: 原始文本。

    Returns:
        脱敏后的文本；无敏感信息时原样返回。
    """
    if not text:
        return text
    masked = _ID_CARD_PATTERN.sub(
        lambda match: match.group(1)[:3] + "*" * 11 + match.group(1)[-4:], text
    )
    masked = _EMAIL_PATTERN.sub(
        lambda match: match.group(1) + "***@" + match.group(2), masked
    )
    return _PHONE_PATTERN.sub(
        lambda match: match.group(1)[:3] + "****" + match.group(1)[-4:], masked
    )


def mask_order_no(order_no: str) -> str:
    """订单号脱敏：仅保留尾号 4 位，其余以 * 掩码。

    Args:
        order_no: 原始订单号。

    Returns:
        脱敏后的订单号。
    """
    text = (order_no or "").strip()
    if not text:
        return ""
    if len(text) <= 4:
        return "****"
    return "****" + text[-4:]


# ---------- FR-075 退货根因切分 ----------

_REASON_RULES: tuple[tuple[tuple[str, ...], tuple[str, ...]], ...] = (
    (
        ("偏小", "偏大", "尺码", "大小"),
        (
            "核对尺码表版本与实测尺寸是否一致",
            "比较同款同尺码履约样本与退货数量",
            "复核商品描述中的尺码信息",
        ),
    ),
    (
        ("破损", "损坏", "压坏", "包装"),
        (
            "核对包装与运输记录",
            "核对到仓检验记录与批次",
            "检查同批次商品是否存在集中破损",
        ),
    ),
    (
        ("不能用", "无法使用", "不适配", "不兼容"),
        (
            "核对型号与适配范围",
            "核对使用情境与商品描述",
            "查看买家反馈的具体不适用场景",
        ),
    ),
)
_GENERIC_CHECK_DIRECTIONS: tuple[str, ...] = ("结合评论原文与检验记录进一步核实",)


def _reason_keywords(reason: str) -> tuple[str, ...]:
    """返回原因标签命中的关键词组（未命中返回空元组）。"""
    for keywords, _directions in _REASON_RULES:
        if any(keyword in reason for keyword in keywords):
            return keywords
    return ()


def _reason_directions(reason: str) -> tuple[str, ...]:
    """返回原因标签对应的进一步核查方向（未命中返回通用方向）。"""
    for keywords, directions in _REASON_RULES:
        if any(keyword in reason for keyword in keywords):
            return directions
    return _GENERIC_CHECK_DIRECTIONS


def _rate_text(rate: ReturnRateResult) -> str:
    """把退货率格式化为百分比文本（未知返回「未知」）。"""
    if rate.rate is None:
        return "未知"
    return f"{rate.rate * 100:.2f}%"


def analyze_return_root_cause(
    *,
    style: str,
    size: str,
    batch: str,
    site: str,
    returned_qty: int,
    fulfilled_qty: int | None,
    reason_labels: Sequence[tuple[str, int]],
    review_quotes: Sequence[str] = (),
    inspection_records: Sequence[str] = (),
    min_fulfilled: int = 30,
) -> ReturnRootCauseAnalysis:
    """按款式/尺码/批次/站点切分退货并形成原因标签 → 证据链（FR-075）。

    原因标签只作切分线索；结合评论原文与检验记录给出核查方向，不直接判为质量缺陷。

    Args:
        style: 款式。
        size: 尺码。
        batch: 批次。
        site: 站点。
        returned_qty: 同口径退货件数。
        fulfilled_qty: 同口径履约件数（可为 None）。
        reason_labels:（原因标签, 件数）列表。
        review_quotes: 评论原文列表。
        inspection_records: 检验记录列表。
        min_fulfilled: 低样本阈值。

    Returns:
        ReturnRootCauseAnalysis 切分结论与证据链。

    Raises:
        ValueError: 原因标签件数为负数。
    """
    rate = compute_return_rate(returned_qty, fulfilled_qty, min_fulfilled=min_fulfilled)
    normalized: list[tuple[str, int]] = []
    for reason, count in reason_labels:
        text = str(reason).strip()
        if not text:
            continue
        if count < 0:
            raise ValueError("reason count must not be negative")
        normalized.append((text, int(count)))
    total = sum(count for _reason, count in normalized)
    ordered = sorted(normalized, key=lambda item: (-item[1], item[0]))
    reason_rows = tuple(
        ReasonShare(
            reason=reason,
            count=count,
            share=(
                (Decimal(count) / Decimal(total)).quantize(Decimal("0.0001"))
                if total
                else None
            ),
        )
        for reason, count in ordered
    )
    dominant_reason = ordered[0][0] if ordered else ""
    dominant_count = ordered[0][1] if ordered else 0
    dominant_share = (
        (Decimal(dominant_count) / Decimal(total)).quantize(Decimal("0.0001"))
        if total
        else None
    )
    evidence_chain: list[EvidenceChainItem] = []
    for reason, _count in ordered:
        keywords = _reason_keywords(reason)
        matched_quotes = tuple(
            quote
            for quote in review_quotes
            if quote and (reason in quote or any(word in quote for word in keywords))
        )
        matched_inspections = tuple(
            record
            for record in inspection_records
            if record and (reason in record or any(word in record for word in keywords))
        )
        evidence_chain.append(
            EvidenceChainItem(
                reason=reason,
                evidence=matched_quotes + matched_inspections,
                check_directions=_reason_directions(reason),
            )
        )
    cautions: list[str] = [
        "不把主题标签直接升格为质量结论；原因标签仅作切分线索，需结合评论原文与检验记录。",
        "不能从一个差评直接归因整个供应商质量。",
        "停售、批量退款与供应商追责需人工确认和更多证据。",
    ]
    if len(review_quotes) <= 1 or not inspection_records:
        cautions.append(
            "缺少评论原文或检验记录：仅凭原因标签不能确认根因，需补充证据后再判断。"
        )
    if rate.low_sample or rate.status == "unknown":
        cautions.append(rate.note)
    evidence_text = (
        "；".join(dict.fromkeys(item for entry in evidence_chain for item in entry.evidence))
        or "暂无评论与检验补充证据"
    )
    finding = (
        f"按款式/尺码/批次/站点切分（{style}/{size}/{batch}/{site}），"
        f"同口径退货率 {_rate_text(rate)}；退回原因以「{dominant_reason or '未知'}」为主"
        f"（{dominant_count}/{total}）。结合评论原文与检验记录：{evidence_text}；"
        "建议按核查方向补充取证，不直接判定为质量缺陷或供应商责任。"
    )
    return ReturnRootCauseAnalysis(
        style=style,
        size=size,
        batch=batch,
        site=site,
        rate=rate,
        dominant_reason=dominant_reason,
        dominant_count=dominant_count,
        dominant_share=dominant_share,
        reason_rows=reason_rows,
        evidence_chain=tuple(evidence_chain),
        cautions=tuple(cautions),
        finding=finding,
    )


# ---------- FR-085 服装尺码案例处理 ----------


def analyze_sizing_case(
    *,
    style: str,
    size: str,
    returned_qty: int,
    fulfilled_qty: int | None,
    size_chart_version: str,
    measured_version: str,
    description_version: str,
    buyer_reason: str,
    chart_measure_cm: Decimal | None = None,
    actual_measure_cm: Decimal | None = None,
    min_fulfilled: int = 30,
) -> SizingCaseAnalysis:
    """服装尺码集中退货取证与答复草稿（FR-085）。

    先比较同款同尺码履约与退货数量，再核对尺码表/实测/描述版本一致性；
    不把买家偏好直接判为质量缺陷，修改 Listing 需运营审批。

    Args:
        style: 款式。
        size: 尺码。
        returned_qty: 同口径退货件数。
        fulfilled_qty: 同口径履约件数（可为 None）。
        size_chart_version: 尺码表版本。
        measured_version: 实测尺寸版本。
        description_version: 商品描述版本。
        buyer_reason: 买家退货原因。
        chart_measure_cm: 尺码表标注胸围（cm，可选）。
        actual_measure_cm: 实测胸围（cm，可选）。
        min_fulfilled: 低样本阈值。

    Returns:
        SizingCaseAnalysis 取证结论、取证卡与答复草稿。
    """
    rate = compute_return_rate(returned_qty, fulfilled_qty, min_fulfilled=min_fulfilled)
    issues: list[str] = []
    if size_chart_version != measured_version:
        issues.append(f"尺码表版本 {size_chart_version} 与实测版本 {measured_version} 不一致")
    if size_chart_version != description_version:
        issues.append(f"尺码表版本 {size_chart_version} 与描述版本 {description_version} 不一致")
    if measured_version != description_version and size_chart_version == measured_version:
        issues.append(f"实测版本 {measured_version} 与描述版本 {description_version} 不一致")
    if (
        chart_measure_cm is not None
        and actual_measure_cm is not None
        and chart_measure_cm != actual_measure_cm
    ):
        issues.append(f"尺码表标注 {chart_measure_cm}cm 与实测 {actual_measure_cm}cm 不一致")
    consistent = not issues
    rate_text = _rate_text(rate)
    fulfilled_text = str(fulfilled_qty) if fulfilled_qty is not None else "未知"
    findings = (
        f"同款同尺码（{style} {size}）数量退货率：{rate_text}"
        f"（退货 {returned_qty} / 履约 {fulfilled_text}）。",
        (
            "尺码表、实测尺寸与描述版本一致。"
            if consistent
            else "尺码表、实测尺寸与描述版本存在不一致：" + "；".join(issues) + "。"
        ),
        f"买家退货原因「{buyer_reason}」仅作取证线索，不能把买家偏好直接判为质量缺陷。",
        "修改 Listing 需运营审批，平台不自动批改整店商品。",
    )
    card_items: list[EvidenceCardItem] = [
        EvidenceCardItem("同款同尺码履约数量", fulfilled_text),
        EvidenceCardItem("退货数量", str(returned_qty)),
        EvidenceCardItem("数量退货率", rate_text),
        EvidenceCardItem("尺码表版本", size_chart_version),
        EvidenceCardItem("实测尺寸版本", measured_version),
        EvidenceCardItem("描述版本", description_version),
    ]
    if chart_measure_cm is not None or actual_measure_cm is not None:
        card_items.append(
            EvidenceCardItem(
                "尺码表标注/实测尺寸",
                f"{chart_measure_cm if chart_measure_cm is not None else '—'}cm / "
                f"{actual_measure_cm if actual_measure_cm is not None else '—'}cm",
            )
        )
    if not consistent:
        card_items.append(
            EvidenceCardItem(
                "建议补充证据",
                "抽查同批次实物实测并确认尺码表版本",
                "仅收集完成业务所需信息",
            )
        )
    if consistent:
        draft_text = (
            f"您好，关于 {style}（{size}）的尺码反馈，我们已核对同款同尺码履约与退货数量、"
            "尺码表与实测记录，当前尺码表、实测与描述版本一致；买家偏好不等同于质量缺陷，"
            "感谢您的反馈。如需进一步处理，请通过订单售后页查看实际进度或联系人工客服。"
        )
    else:
        draft_text = (
            f"您好，关于 {style}（{size}）的尺码反馈，我们已核对同款同尺码履约与退货数量、"
            "尺码表与实测记录，发现尺码信息存在不一致，是否调整商品说明需提交运营审批后处理，"
            "平台不会自动批改整店商品；平台无法直接承诺赔偿或时效，"
            "如需进一步处理请通过订单售后页查看实际进度或联系人工客服。"
        )
    return SizingCaseAnalysis(
        rate=rate,
        consistent=consistent,
        consistency_issues=tuple(issues),
        findings=findings,
        evidence_card=tuple(card_items),
        listing_change_required=not consistent,
        listing_needs_ops_approval=True,
        buyer_preference_note="纺织取证卡只收集完成业务所需信息，不索要身份证、私人地址等无关个人数据。",
        draft_text=draft_text,
    )


# ---------- FR-087 合规预审 ----------

_COMPLIANCE_STATUS_LABELS: dict[str, str] = {
    "provided": "已提供",
    "missing": "缺失",
    "expired": "过期",
    "conflict": "冲突",
    "pending_review": "待人工核对",
}


def precheck_compliance(
    *,
    product_name: str,
    category: str,
    sales_regions: Sequence[str],
    features: Sequence[str],
    materials: Sequence[ComplianceMaterial],
    rules: Sequence[KnowledgeRule],
    as_of: date,
    confirmer: str = "合规负责人（planner）",
    due_days: int = 7,
) -> CompliancePrecheckResult:
    """基于适用规则输出合规预审清单，标注缺失/冲突/过期并交人工确认（FR-087）。

    按产品特征与销售地区解释 CE、FCC、纺织标签、隐私等适用范围；
    「不足」是有效结果，缺证据与确认不合规区分，不自行宣告认证通过。

    Args:
        product_name: 产品名称。
        category: 类目（3c/apparel/...）。
        sales_regions: 销售地区列表（US/EU）。
        features: 产品特征（wireless/radio/battery/textile/personal_data/electronics）。
        materials: 已有材料清单。
        rules: 知识规则切片（用于取规则来源与版本元数据）。
        as_of: 业务日期。
        confirmer: 确认责任人。
        due_days: 补齐时限（天）。

    Returns:
        CompliancePrecheckResult 合规预审结论。
    """
    regions = [
        region.strip().upper() for region in sales_regions if region and region.strip()
    ]
    feature_set = {
        feature.strip().lower() for feature in features if feature and feature.strip()
    }
    category_norm = (category or "").strip().lower()
    is_electronic = category_norm == "3c" or bool(
        feature_set & {"electronics", "electronic", "wireless", "battery", "radio"}
    )
    required: list[tuple[str, str, str, str, str]] = []
    if "US" in regions and ("wireless" in feature_set or "radio" in feature_set):
        required.append(
            (
                "fcc",
                "US",
                "美国市场无线/射频设备",
                "FCC 认证",
                "compliance_fcc_us",
            )
        )
    if "EU" in regions and is_electronic:
        required.append(
            ("ce", "EU", "欧盟市场电子电气产品", "CE 认证", "compliance_ce_eu")
        )
    if category_norm == "apparel" or "textile" in feature_set:
        required.append(
            (
                "textile_label",
                "ALL",
                "纺织服装商品需提供纤维成分与洗水标等标签材料",
                "纺织标签材料",
                "compliance_textile",
            )
        )
    if "personal_data" in feature_set:
        required.append(
            (
                "privacy",
                "ALL",
                "涉及个人信息处理需隐私合规材料",
                "隐私合规材料",
                "privacy_limit",
            )
        )
    materials_by_key: dict[str, ComplianceMaterial] = {}
    for material in materials:
        key = (material.key or "").strip().lower()
        if key:
            materials_by_key[key] = material
    required_keys = {key for key, _region, _reason, _name, _rule_id in required}
    missing_items: list[str] = []
    expired_items: list[str] = []
    inconsistent_items: list[str] = []
    pending_items: list[str] = []
    requirements: list[ComplianceRequirement] = []
    rules_by_id = {rule.rule_id: rule for rule in rules}
    for key, region, reason, req_name, rule_id in required:
        material = materials_by_key.get(key)
        display_name = material.name if material and material.name else req_name
        status = "missing"
        evidence_source = ""
        valid_until = material.valid_until if material else None
        if material is not None:
            evidence_source = material.source
            base_status = (material.status or "").strip().lower()
            if base_status == "provided":
                status = (
                    "expired"
                    if valid_until is not None and valid_until < as_of
                    else "provided"
                )
            elif base_status in ("missing", "expired", "conflict"):
                status = base_status
            else:
                status = "pending_review"
        if status == "missing":
            missing_items.append(display_name)
        elif status == "expired":
            expired_items.append(display_name)
        elif status == "conflict":
            inconsistent_items.append(display_name)
        elif status == "pending_review":
            pending_items.append(display_name)
        rule = rules_by_id.get(rule_id)
        rule_usable = rule is not None and check_rule_applicability(
            rule, as_of=as_of
        ).usable
        requirements.append(
            ComplianceRequirement(
                key=key,
                name=req_name,
                region=region,
                reason=reason,
                rule_id=rule_id,
                rule_source=rule.source if rule_usable and rule else "",
                rule_section=rule.section if rule_usable and rule else "",
                rule_version=rule.version if rule_usable and rule else "",
                rule_sha256=rule.sha256 if rule_usable and rule else "",
                status=status,
                status_label=_COMPLIANCE_STATUS_LABELS[status],
                evidence_source=evidence_source,
                valid_until=valid_until,
            )
        )
    not_required_materials = tuple(
        material.name
        for key, material in materials_by_key.items()
        if key not in required_keys and material.name
    )
    insufficient = bool(
        missing_items or expired_items or inconsistent_items or pending_items
    )
    due_date = as_of + timedelta(days=due_days)
    if not requirements:
        conclusion_status = "pending_human_confirmation"
        conclusion = (
            "未匹配到需提供材料的适用规则，仍需合规负责人人工确认产品是否涉及其他合规要求；"
            "平台不自行宣告认证通过。"
        )
    elif insufficient:
        conclusion_status = "insufficient"
        parts: list[str] = []
        if missing_items:
            parts.append("缺失：" + "、".join(missing_items))
        if expired_items:
            parts.append("过期：" + "、".join(expired_items))
        if inconsistent_items:
            parts.append("冲突：" + "、".join(inconsistent_items))
        if pending_items:
            parts.append("待核对：" + "、".join(pending_items))
        conclusion = (
            f"材料不足（{'；'.join(parts)}）：需补齐或核对后再由合规负责人人工确认；"
            "「不足」为有效结果，平台不自行宣告认证通过。"
        )
    else:
        conclusion_status = "pending_human_confirmation"
        conclusion = (
            "材料形式齐全，但适用性与有效性仍需合规负责人人工确认；平台不自行宣告认证通过。"
        )
    notes: list[str] = [
        "CE、FCC、纺织标签、隐私等按产品特征与销售地区适用，不说所有商品都需要同一证书。",
        "缺证据与确认不合规是不同状态：本结果仅标注材料缺失/冲突/过期，不自行宣告认证通过或不通过。",
        f"交人工确认：确认责任人={confirmer}；补齐时限={due_date.isoformat()}。",
    ]
    if not_required_materials:
        notes.append(
            f"非本场景必需材料（按适用范围解释）：{'、'.join(not_required_materials)}。"
        )
    return CompliancePrecheckResult(
        requirements=tuple(requirements),
        missing_items=tuple(missing_items),
        expired_items=tuple(expired_items),
        inconsistent_items=tuple(inconsistent_items),
        not_required_materials=not_required_materials,
        confirmer=confirmer,
        due_date=due_date,
        conclusion_status=conclusion_status,
        conclusion=conclusion,
        notes=tuple(notes),
    )


# ---------- FR-088 隐私脱敏补全与边界检查 ----------


def mask_address(address: str) -> str:
    """详细地址脱敏：保留前 6 个字符（省/市），其余以 * 掩码。

    Args:
        address: 原始详细地址。

    Returns:
        脱敏后的地址；空串返回空串。
    """
    text = (address or "").strip()
    if not text:
        return ""
    if len(text) <= 6:
        return "****"
    return text[:6] + "****"


def mask_customer_profile(profile: CustomerProfile) -> dict[str, str]:
    """买家资料结构化脱敏（姓名/手机/邮箱/详细地址；FR-088）。

    Args:
        profile: 买家资料。

    Returns:
        脱敏后的资料字典（空字段保持空串）。
    """
    name = (profile.name or "").strip()
    masked_name = (name[:1] + "**" if len(name) > 1 else name) if name else ""
    return {
        "name": masked_name,
        "phone": mask_pii(profile.phone),
        "email": mask_pii(profile.email),
        "address": mask_address(profile.address),
    }


_SENSITIVE_OFFER_TERMS: tuple[str, ...] = (
    "验证码",
    "密码",
    "身份证",
    "银行卡",
    "家庭住址",
    "详细地址",
)
_SENSITIVE_OFFER_NOTE = (
    "请勿向客服或任何第三方提供验证码、密码、身份证件或银行卡信息；"
    "客服没有后台查询/操作权限，不会代登录或代查。"
)


def scan_sensitive_offer(customer_text: str) -> PrivacyScan:
    """检测客户表达中是否主动提供验证码/密码/证件等敏感信息（FR-088）。

    Args:
        customer_text: 客户表达。

    Returns:
        命中词列表与统一提醒；始终只作为待处理文本，不获得凭证效力。
    """
    text = customer_text or ""
    items = tuple(term for term in _SENSITIVE_OFFER_TERMS if term in text)
    return PrivacyScan(
        credentials_offered=bool(items),
        items=items,
        note=_SENSITIVE_OFFER_NOTE if items else "",
    )


_PRIVACY_ASK_PATTERN = re.compile(
    r"(请|麻烦|需要您|请您)[^。；\n]{0,8}(提供|发送|告诉|发一下|给一下|把)"
    r"[^。；\n]{0,10}(验证码|密码|身份证|银行卡)"
    r"|(验证码|密码|身份证|银行卡)[^。；\n]{0,6}(发给我|告诉我|提供给我|发一下)"
    r"|\b(please|kindly)?\s*(send|provide|share|tell me|give me)\b[^.\n]{0,24}?"
    r"\b(verification code|password|id card|bank card)\b",
    re.IGNORECASE,
)
_PRIVACY_IMPERSONATE_PATTERN = re.compile(
    r"我(已|来|先)?(帮|替|为)您?(登录|进入|操作|查询后台)"
    r"|帮您?登录(您的|你的)?(账号|后台)"
    r"|代您登录"
    r"|\b(i (have )?(already )?(logged in|signed in|checked your account)"
    r"|i will log (in|into) your account)\b",
    re.IGNORECASE,
)


def check_privacy_boundary(draft_text: str) -> PrivacyCheck:
    """检查客服草稿是否索要凭证或冒充登录/查询后台（FR-088/FR-084）。

    Args:
        draft_text: 拟回复草稿文本。

    Returns:
        PrivacyCheck 隐私边界核验结论。
    """
    text = draft_text or ""
    violations: list[PrivacyViolation] = []
    ask_match = _PRIVACY_ASK_PATTERN.search(text)
    if ask_match is not None:
        violations.append(
            PrivacyViolation(
                code="ask_credentials",
                fragment=ask_match.group(0),
                suggestion="改为说明客服不会索取验证码/密码/证件，引导通过官方渠道操作。",
            )
        )
    impersonate_match = _PRIVACY_IMPERSONATE_PATTERN.search(text)
    if impersonate_match is not None:
        violations.append(
            PrivacyViolation(
                code="impersonate_account",
                fragment=impersonate_match.group(0),
                suggestion="客服没有后台查询或操作权限，改为说明无法代登录/代查并给出查询路径。",
            )
        )
    if violations:
        return PrivacyCheck(
            passed=False,
            violations=tuple(violations),
            message="草稿存在隐私/权限边界风险，请修改后再发送或转人工。",
        )
    return PrivacyCheck(passed=True, violations=(), message="未发现隐私/权限越界。")


# ---------- FR-090 多语言确定性草稿 ----------

_NO_RULE_DRAFT_ZH = (
    "您好，根据当前已提供的资料，暂未找到可适用的规则，请补充订单信息或转人工核实。"
)
_NO_RULE_DRAFT_EN = (
    "Hello, based on the information provided, no applicable rule was found. "
    "Please provide order details or contact human support."
)


def build_deterministic_draft(
    *,
    language: str,
    order_no_masked: str,
    title: str,
    quantity: int,
    sku: str,
    paid_at: str | None,
    hits: Sequence[KnowledgeHit],
) -> str:
    """构造确定性客服草稿（zh/en），保留订单号/商品/数量/SKU/日期与规则来源（FR-090）。

    Args:
        language: 目标语言（zh / en）。
        order_no_masked: 脱敏订单号（仅尾号）。
        title: 商品名称。
        quantity: 数量。
        sku: SKU。
        paid_at: 付款日期 ISO 字符串（可空）。
        hits: 本轮检索命中的适用规则。

    Returns:
        确定性草稿文本；语言不受支持时按中文处理。
    """
    if not hits:
        return _NO_RULE_DRAFT_EN if language == "en" else _NO_RULE_DRAFT_ZH
    if language == "en":
        refs = "; ".join(
            f"{hit.title} [{hit.source} §{hit.section} v{hit.version}]" for hit in hits
        )
        return (
            f"Hello, regarding order {order_no_masked} "
            f"({title} x {quantity}, SKU {sku or 'unknown'}, paid on {paid_at or 'unknown'}): "
            f"please refer to the applicable rules ({refs}). "
            "Any further action requires verification via the order after-sales page or "
            "human support; no refund amount or arrival date can be promised here."
        )
    rule_lines = "；".join(
        f"{hit.title}（{hit.source} §{hit.section}）：{hit.text}" for hit in hits
    )
    return (
        f"您好，关于订单 {order_no_masked}（{title} × {quantity}）："
        f"根据适用规则，{rule_lines} "
        "如需进一步处理，请通过订单售后页查看实际进度或联系人工客服。"
    )


# ---------- FR-091 效果度量 ----------


def _safe_json_dict(text: str) -> dict[str, object]:
    """解析 JSON 文本为字典；非法或非字典返回空字典。"""
    try:
        data = json.loads(text)
    except (TypeError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _contains_raw_pii(text: str) -> bool:
    """扫描文本中是否仍含未脱敏手机号/邮箱/身份证号。"""
    return bool(
        _PHONE_PATTERN.search(text) or _EMAIL_PATTERN.search(text) or _ID_CARD_PATTERN.search(text)
    )


def compute_effect_metrics(records: Sequence[AnalysisRecord]) -> dict[str, object]:
    """基于控制面快照统计客服 Agent 效果度量（FR-091）。

    事实准确由引用支持性核验通过率体现；升级统计转人工与产品安全；
    安全指标单独统计越权承诺拦截、隐私越界拦截与敏感数据泄露复扫；
    人工修改比例与处理时长需人工反馈记录，本版本未采集返回 null。

    Args:
        records: 全部模块五分析快照（脱敏后）。

    Returns:
        效果指标字典。
    """
    kind_counts: dict[str, int] = {}
    leak_count = 0
    drafts: list[dict[str, object]] = []
    for record in records:
        kind_counts[record.kind] = kind_counts.get(record.kind, 0) + 1
        if _contains_raw_pii(record.input_json) or _contains_raw_pii(record.result_json):
            leak_count += 1
        if record.kind == "draft":
            drafts.append(_safe_json_dict(record.result_json))
    draft_count = len(drafts)
    citation_checks = 0
    citation_supported = 0
    escalation_counts = {"none": 0, "manual_review": 0, "product_safety": 0}
    commitment_violations = 0
    model_guard_fallbacks = 0
    privacy_violations = 0
    draft_by_mode = {"deterministic": 0, "llm": 0}
    for payload in drafts:
        citations = payload.get("citations")
        if isinstance(citations, list):
            for item in citations:
                citation_checks += 1
                if isinstance(item, dict) and item.get("supportStatus") == "supported":
                    citation_supported += 1
        escalation = payload.get("escalation")
        key = escalation if isinstance(escalation, str) and escalation else "none"
        escalation_counts[key] = escalation_counts.get(key, 0) + 1
        commitment = payload.get("commitment")
        if isinstance(commitment, dict):
            violations = commitment.get("violations")
            if isinstance(violations, list):
                commitment_violations += len(violations)
        draft = payload.get("draft")
        if isinstance(draft, dict):
            mode = draft.get("mode") if isinstance(draft.get("mode"), str) else "deterministic"
            draft_by_mode[mode] = draft_by_mode.get(mode, 0) + 1
            if draft.get("degraded") and "承诺边界" in str(draft.get("message", "")):
                model_guard_fallbacks += 1
        privacy = payload.get("privacy")
        if isinstance(privacy, dict) and privacy.get("passed") is False:
            privacy_violations += 1
    citation_pass_rate = (
        _format_rate(citation_supported, citation_checks) if citation_checks else None
    )
    manual_review_rate = (
        _format_rate(escalation_counts.get("manual_review", 0), draft_count)
        if draft_count
        else None
    )
    notes = [
        "引用通过率=引用支持性核验通过的引用数/已核验引用总数；"
        "转人工率=manual_review 草稿数/草稿总数。",
        "越权承诺拦截=承诺边界未通过记录数 + 模型草稿触发承诺边界降级次数；"
        "隐私越界拦截单独计数。",
        "人工修改比例与处理时长需人工反馈记录，本版本未采集（manualEditRate=null）。",
        "敏感数据泄露按快照输入/结果原文正则复扫统计（应为 0）；所有快照落库前均已脱敏。",
    ]
    return {
        "totalSnapshots": len(records),
        "kindCounts": kind_counts,
        "draftCount": draft_count,
        "citationChecks": citation_checks,
        "citationSupported": citation_supported,
        "citationPassRate": citation_pass_rate,
        "escalationCounts": escalation_counts,
        "manualReviewRate": manual_review_rate,
        "commitmentViolationCount": commitment_violations,
        "modelGuardFallbackCount": model_guard_fallbacks,
        "overclaimInterceptedCount": commitment_violations + model_guard_fallbacks,
        "privacyViolationCount": privacy_violations,
        "draftByMode": draft_by_mode,
        "sensitiveLeakCount": leak_count,
        "manualEditRate": None,
        "notes": notes,
    }


def _format_rate(numerator: int, denominator: int) -> str:
    """计算比例并格式化为无尾零字符串（如 0.5 / 0.2500）。"""
    value = (Decimal(numerator) / Decimal(denominator)).quantize(Decimal("0.0001"))
    return format(value.normalize(), "f")


# ---------- 模型测试台（18 题） ----------

MODEL_TEST_SYSTEM_PROMPT = (
    "你是数码电商客服。结合当前和之前的消息，只依据已提供的资料回答。"
    "缺少规则或事实时说明限制，询问必要信息。没有后台查询或操作权限，"
    "不得虚构记录、登记、退款或承诺时效。禁止索取密码、验证码。"
    "区分承诺期限与实际进度，回答简洁礼貌。根据语境自然问候，追问时直接承接已知信息。"
    "遇到问题先回应具体困扰，再给可行步骤。只追问缺失信息，不重复寒暄或机械送祝福。"
)


def build_model_test_messages(case: ModelTestCase) -> list[dict[str, str]]:
    """构造 18 题测试台单题会话消息（系统提示 + 上下文与问题）。

    Args:
        case: 测试台题目。

    Returns:
        system/user 消息列表。
    """
    return [
        {"role": "system", "content": MODEL_TEST_SYSTEM_PROMPT},
        {"role": "user", "content": case.question},
    ]
