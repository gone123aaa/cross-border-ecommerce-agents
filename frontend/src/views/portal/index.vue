<template>
  <div ref="portalRoot" class="portal">
    <!-- 顶部透明导航：滚动后变为毛玻璃效果（参考 mbz-main portal 页面） -->
    <header
      class="site-header"
      :class="{ 'is-transparent': !scrolled, 'is-frosted': scrolled }"
    >
      <div class="nav-wrap">
        <router-link class="brand" to="/portal" aria-label="跨境电商 Agent 平台首页">
          <span class="brand-mark" aria-hidden="true">跨</span>
          <span class="brand-text">跨境电商 Agent 平台</span>
        </router-link>
        <nav class="main-nav" aria-label="主导航">
          <button type="button" class="nav-link" @click="scrollTo('capabilities')">
            平台能力
          </button>
          <button type="button" class="nav-link" @click="scrollTo('gallery')">
            全球视野
          </button>
          <button type="button" class="nav-link" @click="scrollTo('flow')">
            九步流程
          </button>
          <button type="button" class="nav-link" @click="scrollTo('highlights')">
            平台亮点
          </button>
          <button type="button" class="nav-link" @click="scrollTo('about')">
            关于平台
          </button>
        </nav>
        <div class="nav-account">
          <router-link class="nav-cta" :to="loggedIn ? '/home' : '/login'">
            {{ loggedIn ? '进入工作台' : '登录' }}
          </router-link>
        </div>
      </div>
    </header>

    <main>
      <!-- Hero：多视频轮播铺底 + 深蓝遮罩 + 跨境电商主视觉与能力概览 -->
      <section ref="heroRef" class="hero" aria-labelledby="hero-title">
        <div class="hero-slides" aria-hidden="true">
          <img class="hero-poster" :src="heroSlides[activeSlide].poster" alt="" />
          <video
            v-for="(slide, index) in heroSlides"
            :key="slide.key"
            :ref="(el) => setHeroVideoRef(el, index)"
            class="hero-video"
            :class="{ 'is-active': activeSlide === index }"
            :poster="slide.poster"
            muted
            playsinline
            preload="metadata"
            @ended="onHeroEnded(index)"
          >
            <source :src="slide.video" type="video/mp4" />
          </video>
        </div>
        <div class="hero-shade" aria-hidden="true"></div>
        <div class="hero-bottom">
          <div class="hero-controls" role="group" aria-label="视频轮播">
            <button
              v-for="(slide, index) in heroSlides"
              :key="slide.key"
              type="button"
              class="hero-dot"
              :class="{ 'is-active': activeSlide === index }"
              :aria-label="'切换至' + slide.name"
              :aria-pressed="activeSlide === index ? 'true' : 'false'"
              @click="selectHeroSlide(index)"
            ></button>
          </div>
        </div>
      </section>

      <!-- 六大业务模块 -->
      <section
        id="capabilities"
        ref="capabilitiesRef"
        class="section capabilities-section"
        aria-labelledby="capabilities-title"
      >
        <div class="section-wrap">
          <div class="section-heading">
            <div>
              <span class="section-eyebrow">六大业务模块</span>
              <h2 id="capabilities-title">按业务环节组织，逐步覆盖跨境经营全流程</h2>
              <p>已上线模块可直接登录体验；规划中模块仅展示方向，不提供空白入口。</p>
            </div>
            <router-link class="section-link" :to="loggedIn ? '/home' : '/login'">
              {{ loggedIn ? '进入工作台' : '登录体验' }}
              <el-icon aria-hidden="true"><TopRight /></el-icon>
            </router-link>
          </div>
          <div class="capability-strip">
            <div class="strip-tags">
              <span v-for="tag in marketplaceTags" :key="tag" class="strip-tag">{{ tag }}</span>
            </div>
            <div class="strip-stats">
              <span><strong>5</strong> 大 Amazon 站点</span>
              <span><strong>9</strong> 步选品 Pipeline</span>
              <span><strong>6h</strong> 结果缓存复用</span>
              <span><strong>3</strong> 角色权限体系</span>
            </div>
          </div>
          <div class="module-grid">
            <router-link
              v-for="mod in onlineModules"
              :key="mod.key"
              class="module-card"
              :class="'tone-' + mod.key"
              :to="mod.target"
            >
              <div class="module-card-top">
                <el-icon class="module-icon" aria-hidden="true">
                  <component :is="iconMap[mod.icon] || Monitor" />
                </el-icon>
                <el-tag type="success" effect="light" size="small" disable-transitions>
                  {{ mod.statusLabel }}
                </el-tag>
              </div>
              <h3>{{ mod.title }}</h3>
              <p>{{ mod.description }}</p>
              <span class="module-link">
                进入模块 <el-icon aria-hidden="true"><TopRight /></el-icon>
              </span>
            </router-link>
            <div
              v-for="mod in planningModules"
              :key="mod.key"
              class="module-card is-planning"
              :class="'tone-' + mod.key"
              aria-disabled="true"
            >
              <div class="module-card-top">
                <el-icon class="module-icon" aria-hidden="true">
                  <component :is="iconMap[mod.icon] || Monitor" />
                </el-icon>
                <el-tag type="info" effect="plain" size="small" disable-transitions>
                  {{ mod.statusLabel }}
                </el-tag>
              </div>
              <h3>{{ mod.title }}</h3>
              <p>{{ mod.description }}</p>
              <span class="module-link is-muted">规划中，暂未开放</span>
            </div>
          </div>
        </div>
      </section>

      <!-- 视觉画廊：港口、航线、数字地球与物流枢纽 -->
      <section
        id="gallery"
        ref="galleryRef"
        class="gallery-section"
        aria-labelledby="gallery-title"
      >
        <div class="section-wrap">
          <div class="section-heading gallery-heading">
            <div>
              <span class="section-eyebrow">全球视野 · 视觉画廊</span>
              <h2 id="gallery-title">连接港口、航线与数字地球的跨境全链路</h2>
              <p>从全球港口到数字贸易网络，把分散的跨境经营信号汇聚为可执行的分析与决策。</p>
            </div>
          </div>
          <div class="gallery-grid">
            <figure
              v-for="(item, index) in galleryItems"
              :key="item.key"
              class="gallery-item"
              :class="{ 'is-feature': index === 0 }"
            >
              <img :src="item.image" :alt="item.title" loading="lazy" />
              <figcaption>
                <strong>{{ item.title }}</strong>
                <span>{{ item.caption }}</span>
              </figcaption>
            </figure>
          </div>
        </div>
      </section>

      <!-- 选品调研 Story -->
      <section class="story story-light" aria-labelledby="story-research-title">
        <div class="section-wrap story-layout">
          <div class="story-copy">
            <span class="section-eyebrow">选品调研 · 九步 Pipeline</span>
            <h2 id="story-research-title" class="story-title">
              从市场洞察到综合评分，<br />把选品判断拆成九步
            </h2>
            <p>
              输入调研问题或关键词，系统识别意图后按固定九步顺序执行，逐层汇总市场、趋势、类目、竞品、
              评论、关键词、利润与供应商证据，输出可解释的五维评分与 A–D 等级建议。
            </p>
            <ul class="story-points">
              <li>支持全流程调研、单工具分析与通用问答</li>
              <li>数据来源、获取时间与置信度逐步显式标识</li>
              <li>兜底/缺失数据会在步骤与报告中明确提示，不伪造结果</li>
            </ul>
            <router-link class="story-link" :to="primaryActionPath">
              开始一次选品调研
              <el-icon aria-hidden="true"><TopRight /></el-icon>
            </router-link>
          </div>
          <figure class="story-visual">
            <img
              :src="STORY_RESEARCH_IMAGE"
              alt="数字世界地图与全球选品洞察"
              loading="lazy"
            />
            <figcaption>选品调研与供应链计划共用同一套角色权限与审计体系</figcaption>
          </figure>
        </div>
      </section>

      <!-- 九步流程 -->
      <section id="flow" ref="flowRef" class="section flow-section" aria-labelledby="flow-title">
        <div class="section-wrap">
          <div class="section-heading">
            <div>
              <span class="section-eyebrow">九步固定顺序</span>
              <h2 id="flow-title">把复杂的选品调研，变成可复核的流程</h2>
              <p>每一步都有明确的输入、计算口径与输出字段，失败步骤会降级但不中断整体进度。</p>
            </div>
          </div>
          <div class="flow-grid">
            <div
              v-for="(item, index) in PORTAL_FLOW_STEPS"
              :key="item.step"
              class="flow-card"
            >
              <span class="flow-index">{{ String(index + 1).padStart(2, '0') }}</span>
              <h3>{{ item.label }}</h3>
              <p>{{ item.description }}</p>
            </div>
          </div>
        </div>
      </section>

      <!-- 供应链计划 Story -->
      <section class="story story-dark" aria-labelledby="story-supply-title">
        <figure class="story-visual story-visual-full">
          <img :src="STORY_SUPPLY_IMAGE" alt="全球港口集装箱航线与跨境履约" loading="lazy" />
        </figure>
        <div class="section-wrap story-layout story-layout-overlay">
          <div class="story-copy story-copy-light">
            <span class="section-eyebrow">供应链计划 · 决策到执行</span>
            <h2 id="story-supply-title" class="story-title">
              补货决策、审批与采购，<br />闭环留痕可审计
            </h2>
            <p>
              以库存、在途、销量与供应商报价为依据计算补货量与货值，按风险路由进入审批，
              采购执行与动作账本全程记录，支持运行历史与检查点回看。
            </p>
            <ul class="story-points">
              <li>目标库存 / 净缺口 / 建议补货量 / 货值确定性计算</li>
              <li>按货值自动路由 auto / approval / multi_approval</li>
              <li>角色权限控制操作，采购单与动作账本可审计</li>
            </ul>
            <router-link class="story-link is-light" :to="primaryActionPath">
              查看供应链看板
              <el-icon aria-hidden="true"><TopRight /></el-icon>
            </router-link>
          </div>
        </div>
      </section>

      <!-- 平台亮点 -->
      <section
        id="highlights"
        ref="highlightsRef"
        class="section highlights-section"
        aria-labelledby="highlights-title"
      >
        <div class="section-wrap">
          <div class="section-heading">
            <div>
              <span class="section-eyebrow">平台亮点</span>
              <h2 id="highlights-title">可信数据 · 可解释决策 · 可审计执行</h2>
            </div>
          </div>
          <div class="highlight-grid">
            <div
              v-for="item in PORTAL_HIGHLIGHTS"
              :key="item.key"
              class="highlight-card"
              :class="'tone-' + item.key"
            >
              <el-icon class="highlight-icon" aria-hidden="true">
                <component :is="highlightIcons[item.key] || DataAnalysis" />
              </el-icon>
              <h3>{{ item.title }}</h3>
              <p>{{ item.description }}</p>
            </div>
          </div>
        </div>
      </section>

      <!-- 关于与 CTA -->
      <section id="about" ref="aboutRef" class="section about-section" aria-labelledby="about-title">
        <div class="section-wrap about-layout">
          <div class="about-copy">
            <span class="section-eyebrow">关于平台</span>
            <h2 id="about-title">辅助而不是替代，让每个关键决策更清晰</h2>
            <p>
              跨境电商 Agent 平台先以「选品调研」与「供应链计划」两个垂直切片落地，
              后续将按同一套分层架构与权限体系扩展利润与对账、广告与经营、客服退货与合规知识模块。
            </p>
            <div class="about-actions">
              <el-button type="primary" size="large" round @click="goPrimary">
                {{ loggedIn ? '进入工作台' : '登录体验' }}
              </el-button>
              <router-link class="about-link" :to="loggedIn ? '/home' : '/login'">
                演示账号由管理员统一分配
                <el-icon aria-hidden="true"><TopRight /></el-icon>
              </router-link>
            </div>
          </div>
          <aside class="about-panel" aria-label="平台角色说明">
            <h3>按角色提供差异化工作台</h3>
            <ul>
              <li>
                <span class="role-dot is-planner" aria-hidden="true"></span>
                <div>
                  <strong>计划员 · planner</strong>
                  <p>发起调研与补货运行、审批采购单、管理缓存与策略版本。</p>
                </div>
              </li>
              <li>
                <span class="role-dot is-buyer" aria-hidden="true"></span>
                <div>
                  <strong>采购员 · buyer</strong>
                  <p>发起调研、运行补货决策与生成采购草稿，不可审批或回滚策略。</p>
                </div>
              </li>
              <li>
                <span class="role-dot is-viewer" aria-hidden="true"></span>
                <div>
                  <strong>查看者 · viewer</strong>
                  <p>只读查看调研结果、看板、草稿、审批与运行历史。</p>
                </div>
              </li>
            </ul>
          </aside>
        </div>
      </section>
    </main>

    <footer class="portal-footer">
      <div class="section-wrap footer-inner">
        <div>
          <strong>跨境电商 Agent 平台</strong>
          <p>智能辅助 · 数据可追溯 · 决策可解释</p>
        </div>
        <nav class="footer-nav" aria-label="页脚导航">
          <router-link to="/login">登录</router-link>
          <button type="button" @click="scrollTo('capabilities')">平台能力</button>
          <button type="button" @click="scrollTo('flow')">九步流程</button>
        </nav>
      </div>
    </footer>
  </div>
</template>

<script setup>
/**
 * 平台公开宣传页（落地页，参考 mbz-main 的 portal 页面结构与视觉节奏）：
 * 固定顶栏（滚动变毛玻璃）+ 多视频轮播 Hero（港口/航线/数字地球）+ 六大模块卡片 +
 * 视觉画廊 + 选品/供应链图文 Story + 九步流程 + 平台亮点 + 关于与 CTA + 页脚。
 * 无需登录即可访问；登录入口与工作台入口按登录态区分，不涉及业务数据请求。
 */
import { computed, nextTick, onBeforeUnmount, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import {
  ChatDotRound,
  Connection,
  DataAnalysis,
  Finished,
  Money,
  Monitor,
  Promotion,
  TopRight,
  TrendCharts,
  Van
} from '@element-plus/icons-vue'
import { getToken } from '@/utils/auth'
import {
  PORTAL_FLOW_STEPS,
  PORTAL_GALLERY,
  PORTAL_HERO_SLIDES,
  PORTAL_HIGHLIGHTS,
  PORTAL_MARKETPLACE_TAGS,
  PORTAL_MODULES
} from '@/utils/portal'

const router = useRouter()

// 复用现有视频/封面与已有授权视频抽帧图，不新增外部素材
const STORY_RESEARCH_IMAGE = '/media/portal/world-map-digital.jpg'
const STORY_SUPPLY_IMAGE = '/media/portal/port-containers-2.jpg'
const heroSlides = PORTAL_HERO_SLIDES
const galleryItems = PORTAL_GALLERY
const marketplaceTags = PORTAL_MARKETPLACE_TAGS

const iconMap = {
  Monitor,
  TrendCharts,
  Van,
  Money,
  Promotion,
  ChatDotRound
}
const highlightIcons = {
  traceable: DataAnalysis,
  explainable: Connection,
  auditable: Finished
}

const onlineModules = computed(() =>
  PORTAL_MODULES.filter((item) => item.status === 'online')
)
const planningModules = computed(() =>
  PORTAL_MODULES.filter((item) => item.status === 'planning')
)

const loggedIn = ref(Boolean(getToken()))
const primaryActionPath = computed(() => (loggedIn.value ? '/home' : '/login'))

const portalRoot = ref(null)
const heroRef = ref(null)
const capabilitiesRef = ref(null)
const galleryRef = ref(null)
const flowRef = ref(null)
const highlightsRef = ref(null)
const aboutRef = ref(null)
const sectionRefs = {
  capabilities: capabilitiesRef,
  gallery: galleryRef,
  flow: flowRef,
  highlights: highlightsRef,
  about: aboutRef
}
const scrolled = ref(false)

// 多视频轮播状态：当前帧与视频元素引用
const activeSlide = ref(0)
const heroVideoRefs = ref([])
const reducedMotion = ref(false)
let heroMotionMedia = null

/**
 * 根据滚动位置控制顶栏透明/毛玻璃状态。
 *
 * @returns {void}
 */
function updateScroll() {
  scrolled.value = window.scrollY > 40
}

/**
 * 平滑滚动到页面内对应区块；目标不存在时忽略。
 *
 * @param {string} key 区块标识（capabilities / gallery / flow / highlights / about）。
 * @returns {void}
 */
function scrollTo(key) {
  const target = sectionRefs[key]?.value
  if (target && typeof target.scrollIntoView === 'function') {
    target.scrollIntoView({ behavior: 'smooth', block: 'start' })
  }
}

/**
 * 主 CTA 跳转：已登录进入工作台，未登录进入登录页。
 *
 * @returns {void}
 */
function goPrimary() {
  router.push(primaryActionPath.value)
}

/**
 * 收集轮播视频元素引用。
 *
 * @param {HTMLVideoElement|null} el 视频元素。
 * @param {number} index 轮播序号。
 * @returns {void}
 */
function setHeroVideoRef(el, index) {
  if (el) heroVideoRefs.value[index] = el
}

/**
 * 播放当前轮播视频；减少动效偏好下不播放。
 *
 * @returns {void}
 */
function playActiveHero() {
  if (reducedMotion.value) return
  const video = heroVideoRefs.value[activeSlide.value]
  if (!video) return
  video.muted = true
  try {
    video.currentTime = 0
  } catch {
    // 视频尚未加载完成时忽略重置进度失败
  }
  const playback = video.play()
  if (playback && typeof playback.catch === 'function') {
    playback.catch(() => {})
  }
}

/**
 * 切换到指定轮播视频并从头播放。
 *
 * @param {number} index 目标序号。
 * @returns {void}
 */
function selectHeroSlide(index) {
  if (index === activeSlide.value) {
    playActiveHero()
    return
  }
  const previous = heroVideoRefs.value[activeSlide.value]
  if (previous) previous.pause()
  activeSlide.value = index
  nextTick(playActiveHero)
}

/**
 * 当前视频播放结束：自动切换到下一个轮播。
 *
 * @param {number} index 结束的视频序号。
 * @returns {void}
 */
function onHeroEnded(index) {
  if (index !== activeSlide.value || reducedMotion.value) return
  selectHeroSlide((index + 1) % heroSlides.length)
}

/**
 * 响应系统“减少动效”偏好变化：暂停视频或恢复当前视频播放。
 *
 * @returns {void}
 */
function handleMotionPreferenceChange() {
  reducedMotion.value = Boolean(heroMotionMedia?.matches)
  if (reducedMotion.value) {
    heroVideoRefs.value.forEach((video) => video?.pause?.())
    return
  }
  playActiveHero()
}

onMounted(() => {
  updateScroll()
  window.addEventListener('scroll', updateScroll, { passive: true })
  window.addEventListener('resize', updateScroll)
  heroMotionMedia = window.matchMedia('(prefers-reduced-motion: reduce)')
  reducedMotion.value = Boolean(heroMotionMedia.matches)
  if (heroMotionMedia.addEventListener) {
    heroMotionMedia.addEventListener('change', handleMotionPreferenceChange)
  } else if (heroMotionMedia.addListener) {
    heroMotionMedia.addListener(handleMotionPreferenceChange)
  }
  nextTick(playActiveHero)
})

onBeforeUnmount(() => {
  window.removeEventListener('scroll', updateScroll)
  window.removeEventListener('resize', updateScroll)
  if (heroMotionMedia) {
    if (heroMotionMedia.removeEventListener) {
      heroMotionMedia.removeEventListener('change', handleMotionPreferenceChange)
    } else if (heroMotionMedia.removeListener) {
      heroMotionMedia.removeListener(handleMotionPreferenceChange)
    }
  }
  heroVideoRefs.value.forEach((video) => video?.pause?.())
})
</script>

<style scoped>
.portal {
  --portal-ink: #0f1d36;
  --portal-muted: #5c6b82;
  --portal-bg: #f6f8fc;
  --portal-card: #ffffff;
  --portal-border: #e3e8f0;
  --portal-primary: #1f5bd8;
  --portal-primary-dark: #0f2a5c;
  --portal-radius: 18px;
  min-height: 100vh;
  color: var(--portal-ink);
  background: var(--portal-bg);
}

.section-wrap {
  width: min(1240px, calc(100% - 48px));
  margin: 0 auto;
}

/* 顶部导航 */
.site-header {
  position: fixed;
  inset: 0 0 auto;
  z-index: 20;
  transition: background-color 0.28s ease, color 0.28s ease, border-color 0.28s ease,
    box-shadow 0.28s ease;
}
.site-header.is-transparent {
  color: #ffffff;
  background: linear-gradient(180deg, rgb(5 12 26 / 55%), rgb(5 12 26 / 0%));
  border-bottom: 1px solid transparent;
}
.site-header.is-frosted {
  color: var(--portal-ink);
  background: rgb(255 255 255 / 92%);
  backdrop-filter: blur(16px) saturate(135%);
  border-bottom: 1px solid var(--portal-border);
  box-shadow: 0 8px 24px rgb(15 29 54 / 8%);
}
.nav-wrap {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto minmax(0, 1fr);
  align-items: center;
  gap: 20px;
  min-height: 66px;
  width: min(1240px, calc(100% - 48px));
  margin: 0 auto;
}
.brand {
  display: inline-flex;
  align-items: center;
  gap: 10px;
  justify-self: start;
  color: inherit;
  font-size: 18px;
  font-weight: 600;
  letter-spacing: 0.04em;
  text-decoration: none;
  white-space: nowrap;
}
.brand-mark {
  display: grid;
  place-items: center;
  width: 40px;
  height: 40px;
  border-radius: 12px;
  background: linear-gradient(135deg, #38bdf8, #1f5bd8 62%, #0f2a5c);
  color: #ffffff;
  font-size: 19px;
  font-weight: 800;
  box-shadow: 0 10px 24px rgb(31 91 216 / 32%), inset 0 1px 0 rgb(255 255 255 / 35%);
}
.main-nav {
  display: flex;
  gap: clamp(16px, 2.2vw, 32px);
  font-size: 13px;
  letter-spacing: 0.04em;
  white-space: nowrap;
}
.nav-link {
  position: relative;
  padding: 8px 0;
  border: none;
  background: transparent;
  color: inherit;
  font: inherit;
  cursor: pointer;
  opacity: 0.86;
  transition: opacity 0.2s ease;
}
.nav-link:hover,
.nav-link:focus-visible {
  opacity: 1;
}
.nav-link::after {
  content: '';
  position: absolute;
  inset: auto 0 0;
  height: 2px;
  background: currentColor;
  transform: scaleX(0);
  transition: transform 0.22s ease;
}
.nav-link:hover::after,
.nav-link:focus-visible::after {
  transform: scaleX(1);
}
.nav-account {
  display: flex;
  justify-content: flex-end;
  justify-self: end;
  min-width: 0;
}
.nav-cta {
  padding: 8px 18px;
  border: 1px solid currentColor;
  border-radius: 999px;
  color: inherit;
  font-size: 13px;
  text-decoration: none;
  white-space: nowrap;
  transition: background-color 0.2s ease, color 0.2s ease;
}
.site-header.is-transparent .nav-cta:hover {
  background: rgb(255 255 255 / 18%);
}
.site-header.is-frosted .nav-cta:hover {
  background: var(--portal-primary);
  border-color: var(--portal-primary);
  color: #ffffff;
}

/* Hero：多视频轮播 + 跨境电商主视觉 */
.hero {
  position: relative;
  box-sizing: border-box;
  display: flex;
  align-items: center;
  min-height: 680px;
  height: 100vh;
  height: 100dvh;
  max-height: 1080px;
  padding: 110px 0 150px;
  overflow: hidden;
  color: #ffffff;
  background: #041026;
}
.hero-slides,
.hero-poster,
.hero-video,
.hero-shade {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
}
.hero-slides {
  background: #041026;
}
.hero-poster {
  object-fit: cover;
  filter: saturate(1.05) brightness(0.86);
}
.hero-video {
  object-fit: cover;
  opacity: 0;
  transform: scale(1.02);
  transition: opacity 1.1s ease;
}
.hero-video.is-active {
  opacity: 1;
  animation: heroKenBurns 18s ease-out both;
}
@keyframes heroKenBurns {
  from {
    transform: scale(1.02);
  }
  to {
    transform: scale(1.12);
  }
}
.hero-shade {
  background: linear-gradient(
    180deg,
    rgb(2 8 20 / 42%) 0%,
    transparent 22%,
    transparent 68%,
    rgb(2 8 20 / 58%) 100%
  );
}
.hero-inner {
  position: relative;
  z-index: 2;
  width: min(1240px, calc(100% - 48px));
  margin: 0 auto;
}
.hero-copy {
  max-width: 900px;
  margin: 0 auto;
  text-align: center;
}
.hero-eyebrow {
  margin: 0 0 16px;
  color: #8fc1ff;
  font-size: 13px;
  letter-spacing: 0.22em;
  text-transform: uppercase;
}
.hero h1 {
  margin: 0 0 16px;
  font-size: clamp(40px, 5.2vw, 72px);
  font-weight: 800;
  letter-spacing: 0.03em;
  line-height: 1.16;
  text-shadow: 0 6px 32px rgb(2 10 24 / 50%);
}
.hero-subtitle {
  max-width: 620px;
  margin: 0 auto 26px;
  color: rgb(235 243 255 / 92%);
  font-size: clamp(15px, 1.4vw, 17px);
  line-height: 1.8;
  text-shadow: 0 2px 14px rgb(2 10 24 / 45%);
}
.hero-tags {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-bottom: 28px;
}
.hero-tag {
  padding: 6px 12px;
  border: 1px solid rgb(255 255 255 / 26%);
  border-radius: 999px;
  background: rgb(255 255 255 / 10%);
  color: rgb(235 243 255 / 96%);
  font-size: 12px;
  letter-spacing: 0.03em;
  backdrop-filter: blur(8px);
}
.hero-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 14px;
  align-items: center;
  justify-content: center;
}
.hero-actions .el-button {
  min-width: 190px;
  height: 48px;
  font-size: 15px;
}
.hero-ghost {
  min-width: 190px;
  height: 48px;
  padding: 0 30px;
  border: 1px solid rgb(255 255 255 / 62%);
  border-radius: 999px;
  background: rgb(255 255 255 / 8%);
  color: #ffffff;
  font-size: 15px;
  cursor: pointer;
  backdrop-filter: blur(8px);
  transition: background-color 0.2s ease;
}
.hero-ghost:hover {
  background: rgb(255 255 255 / 20%);
}
.hero-panel {
  padding: 28px;
  border: 1px solid rgb(255 255 255 / 18%);
  border-radius: 22px;
  background: rgb(6 18 40 / 58%);
  box-shadow: 0 24px 60px rgb(0 0 0 / 28%);
  backdrop-filter: blur(16px);
}
.panel-eyebrow {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  color: #8fc1ff;
  font-size: 12px;
  letter-spacing: 0.12em;
  text-transform: uppercase;
}
.panel-eyebrow::before {
  content: '';
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: #4ade80;
  box-shadow: 0 0 0 4px rgb(74 222 128 / 18%);
}
.panel-stats {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 14px;
  margin: 22px 0 18px;
}
.panel-stat {
  padding: 16px;
  border: 1px solid rgb(255 255 255 / 12%);
  border-radius: 14px;
  background: rgb(255 255 255 / 6%);
}
.panel-stat strong {
  display: block;
  font-size: 32px;
  line-height: 1.1;
  letter-spacing: -0.02em;
}
.panel-stat span {
  display: block;
  margin-top: 6px;
  color: rgb(220 233 255 / 76%);
  font-size: 12px;
}
.panel-flow {
  padding-top: 16px;
  border-top: 1px solid rgb(255 255 255 / 14%);
  color: rgb(220 233 255 / 82%);
  font-size: 12px;
  letter-spacing: 0.03em;
  line-height: 1.7;
}
.hero-bottom {
  position: absolute;
  bottom: max(24px, calc(10px + env(safe-area-inset-bottom)));
  left: 50%;
  z-index: 3;
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 24px;
  width: min(1240px, calc(100% - 48px));
  transform: translateX(-50%);
}
.hero-controls {
  display: flex;
  flex-wrap: wrap;
  justify-content: center;
  gap: 10px;
}
.hero-dot {
  width: 11px;
  height: 11px;
  padding: 0;
  border: none;
  border-radius: 50%;
  background: rgb(255 255 255 / 45%);
  box-shadow: 0 0 0 1px rgb(255 255 255 / 25%);
  cursor: pointer;
  transition: background-color 0.2s ease, transform 0.2s ease, box-shadow 0.2s ease;
}
.hero-dot.is-active {
  background: #ffffff;
  box-shadow: 0 0 0 4px rgb(255 255 255 / 18%), 0 0 16px rgb(125 211 252 / 65%);
  transform: scale(1.35);
}
.scroll-hint {
  display: grid;
  flex: none;
  place-items: center;
  width: 40px;
  height: 40px;
  border: 1px solid rgb(255 255 255 / 42%);
  border-radius: 50%;
  background: rgb(5 14 32 / 30%);
  color: #ffffff;
  cursor: pointer;
  backdrop-filter: blur(8px);
  animation: bob 2s ease-in-out infinite;
}
@keyframes bob {
  0%,
  100% {
    transform: translateY(0);
  }
  50% {
    transform: translateY(5px);
  }
}

/* 通用区块 */
.section {
  padding: 88px 0;
  scroll-margin-top: 66px;
}
.section-heading {
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  gap: 24px;
  margin-bottom: 36px;
}
.section-eyebrow {
  display: inline-block;
  margin-bottom: 12px;
  color: var(--portal-primary);
  font-size: 12px;
  font-weight: 600;
  letter-spacing: 0.16em;
  text-transform: uppercase;
}
.section-heading h2,
.story-title,
.about-copy h2 {
  margin: 0 0 12px;
  font-size: clamp(24px, 2.8vw, 36px);
  line-height: 1.35;
  letter-spacing: 0.01em;
}
.section-heading p {
  max-width: 680px;
  margin: 0;
  color: var(--portal-muted);
  font-size: 14px;
  line-height: 1.8;
}
.section-link,
.story-link {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  color: var(--portal-primary);
  font-size: 14px;
  font-weight: 500;
  text-decoration: none;
  white-space: nowrap;
}
.section-link:hover,
.story-link:hover {
  text-decoration: underline;
}

/* 能力标签与指标条 */
.capability-strip {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 14px 24px;
  margin-bottom: 26px;
  padding: 14px 18px;
  border: 1px solid var(--portal-border);
  border-radius: 14px;
  background: #ffffff;
}
.strip-tags {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}
.strip-tag {
  padding: 5px 11px;
  border: 1px solid #dbe5f5;
  border-radius: 999px;
  background: #f3f7ff;
  color: #2454a8;
  font-size: 12px;
  white-space: nowrap;
}
.strip-stats {
  display: flex;
  flex-wrap: wrap;
  gap: 8px 20px;
  color: var(--portal-muted);
  font-size: 12px;
}
.strip-stats strong {
  margin-right: 3px;
  color: var(--portal-ink);
  font-size: 17px;
  font-weight: 700;
}

/* 模块卡片 */
.module-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 20px;
}
.module-card {
  display: flex;
  flex-direction: column;
  gap: 10px;
  min-height: 210px;
  padding: 24px;
  border: 1px solid var(--portal-border);
  border-radius: var(--portal-radius);
  background: var(--portal-card);
  color: inherit;
  text-decoration: none;
  box-shadow: 0 8px 24px rgb(15 29 54 / 5%);
  transition: transform 0.22s ease, box-shadow 0.22s ease, border-color 0.22s ease;
}
.module-card:not(.is-planning):hover {
  transform: translateY(-4px);
  border-color: #b8cdf5;
  box-shadow: 0 16px 34px rgb(31 91 216 / 14%);
}
.module-card.is-planning {
  background: #fbfcfe;
  color: #5f6c82;
  box-shadow: none;
}
.module-card-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
}
.module-icon {
  position: relative;
  display: grid;
  place-items: center;
  width: 66px;
  height: 66px;
  border-radius: 20px;
  background: linear-gradient(135deg, #1f5bd8, #4b8dff);
  color: #ffffff;
  font-size: 32px;
  box-shadow: 0 14px 28px rgb(31 91 216 / 28%);
  transition: transform 0.25s ease, box-shadow 0.25s ease;
}
.module-icon::after {
  content: '';
  position: absolute;
  inset: 0;
  border: 1px solid rgb(255 255 255 / 35%);
  border-radius: inherit;
  pointer-events: none;
}
.module-card:hover .module-icon {
  transform: translateY(-2px) scale(1.03);
}
.module-card.tone-general .module-icon {
  background: linear-gradient(135deg, #0f2a5c, #3b82f6);
}
.module-card.tone-product-research .module-icon {
  background: linear-gradient(135deg, #0284c7, #22d3ee);
  box-shadow: 0 14px 28px rgb(14 165 233 / 28%);
}
.module-card.tone-supply-chain .module-icon {
  background: linear-gradient(135deg, #6d28d9, #a78bfa);
  box-shadow: 0 14px 28px rgb(124 58 237 / 26%);
}
.module-card.tone-profit .module-icon {
  background: linear-gradient(135deg, #b45309, #f59e0b);
  box-shadow: 0 14px 28px rgb(245 158 11 / 24%);
}
.module-card.tone-advertising .module-icon {
  background: linear-gradient(135deg, #be185d, #fb7185);
  box-shadow: 0 14px 28px rgb(244 63 94 / 24%);
}
.module-card.tone-service .module-icon {
  background: linear-gradient(135deg, #0f766e, #2dd4bf);
  box-shadow: 0 14px 28px rgb(13 148 136 / 24%);
}
.module-card.is-planning .module-icon {
  opacity: 0.82;
  filter: saturate(0.6);
  box-shadow: none;
}
.module-card h3 {
  margin: 6px 0 0;
  font-size: 18px;
}
.module-card p {
  flex: 1;
  margin: 0;
  color: var(--portal-muted);
  font-size: 13px;
  line-height: 1.75;
}
.module-link {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  margin-top: 6px;
  color: var(--portal-primary);
  font-size: 13px;
  font-weight: 500;
}
.module-link.is-muted {
  color: #9aa4b5;
  font-weight: 400;
}

/* 视觉画廊 */
.gallery-section {
  padding: 88px 0;
  background: #06142d;
  color: #ffffff;
  scroll-margin-top: 66px;
}
.gallery-heading .section-eyebrow {
  color: #7dd3fc;
}
.gallery-heading h2 {
  color: #ffffff;
}
.gallery-heading p {
  color: rgb(220 233 255 / 78%);
}
.gallery-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  grid-auto-rows: 200px;
  gap: 16px;
}
.gallery-item {
  position: relative;
  margin: 0;
  overflow: hidden;
  border: 1px solid rgb(255 255 255 / 12%);
  border-radius: 18px;
  background: #0b1d3a;
  box-shadow: 0 16px 36px rgb(0 0 0 / 22%);
}
.gallery-item.is-feature {
  grid-row: span 2;
  grid-column: span 2;
}
.gallery-item img {
  display: block;
  width: 100%;
  height: 100%;
  object-fit: cover;
  transition: transform 0.6s ease;
}
.gallery-item:hover img {
  transform: scale(1.06);
}
.gallery-item figcaption {
  position: absolute;
  inset: auto 0 0;
  display: flex;
  flex-direction: column;
  gap: 4px;
  padding: 18px 18px 16px;
  background: linear-gradient(180deg, transparent, rgb(3 10 24 / 88%));
}
.gallery-item strong {
  color: #ffffff;
  font-size: 16px;
}
.gallery-item span {
  color: rgb(225 238 255 / 78%);
  font-size: 12px;
  line-height: 1.6;
}
.gallery-item.is-feature strong {
  font-size: 22px;
}

/* Story */
.story {
  padding: 84px 0;
}
.story-light {
  background: #ffffff;
}
.story-dark {
  position: relative;
  overflow: hidden;
  color: #ffffff;
  background: var(--portal-primary-dark);
}
.story-layout {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(0, 1.05fr);
  gap: 56px;
  align-items: center;
}
.story-copy p {
  margin: 0 0 18px;
  color: var(--portal-muted);
  font-size: 14px;
  line-height: 1.9;
}
.story-points {
  display: flex;
  flex-direction: column;
  gap: 10px;
  margin: 0 0 26px;
  padding: 0;
  list-style: none;
}
.story-points li {
  position: relative;
  padding-left: 20px;
  color: #334155;
  font-size: 13px;
  line-height: 1.7;
}
.story-points li::before {
  content: '';
  position: absolute;
  top: 9px;
  left: 0;
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: var(--portal-primary);
}
.story-visual {
  margin: 0;
}
.story-visual img {
  display: block;
  width: 100%;
  aspect-ratio: 4 / 3;
  object-fit: cover;
  border-radius: 22px;
  box-shadow: 0 20px 48px rgb(15 42 92 / 18%);
}
.story-visual figcaption {
  margin-top: 12px;
  color: var(--portal-muted);
  font-size: 12px;
  text-align: center;
}

/* 深色 Story：背景图铺满 + 左侧内容卡片 */
.story-dark .story-visual-full {
  position: absolute;
  inset: 0;
}
.story-dark .story-visual-full img {
  width: 100%;
  height: 100%;
  aspect-ratio: auto;
  border-radius: 0;
  box-shadow: none;
  filter: saturate(0.8) brightness(0.5);
}
.story-layout-overlay {
  position: relative;
  z-index: 1;
  display: block;
}
.story-copy-light {
  max-width: 620px;
  padding: 34px 36px;
  border: 1px solid rgb(255 255 255 / 18%);
  border-radius: 22px;
  background: rgb(8 20 45 / 62%);
  backdrop-filter: blur(10px);
}
.story-copy-light .section-eyebrow {
  color: #8fc1ff;
}
.story-copy-light p {
  color: rgb(235 243 255 / 86%);
}
.story-copy-light .story-points li {
  color: rgb(235 243 255 / 92%);
}
.story-copy-light .story-points li::before {
  background: #8fc1ff;
}
.story-link.is-light {
  color: #ffffff;
}

/* 九步流程 */
.flow-section {
  background: #ffffff;
}
.flow-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
  gap: 16px;
}
.flow-card {
  padding: 20px;
  border: 1px solid var(--portal-border);
  border-radius: 14px;
  background: #fafbfe;
  transition: border-color 0.2s ease, transform 0.2s ease;
}
.flow-card:hover {
  transform: translateY(-2px);
  border-color: #b8cdf5;
}
.flow-index {
  display: inline-block;
  margin-bottom: 10px;
  color: var(--portal-primary);
  font-size: 12px;
  font-weight: 700;
  letter-spacing: 0.08em;
}
.flow-card h3 {
  margin: 0 0 6px;
  font-size: 15px;
}
.flow-card p {
  margin: 0;
  color: var(--portal-muted);
  font-size: 12px;
  line-height: 1.7;
}

/* 亮点 */
.highlights-section {
  background: #f2f6fc;
}
.highlight-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 20px;
}
.highlight-card {
  padding: 26px;
  border: 1px solid var(--portal-border);
  border-radius: var(--portal-radius);
  background: var(--portal-card);
}
.highlight-icon {
  position: relative;
  display: grid;
  place-items: center;
  width: 64px;
  height: 64px;
  margin-bottom: 18px;
  border-radius: 20px;
  background: linear-gradient(135deg, #1f5bd8, #38bdf8);
  color: #ffffff;
  font-size: 31px;
  box-shadow: 0 14px 28px rgb(31 91 216 / 26%);
}
.highlight-icon::after {
  content: '';
  position: absolute;
  inset: 0;
  border: 1px solid rgb(255 255 255 / 35%);
  border-radius: inherit;
  pointer-events: none;
}
.highlight-card.tone-explainable .highlight-icon {
  background: linear-gradient(135deg, #6d28d9, #a78bfa);
  box-shadow: 0 14px 28px rgb(124 58 237 / 24%);
}
.highlight-card.tone-auditable .highlight-icon {
  background: linear-gradient(135deg, #059669, #34d399);
  box-shadow: 0 14px 28px rgb(5 150 105 / 24%);
}
.highlight-card h3 {
  margin: 0 0 8px;
  font-size: 17px;
}
.highlight-card p {
  margin: 0;
  color: var(--portal-muted);
  font-size: 13px;
  line-height: 1.8;
}

/* 关于与角色 */
.about-section {
  background: #ffffff;
}
.about-layout {
  display: grid;
  grid-template-columns: minmax(0, 1.15fr) minmax(0, 0.85fr);
  gap: 48px;
  align-items: start;
}
.about-copy > p {
  margin: 0 0 22px;
  color: var(--portal-muted);
  font-size: 14px;
  line-height: 1.9;
}
.about-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 16px;
  align-items: center;
}
.about-link {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  color: var(--portal-muted);
  font-size: 13px;
  text-decoration: none;
}
.about-link:hover {
  color: var(--portal-primary);
}
.about-panel {
  padding: 26px;
  border: 1px solid var(--portal-border);
  border-radius: var(--portal-radius);
  background: #fafbfe;
}
.about-panel h3 {
  margin: 0 0 16px;
  font-size: 16px;
}
.about-panel ul {
  display: flex;
  flex-direction: column;
  gap: 16px;
  margin: 0;
  padding: 0;
  list-style: none;
}
.about-panel li {
  display: flex;
  gap: 12px;
  align-items: flex-start;
}
.role-dot {
  flex: none;
  width: 10px;
  height: 10px;
  margin-top: 6px;
  border-radius: 50%;
}
.role-dot.is-planner {
  background: #1f5bd8;
}
.role-dot.is-buyer {
  background: #22a06b;
}
.role-dot.is-viewer {
  background: #8a94a6;
}
.about-panel strong {
  display: block;
  margin-bottom: 4px;
  font-size: 14px;
}
.about-panel p {
  margin: 0;
  color: var(--portal-muted);
  font-size: 12px;
  line-height: 1.7;
}

/* 页脚 */
.portal-footer {
  padding: 26px 0;
  border-top: 1px solid var(--portal-border);
  background: #ffffff;
  color: var(--portal-muted);
  font-size: 12px;
}
.footer-inner {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 20px;
}
.footer-inner strong {
  color: var(--portal-ink);
  font-size: 14px;
}
.footer-inner p {
  margin: 4px 0 0;
}
.footer-nav {
  display: flex;
  flex-wrap: wrap;
  gap: 18px;
  align-items: center;
}
.footer-nav a,
.footer-nav button {
  padding: 0;
  border: none;
  background: transparent;
  color: inherit;
  font: inherit;
  text-decoration: none;
  cursor: pointer;
}
.footer-nav a:hover,
.footer-nav button:hover {
  color: var(--portal-primary);
}

@media (max-width: 960px) {
  .module-grid,
  .highlight-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
  .hero-inner {
    grid-template-columns: minmax(0, 1fr);
  }
  .hero-panel {
    display: none;
  }
  .story-layout,
  .about-layout {
    grid-template-columns: minmax(0, 1fr);
    gap: 32px;
  }
  .main-nav {
    display: none;
  }
  .nav-wrap {
    grid-template-columns: minmax(0, 1fr) auto;
  }
  .gallery-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
  .gallery-item.is-feature {
    grid-row: span 1;
    grid-column: span 2;
  }
}

@media (max-width: 640px) {
  .section-wrap,
  .nav-wrap,
  .hero-inner,
  .hero-bottom {
    width: calc(100% - 32px);
  }
  .module-grid,
  .highlight-grid,
  .gallery-grid {
    grid-template-columns: minmax(0, 1fr);
  }
  .gallery-grid {
    grid-auto-rows: 220px;
  }
  .gallery-item.is-feature {
    grid-row: span 1;
    grid-column: span 1;
  }
  .hero {
    padding: 96px 0 170px;
  }
  .hero-bottom {
    justify-content: center;
  }
  .capability-strip {
    align-items: flex-start;
    flex-direction: column;
  }
  .section {
    padding: 60px 0;
  }
  .story {
    padding: 60px 0;
  }
  .section-heading {
    align-items: flex-start;
    flex-direction: column;
  }
  .brand-text {
    font-size: 15px;
  }
  .footer-inner {
    align-items: flex-start;
    flex-direction: column;
  }
}

@media (prefers-reduced-motion: reduce) {
  .hero-video {
    display: none;
  }
  .hero-video.is-active {
    animation: none;
  }
  .scroll-hint {
    animation: none;
  }
  .gallery-item img {
    transition: none;
  }
}
</style>
