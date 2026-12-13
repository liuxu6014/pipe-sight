<template>
  <div v-stable-caret ref="contentElement" class="ps-digest-content" :contenteditable="editable" @input="syncContent" @compositionend="syncContent">
    <template v-for="(block, index) in blocks" :key="index">
      <figure v-if="block.role === 'image'" class="ps-digest-figure" :data-asset-id="block.assetId" contenteditable="false">
        <img v-if="imageSrc(block.assetId)" :src="imageSrc(block.assetId)" :alt="block.text" loading="lazy" />
        <span v-else class="ps-digest-figure-loading" role="status">配图加载中…</span>
        <figcaption>{{ block.text }}</figcaption>
      </figure>
      <h3 v-else-if="block.role === 'event'" data-role="event">{{ block.text }}</h3>
      <p v-else :class="`ps-digest-${block.role}`" :data-role="block.role" :data-url="block.url" :data-number="block.number">
        <template v-if="block.role === 'source' && block.url">{{ block.number }} <a :href="block.url" target="_blank" rel="noopener noreferrer" @click="editable && $event.preventDefault()">{{ editable ? block.text : cleanSource(block.text) }}</a></template>
        <template v-else-if="block.label"><strong>{{ block.label }}</strong>{{ block.text }}</template>
        <template v-else-if="block.role === 'summary'">
          <template v-for="(part, partIndex) in splitCitation(block.text)" :key="partIndex">
            <sup v-if="part.citation" class="ps-digest-citation">{{ part.text }}</sup>
            <template v-else>{{ part.text }}</template>
          </template>
        </template>
        <template v-else>{{ block.role === 'source' && !editable ? cleanSource(block.text) : block.text }}</template>
      </p>
    </template>
  </div>
</template>

<script setup>
import { computed, ref } from 'vue'
import { vStableCaret } from '@/utils/portal/stableCaret'
import { cleanSource } from '@/utils/portal/discovery'
import { getReportImageBlob } from '@/api/pipeline/assets'
const props = defineProps({ content: { type: String, default: '' }, editable: Boolean })
const emit = defineEmits(['update:content'])
const contentElement = ref()
function splitCitation(text) {
  const value = String(text || '')
  const parts = []
  let last = 0
  for (const match of value.matchAll(/\[(\d+)\]/g)) {
    if (match.index > last) parts.push({ text: value.slice(last, match.index), citation: false })
    parts.push({ text: match[0], citation: true })
    last = match.index + match[0].length
  }
  if (last < value.length) parts.push({ text: value.slice(last), citation: false })
  return parts.length ? parts : [{ text: value, citation: false }]
}
function syncContent(event) {
  if (!props.editable || event.isComposing) return
  const lines = Array.from(contentElement.value.children).map(node => {
    if (node.dataset && node.dataset.assetId) return `![${node.querySelector('figcaption')?.innerText.trim() || '配图'}](asset:${node.dataset.assetId})`
    const text = node.innerText.trim()
    if (node.dataset.role === 'event') return `### ${text}`
    if (node.dataset.role === 'source' && node.dataset.url) {
      const number = node.dataset.number
      return `${number} [${text.replace(/^\[\d+\]\s*/, '')}](${node.dataset.url})`
    }
    return text
  }).filter(Boolean)
  emit('update:content', lines.join('\n\n'))
}
const imageUrls = ref({})
const imagePending = new Set()
function imageSrc(assetId) {
  const key = String(assetId)
  if (imageUrls.value[key]) return imageUrls.value[key]
  if (!imagePending.has(key)) {
    imagePending.add(key)
    getReportImageBlob(key)
      .then(blob => { if (blob && blob.size) imageUrls.value = { ...imageUrls.value, [key]: URL.createObjectURL(blob) } })
      .catch(() => {})
      .finally(() => imagePending.delete(key))
  }
  return ''
}
const blocks = computed(() => props.content.split(/\n+/).filter(line => line.trim()).map(line => {
  const text = line.trim()
  if (text.startsWith('### ')) return { role: 'event', text: text.slice(4) }
  for (const [prefix, role] of [['发布时间：', 'published'], ['行业洞察：', 'insight']]) {
    if (text.startsWith(prefix)) return { role, label: prefix, text: text.slice(prefix.length) }
  }
  const image = text.match(/^!\[([^\]]*)\]\(asset:(\d+)\)$/)
  if (image) return { role: 'image', text: image[1] || '配图', assetId: image[2] }
  if (text === '数据源：') return { role: 'source-label', text }
  const source = text.match(/^(\[\d+\]) \[(.+)\]\((https?:\/\/[^\s]+)\)$/)
  if (source) return { role: 'source', number: source[1], text: source[2], url: source[3] }
  if (/^\[\d+\] /.test(text)) return { role: 'source', text }
  return { role: 'summary', text }
}))
</script>

<style scoped>
.ps-digest-content { font-size: 16px; line-height: 1.75; color: #111; overflow-wrap: anywhere; }
.ps-digest-citation { color: #1f64a6; font-size: 11px; font-weight: 600; margin-inline: 1px; vertical-align: super; }
.ps-digest-figure { margin: 20px 0; display: flex; flex-direction: column; align-items: center; gap: 8px; }
.ps-digest-figure img { max-width: 100%; border-radius: 10px; border: 1px solid #e5e7eb; }
.ps-digest-figure figcaption { color: #64748b; font-size: 13px; text-align: center; }
.ps-digest-figure-loading { display: inline-flex; align-items: center; justify-content: center; width: min(100%, 480px); height: 160px; border-radius: 10px; background: #f5f7fa; color: #64748b; font-size: 13px; }
h3 { font-size: 18px; font-weight: 700; line-height: 1.6; margin: 22px 0 12px; }
p { margin: 12px 0; }
.ps-digest-summary { text-indent: 2em; }
.ps-digest-published, .ps-digest-insight, .ps-digest-source-label, .ps-digest-source { padding: 10px 14px; }
.ps-digest-published { background: #f8fbf6; }
.ps-digest-insight { background: #fefcf2; }
.ps-digest-insight strong { text-decoration: underline; }
.ps-digest-source-label, .ps-digest-source { background: #f6f8fc; margin: 0; padding-block: 10px; }
.ps-digest-source-label { font-weight: 700; margin-top: 16px; }
a { color: #00e; text-decoration: underline; }
@media (max-width: 768px) { .ps-digest-content { font-size: 16px; } h3 { font-size: 18px; } }
</style>
