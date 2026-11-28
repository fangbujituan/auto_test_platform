<template>
  <section class="response-body-viewer" :aria-label="label">
    <div class="response-code-box">
      <div ref="editorHost" class="response-editor"></div>
      <CodeCopyButton class="copy-button" :label="copying ? '复制中…' : `复制${label}`" :disabled="copying" @click="copyAll" />
    </div>
    <div v-if="copyFeedback" class="copy-feedback" :class="{ 'is-error': copyFailed }" role="status" aria-live="polite">{{ copyFeedback }}</div>
  </section>
</template>

<script setup>
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { Compartment, EditorState } from '@codemirror/state'
import { drawSelection, EditorView, keymap } from '@codemirror/view'
import { defaultKeymap, selectAll } from '@codemirror/commands'
import CodeCopyButton from './CodeCopyButton.vue'
import { codeEditorTheme, jsonEditorExtensions } from '../utils/codeEditorTheme'

const props = defineProps({
  text: { type: String, default: '' },
  json: { type: Boolean, default: false },
  label: { type: String, default: '响应体' }
})

const editorHost = ref(null)
const copying = ref(false)
const copyFeedback = ref('')
const copyFailed = ref(false)
const language = new Compartment()
const accessibility = new Compartment()
let editor = null
let feedbackTimer = null
let copyGeneration = 0
let disposed = false

const languageExtensions = isJson => isJson
  ? jsonEditorExtensions()
  : []

const contentAttributes = () => EditorView.contentAttributes.of({
  tabindex: '0',
  role: 'textbox',
  'aria-label': props.label,
  'aria-readonly': 'true',
  'aria-multiline': 'true'
})

onMounted(() => {
  editor = new EditorView({
    parent: editorHost.value,
    state: EditorState.create({
      doc: props.text,
      extensions: [
        EditorState.readOnly.of(true),
        EditorView.editable.of(false),
        accessibility.of(contentAttributes()),
        // These bindings apply only while this editor has focus.
        keymap.of([
          { key: 'Mod-a', run: selectAll, preventDefault: true, stopPropagation: true },
          ...defaultKeymap
        ]),
        drawSelection(),
        language.of(languageExtensions(props.json)),
        codeEditorTheme
      ]
    })
  })
})

function resetCopyFeedback() {
  copyGeneration += 1
  clearTimeout(feedbackTimer)
  feedbackTimer = null
  copying.value = false
  copyFeedback.value = ''
  copyFailed.value = false
}

watch(() => props.text, text => {
  resetCopyFeedback()
  if (!editor) return
  editor.dispatch({
    changes: { from: 0, to: editor.state.doc.length, insert: text },
    selection: { anchor: 0 }
  })
  editor.scrollDOM.scrollTop = 0
  editor.scrollDOM.scrollLeft = 0
})

watch(() => props.json, isJson => {
  editor?.dispatch({ effects: language.reconfigure(languageExtensions(isJson)) })
})

watch(() => props.label, () => {
  editor?.dispatch({ effects: accessibility.reconfigure(contentAttributes()) })
})

async function copyAll() {
  resetCopyFeedback()
  const generation = copyGeneration
  const text = props.text
  copying.value = true
  try {
    if (!navigator.clipboard?.writeText) throw new Error('Clipboard unavailable')
    // Copy the supplied text, never rendered DOM, line numbers, or parsed JSON.
    await navigator.clipboard.writeText(text)
    if (disposed || generation !== copyGeneration) return
    copyFeedback.value = '已复制'
    feedbackTimer = setTimeout(() => { copyFeedback.value = '' }, 2500)
  } catch {
    if (disposed || generation !== copyGeneration) return
    editor?.focus()
    if (editor) selectAll(editor)
    copyFailed.value = true
    copyFeedback.value = '自动复制失败，已选中响应体，请按 ⌘C 或 Ctrl+C 复制'
  } finally {
    if (!disposed && generation === copyGeneration) copying.value = false
  }
}

onBeforeUnmount(() => {
  disposed = true
  resetCopyFeedback()
  editor?.destroy()
  editor = null
})
</script>

<style scoped>
.response-body-viewer {
  display: flex;
  flex: 1;
  flex-direction: column;
  min-width: 0;
  min-height: 0;
  overflow: hidden;
}

.response-code-box {
  position: relative;
  display: flex;
  flex: 1;
  min-width: 0;
  min-height: 0;
  overflow: hidden;
  border: 1px solid #e5e7eb;
  border-radius: 6px;
  background: #fff;
}

.response-code-box:focus-within {
  border-color: var(--el-color-primary, #409eff);
}

.copy-feedback {
  flex-shrink: 0;
  padding: 5px 2px 0;
  color: var(--el-text-color-regular, #606266);
  font-size: 12px;
  line-height: 18px;
}

.copy-feedback.is-error {
  color: var(--el-color-danger, #f56c6c);
}

.response-editor {
  display: flex;
  flex: 1;
  min-width: 0;
  min-height: 0;
  overflow: hidden;
}
</style>
