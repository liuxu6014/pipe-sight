import { downloadGet } from '@/utils/request'
import request from './request'
import { requireBusinessId } from '@/utils/portal/businessId'

// crypto.randomUUID 只在安全上下文（HTTPS/localhost）可用；HTTP 部署下回退到时间戳+随机数。
function manualRequestId() {
  const uuid = globalThis.crypto?.randomUUID?.() || `${Date.now()}-${Math.random().toString(16).slice(2)}`
  return `manual:${uuid}`
}

export function getPipelinePortalOverview() {
  return request({ url: '/pipeline/portal/overview', method: 'get' })
}

export function proposePipelineReportRewrite(reportId, data) {
  return request({ url: `/pipeline/research/reports/${requireBusinessId(reportId)}/rewrite`,
    method: 'post', data, timeout: 150000 })
}

export function getPipelineDashboard() {
  return request({
    url: '/pipeline/dashboard',
    method: 'get'
  })
}

export function listPipelineAdminReports(params) {
  return request({ url: '/pipeline/research/admin/reports', method: 'get', params })
}

export function getPipelineContentFilters() {
  return request({ url: '/pipeline/intelligence/filters', method: 'get' })
}

export function listPipelineIntelligence(query) {
  return request({
    url: '/pipeline/intelligence/list',
    method: 'get',
    params: query
  })
}

export function getPipelineIntelligenceDetail(itemId) {
  return request({
    url: `/pipeline/intelligence/${requireBusinessId(itemId)}`,
    method: 'get'
  })
}

export function translatePipelinePaperTitle(itemId) {
  return request({
    url: `/pipeline/intelligence/${requireBusinessId(itemId)}/translate-title`,
    method: 'post',
    timeout: 180000
  })
}

export function translatePipelinePaperAbstract(itemId) {
  return request({
    url: `/pipeline/intelligence/${requireBusinessId(itemId)}/translate-abstract`,
    method: 'post',
    timeout: 180000
  })
}

export function searchPipelineIntelligence(params) {
  return request({
    url: '/pipeline/search',
    method: 'get',
    params
  })
}

export function searchPipelineResearchMaterials(params) {
  return request({ url: '/pipeline/research/materials', method: 'get', params })
}

export function listPipelineSources() {
  return request({
    url: '/pipeline/sources',
    method: 'get'
  })
}

export function listPipelinePaperJournals() {
  return request({
    url: '/pipeline/sources/journals',
    method: 'get'
  })
}

export function createPipelineSource(data) {
  return request({
    url: '/pipeline/sources',
    method: 'post',
    data
  })
}

export function updatePipelineSource(sourceId, data) {
  return request({
    url: `/pipeline/sources/${requireBusinessId(sourceId)}`,
    method: 'put',
    data
  })
}

export function setPipelineSourceEnabled(sourceId, isEnabled) {
  return request({
    url: `/pipeline/sources/${requireBusinessId(sourceId)}/enabled`,
    method: 'put',
    data: { isEnabled }
  })
}

export function deletePipelineSource(sourceId) {
  return request({
    url: `/pipeline/sources/${requireBusinessId(sourceId)}`,
    method: 'delete'
  })
}

export function listPipelineTemplates(params) {
  return request({
    url: params?.publishedOnly === true ? '/pipeline/templates/published' : '/pipeline/templates',
    method: 'get',
    params
  })
}

export function getPipelineTemplate(templateKey) {
  return request({ url: `/pipeline/templates/${requireBusinessId(templateKey)}`, method: 'get' })
}

export function installPipelineTemplatePresets() {
  return request({ url: '/pipeline/templates/presets', method: 'post' })
}

export function createPipelineTemplate(data) {
  return request({
    url: '/pipeline/templates',
    method: 'post',
    data
  })
}

export function updatePipelineTemplate(templateKey, data) {
  return request({
    url: `/pipeline/templates/${requireBusinessId(templateKey)}`,
    method: 'put',
    data
  })
}

export function retirePipelineTemplate(templateKey) {
  return request({
    url: `/pipeline/templates/${requireBusinessId(templateKey)}`,
    method: 'delete'
  })
}

export function deletePipelineTemplate(templateKey) {
  return request({ url: `/pipeline/templates/${requireBusinessId(templateKey)}/archive`, method: 'post' })
}

export function restorePipelineTemplate(templateKey) {
  return request({ url: `/pipeline/templates/${requireBusinessId(templateKey)}/restore`, method: 'post' })
}

export function listPipelineTasks() {
  return request({
    url: '/pipeline/tasks',
    method: 'get'
  })
}

export function runPipelineTask(taskId, requestId = manualRequestId()) {
  return request({
    url: `/pipeline/tasks/${encodeURIComponent(requireBusinessId(taskId))}/run`,
    method: 'post',
    data: { requestId }
  })
}

export function getPipelineCollectionRun(runId) {
  return request({
    url: `/pipeline/tasks/runs/${requireBusinessId(runId)}`,
    method: 'get'
  })
}

export function retryPipelineTask(runId, requestId = manualRequestId()) {
  return request({
    url: `/pipeline/tasks/runs/${encodeURIComponent(requireBusinessId(runId))}/retry`,
    method: 'post',
    data: { requestId }
  })
}

export function stopPipelineCollectionRun(runId) {
  return request({ url: `/pipeline/tasks/runs/${encodeURIComponent(requireBusinessId(runId))}/stop`, method: 'post' })
}

export function listPipelineReports(params) {
  return request({
    url: '/pipeline/research/reports',
    method: 'get', params
  })
}

export function exportPipelineReport(reportId, params) {
  return request({
    url: `/pipeline/research/reports/${encodeURIComponent(requireBusinessId(reportId))}/export`,
    method: 'get',
    params
  })
}

export function searchPipelineDigestCandidates(data) {
  return request({ url: '/pipeline/research/digest-candidates', method: 'post', data })
}

export function startPipelineDigestScreening(data) {
  return request({ url: '/pipeline/research/digest-screening', method: 'post', data })
}

export function advancePipelineDigestScreening(id) {
  if (!/^[0-9a-f]{32}$/.test(id)) throw new Error('复筛编号无效，请重新复筛')
  return request({ url: `/pipeline/research/digest-screening/${id}/batch`, method: 'post', timeout: 135000, headers: { repeatSubmit: false } })
}

export function listPipelineKnowledgeDocuments(params) {
  return request({
    url: '/pipeline/knowledge/documents',
    method: 'get', params
  })
}

export function uploadPipelineKnowledgeDocument(data) {
  return request({
    url: '/pipeline/knowledge/documents',
    method: 'post',
    data,
    timeout: 60000,
    headers: { 'Content-Type': 'multipart/form-data' }
  })
}

export function getPipelineKnowledgeDocument(documentId) {
  return request({
    url: `/pipeline/knowledge/documents/${requireBusinessId(documentId)}`,
    method: 'get'
  })
}

export function updatePipelineKnowledgeDocument(documentId, data) {
  return request({
    url: `/pipeline/knowledge/documents/${requireBusinessId(documentId)}`,
    method: 'put',
    data
  })
}

export function downloadPipelineKnowledgeDocument(documentId, filename) {
  return downloadGet(`/pipeline/knowledge/documents/${requireBusinessId(documentId)}/download`, {}, filename || '资料文件')
}

export function previewPipelineKnowledgeDocument(documentId) {
  return request({
    url: `/pipeline/knowledge/documents/${requireBusinessId(documentId)}/download`,
    method: 'get',
    responseType: 'blob'
  })
}

export function reparsePipelineKnowledgeDocument(documentId) {
  return request({
    url: `/pipeline/knowledge/documents/${requireBusinessId(documentId)}/retry`,
    method: 'post'
  })
}

export function classifyPipelineKnowledgeDocument(documentId) {
  return request({ url: `/pipeline/knowledge/documents/${requireBusinessId(documentId)}/classify`, method: 'post', data: { consent: true } })
}

export function getPipelineKnowledgeCategories() {
  return request({ url: '/pipeline/knowledge/categories', method: 'get' })
}

export function deletePipelineKnowledgeDocument(documentId) {
  return request({
    url: `/pipeline/knowledge/documents/${requireBusinessId(documentId)}`,
    method: 'delete'
  })
}

export function getPipelineWorkspace() {
  return request({
    url: '/pipeline/workspace',
    method: 'get'
  })
}

export function savePipelineWorkspaceItem(data) {
  return request({
    url: '/pipeline/workspace/items',
    method: 'post',
    data
  })
}

export function deletePipelineWorkspaceItem(action, itemId) {
  return request({
    url: `/pipeline/workspace/items/${action}/${requireBusinessId(itemId)}`,
    method: 'delete'
  })
}

export function listPipelineResearchJobs(params) {
  return request({
    url: '/pipeline/research/jobs',
    method: 'get',
    params
  })
}

export function createPipelineResearchJob(data) {
  return request({
    url: '/pipeline/research/jobs',
    method: 'post',
    data
  })
}

export function listPipelineDigestSchedules() {
  return request({
    url: '/pipeline/research/digest-schedules',
    method: 'get'
  })
}

export function createPipelineDigestSchedule(data) {
  return request({
    url: '/pipeline/research/digest-schedules',
    method: 'post',
    data
  })
}

export function updatePipelineDigestSchedule(scheduleId, data) {
  return request({
    url: `/pipeline/research/digest-schedules/${requireBusinessId(scheduleId)}`,
    method: 'put',
    data
  })
}

export function savePipelineDigestScheduleConfig(scheduleId, data) {
  return request({ url: `/pipeline/research/digest-schedules/${requireBusinessId(scheduleId)}/config`, method: 'put', data })
}

export function runPipelineDigestSchedule(scheduleId) {
  return request({
    url: `/pipeline/research/digest-schedules/${requireBusinessId(scheduleId)}/run`,
    method: 'post'
  })
}

export function deletePipelineDigestSchedule(scheduleId) {
  return request({
    url: `/pipeline/research/digest-schedules/${requireBusinessId(scheduleId)}`,
    method: 'delete'
  })
}

export function getPipelineResearchJob(jobId) {
  return request({
    url: `/pipeline/research/jobs/${requireBusinessId(jobId)}`,
    method: 'get'
  })
}

export function cancelPipelineResearchJob(jobId) {
  return request({
    url: `/pipeline/research/jobs/${requireBusinessId(jobId)}/cancel`,
    method: 'post'
  })
}

export function retryPipelineResearchJob(jobId) {
  return request({
    url: `/pipeline/research/jobs/${requireBusinessId(jobId)}/retry`,
    method: 'post'
  })
}

export function listPipelineResearchReports(params) {
  return request({
    url: '/pipeline/research/reports',
    method: 'get', params
  })
}

export function getPipelineResearchReport(reportId) {
  return request({
    url: `/pipeline/research/reports/${requireBusinessId(reportId)}`,
    method: 'get'
  })
}

export function deletePipelineResearchReport(reportId) {
  return request({ url: `/pipeline/research/reports/${requireBusinessId(reportId)}`, method: 'delete' })
}

export function updatePipelineResearchReport(reportId, data) {
  return request({
    url: `/pipeline/research/reports/${requireBusinessId(reportId)}`,
    method: 'put',
    data
  })
}

export function listPipelineResearchReportPublications(reportId) {
  return request({
    url: `/pipeline/research/reports/${requireBusinessId(reportId)}/publications`,
    method: 'get'
  })
}

export function finalizePipelineResearchReport(reportId, data) {
  return request({
    url: '/pipeline/research/reports/' + requireBusinessId(reportId) + '/finalize',
    method: 'post',
    data
  })
}

export function getPipelineResearchReportDiagram(reportId) {
  return request({
    url: `/pipeline/research/reports/${requireBusinessId(reportId)}/diagram`,
    method: 'get'
  })
}

export function updatePipelineResearchReportDiagram(reportId, data) {
  return request({
    url: `/pipeline/research/reports/${requireBusinessId(reportId)}/diagram`,
    method: 'put',
    data
  })
}

export function createPipelineReportConceptMap(reportId) {
  return request({
    url: `/pipeline/research/reports/${requireBusinessId(reportId)}/concept`,
    method: 'post'
  })
}

export function createPipelineReportMindmap(reportId) {
  return request({
    url: `/pipeline/research/reports/${requireBusinessId(reportId)}/mindmap`,
    method: 'post'
  })
}

export function listPipelineResearchReportVersions(reportId) {
  return request({
    url: `/pipeline/research/reports/${requireBusinessId(reportId)}/versions`,
    method: 'get'
  })
}

export function getPipelineResearchReportVersion(reportId, versionNo) {
  return request({
    url: `/pipeline/research/reports/${requireBusinessId(reportId)}/versions/${versionNo}`,
    method: 'get'
  })
}

export function restorePipelineResearchReportVersion(reportId, versionNo) {
  return request({
    url: `/pipeline/research/reports/${requireBusinessId(reportId)}/versions/${versionNo}/restore`,
    method: 'post'
  })
}

export function exportPipelineResearchReport(reportId, params) {
  return request({
    url: `/pipeline/research/reports/${requireBusinessId(reportId)}/export`,
    method: 'get',
    params
  })
}

export function downloadPipelineResearchReport(reportId, format, params, filename) {
  return downloadGet(`/pipeline/research/reports/${requireBusinessId(reportId)}/export`, {
    ...(params || {}),
    format
  }, filename)
}

export function createPipelineResearchReportExport(reportId, data) {
  return request({
    url: `/pipeline/research/reports/${requireBusinessId(reportId)}/exports`,
    method: 'post',
    data
  })
}

export function listPipelineResearchReportExports(reportId) {
  return request({
    url: `/pipeline/research/reports/${requireBusinessId(reportId)}/exports`,
    method: 'get'
  })
}

export function downloadPipelineResearchReportExport(exportId, filename) {
  return downloadGet(`/pipeline/research/exports/${requireBusinessId(exportId)}/download`, {}, filename)
}
