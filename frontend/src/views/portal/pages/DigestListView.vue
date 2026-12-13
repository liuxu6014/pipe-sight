<template>
  <div class="ps-page ps-list-page ps-digest-page">
    <div class="ps-toolbar ps-digest-toolbar"><div class="ps-search-inline"><Search /><input v-model.trim="keyword" aria-label="搜索简报或计划名称" placeholder="搜索简报或计划名称" /></div><template v-if="activeTab !== '自动任务'"><el-date-picker v-model="date" aria-label="简报覆盖周期" type="daterange" value-format="YYYY-MM-DD" start-placeholder="覆盖开始日期" end-placeholder="覆盖结束日期" /><el-select v-model="status" aria-label="简报状态" style="width: 130px"><el-option label="全部状态" value="all" /><el-option v-for="value in reportStatuses" :key="value" :label="value" :value="value" /></el-select></template><el-button v-if="hasActiveFilters" @click="resetFilters">清除筛选</el-button><el-button :icon="Plus" @click="editSchedule()">新建任务</el-button><el-button type="primary" :icon="Plus" @click="router.push('/portal/digests/create')">新建简报</el-button></div>
    <div v-if="currentError" class="ps-inline-state is-warning" role="alert"><span>{{ currentError }}</span><el-button plain @click="refreshCurrent">重试</el-button></div>
    <div class="ps-digest-tabs ps-segmented-row"><el-segmented v-model="activeTab" :options="tabs" aria-label="简报与自动计划" /></div>
    <section v-if="activeTab !== '自动任务'" ref="listRegion" class="ps-panel ps-digest-list ps-list-scroll" tabindex="0" aria-label="简报列表">
      <el-table v-if="filteredReports.length" :data="pagedReports" row-key="id" :max-height="listHeight" :default-sort="tableSort" @sort-change="changeReportSort" style="width: 100%" class="ps-digest-records-table">
        <el-table-column type="index" label="序号" width="72" header-align="center" align="center" :index="indexMethod" />
        <el-table-column header-align="center" align="center" prop="title" label="简报名称" min-width="320" sortable="custom" :sort-orders="['ascending', 'descending']"><template #default="{ row }">
          <div class="ps-digest-identity">
            <el-icon class="ps-digest-file-icon" aria-hidden="true"><Document /></el-icon>
            <div class="ps-digest-title-copy">
              <el-link underline="hover" :href="$router.resolve(row.path || '/portal').href" class="ps-digest-title-link" :disabled="!row.path" @click.prevent="router.push(row.path)">{{ row.title }}</el-link>
              <small v-if="row.sources != null">{{ row.sources }} 条来源</small>
            </div>
          </div>
        </template></el-table-column>
        <el-table-column header-align="center" align="center" label="类型" min-width="90"><template #default="{ row }"><el-tag effect="plain" :type="scheduleType(row.reportType || row.type) === '月报' ? 'success' : 'primary'">{{ scheduleType(row.reportType || row.type) }}</el-tag></template></el-table-column>
        <el-table-column header-align="center" align="center" prop="period" label="覆盖周期" min-width="220"><template #default="{ row }"><span class="ps-digest-period">{{ row.period }}</span></template></el-table-column>
        <el-table-column header-align="center" align="center" label="状态" min-width="104"><template #default="{ row }"><el-tag :type="({ success: 'success', warning: 'warning', running: 'primary', danger: 'danger' })[statusClass(row.status)] || 'info'">{{ row.status }}</el-tag></template></el-table-column>
        <el-table-column header-align="center" align="center" prop="generatedAt" label="生成时间" min-width="180" sortable="custom" :sort-orders="['descending', 'ascending']"><template #default="{ row }"><time v-if="row.generatedAt">{{ row.generatedAt }}</time><span v-else>—</span></template></el-table-column>
        <el-table-column header-align="center" label="操作" min-width="240" align="center">
          <template #default="{ row: report }">
            <div class="ps-digest-row-actions">
              <el-button type="primary" plain :disabled="!report.path" @click="router.push(report.path)">{{ report.hasOutput ? '查看' : '生成记录' }}</el-button>
              <template v-if="report.hasOutput">
                <el-button plain :loading="exportingId === report.id" :disabled="Boolean(exportingId)" :title="report.requiresReview ? '导出草稿 Markdown' : '导出 Markdown'" @click="exportDigest(report)">导出</el-button>
              </template>
              <el-button type="danger" plain :loading="deletingReportId === report.id" :disabled="deletingReportId !== null" @click="deleteReport(report)">删除</el-button>
            </div>
          </template>
        </el-table-column>
      </el-table>
      <el-skeleton v-if="reportsLoading && !pagedReports.length" :rows="4" animated />
      <div v-else-if="!filteredReports.length && !currentError" class="ps-empty-state" role="status">暂无简报</div>
    </section>
    <section v-else ref="listRegion" class="ps-panel ps-digest-list ps-schedule-list ps-list-scroll" tabindex="0" aria-label="简报自动任务列表">
      <el-table v-if="pagedSchedules.length" :data="pagedSchedules" row-key="id" :max-height="listHeight" class="ps-digest-records-table ps-schedule-table" style="width: 100%">
        <el-table-column label="名称" min-width="172" header-align="center">
          <template #default="{ row: schedule }">
            <h2 class="ps-schedule-name">{{ schedule.name }}</h2><el-tag v-if="schedule.suspended" type="danger" effect="light">配置待修复</el-tag><small v-if="schedule.lastError" class="ps-schedule-error">{{ schedule.lastError }}</small>
          </template>
        </el-table-column>
        <el-table-column label="关键词" min-width="106" header-align="center">
          <template #default="{ row: schedule }">
            <span class="ps-schedule-keywords">{{ (schedule.config?.keywords ?? schedule.generationConfig?.keywords ?? []).join('、') || '不限' }}</span>
          </template>
        </el-table-column>
        <el-table-column label="类型" width="60" align="center" header-align="center" class-name="ps-schedule-type-cell">
          <template #default="{ row: schedule }">
            <el-tag effect="plain">{{ scheduleType(schedule.reportType) }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="执行时间" min-width="108" header-align="center">
          <template #default="{ row: schedule }"><span class="ps-schedule-timing">{{ scheduleTimeDescription(schedule) }}</span></template>
        </el-table-column>
        <el-table-column label="结果统计" min-width="164" align="center">
          <template #header><span title="累计执行结果，包含已有记录和后续执行">结果统计</span></template>
          <template #default="{ row: schedule }">
            <div v-if="schedule.resultStats" class="ps-schedule-stats">
              <span>成功 <strong>{{ schedule.resultStats.success }}</strong></span>
              <span>失败 <strong>{{ schedule.resultStats.failed }}</strong></span>
              <span>跳过 <strong>{{ schedule.resultStats.skipped }}</strong></span>
            </div>
            <span v-else aria-label="暂无统计">—</span>
          </template>
        </el-table-column>
        <el-table-column label="下次执行" min-width="113" header-align="center"><template #default="{ row: schedule }"><span class="ps-schedule-next-run">{{ schedule.suspended ? '已挂起' : schedule.enabled ? (schedule.nextRetryTime ? '重试：' + formatBusinessTime(schedule.nextRetryTime) : formatBusinessTime(schedule.nextRunTime) || '等待调度确认') : '停用' }}</span></template></el-table-column>
        <el-table-column label="操作" min-width="171" header-align="center" align="right">
          <template #default="{ row: schedule }">
            <div class="ps-schedule-actions">
              <el-button plain @click="editSchedule(schedule)">{{ isDaily(schedule) ? '查看计划' : '编辑计划' }}</el-button>
              <template v-if="!isDaily(schedule)">
                <el-button type="primary" plain :loading="runningScheduleId === schedule.id" :disabled="!schedule.enabled || !!runningScheduleId" @click="runSchedule(schedule)">立即补跑</el-button>
                <el-switch :model-value="schedule.enabled" :loading="changingScheduleId === schedule.id" :disabled="!!changingScheduleId" :aria-label="`${schedule.name}自动计划开关`" active-text="启用" inactive-text="停用" @change="toggleSchedule(schedule)" />
              </template>
              <el-button
                type="danger"
                plain
                :loading="deletingScheduleId === schedule.id"
                :disabled="schedule.canDelete !== true || !!deletingScheduleId"
                :title="schedule.canDelete === true ? '删除自动计划' : '已有生成历史，无法删除'"
                @click="removeSchedule(schedule)"
              >删除</el-button>
            </div>
          </template>
        </el-table-column>
      </el-table>
      <el-skeleton v-if="schedulesLoading && !schedules.length" :rows="4" animated />
      <div v-else-if="!filteredSchedules.length && !currentError && !schedulesLoading" class="ps-empty-state" role="status">暂无自动任务</div>
    </section>
    <div v-if="listTotal && !currentError" class="ps-pagination" aria-label="情报简报列表分页"><el-pagination v-model:current-page="currentPage" v-model:page-size="pageSize" :page-sizes="[10, 20, 50]" :total="listTotal" :pager-count="5" layout="total, sizes, ->, prev, pager, next, jumper" background /></div>
    <DigestScheduleDialog v-model="scheduleDialog" :record="editingSchedule" @saved="scheduleSaved" />
  </div>
</template>

<script setup>
import { formatBusinessTime } from '@/utils/portal/businessTime'
import { toRefs, computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { bindListQuery } from '@/utils/portal/listQuery'
import { usePagedResults } from '@/utils/portal/usePagedResults'
import { reportSummaryRow } from '@/utils/portal/reportSummary'
import { deletePipelineResearchReport, listPipelineResearchReports } from '@/api/pipeline/intelligence'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { Document, Plus, Search } from '@element-plus/icons-vue'
import usePortalStore from '@/store/modules/portal'
import { exportPipelineResearchReport } from '@/api/pipeline/intelligence'
import { deletePipelineDigestSchedule, listPipelineDigestSchedules, runPipelineDigestSchedule, updatePipelineDigestSchedule } from '@/api/pipeline/intelligence'
import { periodOverlaps } from '../utils/workspace'
import { hasReportOutput } from '@/utils/portal/personalReports'
import DigestScheduleDialog from '../components/DigestScheduleDialog.vue'
import { readScheduleForm, scheduleSummary } from '@/utils/portal/digestScheduleEditor'

const router = useRouter()
const route = useRoute()
const portalStore = usePortalStore()
const listRegion = ref(null)
const listHeight = ref()
let listResizeObserver
watch(listRegion, element => {
  listResizeObserver?.disconnect()
  if (!element || typeof ResizeObserver === 'undefined') return
  listResizeObserver = new ResizeObserver(([entry]) => {
    listHeight.value = Math.max(1, Math.floor(entry.contentRect.height))
  })
  listResizeObserver.observe(element)
}, { flush: 'post' })
const controls = bindListQuery(route, router, { q: '', dates: [], status: 'all', tab: '', sort: 'generated-desc', page: 1, size: 10 })
const { q: keyword, status, page: currentPage, size: pageSize } = toRefs(controls)
function indexMethod(index) { return (currentPage.value - 1) * pageSize.value + index + 1 }
const date = computed({ get: () => controls.dates, set: value => { controls.dates = value || [] } })
const reportSorts = ['generated-desc', 'generated-asc', 'title', 'title-desc']
const sort = computed({ get: () => reportSorts.includes(controls.sort) ? controls.sort : 'generated-desc', set: value => { controls.sort = value } })
const tableSort = computed(() => ({
  prop: sort.value.startsWith('title') ? 'title' : 'generatedAt',
  order: ['title', 'generated-asc'].includes(sort.value) ? 'ascending' : 'descending'
}))
function changeReportSort({ prop, order }) {
  sort.value = prop === 'title' && order ? (order === 'descending' ? 'title-desc' : 'title')
    : order === 'ascending' ? 'generated-asc' : 'generated-desc'
}
const tabLabels = { '': '全部', weekly: '周报', monthly: '月报', schedules: '自动任务' }
const activeTab = computed({
  get: () => tabLabels[controls.tab] || '全部',
  set: label => { controls.tab = Object.keys(tabLabels).find(key => tabLabels[key] === label) || '' }
})
const hasActiveFilters = computed(() => Boolean(keyword.value
  || (activeTab.value !== '自动任务' && (date.value?.length || status.value !== 'all'))))
const scheduleDialog = ref(false), editingSchedule = ref(null)
function editSchedule(row = null) { editingSchedule.value = row; scheduleDialog.value = true }
async function scheduleSaved() { activeTab.value = '自动任务'; await loadSchedules() }
function scheduleTimeDescription(row) { return scheduleSummary(readScheduleForm(row), { showTimezone: false }) }
const exportingId = ref('')
const deletingReportId = ref(null)
const schedules = ref([])
const schedulesLoading = ref(false)
const schedulesError = ref('')
let disposed = false, scheduleRequest = 0, refreshTimer, reportRefreshTimer
const currentError = computed(() => activeTab.value === '自动任务' ? schedulesError.value : reportsError.value)
const reportStatuses = computed(() => ['已完成', '生成中', '生成失败', '已取消'])
const runningScheduleId = ref('')
const changingScheduleId = ref('')
const deletingScheduleId = ref('')
const tabs = Object.values(tabLabels)
function isDaily(row) { return ['daily', '日报'].includes(row?.reportType || row?.type) }
const filteredSchedules = computed(() => schedules.value.filter(item => !keyword.value || item.name.includes(keyword.value)))
const params = computed(() => ({ pageNum: currentPage.value, pageSize: pageSize.value, keyword: keyword.value, status: status.value, kind: ({ '周报': 'weekly', '月报': 'monthly' })[activeTab.value] || 'brief', sort: sort.value, start: date.value?.[0] || '', end: date.value?.[1] || '' }))
const { rows: digestRows, total: reportsTotal, error: reportsError, loading: reportsLoading, refresh: loadReports } = usePagedResults(listPipelineResearchReports, params, computed(() => portalStore.workspaceEpoch), currentPage, computed(() => activeTab.value !== '自动任务'))
const pagedReports = computed(() => digestRows.value.map(item => { const row = reportSummaryRow(item); return { ...row, status: row.hasOutput ? '已完成' : row.statusLabel } }))
const filteredReports = pagedReports
function queueReportRefresh() {
  clearTimeout(reportRefreshTimer)
  if (disposed || activeTab.value === '自动任务' || reportsLoading.value || reportsError.value || !pagedReports.value.some(row => row.listStatus === 'active')) return
  reportRefreshTimer = setTimeout(() => { if (typeof document === 'undefined' || !document.hidden) void loadReports(); else queueReportRefresh() }, 5000)
}
watch([pagedReports, reportsLoading, reportsError, activeTab], queueReportRefresh)
const listTotal = computed(() => activeTab.value === '自动任务' ? filteredSchedules.value.length : reportsTotal.value)
const pagedSchedules = computed(() => filteredSchedules.value.slice((currentPage.value - 1) * pageSize.value, currentPage.value * pageSize.value))
watch(listTotal, count => { if (activeTab.value === '自动任务') currentPage.value = Math.min(currentPage.value, Math.max(1, Math.ceil(count / pageSize.value))) })
function typeClass(value) { return ({ '日报': 'daily', '周报': 'weekly', '月报': 'monthly', '自动任务': 'auto' })[value] || 'daily' }
function statusClass(value) { return ({ '已完成': 'success', '生成中': 'running', '排队中': 'running', '生成失败': 'danger', '已取消': 'info', '暂无正文': 'info' })[value] || 'info' }
function scheduleType(value) { return ({ daily: '日报', weekly: '周报', monthly: '月报' })[value] || value }
function digestReportState(report) {
  if (hasReportOutput(report)) return { hasOutput: true, path: `/portal/digests/${report.id}`, status: report.status }
  const task = (portalStore.tasks || []).find(item => String(item.reportId) === String(report.id))
  return {
    hasOutput: false,
    path: task ? `/portal/research/tasks/${task.id}` : '',
    status: ({ queued: '排队中', running: '生成中', failed: '生成失败', dead_letter: '待人工处理', cancelled: '已取消', completed: '正文未就绪' })[task?.status] || '暂无正文',
  }
}
function resetFilters() { keyword.value = ''; date.value = []; status.value = 'all' }
function refreshCurrent() { return activeTab.value === '自动任务' ? loadSchedules() : loadReports() }
async function exportDigest(report) {
  if (!hasReportOutput(report)) return ElMessage.warning('当前简报暂无正文，请先查看生成记录')
  exportingId.value = report.id
  try {
    const res = await exportPipelineResearchReport(report.id, { allowDraft: report.requiresReview })
    const blob = new Blob([res.data.content], { type: 'text/markdown;charset=utf-8' })
    const url = URL.createObjectURL(blob)
    const link = document.createElement('a')
    link.href = url
    link.download = res.data.fileName || `${report.title}.md`
    document.body.appendChild(link)
    link.click()
    link.remove()
    URL.revokeObjectURL(url)
    ElMessage.success(res.data.isDraft ? '草稿已导出' : '情报简报已导出')
  } catch (error) {
    ElMessage.error('导出失败，请确认报告已保存且后端服务可用')
  } finally {
    exportingId.value = ''
  }
}
async function deleteReport(report) {
  if (deletingReportId.value !== null) return
  deletingReportId.value = report.id
  try {
    await ElMessageBox.confirm(`确认删除简报“${report.title}”？删除后无法恢复，生成记录与导出记录会一并删除。`, '删除简报', { type: 'warning', confirmButtonText: '确认删除', cancelButtonText: '取消' })
    await deletePipelineResearchReport(report.id)
    ElMessage.success('简报已删除')
    await loadReports()
  } catch (error) {
    if (error !== 'cancel' && error !== 'close') ElMessage.error(error?.msg || error?.message || '简报删除失败，请重试')
  } finally {
    deletingReportId.value = null
  }
}
async function loadSchedules() {
  if (schedulesLoading.value) return
  const request = ++scheduleRequest, account = portalStore.workspaceEpoch
  schedulesLoading.value = true
  schedulesError.value = ''
  try {
    const res = await listPipelineDigestSchedules()
    if (disposed || request !== scheduleRequest || account !== portalStore.workspaceEpoch) return
    schedules.value = res.data?.rows || []
  } catch (error) {
    if (disposed || request !== scheduleRequest || account !== portalStore.workspaceEpoch) return
    schedulesError.value = error?.msg || '自动计划加载失败，请重试'
  } finally {
    if (request === scheduleRequest) { schedulesLoading.value = false; queueScheduleRefresh() }
  }
}
function queueScheduleRefresh() {
  clearTimeout(refreshTimer)
  if (disposed || activeTab.value !== '自动任务' || schedulesError.value) return
  if (!schedules.value.some(item => item.enabled || ['queued','running'].includes(item.lastStatus))) return
  refreshTimer = setTimeout(() => { if (typeof document === 'undefined' || !document.hidden) loadSchedules(); else queueScheduleRefresh() }, 15000)
}
watch(activeTab, queueScheduleRefresh)
watch(() => portalStore.workspaceEpoch, () => { scheduleRequest++; schedules.value = []; schedulesLoading.value = false; schedulesError.value = ''; clearTimeout(refreshTimer); clearTimeout(reportRefreshTimer) })
onBeforeUnmount(() => { listResizeObserver?.disconnect(); disposed = true; scheduleRequest++; clearTimeout(refreshTimer); clearTimeout(reportRefreshTimer) })
async function toggleSchedule(schedule) {
  if (isDaily(schedule) || changingScheduleId.value) return
  changingScheduleId.value = schedule.id
  try {
    const res = await updatePipelineDigestSchedule(schedule.id, { enabled: !schedule.enabled })
    Object.assign(schedule, res.data || {})
    ElMessage.success(schedule.enabled ? '自动计划已启用' : '自动计划已停用')
    await loadSchedules()
  } catch (error) {
    ElMessage.error(error?.msg || '自动计划状态更新失败')
  } finally {
    changingScheduleId.value = ''
  }
}
async function runSchedule(schedule) {
  if (isDaily(schedule) || !schedule.enabled || runningScheduleId.value) return
  try {
    await ElMessageBox.confirm(`补跑“${schedule.name}”将按计划规则创建任务，请先确认对应周期是否已有成果。不会覆盖现有人工修改。`, '确认补跑', { type: 'warning', confirmButtonText: '提交补跑', cancelButtonText: '取消' })
  } catch { return }
  runningScheduleId.value = schedule.id
  try {
    const res = await runPipelineDigestSchedule(schedule.id)
    Object.assign(schedule, res.data || {})
    ElMessage.success('自动计划已进入补跑队列')
  } catch (error) {
    ElMessage.error(error?.msg || '自动计划补跑提交失败')
  } finally {
    runningScheduleId.value = ''
  }
}
async function removeSchedule(schedule) {
  if (deletingScheduleId.value || schedule.canDelete !== true) return
  const account = portalStore.workspaceEpoch
  deletingScheduleId.value = schedule.id
  try {
    try {
      await ElMessageBox.confirm(`删除“${schedule.name}”后将停止派发，确定删除？`, '删除自动计划', {
        type: 'warning', confirmButtonText: '删除计划', cancelButtonText: '取消',
      })
    } catch { return }
    if (disposed || account !== portalStore.workspaceEpoch) return
    await deletePipelineDigestSchedule(schedule.id)
    if (disposed || account !== portalStore.workspaceEpoch) return
    // Invalidate a list request started before the deletion was acknowledged.
    scheduleRequest++
    schedulesLoading.value = false
    schedules.value = schedules.value.filter(item => item.id !== schedule.id)
    queueScheduleRefresh()
    ElMessage.success('自动计划已删除')
  } catch (error) {
    if (!disposed && account === portalStore.workspaceEpoch) ElMessage.error(error?.msg || '自动计划删除失败')
  } finally {
    deletingScheduleId.value = ''
  }
}
onMounted(() => { void loadSchedules() })
</script>

<style scoped>
.ps-digest-tabs { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; margin: 0; }
.ps-digest-page .ps-digest-list { padding: 0; border: 0; border-radius: 0; background: transparent; overflow: hidden; }
.ps-digest-page > .ps-pagination { margin: 0; padding: 12px 16px; border: 1px solid var(--ps-line); border-radius: 10px; background: #fff; }
.ps-digest-records-table { border: 0; border-radius: 0; }
.ps-digest-records-table :deep(th.el-table__cell) { padding-block: 10px; color: var(--ps-muted); font-size: 12px; font-weight: 500; }
.ps-digest-records-table :deep(.cell) { padding-inline: 16px; }
.ps-digest-records-table :deep(.el-table__inner-wrapper::before) { display: none; }
.ps-digest-identity { display: flex; align-items: center; gap: 12px; width: min(100%, 560px); margin: 0 auto; min-width: 0; }
.ps-digest-file-icon { flex: 0 0 36px; width: 36px; height: 40px; border-radius: 8px; background: var(--el-color-primary-light-9); color: var(--el-color-primary); font-size: 20px; }
.ps-digest-title-copy { flex: 1; min-width: 0; display: flex; flex-direction: column; align-items: flex-start; gap: 6px; }
.ps-digest-title-link { max-width: 100%; color: var(--ps-ink); font-size: 15px; font-weight: 600; line-height: 1.6; text-align: left; white-space: normal; overflow-wrap: anywhere; }
.ps-digest-title-link:hover { color: var(--el-color-primary); }
.ps-digest-title-copy small { color: var(--ps-muted); font-size: 12px; line-height: 1.5; }
.ps-digest-records-table time, .ps-digest-period { color: var(--ps-muted); font-size: 13px; font-variant-numeric: tabular-nums; }
.ps-digest-records-table time, .ps-digest-period { white-space: nowrap; }
.ps-digest-row-actions { display: flex; align-items: center; justify-content: center; flex-wrap: nowrap; gap: 8px; }
.ps-digest-row-actions > .el-button { margin: 0; flex-shrink: 0; }
.ps-schedule-table :deep(td.el-table__cell) { padding-block: 14px; vertical-align: top; }
.ps-schedule-table :deep(.cell) { padding-inline: 10px; overflow-wrap: anywhere; }
.ps-schedule-table :deep(td.ps-schedule-type-cell .cell) { display: flex; justify-content: center; padding-inline: 6px; }
.ps-schedule-name { margin: 0; color: var(--ps-ink); font-size: 15px; font-weight: 600; line-height: 1.6; overflow-wrap: anywhere; }
.ps-schedule-keywords { color: var(--ps-ink); font-size: 13px; }
.ps-schedule-timing { font-size: 13px; line-height: 1.6; }
.ps-schedule-stats { display: flex; flex-wrap: wrap; justify-content: center; gap: 4px 10px; color: var(--ps-muted); font-size: 12px; font-variant-numeric: tabular-nums; line-height: 1.4; }
.ps-schedule-stats > span { display: grid; justify-items: center; }
.ps-schedule-stats strong { grid-row: 1; color: var(--ps-ink); font-size: 14px; font-weight: 600; }
.ps-schedule-next-run { color: var(--ps-muted); font-size: 13px; font-variant-numeric: tabular-nums; }
.ps-schedule-actions { display: flex; justify-content: flex-end; align-items: center; flex-wrap: wrap; gap: 8px; }
.ps-schedule-actions > .el-button, .ps-schedule-actions > .el-switch { margin: 0; }
@media (min-width: 1051px) {
  .ps-digest-toolbar > .ps-search-inline { flex: 1 1 160px; }
  .ps-digest-toolbar :deep(.el-date-editor) { flex: 0 1 260px; width: 260px; }
  .ps-digest-toolbar > .el-select { flex: 0 0 110px; width: 110px !important; }
  .ps-digest-toolbar > .el-button { margin-left: 0; }
}
</style>

<style scoped>.ps-schedule-error { display: block; margin-top: 6px; color: var(--el-color-danger); font-size: 12px; line-height: 1.5; overflow-wrap: anywhere; }</style>
