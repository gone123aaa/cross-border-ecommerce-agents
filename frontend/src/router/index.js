/**
 * 路由与全局守卫：hash 模式、登录态校验、角色权限校验、页面标题与进度条。
 */
import { createRouter, createWebHashHistory } from 'vue-router'
import NProgress from 'nprogress'
import 'nprogress/nprogress.css'
import { ElMessage } from 'element-plus'
import { useUserStore } from '@/stores/user'
import { getToken } from '@/utils/auth'
import { BUSINESS_ROLES, PERMISSIONS, PROFIT_ROLES, canAccessRoute } from '@/utils/permission'

NProgress.configure({ showSpinner: false })

const APP_TITLE = '寰策 CrossMind'

const routes = [
  {
    path: '/portal',
    name: 'Portal',
    component: () => import('@/views/portal/index.vue'),
    meta: { title: '平台介绍' }
  },
  {
    path: '/login',
    name: 'Login',
    component: () => import('@/views/login/index.vue'),
    meta: { title: '登录' }
  },
  {
    path: '/',
    component: () => import('@/layouts/MainLayout.vue'),
    redirect: '/home',
    meta: { requiresAuth: true },
    children: [
      {
        path: '/home',
        name: 'Home',
        component: () => import('@/views/home/index.vue'),
        meta: { title: '首页', requiresAuth: true }
      },
      {
        path: '/product-research',
        name: 'ProductResearch',
        component: () => import('@/views/product-research/index.vue'),
        meta: {
          title: '选品调研发起',
          requiresAuth: true,
          permission: PERMISSIONS.READ,
          roles: BUSINESS_ROLES
        }
      },
      {
        path: '/product-research/history',
        name: 'ProductResearchHistory',
        component: () => import('@/views/product-research/History.vue'),
        meta: {
          title: '选品调研历史',
          requiresAuth: true,
          permission: PERMISSIONS.READ,
          roles: BUSINESS_ROLES
        }
      },
      {
        path: '/product-research/runs/:runId',
        name: 'ProductResearchRunDetail',
        component: () => import('@/views/product-research/RunDetail.vue'),
        meta: {
          title: '选品调研结果',
          requiresAuth: true,
          permission: PERMISSIONS.READ,
          roles: BUSINESS_ROLES,
          hidden: true
        }
      },
      {
        path: '/console',
        name: 'PlatformConsole',
        component: () => import('@/views/console/index.vue'),
        meta: {
          title: '平台控制台',
          requiresAuth: true,
          roles: ['planner']
        }
      },
      {
        path: '/control-panel',
        redirect: '/console'
      },
      {
        path: '/dashboard',
        name: 'Dashboard',
        component: () => import('@/views/dashboard/index.vue'),
        meta: {
          title: '供应链计划看板',
          requiresAuth: true,
          permission: PERMISSIONS.READ,
          roles: BUSINESS_ROLES
        }
      },
      {
        path: '/decision',
        name: 'Decision',
        component: () => import('@/views/decision/index.vue'),
        meta: {
          title: '补货决策',
          requiresAuth: true,
          permission: PERMISSIONS.READ,
          roles: BUSINESS_ROLES
        }
      },
      {
        path: '/drafts',
        name: 'Drafts',
        component: () => import('@/views/drafts/index.vue'),
        meta: {
          title: '采购计划',
          requiresAuth: true,
          permission: PERMISSIONS.READ,
          roles: BUSINESS_ROLES
        }
      },
      {
        path: '/purchase-execution',
        name: 'PurchaseExecution',
        component: () => import('@/views/purchase-execution/index.vue'),
        meta: {
          title: '采购执行',
          requiresAuth: true,
          permission: PERMISSIONS.READ,
          roles: BUSINESS_ROLES
        }
      },
      {
        path: '/supply-chain-loop',
        name: 'SupplyChainLoop',
        component: () => import('@/views/supply-chain-loop/index.vue'),
        meta: {
          title: '供应链闭环',
          requiresAuth: true,
          permission: PERMISSIONS.READ,
          roles: BUSINESS_ROLES
        }
      },
      {
        path: '/approvals',
        redirect: (to) => ({
          path: '/purchase-execution',
          query: { ...to.query, tab: 'approvals' }
        })
      },
      {
        path: '/orders',
        redirect: (to) => ({
          path: '/purchase-execution',
          query: { ...to.query, tab: 'orders' }
        })
      },
      {
        path: '/runs',
        redirect: (to) => ({
          path: '/supply-chain-loop',
          query: { ...to.query }
        })
      },
      {
        path: '/profit-recon',
        name: 'ProfitRecon',
        component: () => import('@/views/profit-recon/index.vue'),
        meta: { title: '利润与对账分析', requiresAuth: true, permission: PERMISSIONS.READ, roles: PROFIT_ROLES }
      },
      {
        path: '/profit-recon/analyses/:analysisId',
        name: 'ProfitReconDetail',
        component: () => import('@/views/profit-recon/index.vue'),
        meta: {
          title: '分析详情',
          requiresAuth: true,
          permission: PERMISSIONS.READ,
          roles: PROFIT_ROLES,
          hidden: true
        }
      },
      {
        path: '/ads-operations',
        name: 'AdsOperations',
        component: () => import('@/views/ads-operations/index.vue'),
        meta: {
          title: '广告与经营',
          requiresAuth: true,
          permission: PERMISSIONS.READ,
          roles: BUSINESS_ROLES
        }
      },
      {
        path: '/cs-operations',
        name: 'CsOperations',
        component: () => import('@/views/cs-operations/index.vue'),
        meta: {
          title: '客服退货与合规',
          requiresAuth: true,
          permission: PERMISSIONS.READ,
          roles: BUSINESS_ROLES
        }
      },
    ]
  },
  { path: '/:pathMatch(.*)*', redirect: '/home' }
]

const router = createRouter({
  history: createWebHashHistory(),
  routes
})

router.beforeEach(async (to) => {
  NProgress.start()
  document.title = to.meta?.title ? `${to.meta.title} · ${APP_TITLE}` : APP_TITLE

  const store = useUserStore()
  const hasToken = Boolean(getToken())

  if (to.meta?.requiresAuth) {
    // 未携带令牌：跳登录页并记录原地址，登录后返回
    if (!hasToken) {
      return { name: 'Login', query: { redirect: to.fullPath } }
    }
    // 页面刷新后内存用户信息丢失：用令牌恢复当前用户
    if (!store.user) {
      try {
        await store.fetchMe()
      } catch {
        store.reset()
        return { name: 'Login', query: { redirect: to.fullPath } }
      }
    }
    // 角色/权限不满足：提示并回首页（首页所有角色可访问）
    if (!canAccessRoute(store.role, to.meta)) {
      ElMessage.warning('当前角色无权访问该页面')
      return { path: '/home' }
    }
    return true
  }

  // 已登录用户访问登录页：直接回首页
  if (to.name === 'Login' && hasToken) {
    if (!store.user) {
      try {
        await store.fetchMe()
      } catch {
        store.reset()
      }
    }
    if (getToken() && store.user) {
      return { path: '/home' }
    }
  }
  return true
})

// 导航完成后结束进度条
router.afterEach(() => {
  NProgress.done()
})

// 导航出错（如懒加载失败）时也关闭进度条
router.onError(() => {
  NProgress.done()
})

export default router
