<template>
  <div class="login-page">
    <div class="login-shell">
      <!-- 左侧品牌与视觉背景：静音循环视频 + 封面图，叠加渐变遮罩保证文字可读 -->
      <section class="login-brand-panel">
        <video
          class="brand-media"
          :poster="LOGIN_POSTER_URL"
          autoplay
          muted
          loop
          playsinline
          preload="metadata"
          aria-hidden="true"
        >
          <source :src="LOGIN_VIDEO_URL" type="video/mp4" />
        </video>
        <div class="brand-overlay" aria-hidden="true"></div>

        <div class="brand-content">
          <div class="brand-head">
            <span class="brand-mark" aria-hidden="true">跨</span>
            <div>
              <h1>跨境电商 Agent 平台</h1>
              <p>Cross-border E-commerce Agent Platform</p>
            </div>
          </div>

          <div class="brand-copy">
            <h2>让补货决策有据可依，让采购执行全程可追溯</h2>
            <ul class="brand-points">
              <li>补货决策 · 目标库存 / 净缺口 / 建议补货量</li>
              <li>风险分级 · 按货值自动路由审批</li>
              <li>采购执行 · 幂等下单与动作审计</li>
            </ul>
            <router-link to="/portal" class="brand-portal-link">
              了解平台 →
            </router-link>
          </div>
        </div>
      </section>

      <!-- 右侧登录表单 -->
      <section class="login-form-panel">
        <div class="form-inner">
          <h2 class="form-title">登录</h2>
          <p class="form-subtitle">使用管理员分配的账号登录工作台</p>

          <el-form
            ref="formRef"
            :model="form"
            :rules="rules"
            label-position="top"
            @submit.prevent="handleSubmit"
          >
            <el-form-item label="用户名" prop="username">
              <el-input
                v-model="form.username"
                placeholder="请输入用户名"
                autocomplete="username"
                size="large"
                clearable
              />
            </el-form-item>
            <el-form-item label="密码" prop="password">
              <el-input
                v-model="form.password"
                type="password"
                placeholder="请输入密码"
                autocomplete="current-password"
                show-password
                size="large"
                @keyup.enter="handleSubmit"
              />
            </el-form-item>
            <el-alert
              v-if="errorMessage"
              :title="errorMessage"
              type="error"
              show-icon
              :closable="false"
              class="login-error"
            />
            <el-button
              type="primary"
              size="large"
              class="login-submit"
              :loading="loading"
              native-type="submit"
            >
              登录
            </el-button>
          </el-form>

          <p class="login-hint">账号由管理员统一分配，如忘记密码请联系管理员。</p>
        </div>
      </section>
    </div>
  </div>
</template>

<script setup>
import { reactive, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { useUserStore } from '@/stores/user'

const route = useRoute()
const router = useRouter()
const store = useUserStore()

// 登录页左侧背景素材：默认用世界地图航线视频，封面图为同风格静态兜底；其余备选视频见 public/media/login。
const LOGIN_VIDEO_URL = '/media/login/video-2-world-map-routes.mp4'
const LOGIN_POSTER_URL = '/media/login/login-poster.jpg'

const formRef = ref(null)
const loading = ref(false)
const errorMessage = ref('')
const form = reactive({ username: '', password: '' })

const rules = {
  username: [{ required: true, message: '请输入用户名', trigger: 'blur' }],
  password: [{ required: true, message: '请输入密码', trigger: 'blur' }]
}

/**
 * 解析登录后的跳转地址：仅允许站内路径，非法或登录页地址回首页。
 * @param {unknown} raw 路由 query.redirect 原始值
 * @returns {string} 安全的站内路径
 */
function resolveRedirect(raw) {
  const target = Array.isArray(raw) ? raw[0] : raw
  if (
    typeof target === 'string' &&
    target.startsWith('/') &&
    !target.startsWith('//') &&
    !target.startsWith('/login')
  ) {
    return target
  }
  return '/home'
}

/**
 * 提交登录：校验表单 → 调用登录接口 → 跳转 redirect 或首页；失败时内联展示错误。
 * @returns {Promise<void>} 无返回值
 */
async function handleSubmit() {
  if (!formRef.value || loading.value) return
  let valid = false
  try {
    valid = await formRef.value.validate()
  } catch {
    valid = false
  }
  if (!valid) return

  loading.value = true
  errorMessage.value = ''
  try {
    await store.login({ username: form.username.trim(), password: form.password })
    ElMessage.success('登录成功')
    router.replace(resolveRedirect(route.query.redirect))
  } catch (err) {
    errorMessage.value = err?.message || '登录失败，请稍后重试'
  } finally {
    loading.value = false
  }
}
</script>

<style scoped>
.login-page {
  display: grid;
  place-items: center;
  min-height: 100vh;
  min-height: 100dvh;
  padding: max(20px, env(safe-area-inset-top)) max(16px, env(safe-area-inset-right))
    max(20px, env(safe-area-inset-bottom)) max(16px, env(safe-area-inset-left));
  background: #eef2f8;
}
.login-shell {
  display: grid;
  grid-template-columns: minmax(0, 1.1fr) minmax(360px, 0.9fr);
  width: 100%;
  max-width: 980px;
  min-height: 560px;
  background: #fff;
  border: 1px solid #e6e8eb;
  border-radius: 18px;
  overflow: hidden;
  box-shadow: 0 18px 48px rgb(31 60 136 / 14%);
}
.login-brand-panel {
  position: relative;
  display: flex;
  flex-direction: column;
  gap: 28px;
  padding: 36px 38px;
  overflow: hidden;
  color: #fff;
  background: #1a2440 url('/media/login/login-poster.jpg') center / cover no-repeat;
}
/* 背景视频铺满左侧面板，容器内文字位于上层遮罩之上 */
.brand-media {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  object-fit: cover;
}
.brand-overlay {
  position: absolute;
  inset: 0;
  background: linear-gradient(
    155deg,
    rgb(12 22 48 / 86%) 0%,
    rgb(22 48 104 / 70%) 52%,
    rgb(31 60 136 / 60%) 100%
  );
}
.brand-content {
  position: relative;
  z-index: 1;
  display: flex;
  flex: 1;
  flex-direction: column;
  gap: 28px;
}
.brand-head {
  display: flex;
  align-items: center;
  gap: 12px;
}
.brand-mark {
  display: grid;
  place-items: center;
  width: 42px;
  height: 42px;
  flex: none;
  border-radius: 12px;
  background: #ffffff1f;
  border: 1px solid #ffffff38;
  font-size: 20px;
  font-weight: 600;
}
.brand-head h1 {
  margin: 0;
  font-size: 17px;
  line-height: 1.3;
  overflow-wrap: anywhere;
}
.brand-head p {
  margin: 3px 0 0;
  color: #cfe0ff;
  font-size: 11px;
  letter-spacing: 0.08em;
}
.brand-copy h2 {
  margin: 0;
  font-size: 24px;
  line-height: 1.45;
  font-weight: 600;
}
.brand-points {
  margin: 18px 0 0;
  padding: 0;
  list-style: none;
  display: flex;
  flex-direction: column;
  gap: 10px;
  color: #dbe8ff;
  font-size: 13px;
  line-height: 1.6;
}
.brand-points li {
  position: relative;
  padding-left: 16px;
}
.brand-points li::before {
  content: '';
  position: absolute;
  left: 0;
  top: 0.62em;
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: #87baff;
}
.brand-portal-link {
  display: inline-flex;
  align-items: center;
  margin-top: 24px;
  padding: 9px 18px;
  border: 1px solid rgb(255 255 255 / 45%);
  border-radius: 999px;
  background: rgb(255 255 255 / 10%);
  color: #ffffff;
  font-size: 13px;
  text-decoration: none;
  transition: background-color 0.2s ease;
}
.brand-portal-link:hover {
  background: rgb(255 255 255 / 22%);
}
.login-form-panel {
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 36px 32px;
}
.form-inner {
  width: 100%;
  max-width: 340px;
}
.form-title {
  margin: 0;
  font-size: 22px;
  color: #1f2430;
}
.form-subtitle {
  margin: 8px 0 24px;
  color: #697483;
  font-size: 13px;
}
.login-error {
  margin-bottom: 14px;
}
.login-submit {
  width: 100%;
  margin-top: 6px;
}
.login-hint {
  margin: 18px 0 0;
  color: #697483;
  font-size: 12px;
  text-align: center;
  line-height: 1.6;
}
@media (max-width: 820px) {
  .login-shell {
    grid-template-columns: minmax(0, 1fr);
    min-height: 0;
  }
  .login-brand-panel {
    gap: 16px;
    padding: 22px 22px 20px;
  }
  .brand-copy {
    display: none;
  }
  .login-form-panel {
    padding: 26px 22px 30px;
  }
}
@media (max-height: 520px) and (min-width: 821px) {
  .login-brand-panel {
    padding-block: 22px;
    gap: 16px;
  }
}
/* 用户偏好减少动效时隐藏视频，仅保留同风格封面图 */
@media (prefers-reduced-motion: reduce) {
  .brand-media {
    display: none;
  }
}
</style>
