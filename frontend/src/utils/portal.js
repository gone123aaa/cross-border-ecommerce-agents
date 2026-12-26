/**
 * 平台宣传页展示数据（纯数据配置，不依赖 Vue/Element Plus，便于用 Node 测试直接验证）。
 * 模块顺序与 sidebar 导航 NAV_MODULES 保持一致；九步流程与 RESEARCH_STEP_ORDER 保持一致。
 */

/** 模块状态中文名。 */
export const PORTAL_MODULE_STATUS_LABELS = Object.freeze({
  online: '已上线',
  planning: '规划中'
})

/** 六大业务模块介绍（key/title 与 NAV_MODULES 对齐；规划中模块不配置跳转目标）。 */
export const PORTAL_MODULES = Object.freeze(
  [
    {
      key: 'general',
      title: '平台通用',
      icon: 'Monitor',
      status: 'online',
      description: '统一登录、角色工作台与平台级导航，为各业务模块提供一致的入口与权限基础。',
      target: '/home'
    },
    {
      key: 'product-research',
      title: '选品调研',
      icon: 'TrendCharts',
      status: 'online',
      description:
        '九步 Pipeline 覆盖市场概览、趋势、类目、竞品、评论、关键词、利润、供应商与综合评分，支持单工具分析与通用问答。',
      target: '/product-research'
    },
    {
      key: 'supply-chain',
      title: '供应链计划',
      icon: 'Van',
      status: 'online',
      description:
        '补货决策、补货草稿、审批中心、采购订单与动作账本，贯穿从库存判断到采购执行的闭环。',
      target: '/dashboard'
    },
    {
      key: 'profit',
      title: '利润与对账',
      icon: 'Money',
      status: 'planning',
      description: '利润拆分、汇率与平台费用对账（规划中）。',
      target: ''
    },
    {
      key: 'advertising',
      title: '广告与经营',
      icon: 'Promotion',
      status: 'planning',
      description: '广告归因、投放分析与实验设计（规划中）。',
      target: ''
    },
    {
      key: 'service',
      title: '客服退货与合规知识',
      icon: 'ChatDotRound',
      status: 'planning',
      description: '退货原因分析、客服草稿与合规知识检索（规划中）。',
      target: ''
    }
  ].map((item) =>
    Object.freeze({
      ...item,
      statusLabel: PORTAL_MODULE_STATUS_LABELS[item.status]
    })
  )
)

/** Hero 多视频轮播配置（Mixkit 免费商用实拍素材，封面为对应视频首帧缩略图）。 */
export const PORTAL_HERO_SLIDES = Object.freeze(
  [
    {
      key: 'port-dusk',
      name: '釜山港 · 黄昏集装箱码头',
      video: '/media/portal/hero-port-dusk.mp4',
      poster: '/media/portal/hero-port-dusk.jpg'
    },
    {
      key: 'ship-aerial',
      name: '远洋货轮 · 海上航线',
      video: '/media/portal/hero-ship-aerial.mp4',
      poster: '/media/portal/hero-ship-aerial.jpg'
    },
    {
      key: 'port-night',
      name: '香港港口 · 夜间装卸',
      video: '/media/portal/hero-port-night.mp4',
      poster: '/media/portal/hero-port-night.jpg'
    }
  ].map((item) => Object.freeze(item))
)

/** 跨境电商视觉画廊（图片来自已有授权视频抽帧与现有封面图）。 */
export const PORTAL_GALLERY = Object.freeze(
  [
    {
      key: 'port-hub',
      title: '全球港口枢纽',
      caption: '集装箱航线连接跨境供应链的起点与终点',
      image: '/media/portal/port-containers-1.jpg'
    },
    {
      key: 'trade-routes',
      title: '全球贸易航线',
      caption: '跨站点市场洞察，覆盖 Amazon 五大站点',
      image: '/media/portal/world-map-routes.jpg'
    },
    {
      key: 'logistics-hub',
      title: '未来物流枢纽',
      caption: '从补货决策到采购执行的履约闭环',
      image: '/media/home/home-poster-future-logistics-hub.jpg'
    },
    {
      key: 'holo-globe',
      title: '全息数字地球',
      caption: '数据驱动的全球经营与库存协同',
      image: '/media/portal/holo-globe.jpg'
    },
    {
      key: 'digital-map',
      title: '数字世界地图',
      caption: '多站点趋势与选品机会识别',
      image: '/media/portal/world-map-digital.jpg'
    },
    {
      key: 'globe-network',
      title: '全球网络连接',
      caption: '实时协同、角色权限与审计留痕',
      image: '/media/portal/globe-network.jpg'
    }
  ].map((item) => Object.freeze(item))
)

/** 支持的 Amazon 站点标签。 */
export const PORTAL_MARKETPLACE_TAGS = Object.freeze([
  'Amazon US',
  'Amazon UK',
  'Amazon DE',
  'Amazon JP',
  'Amazon CA',
  'Google Trends',
  '1688 / Alibaba'
])

/** 九步选品调研流程（step/label 与产品调研步骤一致）。 */
export const PORTAL_FLOW_STEPS = Object.freeze(
  [
    {
      step: 'market_overview',
      label: '市场概览',
      description: '统计价格、评分、评论与品牌集中度，判断市场体量。'
    },
    {
      step: 'trend',
      label: '趋势分析',
      description: '按月聚合趋势与同比，识别上行、平稳或下行。'
    },
    {
      step: 'category',
      label: '类目穿透',
      description: '解析类目树、层级、BSR 基准线与规模估计。'
    },
    {
      step: 'competitor',
      label: '竞品分析',
      description: '汇总代表竞品的价格、销量估算与 Listing 质量。'
    },
    {
      step: 'review',
      label: '评论分析',
      description: '统计评分分布、情感占比，提炼好评痛点与改进建议。'
    },
    {
      step: 'keyword',
      label: '关键词研究',
      description: '整理核心词、长尾词与低竞争词，估算搜索量与 CPC。'
    },
    {
      step: 'profit',
      label: '利润测算',
      description: '确定性计算佣金、FBA、费用、净利润与目标利润率。'
    },
    {
      step: 'supplier',
      label: '供应商寻源',
      description: '按价格区间与 MOQ 筛选供应商报价并给出线索提示。'
    },
    {
      step: 'score',
      label: '综合评分',
      description: '五维加权评分、A–D 等级与进入/谨慎/放弃建议。'
    }
  ].map((item) => Object.freeze(item))
)

/** 平台亮点（数据可追溯、决策有依据、执行可审计）。 */
export const PORTAL_HIGHLIGHTS = Object.freeze(
  [
    {
      key: 'traceable',
      title: '数据可追溯',
      description:
        '每个步骤输出都带来源、获取时间与置信度；兜底或缺失数据显式标注，不在报告中掩盖降级。'
    },
    {
      key: 'explainable',
      title: '决策有依据',
      description:
        '利润测算与综合评分由确定性规则计算，评分拆解、缺失维度与建议可复核、可解释。'
    },
    {
      key: 'auditable',
      title: '执行可审计',
      description:
        '补货决策、审批流、采购订单与动作账本全程留痕，按角色权限控制操作并支持运行历史回看。'
    }
  ].map((item) => Object.freeze(item))
)
