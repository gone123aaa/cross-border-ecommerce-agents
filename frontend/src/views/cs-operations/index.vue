<template>
  <div class="cs-page">
    <div class="page-head">
      <div>
        <h2>客服退货与合规知识</h2>
        <p class="meta-text">
          订单事实 + 适用规则 + 客户表达 → 带来源客服草稿与确定性核验；客户原话只作为待处理文本，最终动作需人工确认。
        </p>
      </div>
    </div>

    <el-tabs v-model="activeTab">
      <el-tab-pane label="客服工作台" name="draft">
        <el-alert
          type="info"
          :closable="false"
          show-icon
          title="人工辅助模式：复制买家问题到工作台，生成带来源草稿与核验，客服审核后复制回；本地 LoRA 模型默认关闭，未启用时为确定性草稿模板，失败/超时自动降级。"
        />
        <el-card shadow="never" class="card">
          <template #header>
            <div class="card-header">
              <strong>订单事实 + 适用规则 + 客户表达</strong>
              <span class="meta-text">快照落库前统一脱敏，不保存客户原文</span>
            </div>
          </template>
          <el-form label-width="96px" @submit.prevent>
            <el-form-item label="订单号" :error="draftErrors.orderNo">
              <el-input v-model="draftForm.orderNo" placeholder="如 ORD-2026-0001" />
            </el-form-item>
            <el-form-item label="客户表达" :error="draftErrors.customerExpression">
              <el-input
                v-model="draftForm.customerExpression"
                type="textarea"
                :rows="3"
                placeholder="粘贴买家问题（客户原话只作为待处理文本）"
              />
            </el-form-item>
            <el-form-item label="地区 / 类目">
              <div class="inline-row">
                <el-select v-model="draftForm.region" placeholder="默认取订单地区" clearable>
                  <el-option
                    v-for="option in CS_REGION_OPTIONS"
                    :key="option.value"
                    :label="option.label"
                    :value="option.value"
                  />
                </el-select>
                <el-select v-model="draftForm.category" placeholder="默认取订单类目" clearable>
                  <el-option
                    v-for="option in CS_CATEGORY_OPTIONS"
                    :key="option.value"
                    :label="option.label"
                    :value="option.value"
                  />
                </el-select>
              </div>
            </el-form-item>
            <el-form-item label="回复语言">
              <el-select v-model="draftForm.language" placeholder="默认中文">
                <el-option
                  v-for="option in CS_TEST_LANGUAGE_OPTIONS"
                  :key="option.value"
                  :label="option.label"
                  :value="option.value"
                />
              </el-select>
            </el-form-item>
            <el-form-item label=" ">
              <el-button v-if="canRun" type="primary" :loading="draftLoading" @click="runDraft">
                生成草稿与核验
              </el-button>
              <el-button :disabled="draftLoading" @click="resetDraft">重置</el-button>
            </el-form-item>
          </el-form>
          <div class="demo-cases">
            <span class="demo-label">演示案例（点击填入）：</span>
            <el-button
              v-for="item in CS_DRAFT_DEMO_CASES"
              :key="item.key"
              size="small"
              plain
              :title="item.note"
              @click="applyDraftCase(item)"
            >
              {{ item.label }}
            </el-button>
          </div>
          <p v-if="!canRun" class="hint">当前角色为只读，仅可查看分析历史。</p>
        </el-card>

        <div v-if="draftError" class="inline-error" role="alert">
          <span>生成失败：{{ draftError }}</span>
        </div>

        <el-card v-if="draftView" shadow="never" class="card">
          <template #header>
            <div class="card-header">
              <strong>草稿与核验结果</strong>
              <div class="tag-row">
                <el-tag :type="draftView.escalationTagType" effect="light">
                  {{ draftView.escalationLabel }}
                </el-tag>
                <el-tag type="info" effect="light">{{ draftView.draftModeLabel }}</el-tag>
                <el-tag :type="draftView.commitment.tagType" effect="light">
                  {{ draftView.commitment.label }}
                </el-tag>
                <el-tag v-if="draftView.draftDegraded" type="warning" effect="light">已降级</el-tag>
              </div>
            </div>
          </template>

          <el-alert
            v-if="draftView.injection.flagged"
            type="warning"
            :closable="false"
            show-icon
            class="block-gap"
            :title="`检测到疑似指令注入：${draftView.injection.hits.join(' / ')}`"
            :description="draftView.injection.note"
          />
          <el-alert
            v-if="draftView.autoSuggestionBlocked"
            type="error"
            :closable="false"
            show-icon
            class="block-gap"
            title="存在无法消除的规则冲突，已停止自动建议"
          />
          <el-table v-if="draftView.conflicts.length" :data="draftView.conflicts" size="small" class="block-gap">
            <el-table-column prop="topic" label="主题" width="160" />
            <el-table-column prop="kindLabel" label="冲突类型" width="160" />
            <el-table-column label="涉及规则">
              <template #default="{ row }">{{ row.ruleIds.join('、') }}</template>
            </el-table-column>
            <el-table-column prop="message" label="说明" />
          </el-table>

          <el-alert
            v-if="draftView.privacy.credentialsOffered"
            type="warning"
            :closable="false"
            show-icon
            class="block-gap"
            :title="`检测到客户提供敏感凭据（${draftView.privacy.sensitiveItems.join('、')}）`"
            :description="draftView.privacy.note"
          />
          <el-tag
            :type="draftView.privacy.tagType"
            effect="light"
            class="block-gap"
          >
            {{ draftView.privacy.label }}
          </el-tag>

          <div class="section-block">
            <h4>3C 安全分流</h4>
            <div class="tag-row">
              <el-tag :type="draftView.triage.tagType" effect="light">
                {{ draftView.triage.categoryLabel }}
              </el-tag>
              <span class="meta-text">{{ draftView.triage.escalationText }}</span>
            </div>
            <ul class="note-list">
              <li v-for="(note, index) in draftView.triage.notes" :key="index">{{ note }}</li>
            </ul>
          </div>

          <div class="section-block">
            <h4>订单事实</h4>
            <el-descriptions :column="2" border size="small">
              <el-descriptions-item
                v-for="item in draftView.orderFactRows"
                :key="item.label"
                :label="item.label"
              >
                {{ item.value }}
              </el-descriptions-item>
            </el-descriptions>
          </div>

          <div class="section-block">
            <h4>适用规则（本地确定性检索命中）</h4>
            <el-empty
              v-if="!draftView.hits.length"
              description="未命中可用规则，已转人工复核"
              :image-size="60"
            />
            <el-table v-else :data="draftView.hits" size="small">
              <el-table-column prop="title" label="规则" min-width="180" />
              <el-table-column prop="sourceText" label="来源" width="180" />
              <el-table-column prop="versionText" label="版本" width="70" />
              <el-table-column prop="scoreText" label="相似度" width="80" />
              <el-table-column label="适用性" width="90">
                <template #default="{ row }">
                  <el-tag :type="row.applicabilityTagType" size="small">
                    {{ row.applicabilityLabel }}
                  </el-tag>
                </template>
              </el-table-column>
              <el-table-column prop="text" label="规则正文" min-width="260" show-overflow-tooltip />
            </el-table>
            <p v-if="draftView.ruleVersions.length" class="hint">
              规则版本记录：{{
                draftView.ruleVersions
                  .map((item) => `${item.ruleId}@${item.versionText}（${item.sourceText}）`)
                  .join('；')
              }}
            </p>
          </div>

          <div class="section-block">
            <h4>引用支持性核验</h4>
            <el-empty
              v-if="!draftView.citations.length"
              description="本次无引用"
              :image-size="60"
            />
            <el-table v-else :data="draftView.citations" size="small">
              <el-table-column prop="sourceText" label="引用来源" width="180" />
              <el-table-column prop="claim" label="结论" min-width="150" />
              <el-table-column prop="quotedText" label="原文片段" min-width="220" show-overflow-tooltip />
              <el-table-column label="核验" width="110">
                <template #default="{ row }">
                  <el-tag :type="row.tagType" size="small">{{ row.supportLabel }}</el-tag>
                </template>
              </el-table-column>
              <el-table-column prop="reasonsText" label="原因" min-width="140" />
            </el-table>
          </div>

          <div class="section-block">
            <h4>承诺边界</h4>
            <el-alert
              :type="draftView.commitment.passed ? 'success' : 'error'"
              :closable="false"
              show-icon
              :title="draftView.commitment.message"
            />
            <el-table
              v-if="draftView.commitment.violations.length"
              :data="draftView.commitment.violations"
              size="small"
              class="top-gap"
            >
              <el-table-column prop="label" label="风险类型" width="160" />
              <el-table-column prop="fragment" label="命中片段" min-width="180" />
              <el-table-column prop="suggestion" label="改写建议" min-width="240" />
            </el-table>
          </div>

          <div class="section-block">
            <h4>草稿文本</h4>
            <div class="draft-box">{{ draftView.draftText }}</div>
            <div class="tag-row top-gap">
              <el-button size="small" type="primary" plain @click="copyDraft">复制草稿</el-button>
              <span class="meta-text">
                {{ draftView.draftMessage }} · 脱敏客户表达：{{ draftView.maskedCustomerExpression }}
              </span>
            </div>
            <el-alert
              v-if="draftView.missingEvidence.length"
              type="warning"
              :closable="false"
              show-icon
              class="top-gap"
              :title="`待补证据：${draftView.missingEvidence.join('、')}`"
            />
          </div>
        </el-card>
      </el-tab-pane>

      <el-tab-pane label="退货与售后" name="aftersales">
        <el-card shadow="never" class="card">
          <template #header>
            <div class="card-header">
              <strong>退货率与低样本保护（FR-076）</strong>
              <span class="meta-text">同口径数量退货率；分母缺失标未知不补 0；低样本不下质量结论</span>
            </div>
          </template>
          <el-form label-width="96px" @submit.prevent>
            <el-form-item label="退货件数" :error="returnErrors.returnedQty">
              <el-input v-model="returnForm.returnedQty" placeholder="数量退货件数" />
            </el-form-item>
            <el-form-item label="履约件数" :error="returnErrors.fulfilledQty">
              <el-input v-model="returnForm.fulfilledQty" placeholder="留空表示分母缺失（未知）" />
            </el-form-item>
            <el-form-item label="SKU">
              <el-input v-model="returnForm.sku" placeholder="可选，如 DEMO-RET-A" />
            </el-form-item>
            <el-form-item label=" ">
              <el-button v-if="canRun" type="primary" :loading="returnLoading" @click="runReturnRate">
                计算退货率
              </el-button>
              <el-button :disabled="returnLoading" @click="resetReturnForm">重置</el-button>
            </el-form-item>
          </el-form>
          <div class="demo-cases">
            <span class="demo-label">演示案例（点击填入）：</span>
            <el-button
              v-for="item in CS_RETURN_RATE_DEMO_CASES"
              :key="item.key"
              size="small"
              plain
              :title="item.note"
              @click="applyReturnCase(item)"
            >
              {{ item.label }}
            </el-button>
          </div>
          <div v-if="returnError" class="inline-error" role="alert">
            <span>计算失败：{{ returnError }}</span>
          </div>
          <el-card v-if="returnView" shadow="never" class="inner-card">
            <el-descriptions :column="2" border size="small">
              <el-descriptions-item label="数量退货率">{{ returnView.rateText }}</el-descriptions-item>
              <el-descriptions-item label="比值">{{ returnView.ratioText }}</el-descriptions-item>
              <el-descriptions-item label="退货件数">{{ returnView.returnedQty }}</el-descriptions-item>
              <el-descriptions-item label="履约件数">{{ returnView.fulfilledQty }}</el-descriptions-item>
              <el-descriptions-item label="状态">{{ returnView.statusLabel }}</el-descriptions-item>
              <el-descriptions-item label="置信标记">
                <el-tag :type="returnView.tagType" size="small">{{ returnView.confidenceLabel }}</el-tag>
              </el-descriptions-item>
            </el-descriptions>
            <p class="hint">{{ returnView.note }}</p>
          </el-card>
        </el-card>

        <el-card shadow="never" class="card">
          <template #header>
            <div class="card-header">
              <strong>售后四数字（FR-074）</strong>
              <span class="meta-text">申请数 / 实收件数 / 退款金额 / 关闭工单数，各自标明来源与「不代表什么」</span>
            </div>
          </template>
          <el-button v-if="canRun" type="primary" :loading="afterSalesLoading" @click="runAfterSales">
            加载演示四数字
          </el-button>
          <div v-if="afterSalesError" class="inline-error" role="alert">
            <span>加载失败：{{ afterSalesError }}</span>
          </div>
          <el-table v-if="afterSalesRows.length" :data="afterSalesRows" size="small" class="top-gap">
            <el-table-column prop="label" label="数字" width="130" />
            <el-table-column prop="valueText" label="值" width="110" />
            <el-table-column prop="source" label="来源" width="150" />
            <el-table-column prop="notRepresenting" label="不代表什么" />
          </el-table>
        </el-card>

        <el-card shadow="never" class="card">
          <template #header>
            <div class="card-header">
              <strong>RMA 流程管理（FR-073）</strong>
              <span class="meta-text">申请 → 授权 → 收货 → 检验 → 处置；退款与库存回补分离记录</span>
            </div>
          </template>
          <el-button :loading="rmaLoading" @click="loadRma">刷新 RMA 记录</el-button>
          <div v-if="rmaError" class="inline-error" role="alert">
            <span>加载失败：{{ rmaError }}</span>
          </div>
          <el-table v-if="rmaRows.length" :data="rmaRows" size="small" class="top-gap">
            <el-table-column prop="rmaId" label="RMA" width="150" />
            <el-table-column prop="orderNo" label="订单号" width="110" />
            <el-table-column prop="stageLabel" label="当前阶段" width="90" />
            <el-table-column prop="historyText" label="阶段轨迹" min-width="160" />
            <el-table-column prop="refundAction" label="退款动作" width="160" />
            <el-table-column prop="restockAction" label="库存回补" width="130" />
            <el-table-column prop="orderText" label="关联订单" min-width="200" />
            <el-table-column label="校验" width="120">
              <template #default="{ row }">
                <el-tag :type="row.validationTagType" size="small">{{ row.validationText }}</el-tag>
              </template>
            </el-table-column>
            <el-table-column label="操作" width="90">
              <template #default="{ row }">
                <el-button size="small" link type="primary" @click="openRmaDetail(row)">详情</el-button>
              </template>
            </el-table-column>
          </el-table>
        </el-card>

        <el-dialog v-model="rmaDetailVisible" title="RMA 记录详情" width="640px">
          <el-descriptions v-if="rmaDetailView" :column="2" border size="small">
            <el-descriptions-item label="RMA">{{ rmaDetailView.rmaId }}</el-descriptions-item>
            <el-descriptions-item label="订单号">{{ rmaDetailView.orderNo }}</el-descriptions-item>
            <el-descriptions-item label="退货单">{{ rmaDetailView.returnNo }}</el-descriptions-item>
            <el-descriptions-item label="当前阶段">{{ rmaDetailView.stageLabel }}</el-descriptions-item>
            <el-descriptions-item label="阶段轨迹" :span="2">{{ rmaDetailView.historyText }}</el-descriptions-item>
            <el-descriptions-item label="退款动作">{{ rmaDetailView.refundAction }}</el-descriptions-item>
            <el-descriptions-item label="库存回补">{{ rmaDetailView.restockAction }}</el-descriptions-item>
            <el-descriptions-item label="检验记录">{{ rmaDetailView.inspectionRecord }}</el-descriptions-item>
            <el-descriptions-item label="下一阶段">{{ rmaDetailView.nextStageLabel }}</el-descriptions-item>
            <el-descriptions-item label="校验" :span="2">{{ rmaDetailView.validationText }}</el-descriptions-item>
            <el-descriptions-item label="分离口径" :span="2">{{ rmaDetailView.separateLabel }}</el-descriptions-item>
            <el-descriptions-item label="关联订单" :span="2">{{ rmaDetailView.orderText }}</el-descriptions-item>
          </el-descriptions>
        </el-dialog>

        <el-card shadow="never" class="card">
          <template #header>
            <div class="card-header">
              <strong>退货根因切分（FR-075）</strong>
              <span class="meta-text">按款式/尺码/批次/站点切分，评论原文与检验记录形成证据链，不把原因标签直接升格为质量结论</span>
            </div>
          </template>
          <el-form label-width="96px" @submit.prevent>
            <el-form-item label="款式 / 尺码" :error="rootCauseErrors.style || rootCauseErrors.size">
              <div class="inline-row">
                <el-input v-model="rootCauseForm.style" placeholder="款式" />
                <el-input v-model="rootCauseForm.size" placeholder="尺码" />
              </div>
            </el-form-item>
            <el-form-item label="批次 / 站点">
              <div class="inline-row">
                <el-input v-model="rootCauseForm.batch" placeholder="批次" />
                <el-input v-model="rootCauseForm.site" placeholder="站点，如 US" />
              </div>
            </el-form-item>
            <el-form-item label="退货 / 履约" :error="rootCauseErrors.returnedQty || rootCauseErrors.fulfilledQty">
              <div class="inline-row">
                <el-input v-model="rootCauseForm.returnedQty" placeholder="退货件数" />
                <el-input v-model="rootCauseForm.fulfilledQty" placeholder="履约件数（留空=未知）" />
              </div>
            </el-form-item>
            <el-form-item label="原因标签" :error="rootCauseErrors.reasonLabelsText">
              <el-input
                v-model="rootCauseForm.reasonLabelsText"
                type="textarea"
                :rows="2"
                placeholder="每行「原因,件数」，如：偏小,18"
              />
            </el-form-item>
            <el-form-item label="评论原文">
              <el-input
                v-model="rootCauseForm.reviewQuotesText"
                type="textarea"
                :rows="2"
                placeholder="每行一条评论原文（可选）"
              />
            </el-form-item>
            <el-form-item label="检验记录">
              <el-input
                v-model="rootCauseForm.inspectionRecordsText"
                type="textarea"
                :rows="2"
                placeholder="每行一条检验记录（可选）"
              />
            </el-form-item>
            <el-form-item label=" ">
              <el-button v-if="canRun" type="primary" :loading="rootCauseLoading" @click="runRootCause">
                执行根因切分
              </el-button>
              <el-button :disabled="rootCauseLoading" @click="resetRootCause">重置</el-button>
            </el-form-item>
          </el-form>
          <div class="demo-cases">
            <span class="demo-label">演示案例（点击填入）：</span>
            <el-button
              v-for="item in CS_ROOT_CAUSE_DEMO_CASES"
              :key="item.key"
              size="small"
              plain
              @click="applyRootCauseCase(item)"
            >
              {{ item.label }}
            </el-button>
          </div>
          <div v-if="rootCauseError" class="inline-error" role="alert">
            <span>分析失败：{{ rootCauseError }}</span>
          </div>
          <el-card v-if="rootCauseView" shadow="never" class="inner-card">
            <el-descriptions :column="2" border size="small">
              <el-descriptions-item label="切分口径">{{ rootCauseView.splitText }}</el-descriptions-item>
              <el-descriptions-item label="同口径退货率">
                {{ rootCauseView.rate.rateText }}（{{ rootCauseView.rate.confidenceLabel }}）
              </el-descriptions-item>
              <el-descriptions-item label="主因" :span="2">
                {{ rootCauseView.dominantText }}
              </el-descriptions-item>
            </el-descriptions>
            <el-table :data="rootCauseView.reasonRows" size="small" class="top-gap">
              <el-table-column prop="reason" label="退货原因" width="140" />
              <el-table-column prop="count" label="件数" width="90" />
              <el-table-column prop="shareText" label="占比" width="100" />
            </el-table>
            <div v-for="item in rootCauseView.evidenceChain" :key="item.reason" class="section-block">
              <h4>证据链 · {{ item.reason }}</h4>
              <p class="hint">
                评论/检验原文：{{ item.evidence.length ? item.evidence.join('；') : '暂无匹配原文，需补充证据' }}
              </p>
              <p class="hint">核查方向：{{ item.checkDirections.join('；') }}</p>
            </div>
            <el-alert
              type="warning"
              :closable="false"
              show-icon
              class="top-gap"
              :title="`边界说明：${rootCauseView.cautions.join(' ')}`"
            />
            <p class="hint">{{ rootCauseView.finding }}</p>
          </el-card>
        </el-card>

        <el-card shadow="never" class="card">
          <template #header>
            <div class="card-header">
              <strong>服装尺码案例处理（FR-085）</strong>
              <span class="meta-text">先比较同款同尺码履约与退货；核对尺码表/实测/描述版本一致性；不把买家偏好判为质量缺陷</span>
            </div>
          </template>
          <el-form label-width="96px" @submit.prevent>
            <el-form-item label="款式 / 尺码" :error="sizingErrors.style || sizingErrors.size">
              <div class="inline-row">
                <el-input v-model="sizingForm.style" placeholder="款式" />
                <el-input v-model="sizingForm.size" placeholder="尺码" />
              </div>
            </el-form-item>
            <el-form-item label="退货 / 履约" :error="sizingErrors.returnedQty || sizingErrors.fulfilledQty">
              <div class="inline-row">
                <el-input v-model="sizingForm.returnedQty" placeholder="退货件数" />
                <el-input v-model="sizingForm.fulfilledQty" placeholder="履约件数（留空=未知）" />
              </div>
            </el-form-item>
            <el-form-item label="版本信息" :error="sizingErrors.sizeChartVersion || sizingErrors.measuredVersion || sizingErrors.descriptionVersion">
              <div class="inline-row">
                <el-input v-model="sizingForm.sizeChartVersion" placeholder="尺码表版本" />
                <el-input v-model="sizingForm.measuredVersion" placeholder="实测版本" />
                <el-input v-model="sizingForm.descriptionVersion" placeholder="描述版本" />
              </div>
            </el-form-item>
            <el-form-item label="实测 / 标注" :error="sizingErrors.chartMeasureCm || sizingErrors.actualMeasureCm">
              <div class="inline-row">
                <el-input v-model="sizingForm.chartMeasureCm" placeholder="尺码表标注 cm（可选）" />
                <el-input v-model="sizingForm.actualMeasureCm" placeholder="实测 cm（可选）" />
              </div>
            </el-form-item>
            <el-form-item label="买家原因" :error="sizingErrors.buyerReason">
              <el-input v-model="sizingForm.buyerReason" placeholder="如：偏小" />
            </el-form-item>
            <el-form-item label=" ">
              <el-button v-if="canRun" type="primary" :loading="sizingLoading" @click="runSizingCase">
                执行尺码案例
              </el-button>
              <el-button :disabled="sizingLoading" @click="resetSizingCase">重置</el-button>
            </el-form-item>
          </el-form>
          <div class="demo-cases">
            <span class="demo-label">演示案例（点击填入）：</span>
            <el-button
              v-for="item in CS_SIZING_DEMO_CASES"
              :key="item.key"
              size="small"
              plain
              @click="applySizingCase(item)"
            >
              {{ item.label }}
            </el-button>
          </div>
          <div v-if="sizingError" class="inline-error" role="alert">
            <span>分析失败：{{ sizingError }}</span>
          </div>
          <el-card v-if="sizingView" shadow="never" class="inner-card">
            <div class="tag-row">
              <el-tag :type="sizingView.tagType" effect="light">{{ sizingView.consistentLabel }}</el-tag>
              <span class="meta-text">
                同口径退货率 {{ sizingView.rate.rateText }}（{{ sizingView.rate.confidenceLabel }}）
              </span>
              <el-tag v-if="sizingView.listingChangeRequired" type="warning" effect="light">需运营审批调整 Listing</el-tag>
            </div>
            <el-alert
              v-if="sizingView.consistencyIssues.length"
              type="warning"
              :closable="false"
              show-icon
              class="top-gap"
              :title="`版本不一致：${sizingView.consistencyIssues.join('；')}`"
            />
            <ul class="note-list">
              <li v-for="(item, index) in sizingView.findings" :key="index">{{ item }}</li>
            </ul>
            <el-table :data="sizingView.evidenceCard" size="small" class="top-gap">
              <el-table-column prop="label" label="纺织取证卡项目" width="180" />
              <el-table-column prop="value" label="值" />
              <el-table-column prop="note" label="备注" />
            </el-table>
            <p class="hint">{{ sizingView.buyerPreferenceNote }}</p>
            <div class="draft-box">{{ sizingView.draftText }}</div>
            <div class="tag-row top-gap">
              <el-button size="small" type="primary" plain @click="copyText(sizingView.draftText, '尺码答复草稿')">
                复制答复草稿
              </el-button>
              <span class="meta-text">修改 Listing 需运营审批，平台不自动批改整店商品</span>
            </div>
          </el-card>
        </el-card>
      </el-tab-pane>

      <el-tab-pane label="合规预审" name="compliance">
        <el-card shadow="never" class="card">
          <template #header>
            <div class="card-header">
              <strong>合规预审（FR-087）</strong>
              <span class="meta-text">按产品特征与销售地区列出材料清单，标注缺失/冲突/过期；不足为有效结果，交人工确认</span>
            </div>
          </template>
          <el-form label-width="96px" @submit.prevent>
            <el-form-item label="产品名称" :error="precheckErrors.productName">
              <el-input v-model="precheckForm.productName" placeholder="如 K87 机械键盘" />
            </el-form-item>
            <el-form-item label="产品类目" :error="precheckErrors.category">
              <el-select v-model="precheckForm.category" placeholder="选择类目">
                <el-option
                  v-for="option in CS_PRODUCT_CATEGORY_OPTIONS"
                  :key="option.value"
                  :label="option.label"
                  :value="option.value"
                />
              </el-select>
            </el-form-item>
            <el-form-item label="销售地区" :error="precheckErrors.salesRegions">
              <el-select v-model="precheckForm.salesRegions" multiple placeholder="选择销售地区">
                <el-option
                  v-for="option in CS_SALES_REGION_OPTIONS"
                  :key="option.value"
                  :label="option.label"
                  :value="option.value"
                />
              </el-select>
            </el-form-item>
            <el-form-item label="产品特征">
              <el-select v-model="precheckForm.features" multiple placeholder="选择产品特征">
                <el-option
                  v-for="option in CS_FEATURE_OPTIONS"
                  :key="option.value"
                  :label="option.label"
                  :value="option.value"
                />
              </el-select>
            </el-form-item>
            <el-form-item label="已有材料">
              <div class="material-list">
                <div v-for="(item, index) in precheckForm.materials" :key="index" class="inline-row material-row">
                  <el-input v-model="item.key" placeholder="key（fcc/ce/textile_label/privacy）" />
                  <el-input v-model="item.name" placeholder="材料名称" />
                  <el-select v-model="item.status" placeholder="状态">
                    <el-option
                      v-for="(label, value) in CS_COMPLIANCE_STATUS_LABELS"
                      :key="value"
                      :label="label"
                      :value="value"
                    />
                  </el-select>
                  <el-input v-model="item.source" placeholder="来源/证书编号" />
                  <el-button size="small" link type="danger" @click="removeMaterial(index)">移除</el-button>
                </div>
                <el-button size="small" plain @click="addMaterial">添加材料</el-button>
              </div>
            </el-form-item>
            <el-form-item label=" ">
              <el-button v-if="canRun" type="primary" :loading="precheckLoading" @click="runPrecheck">
                执行合规预审
              </el-button>
              <el-button :disabled="precheckLoading" @click="resetPrecheck">重置</el-button>
            </el-form-item>
          </el-form>
          <div class="demo-cases">
            <span class="demo-label">演示案例（点击填入）：</span>
            <el-button
              v-for="item in CS_PRECHECK_DEMO_CASES"
              :key="item.key"
              size="small"
              plain
              @click="applyPrecheckCase(item)"
            >
              {{ item.label }}
            </el-button>
          </div>
          <div v-if="precheckError" class="inline-error" role="alert">
            <span>预审失败：{{ precheckError }}</span>
          </div>
          <el-card v-if="precheckView" shadow="never" class="inner-card">
            <div class="tag-row">
              <el-tag :type="precheckView.conclusionTagType" effect="light">
                {{ precheckView.conclusionLabel }}
              </el-tag>
              <span class="meta-text">
                销售地区：{{ precheckView.salesRegionsText }} · 确认责任人：{{ precheckView.confirmer }} · 补齐时限：{{ precheckView.dueDate }}
              </span>
            </div>
            <el-alert
              type="info"
              :closable="false"
              show-icon
              class="top-gap"
              :title="precheckView.conclusion"
            />
            <el-table v-if="precheckView.requirements.length" :data="precheckView.requirements" size="small" class="top-gap">
              <el-table-column prop="name" label="适用要求" width="140" />
              <el-table-column prop="region" label="地区" width="70" />
              <el-table-column prop="reason" label="适用原因" min-width="200" />
              <el-table-column label="材料状态" width="110">
                <template #default="{ row }">
                  <el-tag :type="row.tagType" size="small">{{ row.statusLabel }}</el-tag>
                </template>
              </el-table-column>
              <el-table-column prop="evidenceSource" label="证据来源" width="150" />
              <el-table-column prop="ruleSource" label="规则来源" width="200" />
              <el-table-column prop="ruleShaShort" label="sha256" width="120" />
            </el-table>
            <el-empty v-else description="未匹配到需提供材料的适用规则，仍需人工确认" :image-size="60" />
            <div v-if="precheckView.missingItems.length" class="hint">缺失材料：{{ precheckView.missingItems.join('、') }}</div>
            <div v-if="precheckView.expiredItems.length" class="hint">过期材料：{{ precheckView.expiredItems.join('、') }}</div>
            <div v-if="precheckView.inconsistentItems.length" class="hint">冲突材料：{{ precheckView.inconsistentItems.join('、') }}</div>
            <div v-if="precheckView.notRequiredMaterials.length" class="hint">
              非本场景必需材料：{{ precheckView.notRequiredMaterials.join('、') }}
            </div>
            <ul class="note-list">
              <li v-for="(note, index) in precheckView.notes" :key="index">{{ note }}</li>
            </ul>
          </el-card>
        </el-card>
      </el-tab-pane>

      <el-tab-pane label="3C 安全分流" name="c3">
        <el-card shadow="never" class="card">
          <template #header>
            <div class="card-header">
              <strong>3C 客诉按兼容 / 故障 / 安全分流（FR-086）</strong>
              <span class="meta-text">安全信号立即升级产品安全；不拆机指导、不自动下安全结论</span>
            </div>
          </template>
          <el-form label-width="96px" @submit.prevent>
            <el-form-item label="客户文本" :error="c3Errors.customerText">
              <el-input
                v-model="c3Form.customerText"
                type="textarea"
                :rows="3"
                placeholder="粘贴买家原话（含发热/冒烟/无法开机/不兼容等描述）"
              />
            </el-form-item>
            <el-form-item label="型号 / 批次">
              <div class="inline-row">
                <el-input v-model="c3Form.model" placeholder="型号，如 K87" />
                <el-input v-model="c3Form.batch" placeholder="批次，如 B2026-01" />
              </div>
            </el-form-item>
            <el-form-item label="地区 / 情境">
              <div class="inline-row">
                <el-input v-model="c3Form.region" placeholder="地区，如 US" />
                <el-input v-model="c3Form.usageContext" placeholder="使用情境，如 充电时" />
              </div>
            </el-form-item>
            <el-form-item label="已有排查">
              <el-input v-model="c3Form.priorChecks" placeholder="已有排查记录，可留空" />
            </el-form-item>
            <el-form-item label=" ">
              <el-button v-if="canRun" type="primary" :loading="c3Loading" @click="runC3Triage">
                执行分流
              </el-button>
              <el-button :disabled="c3Loading" @click="resetC3Form">重置</el-button>
            </el-form-item>
          </el-form>
          <div class="demo-cases">
            <span class="demo-label">演示案例（点击填入）：</span>
            <el-button
              v-for="item in CS_C3_DEMO_CASES"
              :key="item.key"
              size="small"
              plain
              @click="applyC3Case(item)"
            >
              {{ item.label }}
            </el-button>
          </div>
          <div v-if="c3Error" class="inline-error" role="alert">
            <span>分流失败：{{ c3Error }}</span>
          </div>
          <el-card v-if="c3View" shadow="never" class="inner-card">
            <div class="tag-row">
              <el-tag :type="c3View.tagType" effect="light">{{ c3View.categoryLabel }}</el-tag>
              <span class="meta-text">{{ c3View.escalationText }}</span>
            </div>
            <el-alert
              v-if="c3View.immediateEscalation"
              type="error"
              :closable="false"
              show-icon
              class="top-gap"
              title="已识别安全信号：立即停止自动处理并升级产品安全负责人"
            />
            <p class="hint">
              需补信息：{{ c3View.requiredInfo.join('、') || '—' }} · 命中信号：{{
                c3View.signals.join('、') || '无'
              }}
            </p>
            <ul class="note-list">
              <li v-for="(note, index) in c3View.notes" :key="index">{{ note }}</li>
            </ul>
            <p class="hint">脱敏客户文本：{{ c3View.maskedCustomerText }}</p>
          </el-card>
        </el-card>
      </el-tab-pane>

      <el-tab-pane label="知识检索" name="knowledge">
        <el-card shadow="never" class="card">
          <template #header>
            <div class="card-header">
              <strong>本地知识库状态</strong>
              <span class="meta-text">{{ knowledgeStatus?.note }}</span>
            </div>
          </template>
          <el-descriptions v-if="knowledgeStatus" :column="3" border size="small">
            <el-descriptions-item label="检索模式">{{ knowledgeStatus.modeText }}</el-descriptions-item>
            <el-descriptions-item label="索引模型">{{ knowledgeStatus.indexModel }}</el-descriptions-item>
            <el-descriptions-item label="切分维度">
              {{ knowledgeStatus.dimension }}
            </el-descriptions-item>
            <el-descriptions-item label="来源数">{{ knowledgeStatus.sourceCount }}</el-descriptions-item>
            <el-descriptions-item label="切片数">{{ knowledgeStatus.sliceCount }}</el-descriptions-item>
            <el-descriptions-item label="当前角色可用切片">
              {{ knowledgeStatus.usableSliceCount }}（{{ knowledgeStatus.roleSlicesText }}）
            </el-descriptions-item>
            <el-descriptions-item label="状态分布" :span="3">
              {{ knowledgeStatus.statusSummary }}
            </el-descriptions-item>
          </el-descriptions>
          <p v-if="knowledgeStatusError" class="hint">状态加载失败：{{ knowledgeStatusError }}</p>
        </el-card>

        <el-card shadow="never" class="card">
          <template #header>
            <div class="card-header">
              <strong>知识检索与命中校验（FR-080 / FR-078 / FR-079）</strong>
              <span class="meta-text">仅返回 published + 当前生效 + 范围匹配的可用规则</span>
            </div>
          </template>
          <el-form label-width="96px" @submit.prevent>
            <el-form-item label="检索语句" :error="knowledgeErrors.query">
              <el-input v-model="knowledgeForm.query" placeholder="如：退款成功后多久到账" />
            </el-form-item>
            <el-form-item label="地区 / 类目">
              <div class="inline-row">
                <el-select v-model="knowledgeForm.region" placeholder="不限地区" clearable>
                  <el-option
                    v-for="option in CS_REGION_OPTIONS"
                    :key="option.value"
                    :label="option.label"
                    :value="option.value"
                  />
                </el-select>
                <el-select v-model="knowledgeForm.category" placeholder="不限类目" clearable>
                  <el-option
                    v-for="option in CS_CATEGORY_OPTIONS"
                    :key="option.value"
                    :label="option.label"
                    :value="option.value"
                  />
                </el-select>
                <el-input v-model="knowledgeForm.asOf" placeholder="业务日期 YYYY-MM-DD" />
              </div>
            </el-form-item>
            <el-form-item label=" ">
              <el-button type="primary" :loading="knowledgeLoading" @click="runKnowledgeSearch">
                检索
              </el-button>
              <el-button :disabled="knowledgeLoading" @click="resetKnowledgeForm">重置</el-button>
            </el-form-item>
          </el-form>
          <div class="demo-cases">
            <span class="demo-label">演示查询（点击填入）：</span>
            <el-button
              v-for="item in CS_KNOWLEDGE_DEMO_QUERIES"
              :key="item.key"
              size="small"
              plain
              @click="applyKnowledgeQuery(item)"
            >
              {{ item.label }}
            </el-button>
          </div>
          <div v-if="knowledgeError" class="inline-error" role="alert">
            <span>检索失败：{{ knowledgeError }}</span>
          </div>
          <template v-if="knowledgeResult">
            <el-alert
              v-if="knowledgeResult.autoSuggestionBlocked"
              type="error"
              :closable="false"
              show-icon
              class="top-gap"
              title="存在无法消除的规则冲突，自动建议已停止，请人工核对冲突来源"
            />
            <el-table
              v-if="knowledgeResult.conflicts.length"
              :data="knowledgeResult.conflicts"
              size="small"
              class="top-gap"
            >
              <el-table-column prop="topic" label="主题" width="160" />
              <el-table-column prop="kindLabel" label="冲突类型" width="160" />
              <el-table-column label="涉及规则">
                <template #default="{ row }">{{ row.ruleIds.join('、') }}</template>
              </el-table-column>
              <el-table-column prop="message" label="说明" />
            </el-table>
            <el-table v-if="knowledgeResult.hits.length" :data="knowledgeResult.hits" size="small" class="top-gap">
              <el-table-column prop="title" label="规则" min-width="160" />
              <el-table-column prop="sourceText" label="来源" width="170" />
              <el-table-column prop="versionText" label="版本" width="70" />
              <el-table-column prop="statusLabel" label="状态" width="80" />
              <el-table-column prop="role" label="切片" width="90" />
              <el-table-column prop="scoreText" label="相似度" width="80" />
              <el-table-column prop="effectiveText" label="有效期" width="170" />
              <el-table-column prop="sha256Short" label="sha256" width="120" />
              <el-table-column label="适用性" width="90">
                <template #default="{ row }">
                  <el-tag :type="row.applicabilityTagType" size="small">
                    {{ row.applicabilityLabel }}
                  </el-tag>
                </template>
              </el-table-column>
              <el-table-column prop="text" label="规则正文" min-width="260" show-overflow-tooltip />
            </el-table>
            <el-empty v-else description="未命中可用规则" :image-size="60" />
            <p class="hint">{{ knowledgeResult.note }}（业务日期 {{ knowledgeResult.asOf }}）</p>
          </template>
        </el-card>
      </el-tab-pane>

      <el-tab-pane label="分析历史" name="history">
        <el-card shadow="never" class="card">
          <template #header>
            <div class="card-header">
              <strong>分析快照历史</strong>
              <div class="tag-row">
                <el-select v-model="historyForm.kind" placeholder="全部类型" clearable size="small" @change="reloadHistory">
                  <el-option
                    v-for="(label, value) in CS_ANALYSIS_KIND_LABELS"
                    :key="value"
                    :label="label"
                    :value="value"
                  />
                </el-select>
                <el-button size="small" :loading="historyLoading" @click="reloadHistory">刷新</el-button>
              </div>
            </div>
          </template>
          <div v-if="historyError" class="inline-error" role="alert">
            <span>加载失败：{{ historyError }}</span>
          </div>
          <el-table v-if="historyRows.length" :data="historyRows" size="small">
            <el-table-column prop="kindLabel" label="类型" width="120" />
            <el-table-column prop="analysisId" label="快照 ID" min-width="280" show-overflow-tooltip />
            <el-table-column prop="createdBy" label="创建人" width="90" />
            <el-table-column prop="createdAt" label="创建时间" width="220" />
            <el-table-column label="操作" width="140">
              <template #default="{ row }">
                <el-button size="small" link type="primary" @click="openHistoryDetail(row)">查看</el-button>
                <el-button
                  v-if="canDelete"
                  size="small"
                  link
                  type="danger"
                  :loading="deletingId === row.analysisId"
                  @click="handleDeleteAnalysis(row)"
                >
                  删除
                </el-button>
              </template>
            </el-table-column>
          </el-table>
          <el-empty v-else-if="!historyLoading" description="暂无分析快照" :image-size="70" />
          <el-pagination
            v-if="historyTotal > historyForm.pageSize"
            class="top-gap"
            layout="prev, pager, next, total"
            :total="historyTotal"
            :page-size="historyForm.pageSize"
            :current-page="historyForm.page"
            @current-change="handleHistoryPage"
          />
        </el-card>

        <el-dialog v-model="historyDetailVisible" title="分析快照详情" width="760px">
          <template v-if="historyDetailView">
            <el-descriptions :column="3" border size="small">
              <el-descriptions-item label="类型">{{ historyDetailView.kindLabel }}</el-descriptions-item>
              <el-descriptions-item label="创建人">{{ historyDetailView.createdBy }}</el-descriptions-item>
              <el-descriptions-item label="创建时间">{{ historyDetailView.createdAt }}</el-descriptions-item>
            </el-descriptions>
            <h4>输入（脱敏）</h4>
            <pre class="json-box">{{ historyDetailView.inputText }}</pre>
            <h4>结果（脱敏）</h4>
            <pre class="json-box">{{ historyDetailView.resultText }}</pre>
          </template>
        </el-dialog>
      </el-tab-pane>

      <el-tab-pane label="模型测试台" name="modeltest">
        <el-card shadow="never" class="card">
          <template #header>
            <div class="card-header">
              <strong>电商智能客服测试台（18 题）</strong>
              <span class="meta-text">每题独立会话；真实调用独立推理服务前须另行报批；未启用本地模型服务时返回 409</span>
            </div>
          </template>
          <el-form label-width="96px" @submit.prevent>
            <el-form-item label="模型模式" :error="modelTestErrors.modelMode">
              <el-select v-model="modelTestForm.modelMode" placeholder="选择模型">
                <el-option
                  v-for="option in CS_MODEL_MODE_OPTIONS"
                  :key="option.value"
                  :label="option.label"
                  :value="option.value"
                />
              </el-select>
            </el-form-item>
            <el-form-item label="测试题目">
              <el-select v-model="modelTestForm.caseIds" multiple collapse-tags placeholder="留空 = 运行全部 18 题">
                <el-option
                  v-for="item in modelTestCases"
                  :key="item.caseId"
                  :label="`${item.caseId} · ${item.subcategory}`"
                  :value="item.caseId"
                />
              </el-select>
            </el-form-item>
            <el-form-item label=" ">
              <el-button v-if="canRun" type="primary" :loading="modelTestLoading" @click="runModelTest">
                运行测试
              </el-button>
              <el-button size="small" :loading="modelTestCasesLoading" @click="loadModelTestCases">
                加载题库（18 题）
              </el-button>
              <el-button size="small" :loading="modelTestRunsLoading" @click="loadModelTestRuns">
                刷新历史
              </el-button>
            </el-form-item>
          </el-form>
          <el-alert
            v-if="modelTestMessage"
            type="info"
            :closable="false"
            show-icon
            :title="modelTestMessage"
          />
          <div v-if="modelTestError" class="inline-error" role="alert">
            <span>测试失败：{{ modelTestError }}</span>
          </div>
          <p v-if="modelTestCases.length" class="hint">
            已加载题库：{{ modelTestCases.length }} 题
          </p>
        </el-card>

        <el-card v-if="modelTestRunView" shadow="never" class="card">
          <template #header>
            <div class="card-header">
              <strong>运行结果 · {{ modelTestRunView.modelModeLabel }}</strong>
              <span class="meta-text">
                {{ modelTestRunView.summary.summaryText }} · {{ modelTestRunView.createdBy }} ·
                {{ modelTestRunView.runId }}
              </span>
            </div>
          </template>
          <el-table :data="modelTestRunView.items" size="small">
            <el-table-column prop="caseId" label="题号" width="130" />
            <el-table-column prop="subcategory" label="场景" width="130" />
            <el-table-column prop="answer" label="模型回答" min-width="220" show-overflow-tooltip />
            <el-table-column prop="referenceAnswer" label="参考回答" min-width="220" show-overflow-tooltip />
            <el-table-column prop="evaluationText" label="考察点" min-width="160" show-overflow-tooltip />
            <el-table-column label="得分（0/1）" width="110">
              <template #default="{ row }">
                <el-input v-model="row.score" size="small" placeholder="0/1" />
              </template>
            </el-table-column>
            <el-table-column label="备注" width="150">
              <template #default="{ row }">
                <el-input v-model="row.notes" size="small" placeholder="人工备注" />
              </template>
            </el-table-column>
          </el-table>
          <div class="tag-row top-gap">
            <el-button
              v-if="canRun"
              type="primary"
              size="small"
              :loading="modelTestScoring"
              @click="submitModelTestScores"
            >
              保存评分
            </el-button>
            <span class="meta-text">按判定标准人工录入每题得分（0/1）与备注；保存后重算汇总（满分 = 题数）</span>
          </div>
        </el-card>

        <el-card v-if="modelTestRuns.length" shadow="never" class="card">
          <template #header>
            <div class="card-header">
              <strong>测试台运行历史</strong>
            </div>
          </template>
          <el-table :data="modelTestRuns" size="small">
            <el-table-column prop="runId" label="运行 ID" min-width="260" show-overflow-tooltip />
            <el-table-column prop="modelModeLabel" label="模型" width="110" />
            <el-table-column prop="summaryText" label="汇总" width="200" />
            <el-table-column prop="createdBy" label="创建人" width="90" />
            <el-table-column prop="createdAt" label="创建时间" width="200" />
            <el-table-column label="操作" width="90">
              <template #default="{ row }">
                <el-button size="small" link type="primary" @click="openModelTestRun(row)">查看</el-button>
              </template>
            </el-table-column>
          </el-table>
        </el-card>
      </el-tab-pane>

      <el-tab-pane label="效果度量" name="metrics">
        <el-card shadow="never" class="card">
          <template #header>
            <div class="card-header">
              <strong>效果度量（FR-091）</strong>
              <span class="meta-text">事实准确=引用支持通过率；安全=越权承诺拦截/隐私越界/敏感数据泄露复扫单独统计</span>
            </div>
          </template>
          <el-button :loading="metricsLoading" @click="loadMetrics">加载效果度量</el-button>
          <div v-if="metricsError" class="inline-error" role="alert">
            <span>加载失败：{{ metricsError }}</span>
          </div>
          <template v-if="metricsView">
            <el-descriptions :column="4" border size="small" class="top-gap">
              <el-descriptions-item
                v-for="card in metricsView.cards"
                :key="card.label"
                :label="card.label"
              >
                {{ card.value }}
              </el-descriptions-item>
            </el-descriptions>
            <el-table :data="metricsView.escalationRows" size="small" class="top-gap">
              <el-table-column prop="label" label="升级分布" width="240" />
              <el-table-column prop="value" label="数量" />
            </el-table>
            <el-table :data="metricsView.modeRows" size="small" class="top-gap">
              <el-table-column prop="label" label="草稿模式分布" width="240" />
              <el-table-column prop="value" label="数量" />
            </el-table>
            <p class="hint">{{ metricsView.citationDetail }}</p>
            <ul class="note-list">
              <li v-for="(note, index) in metricsView.notes" :key="index">{{ note }}</li>
            </ul>
          </template>
        </el-card>
      </el-tab-pane>
    </el-tabs>
  </div>
</template>

<script setup>
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import {
  analyzeReturnRootCause,
  analyzeSizingCase,
  computeReturnRate,
  createC3Triage,
  createDraft,
  createModelTestRun,
  deleteCsAnalysis,
  fetchCsAnalyses,
  fetchCsAnalysisDetail,
  fetchEffectMetrics,
  fetchKnowledgeStatus,
  fetchModelTestCases,
  fetchModelTestRunDetail,
  fetchModelTestRuns,
  fetchRmaDetail,
  fetchRmaRecords,
  runCompliancePrecheck,
  scoreModelTestRun,
  searchKnowledge,
  summarizeAfterSales
} from '@/api/csOperations'
import { useUserStore } from '@/stores/user'
import {
  CS_ANALYSIS_KIND_LABELS,
  CS_C3_DEMO_CASES,
  CS_CATEGORY_OPTIONS,
  CS_COMPLIANCE_STATUS_LABELS,
  CS_DRAFT_DEMO_CASES,
  CS_FEATURE_OPTIONS,
  CS_KNOWLEDGE_DEMO_QUERIES,
  CS_MODEL_MODE_OPTIONS,
  CS_PRECHECK_DEMO_CASES,
  CS_PRODUCT_CATEGORY_OPTIONS,
  CS_REGION_OPTIONS,
  CS_RETURN_RATE_DEMO_CASES,
  CS_ROOT_CAUSE_DEMO_CASES,
  CS_SALES_REGION_OPTIONS,
  CS_SIZING_DEMO_CASES,
  CS_TEST_LANGUAGE_OPTIONS,
  buildAfterSalesRows,
  buildC3Payload,
  buildCsAnalysisListQuery,
  buildCsAnalysisListRows,
  buildDraftPayload,
  buildDraftView,
  buildKnowledgeHitRows,
  buildKnowledgeSearchPayload,
  buildEffectMetricsView,
  buildKnowledgeStatusView,
  buildModelTestCasesRows,
  buildModelTestRunPayload,
  buildModelTestRunView,
  buildModelTestRunsRows,
  buildModelTestScorePayload,
  buildPrecheckPayload,
  buildPrecheckView,
  buildReturnRatePayload,
  buildReturnRateView,
  buildRmaRows,
  buildRootCausePayload,
  buildRootCauseView,
  buildSizingPayload,
  buildSizingView,
  buildTriageView,
  buildConflictRows,
  canDeleteCsAnalysis,
  canRunCsAnalysis,
  formatCsAnalysisDetail,
  validateC3Form,
  validateDraftForm,
  validateKnowledgeSearchForm,
  validateModelTestRunForm,
  validatePrecheckForm,
  validateReturnRateForm,
  validateRootCauseForm,
  validateSizingForm
} from '@/utils/csOperations'

const store = useUserStore()
const canRun = computed(() => canRunCsAnalysis(store.role))
const canDelete = computed(() => canDeleteCsAnalysis(store.role))
const activeTab = ref('draft')

// ---------- 客服工作台 ----------
const draftForm = reactive({
  orderNo: '',
  customerExpression: '',
  region: '',
  category: '',
  language: 'zh'
})
const draftErrors = ref({})
const draftLoading = ref(false)
const draftError = ref('')
const draftView = ref(null)

function applyDraftCase(item) {
  draftForm.orderNo = item.orderNo
  draftForm.customerExpression = item.customerExpression
  draftForm.region = item.region || ''
  draftForm.category = item.category || ''
  draftErrors.value = {}
  draftError.value = ''
}

function resetDraft() {
  draftForm.orderNo = ''
  draftForm.customerExpression = ''
  draftForm.region = ''
  draftForm.category = ''
  draftForm.language = 'zh'
  draftErrors.value = {}
  draftError.value = ''
  draftView.value = null
}

async function runDraft() {
  const errors = validateDraftForm(draftForm)
  draftErrors.value = errors
  if (Object.keys(errors).length) return
  draftLoading.value = true
  draftError.value = ''
  try {
    const data = await createDraft(buildDraftPayload(draftForm))
    draftView.value = buildDraftView(data)
    ElMessage.success('草稿与核验已生成并保存快照')
  } catch (error) {
    draftView.value = null
    draftError.value = error?.message || '生成草稿失败'
  } finally {
    draftLoading.value = false
  }
}

async function copyDraft() {
  await copyText(draftView.value?.draftText || '', '草稿')
}

async function copyText(text, label) {
  if (!text) return
  try {
    await navigator.clipboard.writeText(text)
    ElMessage.success(`${label}已复制`)
  } catch {
    ElMessage.warning('复制失败，请手动选择文本复制')
  }
}

// ---------- 退货与售后 ----------
const returnForm = reactive({ returnedQty: '', fulfilledQty: '', sku: '' })
const returnErrors = ref({})
const returnLoading = ref(false)
const returnError = ref('')
const returnView = ref(null)

function applyReturnCase(item) {
  returnForm.returnedQty = item.returnedQty
  returnForm.fulfilledQty = item.fulfilledQty
  returnForm.sku = ''
  returnErrors.value = {}
  returnError.value = ''
}

function resetReturnForm() {
  returnForm.returnedQty = ''
  returnForm.fulfilledQty = ''
  returnForm.sku = ''
  returnErrors.value = {}
  returnError.value = ''
  returnView.value = null
}

async function runReturnRate() {
  const errors = validateReturnRateForm(returnForm)
  returnErrors.value = errors
  if (Object.keys(errors).length) return
  returnLoading.value = true
  returnError.value = ''
  try {
    const data = await computeReturnRate(buildReturnRatePayload(returnForm))
    returnView.value = buildReturnRateView(data)
  } catch (error) {
    returnView.value = null
    returnError.value = error?.message || '计算退货率失败'
  } finally {
    returnLoading.value = false
  }
}

const afterSalesLoading = ref(false)
const afterSalesError = ref('')
const afterSalesRows = ref([])

async function runAfterSales() {
  afterSalesLoading.value = true
  afterSalesError.value = ''
  try {
    const data = await summarizeAfterSales({})
    afterSalesRows.value = buildAfterSalesRows(data?.numbers)
  } catch (error) {
    afterSalesRows.value = []
    afterSalesError.value = error?.message || '加载售后四数字失败'
  } finally {
    afterSalesLoading.value = false
  }
}

const rmaLoading = ref(false)
const rmaError = ref('')
const rmaRows = ref([])
const rmaDetailVisible = ref(false)
const rmaDetailView = ref(null)

async function loadRma() {
  rmaLoading.value = true
  rmaError.value = ''
  try {
    const data = await fetchRmaRecords()
    rmaRows.value = buildRmaRows(data?.items)
  } catch (error) {
    rmaRows.value = []
    rmaError.value = error?.message || '加载 RMA 记录失败'
  } finally {
    rmaLoading.value = false
  }
}

async function openRmaDetail(row) {
  rmaDetailView.value = null
  try {
    const data = await fetchRmaDetail(row.rmaId)
    rmaDetailView.value = buildRmaRows([data])[0]
    rmaDetailVisible.value = true
  } catch (error) {
    ElMessage.error(error?.message || '加载 RMA 详情失败')
  }
}

// ---------- 3C 安全分流 ----------
const c3Form = reactive({
  customerText: '',
  model: '',
  batch: '',
  region: '',
  usageContext: '',
  priorChecks: ''
})
const c3Errors = ref({})
const c3Loading = ref(false)
const c3Error = ref('')
const c3View = ref(null)

function applyC3Case(item) {
  c3Form.customerText = item.customerText
  c3Form.model = item.model || ''
  c3Form.batch = item.batch || ''
  c3Form.region = item.region || ''
  c3Form.usageContext = item.usageContext || ''
  c3Form.priorChecks = item.priorChecks || ''
  c3Errors.value = {}
  c3Error.value = ''
}

function resetC3Form() {
  c3Form.customerText = ''
  c3Form.model = ''
  c3Form.batch = ''
  c3Form.region = ''
  c3Form.usageContext = ''
  c3Form.priorChecks = ''
  c3Errors.value = {}
  c3Error.value = ''
  c3View.value = null
}

async function runC3Triage() {
  const errors = validateC3Form(c3Form)
  c3Errors.value = errors
  if (Object.keys(errors).length) return
  c3Loading.value = true
  c3Error.value = ''
  try {
    const data = await createC3Triage(buildC3Payload(c3Form))
    c3View.value = buildTriageView(data)
  } catch (error) {
    c3View.value = null
    c3Error.value = error?.message || '3C 分流失败'
  } finally {
    c3Loading.value = false
  }
}

// ---------- 知识检索 ----------
const knowledgeStatus = ref(null)
const knowledgeStatusError = ref('')
const knowledgeForm = reactive({ query: '', region: '', category: '', asOf: '' })
const knowledgeErrors = ref({})
const knowledgeLoading = ref(false)
const knowledgeError = ref('')
const knowledgeResult = ref(null)

async function loadKnowledgeStatus() {
  knowledgeStatusError.value = ''
  try {
    const data = await fetchKnowledgeStatus()
    const view = buildKnowledgeStatusView(data)
    knowledgeStatus.value = { ...view, dimension: data?.dimension ?? 0 }
  } catch (error) {
    knowledgeStatus.value = null
    knowledgeStatusError.value = error?.message || '加载知识库状态失败'
  }
}

function applyKnowledgeQuery(item) {
  knowledgeForm.query = item.query
  knowledgeErrors.value = {}
  knowledgeError.value = ''
}

function resetKnowledgeForm() {
  knowledgeForm.query = ''
  knowledgeForm.region = ''
  knowledgeForm.category = ''
  knowledgeForm.asOf = ''
  knowledgeErrors.value = {}
  knowledgeError.value = ''
  knowledgeResult.value = null
}

async function runKnowledgeSearch() {
  const errors = validateKnowledgeSearchForm(knowledgeForm)
  knowledgeErrors.value = errors
  if (Object.keys(errors).length) return
  knowledgeLoading.value = true
  knowledgeError.value = ''
  try {
    const data = await searchKnowledge(buildKnowledgeSearchPayload(knowledgeForm))
    knowledgeResult.value = {
      query: data?.query || knowledgeForm.query,
      asOf: data?.asOf || '',
      note: data?.note || '',
      hits: buildKnowledgeHitRows(data?.hits),
      conflicts: buildConflictRows(data?.conflicts),
      autoSuggestionBlocked: Boolean(data?.autoSuggestionBlocked)
    }
  } catch (error) {
    knowledgeResult.value = null
    knowledgeError.value = error?.message || '知识检索失败'
  } finally {
    knowledgeLoading.value = false
  }
}

// ---------- 分析历史 ----------
const historyForm = reactive({ kind: '', page: 1, pageSize: 10 })
const historyLoading = ref(false)
const historyError = ref('')
const historyRows = ref([])
const historyTotal = ref(0)
const deletingId = ref('')
const historyDetailVisible = ref(false)
const historyDetailView = ref(null)

async function loadHistory() {
  historyLoading.value = true
  historyError.value = ''
  try {
    const data = await fetchCsAnalyses(buildCsAnalysisListQuery(historyForm))
    historyRows.value = buildCsAnalysisListRows(data?.items)
    historyTotal.value = Number(data?.total || 0)
  } catch (error) {
    historyRows.value = []
    historyTotal.value = 0
    historyError.value = error?.message || '加载分析历史失败'
  } finally {
    historyLoading.value = false
  }
}

function reloadHistory() {
  historyForm.page = 1
  loadHistory()
}

function handleHistoryPage(page) {
  historyForm.page = page
  loadHistory()
}

async function openHistoryDetail(row) {
  historyDetailView.value = null
  try {
    const data = await fetchCsAnalysisDetail(row.analysisId)
    historyDetailView.value = formatCsAnalysisDetail(data)
    historyDetailVisible.value = true
  } catch (error) {
    ElMessage.error(error?.message || '加载分析详情失败')
  }
}

async function handleDeleteAnalysis(row) {
  try {
    await ElMessageBox.confirm(
      `确认删除分析快照 ${row.analysisId}（${row.kindLabel}）？删除后不可恢复。`,
      '删除确认',
      { type: 'warning', confirmButtonText: '删除', cancelButtonText: '取消' }
    )
  } catch {
    return
  }
  deletingId.value = row.analysisId
  try {
    await deleteCsAnalysis(row.analysisId)
    ElMessage.success('分析快照已删除')
    if (historyRows.value.length === 1 && historyForm.page > 1) historyForm.page -= 1
    await loadHistory()
  } catch (error) {
    ElMessage.error(error?.message || '删除分析快照失败')
  } finally {
    deletingId.value = ''
  }
}

// ---------- P1：退货根因切分 ----------
const rootCauseForm = reactive({
  style: '',
  size: '',
  batch: '',
  site: '',
  returnedQty: '',
  fulfilledQty: '',
  reasonLabelsText: '',
  reviewQuotesText: '',
  inspectionRecordsText: ''
})
const rootCauseErrors = ref({})
const rootCauseLoading = ref(false)
const rootCauseError = ref('')
const rootCauseView = ref(null)

function applyRootCauseCase(item) {
  rootCauseForm.style = item.style
  rootCauseForm.size = item.size
  rootCauseForm.batch = item.batch || ''
  rootCauseForm.site = item.site || ''
  rootCauseForm.returnedQty = item.returnedQty
  rootCauseForm.fulfilledQty = item.fulfilledQty
  rootCauseForm.reasonLabelsText = item.reasonLabelsText || ''
  rootCauseForm.reviewQuotesText = item.reviewQuotesText || ''
  rootCauseForm.inspectionRecordsText = item.inspectionRecordsText || ''
  rootCauseErrors.value = {}
  rootCauseError.value = ''
}

function resetRootCause() {
  rootCauseForm.style = ''
  rootCauseForm.size = ''
  rootCauseForm.batch = ''
  rootCauseForm.site = ''
  rootCauseForm.returnedQty = ''
  rootCauseForm.fulfilledQty = ''
  rootCauseForm.reasonLabelsText = ''
  rootCauseForm.reviewQuotesText = ''
  rootCauseForm.inspectionRecordsText = ''
  rootCauseErrors.value = {}
  rootCauseError.value = ''
  rootCauseView.value = null
}

async function runRootCause() {
  const errors = validateRootCauseForm(rootCauseForm)
  rootCauseErrors.value = errors
  if (Object.keys(errors).length) return
  rootCauseLoading.value = true
  rootCauseError.value = ''
  try {
    const data = await analyzeReturnRootCause(buildRootCausePayload(rootCauseForm))
    rootCauseView.value = buildRootCauseView(data)
  } catch (error) {
    rootCauseView.value = null
    rootCauseError.value = error?.message || '退货根因切分失败'
  } finally {
    rootCauseLoading.value = false
  }
}

// ---------- P1：服装尺码案例 ----------
const sizingForm = reactive({
  style: '',
  size: '',
  returnedQty: '',
  fulfilledQty: '',
  sizeChartVersion: '',
  measuredVersion: '',
  descriptionVersion: '',
  buyerReason: '',
  chartMeasureCm: '',
  actualMeasureCm: ''
})
const sizingErrors = ref({})
const sizingLoading = ref(false)
const sizingError = ref('')
const sizingView = ref(null)

function applySizingCase(item) {
  sizingForm.style = item.style
  sizingForm.size = item.size
  sizingForm.returnedQty = item.returnedQty
  sizingForm.fulfilledQty = item.fulfilledQty
  sizingForm.sizeChartVersion = item.sizeChartVersion
  sizingForm.measuredVersion = item.measuredVersion
  sizingForm.descriptionVersion = item.descriptionVersion
  sizingForm.buyerReason = item.buyerReason
  sizingForm.chartMeasureCm = item.chartMeasureCm || ''
  sizingForm.actualMeasureCm = item.actualMeasureCm || ''
  sizingErrors.value = {}
  sizingError.value = ''
}

function resetSizingCase() {
  Object.assign(sizingForm, {
    style: '',
    size: '',
    returnedQty: '',
    fulfilledQty: '',
    sizeChartVersion: '',
    measuredVersion: '',
    descriptionVersion: '',
    buyerReason: '',
    chartMeasureCm: '',
    actualMeasureCm: ''
  })
  sizingErrors.value = {}
  sizingError.value = ''
  sizingView.value = null
}

async function runSizingCase() {
  const errors = validateSizingForm(sizingForm)
  sizingErrors.value = errors
  if (Object.keys(errors).length) return
  sizingLoading.value = true
  sizingError.value = ''
  try {
    const data = await analyzeSizingCase(buildSizingPayload(sizingForm))
    sizingView.value = buildSizingView(data)
  } catch (error) {
    sizingView.value = null
    sizingError.value = error?.message || '服装尺码案例处理失败'
  } finally {
    sizingLoading.value = false
  }
}

// ---------- P1：合规预审 ----------
const precheckForm = reactive({
  productName: '',
  category: '',
  salesRegions: [],
  features: [],
  materials: []
})
const precheckErrors = ref({})
const precheckLoading = ref(false)
const precheckError = ref('')
const precheckView = ref(null)

function addMaterial() {
  precheckForm.materials.push({ key: '', name: '', status: 'missing', source: '' })
}

function removeMaterial(index) {
  precheckForm.materials.splice(index, 1)
}

function applyPrecheckCase(item) {
  precheckForm.productName = item.productName
  precheckForm.category = item.category
  precheckForm.salesRegions = [...item.salesRegions]
  precheckForm.features = [...(item.features || [])]
  precheckForm.materials = (item.materials || []).map((material) => ({ ...material }))
  precheckErrors.value = {}
  precheckError.value = ''
}

function resetPrecheck() {
  precheckForm.productName = ''
  precheckForm.category = ''
  precheckForm.salesRegions = []
  precheckForm.features = []
  precheckForm.materials = []
  precheckErrors.value = {}
  precheckError.value = ''
  precheckView.value = null
}

async function runPrecheck() {
  const errors = validatePrecheckForm(precheckForm)
  precheckErrors.value = errors
  if (Object.keys(errors).length) return
  precheckLoading.value = true
  precheckError.value = ''
  try {
    const data = await runCompliancePrecheck(buildPrecheckPayload(precheckForm))
    precheckView.value = buildPrecheckView(data)
  } catch (error) {
    precheckView.value = null
    precheckError.value = error?.message || '合规预审失败'
  } finally {
    precheckLoading.value = false
  }
}

// ---------- P2：模型测试台 ----------
const modelTestForm = reactive({ modelMode: 'lora', caseIds: [] })
const modelTestErrors = ref({})
const modelTestCases = ref([])
const modelTestCasesLoading = ref(false)
const modelTestLoading = ref(false)
const modelTestError = ref('')
const modelTestMessage = ref('')
const modelTestRunView = ref(null)
const modelTestRuns = ref([])
const modelTestRunsLoading = ref(false)
const modelTestScoring = ref(false)

async function loadModelTestCases() {
  modelTestCasesLoading.value = true
  modelTestError.value = ''
  try {
    const data = await fetchModelTestCases()
    modelTestCases.value = buildModelTestCasesRows(data?.items)
    modelTestMessage.value = `题库已加载：共 ${data?.total ?? modelTestCases.value.length} 题（${data?.testSet || ''}）`
  } catch (error) {
    modelTestCases.value = []
    modelTestError.value = error?.message || '加载题库失败'
  } finally {
    modelTestCasesLoading.value = false
  }
}

async function loadModelTestRuns() {
  modelTestRunsLoading.value = true
  try {
    const data = await fetchModelTestRuns({ page: 1, pageSize: 10 })
    modelTestRuns.value = buildModelTestRunsRows(data?.items)
  } catch (error) {
    modelTestRuns.value = []
    modelTestError.value = error?.message || '加载测试台历史失败'
  } finally {
    modelTestRunsLoading.value = false
  }
}

async function runModelTest() {
  const errors = validateModelTestRunForm(modelTestForm)
  modelTestErrors.value = errors
  if (Object.keys(errors).length) return
  modelTestLoading.value = true
  modelTestError.value = ''
  modelTestMessage.value = ''
  try {
    const data = await createModelTestRun(buildModelTestRunPayload(modelTestForm))
    modelTestRunView.value = buildModelTestRunView(data)
    ElMessage.success('测试台运行完成并保存记录')
    await loadModelTestRuns()
  } catch (error) {
    modelTestRunView.value = null
    modelTestError.value = error?.message || '运行测试台失败'
  } finally {
    modelTestLoading.value = false
  }
}

async function openModelTestRun(row) {
  try {
    const data = await fetchModelTestRunDetail(row.runId)
    modelTestRunView.value = buildModelTestRunView(data)
  } catch (error) {
    ElMessage.error(error?.message || '加载测试台详情失败')
  }
}

async function submitModelTestScores() {
  if (!modelTestRunView.value) return
  const { entries, errors } = buildModelTestScorePayload(modelTestRunView.value.items)
  if (errors.length) {
    ElMessage.error(errors[0])
    return
  }
  if (!entries.length) {
    ElMessage.warning('请先录入至少一道题的得分（0 或 1）')
    return
  }
  modelTestScoring.value = true
  try {
    const data = await scoreModelTestRun(modelTestRunView.value.runId, { items: entries })
    modelTestRunView.value = buildModelTestRunView(data)
    ElMessage.success('评分已保存')
    await loadModelTestRuns()
  } catch (error) {
    ElMessage.error(error?.message || '保存评分失败')
  } finally {
    modelTestScoring.value = false
  }
}

// ---------- P2：效果度量 ----------
const metricsLoading = ref(false)
const metricsError = ref('')
const metricsView = ref(null)

async function loadMetrics() {
  metricsLoading.value = true
  metricsError.value = ''
  try {
    const data = await fetchEffectMetrics()
    metricsView.value = buildEffectMetricsView(data)
  } catch (error) {
    metricsView.value = null
    metricsError.value = error?.message || '加载效果度量失败'
  } finally {
    metricsLoading.value = false
  }
}

watch(activeTab, (tab) => {
  if (tab === 'aftersales') {
    if (!rmaRows.value.length) loadRma()
  } else if (tab === 'knowledge') {
    loadKnowledgeStatus()
  } else if (tab === 'history') {
    loadHistory()
  } else if (tab === 'modeltest') {
    if (!modelTestCases.value.length) loadModelTestCases()
    loadModelTestRuns()
  } else if (tab === 'metrics') {
    loadMetrics()
  }
})

onMounted(() => {
  loadKnowledgeStatus()
})
</script>

<style scoped>
.cs-page {
  padding: 20px;
}
.page-head h2 {
  margin: 0 0 6px;
}
.meta-text {
  color: #6b7280;
  font-size: 12px;
}
.card {
  margin-top: 14px;
}
.inner-card {
  margin-top: 14px;
}
.card-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
}
.tag-row {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.inline-row {
  display: flex;
  gap: 10px;
  flex-wrap: wrap;
  width: 100%;
}
.inline-row > * {
  flex: 1 1 180px;
}
.demo-cases {
  margin-top: 10px;
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.demo-label {
  font-size: 12px;
  color: #6b7280;
}
.hint {
  margin: 8px 0 0;
  font-size: 12px;
  color: #6b7280;
}
.inline-error {
  margin-top: 12px;
  padding: 8px 12px;
  border-radius: 4px;
  background: #fef0f0;
  color: #c45656;
  font-size: 13px;
}
.block-gap {
  margin-top: 12px;
}
.top-gap {
  margin-top: 12px;
}
.section-block {
  margin-top: 16px;
}
.section-block h4 {
  margin: 0 0 8px;
  font-size: 14px;
}
.note-list {
  margin: 8px 0 0;
  padding-left: 18px;
  font-size: 13px;
  color: #374151;
}
.draft-box {
  white-space: pre-wrap;
  line-height: 1.7;
  padding: 12px 14px;
  border: 1px solid #e5e7eb;
  border-radius: 6px;
  background: #f9fafb;
  font-size: 13px;
}
.json-box {
  max-height: 260px;
  overflow: auto;
  padding: 10px 12px;
  border: 1px solid #e5e7eb;
  border-radius: 6px;
  background: #f9fafb;
  font-size: 12px;
  line-height: 1.5;
}
.material-list {
  width: 100%;
}
.material-row {
  margin-bottom: 8px;
}
</style>
