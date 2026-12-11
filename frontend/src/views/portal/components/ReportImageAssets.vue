<template>
  <section class="ps-report-images" aria-label="报告生成配图" :aria-busy="loading">
    <div class="ps-image-assets-heading">
      <h3>生成配图</h3>
      <div class="ps-image-assets-actions">
        <el-button plain :loading="creatingConcept" @click="createConcept">生成概念图</el-button>
        <el-button plain :loading="creatingMindmap" @click="createMindmap">生成思维导图</el-button>
        <el-button plain :loading="loading" @click="load">刷新配图</el-button>
      </div>
    </div>
    <el-alert v-if="loadError" :title="loadError" type="warning" :closable="false" show-icon />
    <el-alert v-if="actionError" :title="actionError" type="error" :closable="false" show-icon />
    <p v-if="loading && !images.length" role="status">正在加载配图资源…</p>
    <p v-else-if="!loadError && !images.length" role="status">尚无配图。可点击上方生成概念图或思维导图，或由管理员在模板中启用配图后生成。</p>
    <figure v-for="(image, index) in images" :key="image.id" class="ps-report-image">
      <figcaption><strong>{{ kindLabel(image.kind) }}{{ image.position ? ` · ${image.position}` : ` ${index + 1}` }}</strong><span>{{ imageStatusLabel(image.status) }}</span></figcaption>
      <template v-if="image.status === 'completed'">
        <img v-if="image.imageUrl && !image.imageError" :src="image.imageUrl" :alt="`${kindLabel(image.kind)} ${image.position || index + 1}`" @error="image.imageError = '图片无法解码，请重新加载图片'" />
        <p v-else-if="image.imageLoading" role="status">正在读取图片…</p>
        <p v-if="image.imageError" role="alert">{{ image.imageError }} <el-button plain @click="reloadImage(image)">重新加载图片</el-button></p>
        <a v-if="image.imageUrl && !image.imageError" :href="image.imageUrl" :download="`${image.id}.${image.extension}`">下载图片</a>
        <p v-if="image.caption" class="ps-image-caption">{{ image.caption }}</p>
        <div class="ps-image-prompt">
          <el-button v-if="!image.editingPrompt" plain size="small" @click="startEditPrompt(image)">修改提示词</el-button>
          <div v-else class="ps-image-prompt-editor">
            <el-input v-model="image.newPrompt" type="textarea" :rows="3" maxlength="4000" placeholder="输入新的图片提示词" />
            <div class="ps-image-prompt-actions">
              <el-button type="primary" size="small" :loading="image.regenerating" @click="applyPrompt(image)">重新生成</el-button>
              <el-button size="small" @click="cancelEditPrompt(image)">取消</el-button>
            </div>
          </div>
        </div>
      </template>
      <p v-else-if="image.status === 'failed'" role="alert">{{ image.error || '配图生成失败，请检查后台图片模型配置。' }} <el-button plain type="warning" :loading="image.retrying" @click="retry(image)">重试此图</el-button></p>
      <p v-else role="status">配图{{ imageStatusLabel(image.status) }}，状态将自动刷新。</p>
    </figure>
  </section>
</template>
<script setup>
import { ref } from 'vue'
import { ElMessage } from 'element-plus'
import { getPipelineResearchReportDiagram, createPipelineReportConceptMap, createPipelineReportMindmap } from '@/api/pipeline/intelligence'
import { getReportImageBlob, retryReportImage, regenerateReportImagePrompt } from '@/api/pipeline/assets'
import { imageStatusLabel, useReportImages } from '@/utils/portal/reportImages'
import usePortalStore from '@/store/modules/portal'
const props = defineProps({ reportId: { type: String, required: true } })
const store = usePortalStore()
const { images, loading, loadError, actionError, load, retry, reloadImage } = useReportImages(() => props.reportId, {
  getMetadata: getPipelineResearchReportDiagram, getImage: getReportImageBlob, retry: retryReportImage
}, { epoch: () => store.workspaceEpoch })
const creatingConcept = ref(false)
const creatingMindmap = ref(false)
function kindLabel(kind) {
  return ({ concept: '概念图', mindmap: '思维导图' })[kind] || '配图'
}
async function createConcept() {
  if (creatingConcept.value) return
  creatingConcept.value = true
  try {
    await createPipelineReportConceptMap(props.reportId)
    ElMessage.success('概念图已加入生成队列')
    await load()
  } catch (error) {
    ElMessage.error(error?.msg || error?.message || '概念图生成失败，请检查模型配置')
  } finally {
    creatingConcept.value = false
  }
}
async function createMindmap() {
  if (creatingMindmap.value) return
  creatingMindmap.value = true
  try {
    await createPipelineReportMindmap(props.reportId)
    ElMessage.success('思维导图已加入生成队列')
    await load()
  } catch (error) {
    ElMessage.error(error?.msg || error?.message || '思维导图生成失败，请检查模型配置')
  } finally {
    creatingMindmap.value = false
  }
}
function startEditPrompt(image) {
  image.editingPrompt = true
  image.newPrompt = image.prompt || ''
}
function cancelEditPrompt(image) {
  image.editingPrompt = false
  image.newPrompt = ''
}
async function applyPrompt(image) {
  const prompt = String(image.newPrompt || '').trim()
  if (!prompt) { ElMessage.warning('提示词不能为空'); return }
  image.regenerating = true
  try {
    await regenerateReportImagePrompt(image.id, prompt)
    ElMessage.success('已按新提示词重新生成')
    image.editingPrompt = false
    await load()
  } catch (error) {
    ElMessage.error(error?.msg || error?.message || '重新生成失败，请重试')
  } finally {
    image.regenerating = false
  }
}
</script>
<style scoped>
.ps-report-images { padding: 18px; border: 1px solid var(--ps-line); border-radius: 8px; background: #fff; }
.ps-image-assets-heading, figcaption { display: flex; align-items: center; justify-content: space-between; gap: 12px; }
.ps-image-assets-actions { display: flex; flex-wrap: wrap; gap: 8px; }
h3 { margin: 0; font-size: 16px; }
.ps-report-image { margin: 16px 0 0; padding-top: 14px; border-top: 1px solid var(--ps-line); }
figcaption span, p { color: var(--ps-muted); font-size: 13px; line-height: 1.7; }
.ps-image-caption { margin: 8px 0 0; color: var(--ps-text, #163c55); font-size: 14px; font-weight: 500; text-align: center; }
.ps-image-prompt { margin-top: 10px; }
.ps-image-prompt-editor { display: grid; gap: 8px; }
.ps-image-prompt-actions { display: flex; gap: 8px; }
img { display: block; max-width: 100%; height: auto; margin: 12px auto; }
a { display: inline-block; color: var(--ps-blue); margin-top: 8px; }
</style>
