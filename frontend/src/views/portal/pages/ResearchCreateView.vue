<template>
  <div class="ps-page ps-create-page ps-research-create-page">
    <header class="ps-create-context">
      <el-button :icon="Back" circle class="ps-ui-action ps-create-back" :disabled="submitting" :title="activeStep ? '返回上一步' : '返回上一页'" :aria-label="activeStep ? '返回上一步' : '返回上一页'" @click="goBack" />
      <div class="ps-create-heading">
        <h1>新建报告</h1>
      </div>
    </header>
    <div v-if="sourceTaskLoading || sourceTaskError" class="ps-inline-state is-warning" role="status">
      <span>{{ sourceTaskLoading ? '正在载入原任务，尚未确认选材范围…' : sourceTaskError }}</span>
      <el-button v-if="sourceTaskError" plain @click="loadSourceTask(String(draftQuery.sourceTask))">重试载入原任务</el-button>
    </div>
    <el-alert v-if="templateUpgradeNotice" :title="templateUpgradeNotice" type="warning" :closable="false" />
    <el-steps :active="activeStep" finish-status="success" align-center class="ps-create-steps"><el-step title="基本信息" /><el-step title="选择资料" /><el-step title="选择模板" /><el-step title="确认大纲与写作要求" /></el-steps>
    <section ref="stepCard" class="ps-step-card">
      <div v-if="activeStep === MATERIAL_STEP && !verifying && selectionProblems.length" class="ps-inline-state is-warning" role="status">
        <span>部分资料暂不可用，请取消勾选或重试。</span>
        <el-button :loading="verifying" :disabled="submitting" @click="verifySelected(true)">重试</el-button>
      </div>
      <div v-if="activeStep === 0" class="ps-step-content">
        <div class="ps-form-grid ps-form-grid-wide">
          <label>项目名称<el-input v-model="form.project" aria-required="true" :maxlength="500" placeholder="请输入项目名称" /></label>
          <label>报告类型<el-select v-model="form.reportType" aria-label="报告类型"><el-option v-for="type in reportTypes" :key="type.value" :label="type.label" :value="type.value" /></el-select></label>
          <label>关键词<el-input-tag v-model="form.keywords" aria-label="研究关键词" :max="20" :maxlength="200" placeholder="输入后按回车添加" /></label>
          <label>研究起止时间<el-date-picker v-model="form.period" type="daterange" start-placeholder="开始日期" end-placeholder="结束日期" /></label>
          <label class="ps-field-full">项目描述<el-input v-model="form.projectDescription" type="textarea" :rows="4" :maxlength="3000" show-word-limit placeholder="简要说明项目背景、当前问题、研究目标及预期用途" /></label>
        </div>
      </div>
      <div v-else-if="activeStep === MATERIAL_STEP" class="ps-step-content ps-material-step">
        <p class="ps-step-explanation">选择作为本次报告依据的资讯、论文或内部资料。</p>
        <div class="ps-material-picker">
          <div class="ps-material-source">
            <div class="ps-research-material-toolbar">
              <div class="ps-search-inline"><Search /><input v-model="materialKeyword" maxlength="200" aria-label="搜索研究资料" placeholder="搜索资讯、论文或内部资料" /></div>
              <el-button :disabled="submitting || materialLoading || Boolean(materialError) || !selectableMaterialPageIds.length" @click="selectCurrentMaterialPage">{{ currentMaterialPageSelected ? '取消当前页选择' : '全选当前页' }}</el-button>
              <span class="ps-material-selected-count" role="status">已选 {{ selectedIds.length }} 条</span>
            </div>
            <div v-if="projectKeywords.length" class="ps-material-keywords" role="group" aria-label="项目关键词">
              <span>项目关键词</span>
              <el-button v-for="keyword in projectKeywords" :key="keyword" size="small" plain
                :type="!materialKeyword.trim() && materialKeywords.includes(keyword) ? 'primary' : 'default'"
                :aria-pressed="!materialKeyword.trim() && materialKeywords.includes(keyword)" :disabled="submitting"
                @click="toggleMaterialKeyword(keyword)">{{ keyword }}</el-button>
            </div>
            <div class="ps-tabs-line ps-segmented-row"><el-segmented v-model="materialTab" :options="materialTabs" aria-label="资料类型"  /></div>
            <div class="ps-research-material-scroll" tabindex="0" aria-label="研究资料滚动区">
            <p v-if="parsingRefreshError" class="ps-inspector-empty" role="status">{{ parsingRefreshError }}</p>
            <p v-if="materialLoading" class="ps-inspector-empty" role="status">加载中…</p>
            <div v-else-if="materialError" class="ps-inline-state is-warning" role="alert"><span>{{ materialError }}</span><el-button @click="loadMaterials">重试</el-button></div>
            <div v-for="item in availableMaterials" :key="item.id" class="ps-material-option" :class="{ 'is-selected': selectedIds.includes(item.id) }">
              <el-checkbox :model-value="selectedIds.includes(item.id)" :aria-label="`选择研究资料：${item.title}`" :disabled="submitting || (item.state === 'unavailable' && !selectedIds.includes(item.id))" @change="toggleMaterial(item.id, $event)" />
              <span><strong>{{ item.title }}</strong><small>{{ item.state === 'unavailable' && item.reason !== materialParseLabel(item.detail) ? item.reason : materialDescription(item) }}</small></span>
              <span v-if="item.itemType === 'material' && materialParseLabel(item.detail)" class="ps-material-parse-status"><span role="status">{{ materialParseLabel(item.detail) }}</span><el-button v-if="materialParseLabel(item.detail) === '解析失败' && item.detail?.canManage !== false" plain type="primary" :loading="retryingMaterialIds.includes(item.id)" :disabled="submitting" :aria-label="`重试解析：${item.title}`" @click="retryMaterial(item)">重试</el-button></span>
            </div>
            <p v-if="!materialLoading && !materialError && !availableMaterials.length" class="ps-inspector-empty">暂无资料</p>
            </div>
          </div>
        </div>
      </div>
      <div v-else-if="activeStep === TEMPLATE_STEP" class="ps-step-content" tabindex="0" aria-label="报告模板设置滚动区">
        <PersonalTemplateDialog @changed="loadTemplates" />
        <p class="ps-step-explanation">为<strong>{{ reportTypes.find(type => type.value === form.reportType)?.label }}</strong>选择写作模板；下一步再调整大纲与逐章提示词。</p>
        <div v-if="templatesLoading" class="ps-inspector-empty">正在加载已发布模板…</div>
        <PortalEmptyState v-else-if="templatesError || !availableReportTemplates.length" title="暂无可用报告模板" :description="templatesError || '当前报告类型暂无已绑定模板，请在模板管理中为该报告类型创建并启用模板。'" action-label="重新加载" @action="loadTemplates" />
        <div v-else class="ps-template-choice"><el-button :auto-insert-space="false" class="ps-ui-control" v-for="template in availableReportTemplates" :key="template.id" native-type="button" :class="{ 'is-selected': form.template === template.id }" @click="form.template = template.id"><i :style="{ background: template.color }"></i><Check v-if="form.template === template.id" /><strong>{{ templateDisplayName(template) }}</strong><p>{{ template.description }}</p></el-button></div>
        <section v-if="selectedTemplate" class="ps-template-structure" aria-label="模板结构预览">
          <el-collapse>
            <el-collapse-item name="structure">
              <template #title><div class="ps-chapter-summary"><strong>查看所选模板结构</strong><span>{{ selectedTemplatePreview.sections.length }} 章 · 约 {{ selectedTemplatePreview.words.toLocaleString() }} 字</span></div></template>
              <ol v-if="selectedTemplatePreview.sections.length" class="ps-template-chapters">
                <li v-for="section in selectedTemplatePreview.sections" :key="section.number">
                  <div class="ps-chapter-summary"><strong>{{ section.title }}</strong><span>约 {{ section.words.toLocaleString() }} 字</span></div>
                  <p v-if="section.description">{{ section.description }}</p>
                </li>
              </ol>
              <p v-else class="ps-step-explanation">此模板尚未设置章节，可在下一步新增。</p>
            </el-collapse-item>
          </el-collapse>
        </section>
      </div>

      <div v-else class="ps-step-content ps-outline-step">
        <section class="ps-task-writing" aria-label="本次写作要求">
          <label for="research-writing-prompt">正文生成提示词</label>
          <el-input id="research-writing-prompt" v-model="form.templatePrompt" type="textarea" :autosize="{ minRows: 5, maxRows: 12 }" :maxlength="100000" show-word-limit placeholder="模板尚未配置正文提示词，可在此填写本次报告的写作要求" />
          <p>已带入所选模板的提示词，可按需修改；仅用于本次任务，不修改公共模板。</p>
          <label v-if="form.requirements" for="research-extra-requirements">原任务附加要求<el-input id="research-extra-requirements" v-model="form.requirements" type="textarea" :rows="2" :maxlength="5000" /></label>
        </section>
        <div class="ps-outline-heading"><h2>确认大纲与章节提示词</h2><p>调整章节标题与篇幅，并逐章描述您的写作意图。仅影响本次报告。</p></div>
        <div class="ps-outline-editor">
          <div v-for="(section, index) in outline" :key="section.id" class="ps-outline-row">
            <span class="ps-outline-index">{{ index + 1 }}</span>
            <el-input v-model="section.title" :aria-label="`第 ${index + 1} 章标题`" />
            <el-input-number v-model="section.words" :aria-label="`第 ${index + 1} 章目标字数`" :step="100" :min="1" :max="8000" />
            <span class="ps-outline-controls"><el-button :icon="ArrowUp" circle plain :disabled="index === 0" :aria-label="`上移${section.title}`" @click="moveOutline(index, -1)" /><el-button :icon="ArrowDown" circle plain :disabled="index === outline.length - 1" :aria-label="`下移${section.title}`" @click="moveOutline(index, 1)" /><el-button :icon="Delete" circle plain type="danger" :disabled="outline.length <= 1" :aria-label="`删除${section.title}`" @click="removeOutline(section.id)" /></span>
            <ResearchChapterPrompt v-model="section.prompt" class="ps-outline-description" :index="index" />
          </div>
          <el-button :icon="Plus" class="ps-block-action" @click="addOutline">新增章节</el-button>
        </div>
        <section class="ps-generation-settings" aria-label="报告生成设置">
          <h2>生成设置</h2>
          <div class="ps-form-grid ps-template-options">
            <label>输出语言<el-select v-model="form.language"><el-option label="简体中文" value="zh" /><el-option label="中英双语（暂未开放）" value="bilingual" disabled /></el-select></label>
            <div class="ps-length-setting">
              <label for="research-length-mode">预计篇幅</label>
              <el-select id="research-length-mode" v-model="form.length" aria-label="预计篇幅" @change="changeLengthMode">
                <el-option :label="`按当前大纲（约 ${totalWords.toLocaleString()} 字）`" value="standard" />
                <el-option :label="`精简（约 ${presetWordTarget(.7).toLocaleString()} 字）`" value="compact" />
                <el-option :label="`详细（约 ${presetWordTarget(1.5).toLocaleString()} 字）`" value="long" />
                <el-option label="自定义总字数" value="custom" />
              </el-select>
              <div v-if="form.length === 'custom'" class="ps-length-custom">
                <el-input-number :key="totalWords" v-model="lengthTarget" aria-label="报告目标总字数" :min="outline.length || 1" :max="Math.max(1, outline.length) * 8000" :step="100" :precision="0" controls-position="right" @keyup.enter="applyCustomLength" />
                <span>字</span><el-button :disabled="!customLengthPending || !Number.isInteger(lengthTarget)" @click="applyCustomLength">应用到大纲</el-button>
              </div>
              <small>精简、详细和自定义会按章节比例分配字数，仍可逐章调整。</small>
            </div>
          </div>
          <div class="ps-option-row"><el-checkbox v-model="form.diagram">生成配图</el-checkbox><el-tooltip content="检查引用编号、来源和正文位置是否对应，不代表事实核验通过。"><el-checkbox v-model="form.citationCheck">生成后检查引用完整性</el-checkbox></el-tooltip></div>
        </section>
        <el-descriptions class="ps-report-review" title="生成信息" :column="2" border>
          <el-descriptions-item label="报告类型">{{ reportTypes.find(type => type.value === form.reportType)?.label }}</el-descriptions-item>
          <el-descriptions-item label="所选模板">{{ templateDisplayName(selectedTemplate) }}</el-descriptions-item>
          <el-descriptions-item label="已选资料">{{ selectedIds.length }} 条</el-descriptions-item>
          <el-descriptions-item label="预计篇幅">{{ totalWords.toLocaleString() }} 字</el-descriptions-item>
          <el-descriptions-item label="章节提示词">{{ outline.filter(section => section.prompt?.trim()).length }} / {{ outline.length }} 章已填写</el-descriptions-item>
          <el-descriptions-item label="生成配图">{{ form.diagram ? '是' : '否' }}</el-descriptions-item>
        </el-descriptions>
      </div>
      <div v-if="activeStep === MATERIAL_STEP && !materialError" class="ps-pagination ps-material-pagination" aria-label="研究资料列表分页">
        <el-pagination v-model:current-page="materialPage" v-model:page-size="materialPageSize" :page-sizes="[10, 20, 50]" :total="materialTotal" :pager-count="5" :disabled="materialLoading || submitting" layout="total, sizes, ->, prev, pager, next, jumper" background />
      </div>
      <el-alert v-if="activeStep === 3 && finalGenerationError" :title="finalGenerationError" type="warning" :closable="false" show-icon />
      <footer class="ps-step-footer">
        <el-button v-if="activeStep > 0" :disabled="submitting" @click="goBack">上一步</el-button>
        <div class="ps-step-footer-actions">
          <el-button v-if="activeStep === 0" @click="goBack">取消</el-button>
          <el-button v-if="activeStep < 3" type="primary" :disabled="nextStepBlocked" @click="nextStep">下一步</el-button>
          <el-button v-else type="primary" :loading="submitting" :disabled="Boolean(finalGenerationError)" @click="submitTask">提交生成任务</el-button>
        </div>
      </footer>
    </section>
    <el-dialog v-model="uploadDialogVisible" title="上传资料" width="min(480px, calc(100vw - 32px))" append-to-body @open="uploadError = ''" :close-on-click-modal="!uploading" :close-on-press-escape="!uploading" :show-close="!uploading">
      <input ref="fileInput" class="ps-visually-hidden" type="file" accept=".pdf,.docx,.md,.txt" aria-label="选择上传资料" :disabled="uploading || submitting" @change="uploadResearchMaterial" />
      <el-button :icon="UploadFilled" :auto-insert-space="false" native-type="button" class="ps-upload-drop ps-ui-control" style="width: 100%; margin: 0" :disabled="uploading || submitting" @click="fileInput?.click()">
        <span>{{ uploading ? '正在上传…' : '选择文件上传' }}</span><small>支持可搜索 PDF、DOCX、MD、TXT，最大 16MB</small>
      </el-button>
      <p v-if="uploadError" class="ps-upload-error" role="alert">{{ uploadError }}</p>
      <template #footer><el-button :disabled="uploading" @click="uploadDialogVisible = false">取消</el-button></template>
    </el-dialog>
  </div>
</template>

<script setup>
import { useWizardHistory } from '@/utils/portal/wizardHistory'
import { templatePreview } from '@/utils/portal/researchWorkspace'
import { allocateReportWords } from '@/utils/portal/reportLength'
import { displayId, decimalId, requireBusinessId, ID_UPGRADE_NOTICE } from '@/utils/portal/businessId'
import { templateGenerationError } from '@/utils/pipeline/compactContract'
import { computed, nextTick, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { calendarDate } from '@/utils/portal/businessTime'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { ArrowDown, ArrowUp, Back, Check, Delete, Plus, Search, UploadFilled } from '@element-plus/icons-vue'
import PortalEmptyState from '../components/PortalEmptyState.vue'
import ResearchChapterPrompt from '../components/ResearchChapterPrompt.vue'
import PersonalTemplateDialog from '../components/PersonalTemplateDialog.vue'
import usePortalStore from '@/store/modules/portal'
import { createPipelineResearchJob, getPipelineResearchJob, getPipelineIntelligenceDetail, getPipelineKnowledgeDocument, listPipelineTemplates, uploadPipelineKnowledgeDocument, searchPipelineResearchMaterials, reparsePipelineKnowledgeDocument } from '@/api/pipeline/intelligence'
import { mapEvidence, materialParseLabel, selectionReferences, useEvidenceSelection } from '@/utils/portal/evidenceInput'
import { resolveBasketSelection } from '@/utils/portal/basketSelection'

const route = useRoute()
const router = useRouter()
const portalStore = usePortalStore()
const MATERIAL_STEP = 1
const TEMPLATE_STEP = 2
const { activeStep, advanceStep, goBack, isCurrentVisit, draftQuery } = useWizardHistory(router, route, '/portal/research', canEnterResearchStep)
const stepCard = ref()
watch(activeStep, async () => {
  await nextTick()
  stepCard.value?.querySelector('.ps-step-content')?.scrollTo({ top: 0 })
})
const materialTab = ref('全部')
const materialKeyword = ref('')
const materialKeywords = ref([])
const materialTabs = ['全部', '新闻资讯', '公众号', '论文', '内部资料']
const submitting = ref(false)
const requestId = ref('')
let requestFingerprint = ''
const uploading = ref(false)
const uploadDialogVisible = ref(false)
const uploadError = ref('')
const reportTemplates = ref([])
const templatesLoading = ref(false)
const templatesError = ref('')
const templateUpgradeNotice = ref('')
const fileInput = ref()
const sourceTaskLoading = ref(false)
const sourceTaskError = ref('')
let sourceTaskGeneration = 0
onBeforeUnmount(() => { sourceTaskGeneration += 1 })
const { selectedIds, selectedMaterials, verifying, problems: selectionProblems, setHint, setSelection, verifySelected, refreshEvidence } = useEvidenceSelection({ getIntelligence: getPipelineIntelligenceDetail, getMaterial: getPipelineKnowledgeDocument }, () => portalStore.workspaceEpoch)
const reportTypes = [
  { value: 'research-demand', label: '科研需求报告' },
  { value: 'technology-route', label: '技术路线报告' },
  { value: 'project-demand', label: '科技项目需求表' }
]
const form = reactive({ reportType: 'research-demand', template: String(draftQuery.value.template || ''), version: '', language: 'zh', length: 'standard', project: '', projectDescription: '', period: [], keywords: [], templatePrompt: '', requirements: '', diagram: false, publicSupplement: false, citationCheck: true })
const projectKeywords = computed(() => [...new Set(form.keywords.map(keyword => String(keyword ?? '').trim()).filter(Boolean))])
watch(projectKeywords, keywords => { materialKeywords.value = [...keywords] }, { immediate: true })
watch(() => draftQuery.value.template, value => {
  if (value === undefined) return
  form.template = String(value)
  const configuredType = templateReportType(reportTemplates.value.find(item => item.id === form.template))
  if (configuredType) form.reportType = configuredType
  if (!decimalId(form.template)) templateUpgradeNotice.value = ID_UPGRADE_NOTICE
})
const materialPage = ref(1)
const materialPageSize = ref(10)
const materialTotal = ref(0)
const materialRows = ref([])
const materialLoading = ref(false)
const materialError = ref('')
let materialRequest = 0
let materialStopped = false
onBeforeUnmount(() => { materialStopped = true; materialRequest += 1 })
const materialQuery = computed(() => {
  const manual = materialKeyword.value.trim()
  return JSON.stringify({
    keyword: manual,
    keywords: manual ? '' : materialKeywords.value.join(','),
    type: ({ '全部': 'all', '新闻资讯': 'news', '公众号': 'wechat', '论文': 'paper', '内部资料': 'document' })[materialTab.value],
    pageSize: materialPageSize.value
  })
})
watch(materialQuery, () => { materialPage.value = 1 }, { flush: 'sync' })
watch([materialQuery, materialPage, () => portalStore.workspaceEpoch], () => { void loadMaterials() }, { immediate: true })
async function loadMaterials() {
  const request = ++materialRequest
  const epoch = portalStore.workspaceEpoch
  materialLoading.value = true
  materialError.value = ''
  materialRows.value = []
  try {
    const response = await searchPipelineResearchMaterials({ ...JSON.parse(materialQuery.value), pageNum: materialPage.value })
    if (materialStopped || request !== materialRequest || epoch !== portalStore.workspaceEpoch) return
    const data = response?.data
    if (!Array.isArray(data?.rows) || !Number.isInteger(Number(data.total)) || Number(data.total) < 0) throw new Error('资料分页数据无效，请重试')
    materialTotal.value = Number(data.total)
    const lastPage = Math.max(1, Math.ceil(materialTotal.value / materialPageSize.value))
    if (materialPage.value > lastPage) { materialPage.value = lastPage; return }
    materialRows.value = data.rows.map(row => {
      const itemType = ({ news: 'article', paper: 'paper', document: 'material' })[row.type]
      if (!row.id || !itemType) throw new Error('资料列表数据无效，请重试')
      setHint(String(row.id), itemType)
      return { id: String(row.id), title: row.title || '题名未提供', itemType, type: itemType === 'article' ? (row.source_type === 'wechat' ? '公众号' : '新闻资讯') : ({ paper: '论文', material: '内部资料' })[itemType], meta: row.meta || '', detail: row, ready: false, state: 'unchecked', reason: '选择后核验' }
    })
  } catch (error) {
    if (!materialStopped && request === materialRequest && epoch === portalStore.workspaceEpoch) {
      materialError.value = error?.msg || error?.message || '资料加载失败，请重试'
      materialTotal.value = 0
    }
  } finally {
    if (!materialStopped && request === materialRequest) materialLoading.value = false
  }
}
const outline = ref([])
const availableMaterials = computed(() => {
  const selected = new Map(selectedMaterials.value.map(item => [item.id, item]))
  return materialRows.value.map(item => {
    const checked = selected.get(item.id)
    return checked ? { ...item, ...checked, title: item.title, type: item.type } : item
  })
})
const retryingMaterialIds = ref([])
const parsingRefreshError = ref('')
const parsingMaterialIds = computed(() => [...new Set([...materialRows.value, ...selectedMaterials.value]
  .filter(item => item.itemType === 'material' && materialParseLabel(item.detail) === '解析中')
  .map(item => item.id))])
let parsingTimer
let parsingRefreshRunning = false
const parsingVersions = new Map()
function scheduleParsingRefresh() {
  if (isCurrentVisit() && !materialStopped && !parsingTimer && parsingMaterialIds.value.length) {
    parsingTimer = setTimeout(() => { parsingTimer = undefined; void refreshParsingMaterials() }, 3000)
  }
}
watch(isCurrentVisit, current => {
  if (current) scheduleParsingRefresh()
  else { clearTimeout(parsingTimer); parsingTimer = undefined }
})
watch(parsingMaterialIds, ids => {
  if (!ids.length) { clearTimeout(parsingTimer); parsingTimer = undefined; parsingRefreshError.value = '' }
  else scheduleParsingRefresh()
})
watch(() => portalStore.workspaceEpoch, () => {
  clearTimeout(parsingTimer); parsingTimer = undefined; parsingVersions.clear()
  retryingMaterialIds.value = []; parsingRefreshError.value = ''
})
onBeforeUnmount(() => { clearTimeout(parsingTimer); parsingVersions.clear() })
async function refreshParsingMaterials() {
  if (materialStopped || parsingRefreshRunning) return
  if (submitting.value) { scheduleParsingRefresh(); return }
  parsingRefreshRunning = true
  const epoch = portalStore.workspaceEpoch
  const pageRequest = materialRequest
  let failed = false
  try {
    await mapEvidence(parsingMaterialIds.value.filter(id => !retryingMaterialIds.value.includes(id)), async id => {
      const version = parsingVersions.get(id)
      try {
        let detail
        if (selectedIds.value.includes(id)) {
          detail = (await refreshEvidence(id))?.detail
          if (!detail) throw new Error('资料状态获取失败')
        } else {
          detail = (await getPipelineKnowledgeDocument(id)).data
          if (!detail || String(detail.id) !== id) throw new Error('资料状态获取失败')
        }
        if (materialStopped || epoch !== portalStore.workspaceEpoch || version !== parsingVersions.get(id)) return
        if (pageRequest === materialRequest) materialRows.value = materialRows.value.map(item => item.id === id ? { ...item, detail } : item)
      } catch { failed = true }
    })
    if (!materialStopped && epoch === portalStore.workspaceEpoch) parsingRefreshError.value = failed ? '状态更新暂时失败，正在自动重试' : ''
  } finally {
    parsingRefreshRunning = false
    scheduleParsingRefresh()
  }
}
async function retryMaterial(item) {
  const id = item.id
  if (materialStopped || submitting.value || retryingMaterialIds.value.includes(id) || item.detail?.canManage === false || materialParseLabel(item.detail) !== '解析失败') return
  const epoch = portalStore.workspaceEpoch
  const version = (parsingVersions.get(id) || 0) + 1
  parsingVersions.set(id, version)
  retryingMaterialIds.value = [...retryingMaterialIds.value, id]
  try {
    const response = await reparsePipelineKnowledgeDocument(id)
    if (materialStopped || epoch !== portalStore.workspaceEpoch || version !== parsingVersions.get(id)) return
    const detail = response.data
    if (!detail || String(detail.id) !== id) throw new Error('重试状态获取失败')
    materialRows.value = materialRows.value.map(row => row.id === id ? { ...row, detail } : row)
    if (selectedIds.value.includes(id)) await refreshEvidence(id)
    if (!materialStopped && epoch === portalStore.workspaceEpoch) ElMessage.success('已提交重新解析')
  } catch (error) {
    if (!materialStopped && epoch === portalStore.workspaceEpoch) ElMessage.error(error?.msg || error?.message || '重试失败，请稍后再试')
  } finally {
    if (!materialStopped && epoch === portalStore.workspaceEpoch && version === parsingVersions.get(id)) retryingMaterialIds.value = retryingMaterialIds.value.filter(value => value !== id)
    scheduleParsingRefresh()
  }
}
const selectableMaterialPageIds = computed(() => availableMaterials.value
  .filter(item => item.state !== 'unavailable' || selectedIds.value.includes(item.id))
  .map(item => item.id))
const currentMaterialPageSelected = computed(() => selectableMaterialPageIds.value.length > 0
  && selectableMaterialPageIds.value.every(id => selectedIds.value.includes(id)))
// Only an explicitly saved binding associates a concrete template with a report type.
function templateReportType(template) {
  return [template?.reportType, template?.purpose].find(value => reportTypes.some(type => type.value === value)) || ''
}
const availableReportTemplates = computed(() => reportTemplates.value.filter(item => templateReportType(item) === form.reportType))
watch(() => form.reportType, () => {
  if (!availableReportTemplates.value.some(item => item.id === form.template)) form.template = availableReportTemplates.value[0]?.id || ''
})
const selectedTemplate = computed(() => availableReportTemplates.value.find(item => item.id === form.template || item.templateKey === form.template))
const selectedTemplatePreview = computed(() => templatePreview(selectedTemplate.value))
const templateDrafts = new Map()
function templateDisplayName(template) {
  if (!template) return ''
  const typeLabel = reportTypes.find(type => type.value === templateReportType(template))?.label
  return template.name === typeLabel ? '通用模板' : template.name
}
const totalWords = computed(() => outline.value.reduce((sum, item) => sum + (Number(item.words) || 0), 0))
const lengthTarget = ref(0)
watch(totalWords, value => { lengthTarget.value = value }, { immediate: true, flush: 'sync' })
const customLengthPending = computed(() => form.length === 'custom' && lengthTarget.value !== totalWords.value)
function presetWordTarget(ratio) {
  const baseline = selectedTemplatePreview.value.words || totalWords.value
  return Math.max(outline.value.length, Math.min(outline.value.length * 8000, Math.round(baseline * ratio / 100) * 100))
}
function changeLengthMode(mode) {
  if (mode === 'compact' || mode === 'long') {
    try { outline.value = allocateReportWords(outline.value, presetWordTarget(mode === 'compact' ? .7 : 1.5)) }
    catch (error) { ElMessage.warning(error.message) }
  } else lengthTarget.value = totalWords.value
}
function applyCustomLength() {
  try { outline.value = allocateReportWords(outline.value, lengthTarget.value) }
  catch (error) { ElMessage.warning(error.message) }
}
const finalGenerationError = computed(() => {
  if (customLengthPending.value) return '请先将自定义总字数应用到大纲'
  if (!selectedTemplate.value) return '请选择报告模板'
  const error = templateGenerationError(selectedTemplate.value, { images: form.diagram })
  return error ? error.replace('当前模板未配置可用的文本生成模型', '科研报告生成模型尚未配置').replace('请联系管理员配置后再生成', '请联系管理员在模型管理的用途配置中设置后再生成') : ''
})
function canEnterResearchStep(step) {
  if (!form.project.trim()) return false
  if (step >= TEMPLATE_STEP && (uploading.value || !selectedIds.value.length || verifying.value || selectionProblems.value.length || sourceTaskLoading.value || sourceTaskError.value)) return false
  return step <= TEMPLATE_STEP || (step === 3 && Boolean(selectedTemplate.value) && !templatesLoading.value)
}
const nextStepBlocked = computed(() => !canEnterResearchStep(activeStep.value + 1))
function materialDescription(item) {
  const detail = item.detail || {}
  const metadata = [detail.journal || detail.source || detail.owner, detail.year || detail.publish_time || detail.publishTime].filter(Boolean).join(' · ') || item.meta || (item.itemType === 'material' ? '内部资料' : '')
  return metadata.replace(/\s*[（(][^（）()]*(?:转载|官网|核验|核实)[^（）()]*[）)]/g, '').replace(/\s*·\s*$/, '').trim()
}
function selectCurrentMaterialPage() {
  if (submitting.value || materialLoading.value || materialError.value) return
  if (currentMaterialPageSelected.value) {
    const pageIds = new Set(availableMaterials.value.map(item => item.id))
    selectedIds.value = selectedIds.value.filter(id => !pageIds.has(id))
  } else {
    selectedIds.value = [...new Set([...selectedIds.value, ...selectableMaterialPageIds.value])]
  }
}
function toggleMaterial(id, checked) {
  if (submitting.value) return
  id = displayId(id)
  selectedIds.value = checked ? [...new Set([...selectedIds.value, id])] : selectedIds.value.filter(item => item !== id)
}
function toggleMaterialKeyword(keyword) {
  if (submitting.value) return
  if (materialKeyword.value.trim()) {
    materialKeyword.value = ''
    materialKeywords.value = [keyword]
    return
  }
  materialKeywords.value = materialKeywords.value.includes(keyword)
    ? materialKeywords.value.filter(item => item !== keyword)
    : [...materialKeywords.value, keyword]
}
function removeOutline(id) { if (outline.value.length > 1) outline.value = outline.value.filter(item => item.id !== id) }
function moveOutline(index, direction) {
  const target = index + direction
  if (target < 0 || target >= outline.value.length) return
  const [section] = outline.value.splice(index, 1)
  outline.value.splice(target, 0, section)
}
function addOutline() { outline.value.push({ id: Date.now(), title: '新增章节', words: 1000, description: '', prompt: '', sources: 0 }) }
function nextStep() {
  if (activeStep.value === TEMPLATE_STEP && !selectedTemplate.value) return ElMessage.warning('请选择一个已发布的报告模板')
  if (activeStep.value === MATERIAL_STEP && !selectedIds.value.length) return ElMessage.warning('请至少选择一条可用资料')
  if (activeStep.value === MATERIAL_STEP && (sourceTaskLoading.value || sourceTaskError.value || verifying.value || selectionProblems.value.length)) return ElMessage.warning('请完成全部选材核验，重试或明确移除不可用项后继续')
  if (activeStep.value === 0) {
    if (!form.project.trim()) return ElMessage.warning('请填写项目名称')
    materialKeywords.value = [...projectKeywords.value]
  }
  advanceStep()
}
function formatDate(value) {
  return calendarDate(value)
}
function resolveReportType() {
  return form.reportType
}
function ensureRequestId(payload) {
  const fingerprint = JSON.stringify(payload)
  if (!requestId.value || requestFingerprint !== fingerprint) {
    requestId.value = globalThis.crypto?.randomUUID?.() || `research-${Date.now()}-${Math.random().toString(16).slice(2)}`
    requestFingerprint = fingerprint
  }
  return requestId.value
}
// 同时响应模板编码和异步模板数据，不能只监听初始 URL 中的编码。
watch(selectedTemplate, (configured, previous) => {
  if (previous) templateDrafts.set(`${previous.id}:${previous.version || ''}`, { outline: outline.value.map(item => ({ ...item })), prompt: form.templatePrompt, length: form.length, lengthTarget: lengthTarget.value })
  if (!configured) return
  templateUpgradeNotice.value = ''
  form.version = configured?.version || ''
  form.diagram = Boolean(configured?.imageConfig?.enabled)
  const draft = templateDrafts.get(`${configured.id}:${configured.version || ''}`)
  form.templatePrompt = draft ? draft.prompt : String(configured.prompt || '')
  outline.value = draft ? draft.outline.map(item => ({ ...item })) : (configured.sections || []).map(item => ({ ...item, prompt: item.prompt || item.description || '' }))
  form.length = draft?.length || 'standard'
  lengthTarget.value = draft?.lengthTarget ?? totalWords.value
}, { immediate: true })
async function uploadResearchMaterial(event) {
  const file = event.target.files?.[0]
  if (!file || uploading.value || submitting.value) return
  uploadError.value = ''
  const extension = file.name.includes('.') ? file.name.split('.').pop().toLowerCase() : ''
  if (!['pdf', 'docx', 'md', 'txt'].includes(extension)) {
    ElMessage.warning('仅支持可搜索 PDF、DOCX、MD、TXT；旧版 DOC 请先转换为 DOCX')
    event.target.value = ''
    return
  }
  if (!file.size || file.size > 16 * 1024 * 1024) {
    ElMessage.warning(file.size ? '单个文件不能超过 16MB' : '文件内容为空')
    event.target.value = ''
    return
  }
  uploading.value = true
  try {
    const data = new FormData()
    data.append('file', file)
    data.append('category', '内部资料')
    data.append('permissionScope', 'private')
    const res = await uploadPipelineKnowledgeDocument(data)
    await portalStore.hydrate(true)
    const uploadedId = res.data?.id
    if (uploadedId) { setHint(uploadedId, 'material'); selectedIds.value = [...new Set([...selectedIds.value, String(uploadedId)])] }
    await loadMaterials()
    ElMessage.success('已保存到资料库')
    uploadDialogVisible.value = false
  } catch (error) {
    uploadError.value = error?.msg || '资料上传失败，请检查文件或后端服务'
    ElMessage.error(uploadError.value)
  } finally {
    uploading.value = false
    event.target.value = ''
  }
}
async function submitTask() {
  if (submitting.value) return
  if (form.template && !decimalId(form.template)) return ElMessage.warning(ID_UPGRADE_NOTICE)
  if (!selectedTemplate.value) return ElMessage.warning('当前模板不可用，请重新选择启用模板')
  const modelError = templateGenerationError(selectedTemplate.value, { images: form.diagram })
  if (modelError) return ElMessage.warning(modelError)
  if (sourceTaskLoading.value || sourceTaskError.value) return ElMessage.warning('原任务尚未成功载入，请先重试')
  submitting.value = true
  try {
    const idsBefore = JSON.stringify(selectedIds.value)
    const session = portalStore.workspaceEpoch
    if (!await verifySelected(true)) return ElMessage.warning('选材核验未通过，请重试或移除列出的不可用资料')
    if (session !== portalStore.workspaceEpoch || idsBefore !== JSON.stringify(selectedIds.value)) return ElMessage.warning('账号或选材已变化，请重新确认后提交')
    const payload = buildResearchPayload()
    const res = await createPipelineResearchJob({ ...payload, requestId: ensureRequestId(payload) })
    if (session !== portalStore.workspaceEpoch) return
    portalStore.registerGenerationTask(res.data)
    await portalStore.hydrate(true)
    if (session !== portalStore.workspaceEpoch) return
    ElMessage.success('任务已进入后台生成队列，切换页面后会继续生成，完成后将提醒查看')
    if (isCurrentVisit()) router.push(`/portal/research/tasks/${res.data.jobId || res.data.id}`)
  } catch (error) {
    ElMessage.error(error?.msg || error?.message || '任务创建失败，请确认后端已启动并完成业务表初始化')
  } finally {
    submitting.value = false
  }
}
function buildResearchPayload() {
  if (customLengthPending.value) throw new Error('请先将自定义总字数应用到大纲')
  if (!selectedTemplate.value || templateReportType(selectedTemplate.value) !== form.reportType) throw new Error('请重新选择当前报告类型下的启用模板')
  const modelError = templateGenerationError(selectedTemplate.value, { images: form.diagram })
  if (modelError) throw new Error(modelError)
  if (selectedIds.value.length > 50) throw new Error('每次生成最多选择 50 篇资料，请减少勾选')
  if (!selectedIds.value.length || selectionProblems.value.length || verifying.value) throw new Error('存在未核验或不可用选材，不能提交')
  if (sourceTaskLoading.value || sourceTaskError.value) throw new Error('原任务尚未成功载入')
  if (!reportTypes.some(type => type.value === form.reportType)) throw new Error('请选择报告类型')
  if (!form.project.trim()) throw new Error('请填写项目名称')
  if (!outline.value.length || outline.value.some(item => !String(item.title || '').trim() || !Number.isInteger(item.words) || item.words < 1 || item.words > 8000)) throw new Error('请完善章节标题及 1 至 8000 的整数字数')
  if (outline.value.some(item => item.prompt != null && (typeof item.prompt !== 'string' || item.prompt.length > 3000))) throw new Error('每章写作提示词须为不超过 3000 字的文本')
  return {
      title: form.project.trim(),
      reportType: resolveReportType(),
      templateId: requireBusinessId(form.template),
      templateVersion: form.version,
      project: form.project.trim(),
      projectDescription: form.projectDescription.trim(),
      period: (form.period || []).map(formatDate).filter(Boolean),
      keywords: form.keywords,
      requirements: form.requirements,
      templatePrompt: form.templatePrompt,
      diagram: form.diagram,
      citationCheck: form.citationCheck,
      selectedItemIds: selectedIds.value.map(requireBusinessId),
      outline: outline.value.map(item => ({ ...item })),
      options: { language: form.language, length: form.length, publicSupplement: form.publicSupplement }
  }
}

async function loadTemplates() {
  templatesLoading.value = true
  templatesError.value = ''
  try {
    const res = await listPipelineTemplates({ category: 'research', publishedOnly: true })
    reportTemplates.value = (res.data?.rows || []).map(item => ({ ...item, id: displayId(item.id || item.templateKey) }))
    const configuredType = templateReportType(reportTemplates.value.find(item => item.id === form.template))
    if (configuredType) form.reportType = configuredType
    if (!form.template) form.template = availableReportTemplates.value[0]?.id || ''
    else if (!reportTemplates.value.some(item => item.id === form.template)) templateUpgradeNotice.value = ID_UPGRADE_NOTICE
  } catch (error) {
    reportTemplates.value = []
    templatesError.value = error?.msg || '模板服务暂时不可用，请稍后重试。'
  } finally {
    templatesLoading.value = false
  }
}

onMounted(async () => {
  const generation = sourceTaskGeneration
  await Promise.all([loadTemplates(), portalStore.hydrate()])
  if (generation !== sourceTaskGeneration) return
  const selection = resolveBasketSelection(portalStore.basket, draftQuery.value.selected)
  setSelection(selection.items)
  if (selection.upgraded) ElMessage.warning(ID_UPGRADE_NOTICE)
  else if (selection.missing) ElMessage.warning(`${selection.missing} 条选材已不在当前资料库中，请重新选择`)
  if (draftQuery.value.sourceTask) await loadSourceTask(String(draftQuery.value.sourceTask))
})
watch(() => draftQuery.value.sourceTask, taskId => { if (taskId) void loadSourceTask(String(taskId)) })

async function loadSourceTask(taskId) {
  if (!decimalId(taskId)) { sourceTaskError.value = ID_UPGRADE_NOTICE; return }
  const generation = ++sourceTaskGeneration
  const session = portalStore.workspaceEpoch
  sourceTaskLoading.value = true
  sourceTaskError.value = ''
  try {
    const res = await getPipelineResearchJob(taskId)
    if (generation !== sourceTaskGeneration || session !== portalStore.workspaceEpoch) return
    const task = res.data || {}
    const config = task.config || {}
    const copiedType = config.reportType || config.report_type || task.reportType || task.type
    if (reportTypes.some(type => type.value === copiedType)) form.reportType = copiedType
    form.template = String(config.templateId || config.template_id || task.templateId || form.template)
    form.version = config.templateVersion || config.template_version || task.templateVersion || form.version
    form.language = config.options?.language || form.language
    form.length = config.options?.length || form.length
    form.project = config.project || task.title || form.project
    form.projectDescription = config.projectDescription || config.project_description || config.direction || ''
    form.period = Array.isArray(config.period) ? [...config.period] : form.period
    form.keywords = Array.isArray(config.keywords) ? [...config.keywords] : form.keywords
    form.requirements = config.requirements || form.requirements
    form.diagram = config.diagram === true || selectedTemplate.value?.imageConfig?.enabled === true
    form.publicSupplement = false
    form.citationCheck = config.citationCheck !== false && config.citation_check !== false
    await nextTick()
    if (generation !== sourceTaskGeneration || session !== portalStore.workspaceEpoch) return
    const copiedOutline = Array.isArray(task.outline) && task.outline.length
      ? task.outline
      : outline.value
    outline.value = copiedOutline.map(item => ({ ...item, prompt: item.prompt ?? item.description ?? '' }))
    form.templatePrompt = config.templatePrompt ?? config.template_prompt ?? form.templatePrompt
    form.length = config.options?.length || 'standard'
    lengthTarget.value = totalWords.value
    setSelection([...selectionReferences(task.selectedItems || []), ...selectionReferences(config.selectedItemIds || config.selected_item_ids || [])])
    ElMessage.success('已载入原任务配置及全部选材 ID，正在核验当前授权和可用性')
  } catch (error) {
    if (generation === sourceTaskGeneration && session === portalStore.workspaceEpoch) sourceTaskError.value = error?.msg || '原任务配置加载失败，选材范围尚未确认，请重试'
  } finally {
    if (generation === sourceTaskGeneration) sourceTaskLoading.value = false
  }
}
</script>

<style scoped>
.ps-create-context { grid-template-columns: 44px minmax(0, 1fr); gap: 12px; align-items: center; }
.ps-create-back { grid-column: auto; width: 44px; height: 44px; padding: 0; justify-content: center; border: 1px solid var(--ps-line); border-radius: 8px; background: #fff; }
.ps-create-back svg { width: 18px; height: 18px; }
.ps-create-back:hover { border-color: var(--ps-blue); background: var(--ps-blue-soft); }
.ps-create-back:hover svg { transform: none; }
.ps-outline-heading h2, .ps-generation-settings h2 { margin: 0; font-size: 17px; }
.ps-outline-heading p, .ps-task-writing p { margin: 8px 0 16px; color: var(--ps-muted); font-size: 13px; line-height: 1.6; }
.ps-task-writing { margin-bottom: 24px; padding-bottom: 20px; border-bottom: 1px solid var(--ps-line); }
.ps-task-writing > label { display: block; margin-bottom: 10px; font-weight: 600; }
.ps-task-writing .ps-option-row { margin-top: 12px; }
.ps-template-choice { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(240px, 100%), 1fr)); gap: 12px; }
.ps-template-choice > button { min-width: 0; text-align: left; overflow-wrap: anywhere; }
.ps-template-choice > button:focus-visible { outline: 2px solid var(--ps-blue); outline-offset: 2px; }
.ps-form-grid-wide { grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px 16px; }
.ps-form-grid-wide > label { min-width: 0; }
.ps-form-grid-wide :deep(.el-date-editor), .ps-form-grid-wide :deep(.el-input-tag) { width: 100%; }
.ps-outline-editor .ps-outline-description { grid-column: 2 / -1; width: 100%; }
.ps-outline-row { gap: 8px 12px; align-items: start; }
.ps-template-options { grid-template-columns: repeat(2, minmax(0, 1fr)); }
.ps-template-structure { margin: 20px 0; padding: 16px; border: 1px solid var(--ps-line); border-radius: 8px; background: #fff; }
.ps-step-explanation { flex-shrink: 0; margin: 0 0 16px; color: var(--ps-muted); font-size: 13px; line-height: 1.7; }
.ps-step-explanation strong { margin-inline: 4px; color: var(--ps-ink); }
.ps-template-chapters { margin: 0; padding-left: 24px; }
.ps-template-chapters li { padding-bottom: 10px; border-bottom: 1px solid var(--ps-line-soft); }
.ps-template-chapters li:last-child { border-bottom: 0; }
.ps-template-chapters p { margin: 0 0 4px; color: var(--ps-muted); line-height: 1.7; }
.ps-generation-settings { margin-top: 24px; padding-top: 20px; border-top: 1px solid var(--ps-line); }
.ps-generation-settings .ps-template-options { margin-top: 16px; }
.ps-length-setting { display: flex; flex-direction: column; gap: 8px; min-width: 0; }
.ps-length-setting > label { color: var(--ps-ink); font-weight: 600; }
.ps-length-setting > small { color: var(--ps-muted); font-size: 12px; line-height: 1.6; }
.ps-length-custom { display: flex; align-items: center; flex-wrap: wrap; gap: 8px; }
.ps-length-custom > .el-input-number { flex: 1; min-width: 140px; }
.ps-length-custom > .el-button { margin: 0; }
.ps-chapter-summary { display: flex; align-items: center; gap: 12px; width: 100%; min-width: 0; padding: 10px 12px 10px 0; line-height: 1.6; }
.ps-chapter-summary strong { flex: 1; min-width: 0; overflow-wrap: anywhere; }
.ps-chapter-summary > span { flex-shrink: 0; color: var(--ps-muted); font-size: 12px; }
.ps-template-structure :deep(.el-collapse-item__header) { height: auto; min-height: 52px; }
.ps-template-structure :deep(.el-collapse-item__content) { padding: 4px 0 20px; }
.ps-outline-row > .ps-outline-description { margin: 4px 0 12px; }
.ps-report-review { margin-top: 24px; }
.ps-report-review :deep(.el-descriptions__body) { overflow-wrap: anywhere; }
.ps-research-create-page .ps-material-picker { grid-template-columns: minmax(0, 1fr); }
.ps-material-keywords { display: flex; flex-wrap: wrap; align-items: center; gap: 6px 8px; color: var(--ps-muted); font-size: 13px; }
.ps-material-keywords .el-button { margin: 0; max-width: 100%; height: auto; min-height: 24px; white-space: normal; overflow-wrap: anywhere; }
.ps-research-create-page .ps-material-source { min-height: 0; padding: 0; border: 0; }
.ps-research-create-page .ps-material-step { display: flex; flex-direction: column; overflow: hidden; }
.ps-material-step .ps-material-picker,
.ps-material-step .ps-material-source { display: flex; flex-direction: column; flex: 0 1 auto; min-height: 0; overflow: hidden; }
.ps-material-step .ps-research-material-toolbar,
.ps-material-step .ps-tabs-line { flex-shrink: 0; }
.ps-research-material-scroll { flex: 0 1 auto; min-height: 0; overflow-y: auto; scrollbar-gutter: stable; }
.ps-research-material-toolbar { display: flex; align-items: center; gap: 12px; }
.ps-research-material-toolbar .ps-search-inline { flex: 1; min-width: 0; }
.ps-research-material-toolbar .el-button { margin: 0; flex-shrink: 0; }
.ps-material-selected-count { flex-shrink: 0; color: var(--ps-muted); font-size: 13px; white-space: nowrap; }
.ps-research-create-page .ps-material-pagination { flex-shrink: 0; margin: 0; padding: 12px 20px; border-top: 1px solid var(--ps-line); background: #fff; }
.ps-research-create-page .ps-material-option { grid-template-columns: 24px minmax(0, 1fr) auto; padding-inline: 8px; }
.ps-material-parse-status { display: flex; flex-direction: row; align-items: center; gap: 8px; color: var(--ps-muted); white-space: nowrap; }
.ps-material-option.is-selected { background: var(--ps-blue-soft); border-radius: 6px; }
.ps-upload-error { color: var(--el-color-danger); line-height: 1.6; }
.ps-upload-drop { display: flex; flex-direction: column; align-items: center; gap: 10px; min-height: 156px; padding: 24px 16px; border: 1px dashed var(--el-border-color); border-radius: 8px; background: var(--el-fill-color-lighter); color: var(--el-color-primary); cursor: pointer; }
.ps-upload-drop svg { width: 28px; height: 28px; flex-shrink: 0; }
.ps-upload-drop small { color: var(--el-text-color-secondary); line-height: 1.6; }
.ps-upload-drop:disabled { cursor: wait; opacity: .65; }
.ps-upload-drop:focus-visible { outline: 2px solid var(--el-color-primary); outline-offset: 3px; }
.ps-step-footer { display: flex; gap: 12px; }
.ps-step-footer-actions { display: flex; align-items: center; gap: 8px; margin-left: auto; flex-shrink: 0; }
.ps-step-footer-actions .el-button { margin: 0; }
@media (max-width: 760px) {
  .ps-research-material-toolbar { flex-wrap: wrap; }
  .ps-research-material-toolbar .ps-search-inline { flex-basis: 100%; }
  .ps-template-options, .ps-form-grid-wide { grid-template-columns: minmax(0, 1fr); }
  .ps-create-heading h1 { font-size: 22px; line-height: 1.4; }
}
</style>
