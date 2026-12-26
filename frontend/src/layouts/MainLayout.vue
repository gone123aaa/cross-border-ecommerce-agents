<template>
  <div class="app-layout">
    <aside class="app-sidebar">
      <div class="sidebar-brand">
        <img class="brand-mark" src="/favicon.svg?v=2" alt="" aria-hidden="true" />
        <span class="brand-text">寰策</span>
      </div>
      <el-menu
        :default-active="activeMenu"
        router
        class="sidebar-menu"
        background-color="#1f2430"
        text-color="#c7ccd6"
        active-text-color="#ffffff"
      >
        <el-sub-menu
          v-for="module in menuModules"
          :key="module.key"
          :index="module.key"
          :disabled="module.disabled"
        >
          <template #title>
            <span class="menu-module-title">{{ module.title }}</span>
            <span v-if="module.planning" class="planning-tag">规划中</span>
          </template>
          <el-menu-item v-for="item in module.items" :key="item.key" :index="item.index">
            <span>{{ item.title }}</span>
          </el-menu-item>
        </el-sub-menu>
      </el-menu>
      <div class="sidebar-foot">跨境智能体平台</div>
    </aside>

    <div class="app-main">
      <header class="app-topbar">
        <div class="topbar-title">
          <span class="topbar-eyebrow">寰策 CrossMind · 跨境智能体平台</span>
        </div>
        <div class="topbar-account">
          <el-dropdown
            v-if="store.canSwitchIdentity"
            trigger="click"
            :disabled="switching"
            @command="handleSwitchIdentity"
          >
            <el-button link type="primary" :loading="switching">切换身份</el-button>
            <template #dropdown>
              <el-dropdown-menu>
                <el-dropdown-item
                  v-for="role in switchRoles"
                  :key="role"
                  :command="role"
                  :disabled="role === store.role"
                >
                  {{ ROLE_LABELS[role] }}{{ role === store.role ? '（当前）' : '' }}
                </el-dropdown-item>
              </el-dropdown-menu>
            </template>
          </el-dropdown>
          <span class="user-chip">
            <span class="role-tag">{{ store.roleLabel || '未知角色' }}</span>
            {{ store.displayName || store.username || '未登录' }}
          </span>
          <el-button link type="primary" @click="handleLogout">退出登录</el-button>
        </div>
      </header>

      <main class="app-content">
        <router-view />
      </main>
    </div>
  </div>
</template>

<script setup>
import { computed, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { useUserStore } from '@/stores/user'
import { ROLES, ROLE_LABELS } from '@/utils/permission'
import { NAV_MODULES, buildMenuModules, resolveActiveMenu } from '@/utils/navigation'

const route = useRoute()
const router = useRouter()
const store = useUserStore()

// 管理员可切换的演示身份（与后端 switch-identity 支持的角色一致）
const switchRoles = ROLES
// 切换身份请求进行中，避免重复点击
const switching = ref(false)

// 路由名 → 路由记录映射：菜单权限以路由 meta 为唯一来源
const routeRecords = new Map(router.getRoutes().map((record) => [record.name, record]))

/**
 * 按路由名解析路由记录，供菜单构建读取 meta 权限。
 * @param {string} name 路由名。
 * @returns {object|null} 路由记录；不存在返回 null。
 */
function resolveRouteRecord(name) {
  return routeRecords.get(name) || null
}

// 六模块侧边栏菜单：按当前角色权限过滤，未实现模块保留为禁用「规划中」
const menuModules = computed(() =>
  buildMenuModules(NAV_MODULES, store.role, resolveRouteRecord)
)
// 当前高亮菜单项：结果详情路由高亮「调研发起」，带查询约束的入口按查询匹配
const activeMenu = computed(() => resolveActiveMenu(menuModules.value, route))

/**
 * 管理员切换演示身份：成功后更新令牌与用户信息，菜单、角色标签与按钮权限随 store 响应式更新；
 * 当前页面若新身份无权限则回到首页。
 * @param {string} role 目标角色（planner / buyer / viewer）
 * @returns {Promise<void>} 无返回值
 */
async function handleSwitchIdentity(role) {
  if (!role || role === store.role || switching.value) return
  switching.value = true
  try {
    await store.switchIdentity(role)
    ElMessage.success(`已切换为${ROLE_LABELS[role] || role}`)
    router.replace({ name: 'Home' })
  } catch (err) {
    ElMessage.error(err?.message || '切换身份失败')
  } finally {
    switching.value = false
  }
}

/**
 * 退出登录：确认后调用登出接口，清理本地登录态并回到登录页。
 * @returns {Promise<void>} 无返回值
 */
async function handleLogout() {
  try {
    await ElMessageBox.confirm('确认退出登录？', '提示', { type: 'warning' })
  } catch {
    return
  }
  await store.logout()
  ElMessage.success('已退出登录')
  router.replace({ name: 'Login' })
}
</script>

<style scoped>
.app-layout {
  display: grid;
  grid-template-columns: 216px minmax(0, 1fr);
  min-height: 100vh;
}
.app-sidebar {
  display: flex;
  flex-direction: column;
  background: #1f2430;
  color: #fff;
}
.sidebar-brand {
  display: flex;
  align-items: center;
  gap: 10px;
  height: 61px;
  padding: 0 18px;
  font-size: 15px;
  font-weight: 600;
  border-bottom: 1px solid #ffffff14;
  white-space: nowrap;
}
.brand-mark {
  display: block;
  width: 30px;
  height: 30px;
  flex: none;
  border-radius: 7px;
  box-shadow: 0 4px 12px rgb(0 0 0 / 28%);
}
.brand-text {
  overflow: hidden;
  text-overflow: ellipsis;
}
.sidebar-menu {
  flex: 1;
  border: none;
}
.sidebar-menu :deep(.el-sub-menu__title) {
  font-size: 13px;
  font-weight: 600;
}
.sidebar-menu :deep(.el-sub-menu.is-disabled .el-sub-menu__title) {
  color: #7c879b;
  cursor: not-allowed;
}
.planning-tag {
  margin-left: 6px;
  padding: 0 6px;
  border-radius: 8px;
  background: #ffffff14;
  color: #8b95a8;
  font-size: 11px;
  line-height: 18px;
}
.sidebar-menu :deep(.el-menu-item.is-active) {
  background: #324467;
  box-shadow: inset 3px 0 #87baff;
}
.sidebar-foot {
  padding: 16px 18px;
  color: #a8b2c6;
  font-size: 12px;
  border-top: 1px solid #ffffff14;
}
.app-main {
  display: flex;
  flex-direction: column;
  min-width: 0;
  background: #f4f5f7;
}
.app-topbar {
  display: grid;
  grid-template-columns: 1fr auto 1fr;
  align-items: center;
  min-height: 68px;
  padding: 10px 28px;
  background: #fff;
  border-bottom: 1px solid #e6e8eb;
  gap: 12px;
}
.topbar-title {
  grid-column: 2;
  justify-self: center;
  display: flex;
  align-items: center;
  min-width: 0;
}
.topbar-eyebrow {
  color: #1f2430;
  font-size: 16px;
  font-weight: 700;
  letter-spacing: 0.04em;
  white-space: nowrap;
}
.topbar-account {
  grid-column: 3;
  justify-self: end;
  display: flex;
  align-items: center;
  gap: 12px;
  min-width: 0;
}
.user-chip {
  color: #3c414b;
  font-size: 13px;
  overflow-wrap: anywhere;
}
.role-tag {
  display: inline-block;
  margin-right: 8px;
  padding: 2px 8px;
  border-radius: 10px;
  background: #eef3ff;
  color: #2f6feb;
  font-size: 11px;
}
.app-content {
  flex: 1;
  min-width: 0;
  padding: 24px 28px 40px;
  overflow: auto;
}
@media (max-width: 760px) {
  .app-layout {
    grid-template-columns: minmax(0, 1fr);
    grid-template-rows: auto 1fr;
  }
  .app-sidebar {
    min-width: 0;
    padding-top: env(safe-area-inset-top);
  }
  .sidebar-brand,
  .sidebar-foot {
    display: none;
  }
  .sidebar-menu {
    display: flex;
    overflow-x: auto;
    padding-inline: env(safe-area-inset-left) env(safe-area-inset-right);
  }
  .sidebar-menu :deep(.el-sub-menu) {
    flex: none;
  }
  .sidebar-menu :deep(.el-menu-item),
  .sidebar-menu :deep(.el-sub-menu__title) {
    height: 48px;
    padding: 0 14px;
  }
  .sidebar-menu :deep(.el-menu-item.is-active) {
    box-shadow: inset 0 -3px #87baff;
  }
  .app-topbar,
  .app-content {
    padding-inline: max(16px, env(safe-area-inset-left)) max(16px, env(safe-area-inset-right));
  }
  .app-topbar {
    flex-wrap: wrap;
  }
  .app-content {
    padding-block: 16px calc(24px + env(safe-area-inset-bottom));
  }
}
</style>
