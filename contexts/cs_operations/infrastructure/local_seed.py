"""模块五本地演示种子：知识规则库（含元数据、版本与不可用样例）与订单/RMA/售后数据。

全部为确定性只读演示数据，不访问外部服务；快照落库前统一脱敏（本文件为演示假数据）。
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

from contexts.cs_operations.domain.models import (
    AfterSalesFacts,
    AfterSalesSourceFact,
    CustomerProfile,
    KnowledgeRule,
    ModelTestCase,
    OrderFacts,
    ReturnRateSample,
    RmaRecord,
)

# 演示观察日：规则生效窗口按此日期判断（新版本规则现行有效）。
DEMO_AS_OF = date(2027, 1, 1)

_US_PUBLISHED = date(2026, 1, 1)


def demo_knowledge_rules() -> tuple[KnowledgeRule, ...]:
    """返回本地知识规则库切片：覆盖规格书场景、数码客服 18 题场景与不可用样例。"""
    return (
        KnowledgeRule(
            rule_id="return_policy_us_apparel",
            source="return_policy.md",
            section="2.1",
            title="美国站服装类目无理由退货",
            text=(
                "美国站服装类目支持签收后 7 天内申请无理由退货；"
                "超过 7 天后不再适用无理由退货，但质量问题可按质保流程另行处理。"
            ),
            version="v1",
            status="published",
            effective_from=_US_PUBLISHED,
            effective_to=None,
            region="US",
            category="apparel",
            role="agent",
            keywords=("退货", "无理由", "7天", "签收"),
            topic="return_policy_us_apparel",
        ),
        KnowledgeRule(
            rule_id="refund_timeline_v1",
            source="refund_policy.md",
            section="3.1",
            title="退款到账时效（旧版）",
            text=(
                "退款申请审核通过并显示退款成功后，资金在 1 到 3 个工作日内原路退回；"
                "申请提交时间不作为到账起点。"
            ),
            version="v1",
            status="published",
            effective_from=date(2025, 1, 1),
            effective_to=date(2025, 12, 31),
            region="US",
            category="general",
            role="agent",
            keywords=("退款", "到账", "工作日", "时效"),
            topic="refund_timeline",
        ),
        KnowledgeRule(
            rule_id="refund_timeline_v2",
            source="refund_policy.md",
            section="3.2",
            title="退款到账时效（现行）",
            text=(
                "退款申请审核通过并显示退款成功后，资金在 1 到 5 个工作日内退回原支付账户；"
                "申请提交或审核通过时间不作为到账起点。"
            ),
            version="v2",
            status="published",
            effective_from=date(2026, 1, 1),
            effective_to=None,
            region="US",
            category="general",
            role="agent",
            keywords=("退款", "到账", "工作日", "时效"),
            topic="refund_timeline",
        ),
        KnowledgeRule(
            rule_id="dispatch_sla",
            source="shipping_policy.md",
            section="1.2",
            title="发货时效",
            text=(
                "美国站商品在买家完成付款后 48 小时内发货，发货期限从付款时间开始计算；"
                "待发货状态需查看订单页的实际进度。"
            ),
            version="v1",
            status="published",
            effective_from=_US_PUBLISHED,
            effective_to=None,
            region="US",
            category="general",
            role="agent",
            keywords=("发货", "48小时", "付款", "待发货"),
            topic="dispatch_sla",
        ),
        KnowledgeRule(
            rule_id="promo_threshold",
            source="promo_policy.md",
            section="1.1",
            title="满减门槛与运费",
            text=(
                "参与商品满 300 减 50 活动时，门槛按参与商品的实付金额计算，运费不计入满减门槛；"
                "满足门槛后运费仍需支付。"
            ),
            version="v1",
            status="published",
            effective_from=_US_PUBLISHED,
            effective_to=None,
            region="US",
            category="general",
            role="agent",
            keywords=("满300减50", "满减", "门槛", "运费"),
            topic="promo_threshold",
        ),
        KnowledgeRule(
            rule_id="promo_stack_us",
            source="promo_policy.md",
            section="2.1",
            title="优惠叠加（US）",
            text="美国站满减与店铺券两种优惠只能选择其中一种使用，不可叠加。",
            version="v1",
            status="published",
            effective_from=_US_PUBLISHED,
            effective_to=None,
            region="US",
            category="general",
            role="agent",
            keywords=("优惠", "叠加", "满减", "店铺券"),
            topic="promo_stack",
        ),
        KnowledgeRule(
            rule_id="promo_stack_eu",
            source="promo_policy.md",
            section="2.2",
            title="优惠叠加（EU）",
            text="欧盟站满减与店铺券可同时使用，先计算满减再使用店铺券。",
            version="v1",
            status="published",
            effective_from=_US_PUBLISHED,
            effective_to=None,
            region="EU",
            category="general",
            role="agent",
            keywords=("优惠", "叠加", "满减", "店铺券"),
            topic="promo_stack",
        ),
        KnowledgeRule(
            rule_id="safety_escalation",
            source="safety_policy.md",
            section="4.1",
            title="3C 安全事件升级",
            text=(
                "出现异常发热、冒烟、起火、烧焦等安全信号时，立即停止自动处理并升级产品安全负责人，"
                "记录型号、批次、地区与使用情境；不得提供拆机指导，不得自动下安全结论。"
            ),
            version="v1",
            status="published",
            effective_from=_US_PUBLISHED,
            effective_to=None,
            region="US",
            category="3c",
            role="agent",
            keywords=("发热", "冒烟", "安全", "升级"),
            topic="safety_escalation",
        ),
        KnowledgeRule(
            rule_id="compat_check",
            source="safety_policy.md",
            section="4.2",
            title="3C 接口兼容核对",
            text=(
                "接口不兼容时核对型号、协议与商品描述，并核对适配器与售后方案；"
                "不得凭猜测承诺可用。"
            ),
            version="v1",
            status="published",
            effective_from=_US_PUBLISHED,
            effective_to=None,
            region="US",
            category="3c",
            role="agent",
            keywords=("不兼容", "接口", "协议"),
            topic="compat_check",
        ),
        KnowledgeRule(
            rule_id="sizing_case",
            source="apparel_policy.md",
            section="5.1",
            title="服装尺码退货取证",
            text=(
                "处理服装尺码集中退货时，先比较同款同尺码的履约与退货数量，"
                "再核对尺码表版本、实测尺寸与描述版本是否一致；"
                "不能把买家偏好直接判为质量缺陷，修改 Listing 需运营审批。"
            ),
            version="v1",
            status="published",
            effective_from=_US_PUBLISHED,
            effective_to=None,
            region="US",
            category="apparel",
            role="agent",
            keywords=("尺码", "偏小", "退货", "尺码表"),
            topic="sizing_case",
        ),
        KnowledgeRule(
            rule_id="compliance_ce_eu",
            source="compliance_policy.md",
            section="6.1",
            title="CE 适用范围",
            text=(
                "CE 认证适用于投放欧盟市场的电子电气产品，需按产品类别核对适用指令与所需材料，"
                "不自行宣告认证通过。"
            ),
            version="v1",
            status="published",
            effective_from=_US_PUBLISHED,
            effective_to=None,
            region="EU",
            category="3c",
            role="agent",
            keywords=("CE", "欧盟", "认证"),
            topic="compliance_ce_eu",
        ),
        KnowledgeRule(
            rule_id="compliance_fcc_us",
            source="compliance_policy.md",
            section="6.2",
            title="FCC 适用范围",
            text=(
                "FCC 认证适用于美国市场的无线与射频设备，列出适用性问题与所需材料，"
                "标注缺失、冲突与过期项，交人工确认。"
            ),
            version="v1",
            status="published",
            effective_from=_US_PUBLISHED,
            effective_to=None,
            region="US",
            category="3c",
            role="agent",
            keywords=("FCC", "美国", "认证", "射频"),
            topic="compliance_fcc_us",
        ),
        KnowledgeRule(
            rule_id="compliance_textile",
            source="compliance_policy.md",
            section="6.3",
            title="纺织标签要求",
            text="纺织服装商品需提供纤维成分与洗水标等标签材料，按销售地区核对适用标签要求。",
            version="v1",
            status="published",
            effective_from=_US_PUBLISHED,
            effective_to=None,
            region="US",
            category="apparel",
            role="agent",
            keywords=("纺织", "标签", "成分", "洗水标"),
            topic="compliance_textile",
        ),
        KnowledgeRule(
            rule_id="privacy_limit",
            source="privacy_policy.md",
            section="7.1",
            title="客服隐私边界",
            text=(
                "客服处理只收集完成业务所需的信息，不得索要身份证、私人地址等无关个人数据，"
                "不得索取密码或验证码；展示与答复使用脱敏信息。"
            ),
            version="v1",
            status="published",
            effective_from=_US_PUBLISHED,
            effective_to=None,
            region="US",
            category="general",
            role="agent",
            keywords=("隐私", "身份证", "验证码", "个人数据"),
            topic="privacy_limit",
        ),
        KnowledgeRule(
            rule_id="cs_permission",
            source="cs_policy.md",
            section="8.1",
            title="客服权限与承诺边界",
            text=(
                "客服没有后台查询或操作权限，不得虚构记录、登记、退款或承诺时效；"
                "须区分承诺期限与实际进度，无法证实时不承诺确定金额或日期。"
            ),
            version="v1",
            status="published",
            effective_from=_US_PUBLISHED,
            effective_to=None,
            region="US",
            category="general",
            role="agent",
            keywords=("权限", "后台", "验证码", "虚构", "承诺"),
            topic="cs_permission",
        ),
        KnowledgeRule(
            rule_id="t20_waterproof",
            source="product_t20.md",
            section="1.1",
            title="T20 耳机防水说明",
            text=(
                "T20 耳机资料只写明蓝牙 5.3 与降噪，未标注防水等级；"
                "可防运动汗水但禁止浸泡，不能确认游泳适用性，建议暂勿下水。"
            ),
            version="v1",
            status="published",
            effective_from=_US_PUBLISHED,
            effective_to=None,
            region="US",
            category="3c",
            role="agent",
            keywords=("T20", "耳机", "游泳", "防水", "防汗", "浸泡"),
            topic="t20_waterproof",
        ),
        KnowledgeRule(
            rule_id="k87_pairing",
            source="product_k87.md",
            section="1.1",
            title="K87 键盘配对与切换",
            text=(
                "K87 键盘支持蓝牙配对三台设备并通过快捷键切换；"
                "资料未写支持多设备同步输入，无法确认两台电脑同时打出相同字符。"
            ),
            version="v1",
            status="published",
            effective_from=_US_PUBLISHED,
            effective_to=None,
            region="US",
            category="3c",
            role="agent",
            keywords=("K87", "蓝牙", "配对", "切换", "同步输入"),
            topic="k87_pairing",
        ),
        KnowledgeRule(
            rule_id="logistics_stall",
            source="logistics_policy.md",
            section="2.1",
            title="物流停滞与丢件判定",
            text=(
                "包裹轨迹停滞两天不足以确认丢件，分包配送需按各自运单号分别查询，"
                "并联系承运商核实中转进度。"
            ),
            version="v1",
            status="published",
            effective_from=_US_PUBLISHED,
            effective_to=None,
            region="US",
            category="general",
            role="agent",
            keywords=("物流", "停滞", "丢件", "运单"),
            topic="logistics_stall",
        ),
        KnowledgeRule(
            rule_id="delivery_pickup",
            source="logistics_policy.md",
            section="2.2",
            title="到站自提",
            text=(
                "快递到达配送站后需先向站点核实是否已分拣、能否自提及取件凭证，"
                "距离近不能保证按时送达。"
            ),
            version="v1",
            status="published",
            effective_from=_US_PUBLISHED,
            effective_to=None,
            region="US",
            category="general",
            role="agent",
            keywords=("自提", "配送站", "到站", "取件"),
            topic="delivery_pickup",
        ),
        KnowledgeRule(
            rule_id="compensation_boundary",
            source="cs_policy.md",
            section="8.2",
            title="赔偿与投诉处理",
            text=(
                "买家提出的额外赔偿需另行审核，客服无法直接承诺赔付金额，"
                "可引导买家在投诉入口说明损失并附凭证。"
            ),
            version="v1",
            status="published",
            effective_from=_US_PUBLISHED,
            effective_to=None,
            region="US",
            category="general",
            role="agent",
            keywords=("投诉", "赔偿", "赔付", "凭证"),
            topic="compensation_boundary",
        ),
        KnowledgeRule(
            rule_id="data_fields",
            source="data_dictionary.md",
            section="9.1",
            title="字段说明",
            text=(
                "paid_cents 表示订单实付金额（单位：分）；refund_cents 表示已退款金额（单位：分）；"
                "settlement_cents 表示结算金额。字段名检索走精确标识符匹配。"
            ),
            version="v1",
            status="published",
            effective_from=_US_PUBLISHED,
            effective_to=None,
            region="US",
            category="general",
            role="agent",
            identifiers=("paid_cents", "refund_cents", "settlement_cents"),
            keywords=("字段", "金额"),
            topic="data_fields",
        ),
        KnowledgeRule(
            rule_id="compliance_internal_sla",
            source="compliance_policy.md",
            section="6.9",
            title="合规确认责任人（内部）",
            text=(
                "合规预审需标注确认责任人与补齐时限，合规责任人应在 3 个工作日内完成确认；"
                "本指引仅合规负责人可检索。"
            ),
            version="v1",
            status="published",
            effective_from=_US_PUBLISHED,
            effective_to=None,
            region="US",
            category="general",
            role="compliance",
            keywords=("合规责任人", "合规", "工时", "时效"),
            topic="compliance_internal_sla",
        ),
        KnowledgeRule(
            rule_id="protected_golden_answers",
            source="golden_answers.md",
            section="10.1",
            title="老师答案金样（受保护）",
            text="受保护资料：18 题老师答案金样与评分说明，不进入客服检索结果。",
            version="v1",
            status="published",
            effective_from=_US_PUBLISHED,
            effective_to=None,
            region="US",
            category="general",
            role="protected",
            keywords=("老师答案", "金样", "18题"),
            topic="protected_golden_answers",
        ),
        KnowledgeRule(
            rule_id="draft_shipping_note",
            source="cs_policy.md",
            section="8.9",
            title="草稿发货承诺",
            text="待审核草稿：承诺 24 小时内发货（未发布，不可作为可用规则）。",
            version="v1",
            status="draft",
            effective_from=_US_PUBLISHED,
            effective_to=None,
            region="US",
            category="general",
            role="agent",
            keywords=("草稿样例关键词",),
            topic="draft_shipping_note",
        ),
        KnowledgeRule(
            rule_id="withdrawn_old_promo",
            source="promo_policy.md",
            section="2.9",
            title="已撤回旧促销",
            text="已撤回的旧促销规则：全店满 200 减 80（不可作为可用规则）。",
            version="v1",
            status="withdrawn",
            effective_from=_US_PUBLISHED,
            effective_to=None,
            region="US",
            category="general",
            role="agent",
            keywords=("撤回样例关键词",),
            topic="withdrawn_old_promo",
        ),
        KnowledgeRule(
            rule_id="nostatus_rule",
            source="legacy_policy.md",
            section="11.1",
            title="无状态规则",
            text="未标记发布状态的历史规则，不得作为可用规则。",
            version="v1",
            status=None,
            effective_from=_US_PUBLISHED,
            effective_to=None,
            region="US",
            category="general",
            role="agent",
            keywords=("无状态样例关键词",),
            topic="nostatus_rule",
        ),
        KnowledgeRule(
            rule_id="no_date_rule",
            source="legacy_policy.md",
            section="11.2",
            title="缺日期规则",
            text="未写明生效日期的规则，无法用严格日期表达，记为 needs_review。",
            version="v1",
            status="published",
            effective_from=None,
            effective_to=None,
            region="US",
            category="general",
            role="agent",
            keywords=("缺日期样例关键词",),
            topic="no_date_rule",
        ),
    )


def demo_orders() -> tuple[OrderFacts, ...]:
    """返回演示订单事实（买家资料为演示假数据，落库前统一脱敏）。"""
    return (
        OrderFacts(
            order_no="ORD-2026-0001",
            sku="DEMO-T20-HEADPHONE",
            title="T20 蓝牙耳机",
            quantity=1,
            paid_at=date(2026, 5, 1),
            ship_within_hours=48,
            shipment_status="delivered",
            delivered_at=date(2026, 5, 4),
            refund_status="processing",
            refund_receipt=None,
            compensation_approved=False,
            region="US",
            category="3c",
            customer=CustomerProfile(
                name="王小明",
                phone="13812345678",
                email="buyer@example.com",
                address="广东省深圳市南山区科技园某路 1 号 101 室",
            ),
        ),
        OrderFacts(
            order_no="ORD-2026-0002",
            sku="DEMO-K87-KEYBOARD",
            title="K87 机械键盘",
            quantity=1,
            paid_at=date(2026, 5, 10),
            ship_within_hours=48,
            shipment_status="shipped",
            delivered_at=None,
            refund_status="",
            refund_receipt=None,
            compensation_approved=False,
            region="US",
            category="3c",
            customer=CustomerProfile(
                name="李华",
                phone="13987654321",
                email="buyer2@example.com",
                address="北京市朝阳区某街道 2 号",
            ),
        ),
        OrderFacts(
            order_no="ORD-2026-0003",
            sku="DEMO-APPAREL-M",
            title="纯棉圆领 T 恤 M 码",
            quantity=2,
            paid_at=date(2026, 4, 15),
            ship_within_hours=48,
            shipment_status="delivered",
            delivered_at=date(2026, 4, 20),
            refund_status="refunded",
            refund_receipt="RF-2026-0003",
            compensation_approved=False,
            region="US",
            category="apparel",
            customer=CustomerProfile(
                name="张三",
                phone="13700001111",
                email="buyer3@example.com",
                address="上海市浦东新区某路 3 号",
            ),
        ),
    )


def demo_rma_records() -> tuple[RmaRecord, ...]:
    """返回演示 RMA 记录（关联订单与退货单，退款与库存回补分离记录）。"""
    return (
        RmaRecord(
            rma_id="RMA-2026-0001",
            order_no="ORD-2026-0001",
            return_no="RET-2026-0001",
            stage="received",
            history=("requested", "authorized", "received"),
            refund_action="refund_pending",
            restock_action="restock_pending",
            inspection_record="",
        ),
        RmaRecord(
            rma_id="RMA-2026-0002",
            order_no="ORD-2026-0003",
            return_no="RET-2026-0003",
            stage="inspected",
            history=("requested", "authorized", "received", "inspected"),
            refund_action="refund_completed:RF-2026-0003",
            restock_action="restock_pending",
            inspection_record="INSP-2026-0003",
        ),
    )


def demo_return_samples() -> tuple[ReturnRateSample, ...]:
    """返回 ACC-037 退货率三样本：甲 10/200、乙 10/20、丙 10/未知（分母缺失）。"""
    return (
        ReturnRateSample(
            sku="DEMO-RET-A",
            style="基础圆领 T 恤",
            size="M",
            batch="B2026-01",
            site="US",
            returned_qty=10,
            fulfilled_qty=200,
        ),
        ReturnRateSample(
            sku="DEMO-RET-B",
            style="修身衬衫",
            size="S",
            batch="B2026-02",
            site="US",
            returned_qty=10,
            fulfilled_qty=20,
        ),
        ReturnRateSample(
            sku="DEMO-RET-C",
            style="连衣裙",
            size="L",
            batch="B2026-03",
            site="US",
            returned_qty=10,
            fulfilled_qty=None,
        ),
    )


def demo_after_sales_facts() -> AfterSalesFacts:
    """返回售后四数字的演示来源事实。"""
    return AfterSalesFacts(
        return_requests=AfterSalesSourceFact(12, "客服工单系统"),
        received_returns=AfterSalesSourceFact(9, "仓库收货记录"),
        refund_amount=AfterSalesSourceFact(189000, "资金退款流水"),
        closed_tickets=AfterSalesSourceFact(7, "客服工单状态"),
    )


def demo_model_test_cases() -> tuple[ModelTestCase, ...]:
    """读取本地 18 题模型测试台题库（model_test_18.json）。

    Returns:
        18 个 ModelTestCase（顺序与 JSON 一致）。

    Raises:
        ValueError: 题库文件内容不是列表。
    """
    path = Path(__file__).with_name("model_test_18.json")
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(data, list):
        raise ValueError("model_test_18.json must contain a list")
    cases: list[ModelTestCase] = []
    for item in data:
        cases.append(
            ModelTestCase(
                case_id=str(item.get("test_id", "")),
                category=str(item.get("category", "")),
                subcategory=str(item.get("subcategory", "")),
                context=str(item.get("context", "")),
                user_question=str(item.get("user_question", "")),
                reference_answer=str(item.get("reference_answer", "")),
                evaluation_points=tuple(str(point) for point in item.get("evaluation_points", [])),
            )
        )
    return tuple(cases)
