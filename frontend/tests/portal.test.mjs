// 平台宣传页数据纯函数测试：模块配置与导航一致、九步流程顺序与步骤定义一致、亮点冻结。
import assert from 'node:assert/strict'
import test from 'node:test'
import { NAV_MODULES } from '../src/utils/navigation.js'
import {
  PORTAL_FLOW_STEPS,
  PORTAL_GALLERY,
  PORTAL_HERO_SLIDES,
  PORTAL_HIGHLIGHTS,
  PORTAL_MARKETPLACE_TAGS,
  PORTAL_MODULES,
  PORTAL_MODULE_STATUS_LABELS
} from '../src/utils/portal.js'
import { RESEARCH_STEP_LABELS, RESEARCH_STEP_ORDER } from '../src/utils/productResearch.js'

test('PORTAL_MODULES 与六模块导航顺序、key、title 保持一致并冻结', () => {
  const source = [
    { key: 'general', title: '平台通用' },
    { key: 'product-research', title: '选品调研' },
    { key: 'supply-chain', title: '供应链计划' },
    { key: 'profit', title: '利润与对账' },
    { key: 'advertising', title: '广告与经营' },
    { key: 'service', title: '客服退货与合规知识' }
  ]
  assert.ok(Object.isFrozen(NAV_MODULES))
  assert.ok(Object.isFrozen(PORTAL_MODULES))
  assert.deepEqual(
    PORTAL_MODULES.map((item) => ({ key: item.key, title: item.title })),
    source
  )
  for (const item of PORTAL_MODULES) {
    assert.ok(Object.isFrozen(item))
    assert.ok(['online', 'planning'].includes(item.status))
    assert.equal(item.statusLabel, PORTAL_MODULE_STATUS_LABELS[item.status])
    assert.ok(item.icon.trim().length > 0)
    assert.ok(item.description.trim().length > 0)
    if (item.status === 'online') {
      assert.ok(item.target.startsWith('/'), item.key)
    } else {
      assert.equal(item.target, '', item.key)
    }
  }
  assert.deepEqual(
    PORTAL_MODULES.filter((item) => item.status === 'online').map((item) => item.key),
    ['general', 'product-research', 'supply-chain']
  )
  assert.deepEqual(
    PORTAL_MODULES.filter((item) => item.status === 'planning').map((item) => item.key),
    ['profit', 'advertising', 'service']
  )
})

test('PORTAL_FLOW_STEPS 与九步调研流程顺序和中文名一致', () => {
  assert.ok(Array.isArray(PORTAL_FLOW_STEPS))
  assert.equal(PORTAL_FLOW_STEPS.length, 9)
  assert.deepEqual(
    PORTAL_FLOW_STEPS.map((item) => item.step),
    [...RESEARCH_STEP_ORDER]
  )
  assert.deepEqual(
    PORTAL_FLOW_STEPS.map((item) => item.label),
    RESEARCH_STEP_ORDER.map((step) => RESEARCH_STEP_LABELS[step])
  )
  for (const item of PORTAL_FLOW_STEPS) {
    assert.ok(item.description.trim().length > 0, item.step)
  }
})

test('PORTAL_HIGHLIGHTS 提供三项冻结亮点且 key 唯一', () => {
  assert.equal(PORTAL_HIGHLIGHTS.length, 3)
  assert.equal(new Set(PORTAL_HIGHLIGHTS.map((item) => item.key)).size, 3)
  for (const item of PORTAL_HIGHLIGHTS) {
    assert.ok(item.title.trim().length > 0)
    assert.ok(item.description.trim().length > 0)
  }
  assert.ok(Object.isFrozen(PORTAL_HIGHLIGHTS))
})

test('PORTAL_HERO_SLIDES 提供三段实拍视频与对应封面，首段为港口黄昏航拍', () => {
  assert.ok(Object.isFrozen(PORTAL_HERO_SLIDES))
  assert.equal(PORTAL_HERO_SLIDES.length, 3)
  assert.equal(new Set(PORTAL_HERO_SLIDES.map((item) => item.key)).size, 3)
  assert.equal(PORTAL_HERO_SLIDES[0].video, '/media/portal/hero-port-dusk.mp4')
  for (const slide of PORTAL_HERO_SLIDES) {
    assert.ok(Object.isFrozen(slide))
    assert.ok(slide.video.startsWith('/media/portal/'), slide.key)
    assert.ok(slide.poster.startsWith('/media/portal/'), slide.key)
    assert.ok(slide.name.trim().length > 0)
  }
})

test('PORTAL_GALLERY 提供六张不重复图片与文案，站点标签覆盖五站点', () => {
  assert.ok(Object.isFrozen(PORTAL_GALLERY))
  assert.equal(PORTAL_GALLERY.length, 6)
  assert.equal(new Set(PORTAL_GALLERY.map((item) => item.image)).size, 6)
  for (const item of PORTAL_GALLERY) {
    assert.ok(item.image.startsWith('/media/'), item.key)
    assert.ok(item.title.trim().length > 0)
    assert.ok(item.caption.trim().length > 0)
  }
  assert.ok(Object.isFrozen(PORTAL_MARKETPLACE_TAGS))
  for (const tag of ['Amazon US', 'Amazon UK', 'Amazon DE', 'Amazon JP', 'Amazon CA']) {
    assert.ok(PORTAL_MARKETPLACE_TAGS.includes(tag), tag)
  }
  assert.ok(PORTAL_MARKETPLACE_TAGS.includes('Google Trends'))
})
