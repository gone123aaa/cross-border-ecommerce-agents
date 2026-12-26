// 选品调研 OKData 前端纯函数测试：数据源/步骤/海外源选择校验、来源展示与海外数据块格式化。
import assert from 'node:assert/strict'
import test from 'node:test'
import {
  OVERSEAS_SOURCE_OPTIONS,
  RESEARCH_DATA_SOURCE_OPTIONS,
  RESEARCH_STEP_OPTIONS,
  buildOverseasBlocks,
  buildStepProgress,
  validateResearchForm
} from '../src/utils/productResearch.js'

test('选项常量覆盖数据源、分析维度与海外数据源', () => {
  assert.deepEqual(
    RESEARCH_DATA_SOURCE_OPTIONS.map((item) => item.value),
    ['auto', 'okdata', 'scraper']
  )
  assert.deepEqual(
    RESEARCH_STEP_OPTIONS.map((item) => item.value),
    ['market_overview', 'trend', 'category', 'competitor', 'review', 'keyword', 'supplier']
  )
  assert.deepEqual(
    OVERSEAS_SOURCE_OPTIONS.map((item) => item.value),
    ['walmart', 'ebay', 'tiktok_shop']
  )
  assert.ok(Object.isFrozen(RESEARCH_DATA_SOURCE_OPTIONS[0]))
})

test('validateResearchForm 透传数据源、分析维度与海外源并校验非法值', () => {
  const ok = validateResearchForm({
    query: ' 宠物饮水机 ',
    marketplace: 'us',
    dataSource: 'auto',
    steps: ['market_overview', 'trend'],
    overseasSources: ['walmart', 'tiktok_shop']
  })
  assert.equal(ok.valid, true)
  assert.deepEqual(ok.payload, {
    query: '宠物饮水机',
    marketplace: 'US',
    dataSource: 'auto',
    steps: ['market_overview', 'trend'],
    overseasSources: ['walmart', 'tiktok_shop']
  })

  const minimal = validateResearchForm({ query: 'x' })
  assert.equal(minimal.valid, true)
  assert.deepEqual(minimal.payload, { query: 'x' })

  const bad = validateResearchForm({
    query: 'x',
    dataSource: 'bad',
    steps: ['profit'],
    overseasSources: ['bad']
  })
  assert.equal(bad.valid, false)
  assert.ok(bad.errors.dataSource)
  assert.ok(bad.errors.steps)
  assert.ok(bad.errors.overseasSources)

  const overseasWithoutMarket = validateResearchForm({
    query: 'x',
    steps: ['trend'],
    overseasSources: ['walmart']
  })
  assert.equal(overseasWithoutMarket.valid, false)
  assert.ok(overseasWithoutMarket.errors.overseasSources)
})

test('buildStepProgress 提取步骤数据来源名称与获取时间', () => {
  const progress = buildStepProgress([
    {
      step: 'market_overview',
      status: 'completed',
      source: 'live',
      confidence: 'high',
      message: '',
      llmCalls: 0,
      data: {
        sourceName: 'OKData · 亚马逊商品搜索（amazon.products.search）',
        fetchedAt: '2026-12-26T06:38:08Z'
      }
    },
    {
      step: 'trend',
      status: 'skipped',
      source: 'none',
      confidence: null,
      message: '未选择该分析维度',
      llmCalls: 0,
      data: {}
    }
  ])
  assert.equal(progress.rows[0].sourceName, 'OKData · 亚马逊商品搜索（amazon.products.search）')
  assert.equal(progress.rows[0].fetchedAt, '2026-12-26T06:38:08Z')
  assert.equal(progress.rows[1].statusLabel, '已跳过')
  assert.equal(progress.rows[1].sourceName, '')
})

test('buildOverseasBlocks 格式化海外补充数据块与商品行', () => {
  const blocks = buildOverseasBlocks({
    overseas: {
      available: true,
      blocks: [
        {
          key: 'walmart_search',
          label: 'Walmart 商品搜索',
          source: 'live',
          sourceName: 'Walmart via okdata（walmart.products.search）',
          fetchedAt: '2026-12-26T06:38:08Z',
          available: true,
          message: '',
          items: [
            {
              title: 'Camp Coffee Kettle',
              url: 'https://walmart.example/1',
              price: 25,
              currency: 'USD',
              rating: 4.7,
              sold: 120,
              reviews: 20,
              shop: 'CampCo'
            }
          ]
        },
        {
          key: 'ebay_sold',
          label: 'eBay 近 7 天已售',
          source: 'fallback',
          sourceName: 'eBay via okdata（ebay.products.sold.list）',
          fetchedAt: '2026-12-26T06:38:08Z',
          available: false,
          message: 'eBay 不可用',
          items: []
        }
      ]
    }
  })
  assert.equal(blocks.length, 2)
  assert.equal(blocks[0].label, 'Walmart 商品搜索')
  assert.equal(blocks[0].sourceLabel, '实时数据')
  assert.equal(blocks[0].sourceTagType, 'success')
  assert.equal(blocks[0].sourceName, 'Walmart via okdata（walmart.products.search）')
  assert.equal(blocks[0].items[0].title, 'Camp Coffee Kettle')
  assert.equal(blocks[0].items[0].hasUrl, true)
  assert.equal(blocks[0].items[0].rating, '4.7')
  assert.equal(blocks[0].items[0].sold, '120')
  assert.equal(blocks[1].available, false)
  assert.equal(blocks[1].sourceLabel, '兜底数据')
  assert.deepEqual(buildOverseasBlocks(null), [])
  assert.deepEqual(buildOverseasBlocks({}), [])
})
