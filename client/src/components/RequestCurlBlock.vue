<template>
  <section class="request-curl-block" aria-label="请求 cURL">
    <div class="curl-toolbar">
      <span class="curl-title">cURL</span>
    </div>
    <p v-if="configuredOnly" class="curl-note">根据发送时的配置生成，环境变量等以实际执行时为准。</p>
    <div class="curl-code-box">
      <CodeCopyButton class="curl-copy-button" :label="copying ? '复制中…' : '复制 cURL'" :disabled="copying || !command" @click="copyCommand" />
      <pre v-if="command" ref="preview" class="curl-command" tabindex="0" aria-label="cURL 命令" @keydown="selectCommandShortcut"><code><span v-for="(token, index) in highlightedCommand" :key="index" :class="{ 'curl-string': token.type === 'string' }">{{ token.text }}</span></code></pre>
      <p v-else class="curl-unavailable">{{ unavailableText }}</p>
    </div>
    <p v-if="feedback" class="curl-copy-feedback" :class="{ 'is-error': copyFailed }" role="status" aria-live="polite">{{ feedback }}</p>
  </section>
</template>

<script setup>
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import CodeCopyButton from './CodeCopyButton.vue'
import { tokenizeRequestCurl } from '../utils/requestCurlHighlight'

const props = defineProps({
  command: { type: String, required: true },
  configuredOnly: { type: Boolean, default: false },
  unavailableText: { type: String, default: '当前请求暂无法完整转换为 cURL。' },
})

const preview = ref(null)
const highlightedCommand = computed(() => tokenizeRequestCurl(props.command))
const copying = ref(false)
const feedback = ref('')
const copyFailed = ref(false)
let generation = 0
let feedbackTimer

function resetFeedback() {
  generation++
  clearTimeout(feedbackTimer)
  copying.value = false
  feedback.value = ''
  copyFailed.value = false
}

function selectCommand() {
  if (!preview.value) return
  preview.value.focus()
  const selection = window.getSelection()
  const range = document.createRange()
  range.selectNodeContents(preview.value)
  selection?.removeAllRanges()
  selection?.addRange(range)
}

function selectCommandShortcut(event) {
  if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'a') {
    event.preventDefault()
    event.stopPropagation()
    selectCommand()
  }
}

async function copyCommand() {
  if (!props.command) return
  resetFeedback()
  const currentGeneration = generation
  const command = props.command
  copying.value = true
  try {
    if (!navigator.clipboard?.writeText) throw new Error('Clipboard unavailable')
    await navigator.clipboard.writeText(command)
    if (currentGeneration !== generation) return
    feedback.value = '已复制'
    feedbackTimer = setTimeout(() => { feedback.value = '' }, 2500)
  } catch {
    if (currentGeneration !== generation) return
    selectCommand()
    copyFailed.value = true
    feedback.value = '自动复制失败，已选中命令，请按 ⌘C 或 Ctrl+C 复制'
  } finally {
    if (currentGeneration === generation) copying.value = false
  }
}

watch(() => props.command, resetFeedback)
onBeforeUnmount(resetFeedback)
</script>

<style scoped>
.request-curl-block {
  margin-top: 16px;
  min-width: 0;
}
.curl-toolbar {
  display: flex;
  align-items: center;
  margin-bottom: 8px;
}
.curl-title { font-size: 13px; font-weight: 500; color: var(--el-text-color-primary); }
.curl-copy-feedback, .curl-note { font-size: 12px; line-height: 18px; color: var(--el-text-color-secondary); }
.curl-copy-feedback.is-error { color: var(--el-color-danger); }
.curl-copy-feedback, .curl-note { margin: 8px 0; }
.curl-code-box {
  position: relative;
  min-width: 0;
  min-height: 50px;
  border: 1px solid #e5e7eb;
  border-radius: 6px;
  background: #fff;
  overflow: hidden;
}
.curl-unavailable { margin: 14px 52px 14px 16px; color: var(--el-text-color-secondary); font-size: 13px; }
.curl-command:focus-visible { outline: 2px solid var(--el-color-primary); outline-offset: -2px; }
.curl-command {
  margin: 0;
  padding: 14px 52px 14px 16px;
  color: #000;
  background: #fff;
  font-family: var(--api-font-mono, 'SFMono-Regular', Menlo, Consolas, monospace);
  font-size: 13px;
  line-height: 22px;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
  tab-size: 2;
}
.curl-command code { font: inherit; }
.curl-string { color: #a31515; }
</style>
