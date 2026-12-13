<template>
  <div class="pipeline-page pipeline-report-page ws-list-page">
    <el-card shadow="never" class="panel-card report-filter-card">
      <div class="report-management-filters">
        <el-input v-model.trim="keyword" clearable aria-label="查询成果名称或作者" placeholder="查询成果名称或作者" />
        <el-select v-model="statusFilter" clearable aria-label="成果业务状态" placeholder="全部业务状态"><el-option v-for="value in statusOptions" :key="value" :value="value" :label="getReportStatusMeta(value).label" /></el-select>
        <el-button v-if="keyword || statusFilter" @click="keyword = ''; statusFilter = ''">清除筛选</el-button>
        <span class="report-management-scope" aria-live="polite">共 {{ total }} 份</span>
        <div class="heading-actions">
          <el-button v-if="selectedIds.length" plain type="danger" :icon="Delete" :loading="batchDeleting" :disabled="batchDeleting" @click="handleBatchDelete">批量删除（{{ selectedIds.length }}）</el-button>
          <el-button v-if="reportKind !== 'digest'" type="primary" :icon="Refresh" :loading="loading" @click="loadReports">刷新列表</el-button>
        </div>
      </div>
    </el-card>
    <el-alert v-if="reportError" type="warning" show-icon :closable="false" class="report-load-error">
      <template #title>{{ reportError }}</template><template #default><el-button class="ps-ui-action report-retry" @click="loadReports">重新加载</el-button></template>
    </el-alert>
    <el-card v-else shadow="never" class="panel-card report-list-card ws-list-panel">
      <div ref="listRegion" v-loading="loading" :aria-busy="loading" class="ws-list-scroll report-list-grid" tabindex="0" aria-label="成果列表滚动区">
        <div class="report-list-header">
          <span class="report-select-cell"><el-checkbox :model-value="allSelected" :indeterminate="someSelected" :disabled="!pagedRows.length || batchDeleting" aria-label="全选本页成果" @change="toggleSelectAll" /></span>
          <span>序号</span>
          <span>名称</span>
          <span>类型</span>
          <span>状态</span>
          <span>{{ reportKind === 'digest' ? '覆盖周期' : '作者' }}</span>
          <span>更新时间</span>
          <span>操作</span>
        </div>
        <ol v-if="pagedRows.length" :start="pageOffset + 1" class="report-list" role="list" :aria-label="reportKind === 'digest' ? '简报列表' : '报告列表'">
          <li v-for="(row, index) in pagedRows" :key="row.id" class="report-list-item">
            <span class="report-select-cell"><el-checkbox :model-value="selectedIds.includes(String(row.id))" :disabled="batchDeleting" :aria-label="`选择 ${row.title}`" @change="toggleSelectRow(row)" /></span>
            <span class="report-list-index">{{ pageOffset + index + 1 }}</span>
            <h2 class="report-list-title">{{ row.title }}</h2>
            <span class="report-list-type">{{ reportTypeLabel(row.reportType || row.type) }}</span>
            <el-tag class="report-list-status" :type="getReportStatusMeta(row.status).type" effect="light" size="small">{{ getReportStatusMeta(row.status).label }}</el-tag>
            <span class="report-list-period">{{ reportKind === 'digest' ? (reportPeriod(row) || '—') : (row.owner || '—') }}</span>
            <time class="report-list-time">{{ row.updated_at || row.updatedAt || '—' }}</time>
            <div class="report-list-actions">
              <el-button plain type="primary" :icon="View" @click="openReport(row)">查看详情</el-button>
              <el-button v-hasPermi="['pipeline:report:export']" plain type="primary" :icon="Download" :disabled="!canExportReport(row) || Boolean(downloadingReportId)" :loading="downloadingReportId === row.id" @click="handleExportReport(row)">导出</el-button>
              <el-button plain type="danger" :icon="Delete" :loading="deletingReportId === row.id" :disabled="Boolean(deletingReportId) || batchDeleting" @click="handleDeleteReport(row)">删除</el-button>
            </div>
          </li>
        </ol>
        <el-empty v-else-if="!loading" description="当前条件下暂无成果" />
      </div>
      <pagination
        v-if="total"
        v-model:page="page"
        v-model:limit="pageSize"
        :total="total"
        :auto-scroll="false"
        class="report-list-pagination"
      />
    </el-card>
    <ReportDetailDialog v-model="detailVisible" :report-id="selectedReportId" />
  </div>
</template>

<script setup>
import { computed, ref, watch } from 'vue'
import { usePagedResults } from '@/utils/portal/usePagedResults'
import useUserStore from '@/store/modules/user'
import { useRoute } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { Delete, Download, Refresh, View } from '@element-plus/icons-vue'
import { deletePipelineResearchReport, exportPipelineReport, listPipelineAdminReports } from '@/api/pipeline/intelligence'
import { canExportReport, getReportStatusMeta } from '@/utils/pipeline/reportPresentation'
import ReportDetailDialog from './components/ReportDetailDialog.vue'

defineOptions({ name: 'PipelineReport' })

const route = useRoute()
const detailVisible = ref(false)
const selectedReportId = ref('')
const reportKind = computed(() => route.path === '/pipeline/digest' ? 'digest' : 'research')
const keyword = ref('')
const statusFilter = ref('')
const statusOptions = computed(() => ['completed', 'failed', 'queued', 'running', 'draft'])
const downloadingReportId = ref('')
const deletingReportId = ref('')
const selectedIds = ref([])
const batchDeleting = ref(false)
const allSelected = computed(() => pagedRows.value.length > 0 && pagedRows.value.every(row => selectedIds.value.includes(String(row.id))))
const someSelected = computed(() => selectedIds.value.length > 0 && !allSelected.value)
function toggleSelectRow(row) {
  const id = String(row.id)
  selectedIds.value = selectedIds.value.includes(id) ? selectedIds.value.filter(x => x !== id) : [...selectedIds.value, id]
}
function toggleSelectAll(checked) {
  selectedIds.value = checked ? pagedRows.value.map(row => String(row.id)) : []
}
const listRegion = ref(null)
const page = ref(1)
const pageSize = ref(10)
const pageOffset = computed(() => (page.value - 1) * pageSize.value)
watch([page, pageSize], () => { selectedIds.value = [] })
const params = computed(() => ({ pageNum: page.value, pageSize: pageSize.value, keyword: keyword.value, status: statusFilter.value, kind: reportKind.value }))
const { rows: pagedRows, total, error: reportError, loading, refresh: loadReports } = usePagedResults(listPipelineAdminReports, params, computed(() => useUserStore().id), page)

watch([keyword, statusFilter, reportKind, pageSize], () => {
  page.value = 1
}, { flush: 'sync' })


watch([page, pageSize, keyword, statusFilter, reportKind], () => {
  if (listRegion.value) listRegion.value.scrollTop = 0
}, { flush: 'post' })

const reportTypeLabels = {
  research: '科研报告',
  'research-demand': '科研需求报告',
  'technology-route': '技术路线报告',
  'project-demand': '科技项目需求表',
  daily: '日报',
  weekly: '周报',
  monthly: '月报'
}
function reportTypeLabel(type) {
  return reportTypeLabels[type] || type || (reportKind.value === 'digest' ? '情报简报' : '科研报告')
}
function reportPeriod(row) {
  const period = row.period || row.metadata?.period
  return Array.isArray(period) ? period.join(' 至 ') : period
}

function downloadMarkdown(fileName, content) {
  const blob = new Blob([content], { type: 'text/markdown;charset=utf-8' })
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = fileName || '科技情报报告.md'
  document.body.appendChild(link)
  link.click()
  document.body.removeChild(link)
  URL.revokeObjectURL(url)
}

async function handleExportReport(row) {
  if (!canExportReport(row) || downloadingReportId.value) return
  downloadingReportId.value = row.id
  try {
    const res = await exportPipelineReport(row.id, { allowDraft: row.requiresReview })
    downloadMarkdown(res.data.file_name, res.data.content)
    ElMessage.success(res.data.isDraft ? '草稿已导出' : '报告已导出')
  } catch (error) {
    ElMessage.warning('报告导出失败，请稍后重试')
  } finally {
    downloadingReportId.value = ''
  }
}

async function handleBatchDelete() {
  if (!selectedIds.value.length || batchDeleting.value) return
  const count = selectedIds.value.length
  try {
    await ElMessageBox.confirm(`确认删除选中的 ${count} 份成果？删除后无法恢复，生成任务与导出记录会一并删除。`, '批量删除成果', {
      type: 'warning', confirmButtonText: '确认删除', cancelButtonText: '取消'
    })
  } catch { return }
  batchDeleting.value = true
  let ok = 0
  let firstError = ''
  for (const id of [...selectedIds.value]) {
    try {
      await deletePipelineResearchReport(id)
      ok += 1
    } catch (error) {
      firstError = firstError || error?.msg || error?.message || ''
    }
  }
  batchDeleting.value = false
  selectedIds.value = []
  await loadReports()
  if (ok === count) ElMessage.success(`已删除 ${ok} 份成果`)
  else ElMessage.warning(`已删除 ${ok} 份，${count - ok} 份删除失败${firstError ? `（${firstError}）` : ''}`)
}

async function handleDeleteReport(row) {
  if (!row?.id || deletingReportId.value) return
  try {
    await ElMessageBox.confirm(`确认删除「${row.title}」？删除后无法恢复，生成任务与导出记录会一并删除。`, '删除成果', {
      type: 'warning', confirmButtonText: '确认删除', cancelButtonText: '取消'
    })
  } catch { return }
  deletingReportId.value = row.id
  try {
    await deletePipelineResearchReport(row.id)
    ElMessage.success('已删除')
    await loadReports()
  } catch (error) {
    ElMessage.error(error?.msg || error?.message || '删除失败，请稍后重试')
  } finally {
    deletingReportId.value = ''
  }
}

function openReport(row) {
  if (!row?.id) return ElMessage.warning('当前成果缺少有效编号，暂时无法查看')
  selectedReportId.value = String(row.id)
  detailVisible.value = true
}


</script>

<style scoped>
.pipeline-report-page .report-filter-card { margin-bottom: 14px; }
.pipeline-report-page .report-filter-card :deep(.el-card__body) { padding: 14px 16px; }
.report-list-card :deep(.el-card__body) { padding: 0; }
.report-list-grid {
  --report-list-inset: 20px;
  display: grid;
  grid-template-columns: 28px calc(32px + var(--report-list-inset)) minmax(0, 1fr) max-content max-content minmax(0, max-content) minmax(0, max-content) max-content;
  column-gap: 28px;
  align-content: start;
}
.report-list-grid > *,
.report-list-item { grid-column: 1 / -1; }
.report-list-header,
.report-list,
.report-list-item {
  display: grid;
  grid-template-columns: subgrid;
}
.report-list { margin: 0; padding: 0; list-style: none; }
.report-select-cell { display: flex; align-items: center; justify-content: center; }
.report-list-header,
.report-list-item {
  align-items: center;
  padding-block: 14px;
  border-bottom: 1px solid var(--el-border-color-lighter);
}
.report-list-header {
  position: sticky;
  top: 0;
  z-index: 1;
  padding-block: 10px;
  background: var(--el-fill-color-light);
  color: var(--el-text-color-regular);
  font-size: 13px;
  font-weight: 600;
  line-height: 20px;
  white-space: nowrap;
}
.report-list-header > :first-child,
.report-list-index { margin-inline-start: var(--report-list-inset); text-align: center; }
.report-list-header > :last-child,
.report-list-actions { margin-inline-end: var(--report-list-inset); }
.report-list-header > :last-child { text-align: center; }
.report-list-header > :nth-child(3),
.report-list-header > :nth-child(4),
.report-list-header > :nth-child(5),
.report-list-header > :nth-child(6) { text-align: center; }
.report-list-item:last-child { border-bottom: 0; }
.report-list-index { color: var(--el-text-color-secondary); font-size: 13px; font-variant-numeric: tabular-nums; }
.report-list-title { margin: 0; min-width: 0; color: var(--el-text-color-primary); font-size: 16px; font-weight: 600; line-height: 1.5; overflow-wrap: anywhere; }
.report-list-type,
.report-list-period,
.report-list-time { min-width: 0; color: var(--el-text-color-secondary); font-size: 13px; white-space: nowrap; justify-self: center; }
.report-list-status { justify-self: center; }
.report-list-period,
.report-list-time { overflow: hidden; text-overflow: ellipsis; }
.report-list-actions { display: flex; flex-wrap: wrap; justify-content: center; gap: 8px; }
.report-list-actions .el-button { margin: 0; }
.report-list-card .report-list-pagination { padding-inline: 16px; border-top: 1px solid var(--el-border-color-lighter); }
.report-list-pagination :deep(.el-pagination) { flex-wrap: wrap; justify-content: flex-end; }
.heading-actions { display: flex; flex-wrap: wrap; gap: 10px; margin-left: auto; }
.heading-actions .el-button { margin: 0; }
.report-load-error { margin: 18px 0; }
.report-retry { padding: 0; border: 0; background: transparent; color: #409eff; cursor: pointer; font-size: 13px; }
.report-management-filters { display: flex; align-items: center; flex-wrap: wrap; gap: 12px; }
.report-management-filters .el-input { flex: 1 1 260px; }
.report-management-filters .el-select { flex: 0 1 180px; }
.report-management-scope { margin: 0; color: #526277; font-size: 13px; white-space: nowrap; }
@media (max-width: 640px) {
  .report-list-grid {
    --report-list-inset: 14px;
    grid-template-columns: calc(24px + var(--report-list-inset)) minmax(0, 1fr);
    column-gap: 12px;
  }
  .report-list-header,
  .report-list-item {
    grid-template-columns: calc(24px + var(--report-list-inset)) minmax(0, 1fr);
    align-items: start;
    row-gap: 8px;
  }
  .report-list-header { font-size: 12px; }
  .report-list-header > :nth-child(n + 3) { display: none; }
  .report-list-index { grid-column: 1; grid-row: 1; line-height: 24px; }
  .report-list-title { grid-column: 2; grid-row: 1; margin-inline-end: var(--report-list-inset); }
  .report-list-type,
  .report-list-status,
  .report-list-period,
  .report-list-time { grid-column: 2; justify-self: start; }
  .report-list-actions { grid-column: 2; margin-inline-end: var(--report-list-inset); justify-content: flex-start; }
  .report-list-pagination :deep(.el-pagination__jump) { display: none; }
  .report-management-filters > * { flex: 1 1 100%; min-width: 0; }
  .heading-actions { width: 100%; }
}
</style>
