<template>
  <div class="json-editor" :class="{ 'json-editor--plain': plain }">
    <div class="json-code-box">
      <div ref="editorHost" class="json-code-editor"></div>
      <CodeCopyButton class="json-copy-button" :label="copying ? '复制中…' : '复制 JSON'" :disabled="copying" @click="copyJson" />
    </div>
    <div v-if="error" class="error-message" role="alert">{{ error }}</div>
    <p v-if="copyFeedback" class="json-copy-feedback" :class="{ 'is-error': copyFailed }" role="status" aria-live="polite">{{ copyFeedback }}</p>
  </div>
</template>

<script setup>
import { onBeforeUnmount, onMounted, ref, toRaw, watch } from 'vue'
import { Compartment, EditorState } from '@codemirror/state'
import { drawSelection, EditorView, keymap, placeholder as editorPlaceholder } from '@codemirror/view'
import { defaultKeymap, history, historyKeymap, indentWithTab, selectAll } from '@codemirror/commands'
import { codeEditorTheme, jsonEditorExtensions } from '../utils/codeEditorTheme'
import CodeCopyButton from './CodeCopyButton.vue'

const props = defineProps({
  modelValue: { type: [Object, Array, String, Number, Boolean], default: () => ({}) },
  placeholder: { type: String, default: '' },
  plain: { type: Boolean, default: false }
})
const emit = defineEmits(['update:modelValue'])

const editorHost = ref(null)
const error = ref('')
const copying = ref(false)
const copyFeedback = ref('')
const copyFailed = ref(false)
const placeholder = new Compartment()
// The page uses Mod-Enter to send the request; it must not insert a line in the body.
const editorKeymap = defaultKeymap.filter(binding => binding.key !== 'Mod-Enter')
let editor = null
let inputTimer = null
let feedbackTimer = null
let copyGeneration = 0
let emittedValue
let waitingForModelEcho = false

function serialize(value) {
  try { return JSON.stringify(value, null, 2) ?? '' } catch { return '' }
}

function clearInputTimer() {
  clearTimeout(inputTimer)
  inputTimer = null
}

function resetCopyFeedback() {
  copyGeneration += 1
  clearTimeout(feedbackTimer)
  feedbackTimer = null
  copying.value = false
  copyFeedback.value = ''
  copyFailed.value = false
}

function flushInput() {
  clearInputTimer()
  if (!editor) return
  const text = editor.state.doc.toString()
  try {
    const parsed = text.trim() ? JSON.parse(text) : {}
    error.value = ''
    emittedValue = parsed
    waitingForModelEcho = true
    emit('update:modelValue', parsed)
  } catch (e) {
    error.value = 'JSON 格式错误: ' + e.message
  }
}

function createState(text) {
  return EditorState.create({
    doc: text,
    extensions: [
      history(),
      drawSelection(),
      EditorView.lineWrapping,
      EditorView.contentAttributes.of({ role: 'textbox', 'aria-label': '请求 JSON', 'aria-multiline': 'true', spellcheck: 'false' }),
      placeholder.of(editorPlaceholder(props.placeholder)),
      keymap.of([...editorKeymap, ...historyKeymap, indentWithTab]),
      jsonEditorExtensions(),
      codeEditorTheme,
      EditorView.updateListener.of(update => {
        if (!update.docChanged) return
        resetCopyFeedback()
        clearInputTimer()
        inputTimer = setTimeout(flushInput, 500)
      }),
      EditorView.domEventHandlers({
        blur: () => { flushInput(); return false },
        keydown: event => {
          if (!event.isComposing && (event.ctrlKey || event.metaKey) &&
            (event.key.toLowerCase() === 's' || event.key === 'Enter')) flushInput()
          // The page owns save/send shortcuts and must receive the updated model before its handler runs.
          return false
        }
      })
    ]
  })
}

onMounted(() => {
  editor = new EditorView({ parent: editorHost.value, state: createState(serialize(props.modelValue)) })
})

watch(() => props.modelValue, value => {
  if (waitingForModelEcho && Object.is(toRaw(value), emittedValue)) {
    waitingForModelEcho = false
    return
  }
  waitingForModelEcho = false
  clearInputTimer()
  resetCopyFeedback()
  error.value = ''
  if (!editor) return
  const text = serialize(value)
  if (text !== editor.state.doc.toString()) editor.setState(createState(text))
})

watch(() => props.placeholder, value => {
  editor?.dispatch({ effects: placeholder.reconfigure(editorPlaceholder(value)) })
})

async function copyJson() {
  if (!editor) return
  resetCopyFeedback()
  const generation = copyGeneration
  const text = editor.state.doc.toString()
  copying.value = true
  try {
    if (!navigator.clipboard?.writeText) throw new Error('Clipboard unavailable')
    await navigator.clipboard.writeText(text)
    if (!editor || generation !== copyGeneration) return
    copyFeedback.value = '已复制'
    feedbackTimer = setTimeout(() => { copyFeedback.value = '' }, 2500)
  } catch {
    if (!editor || generation !== copyGeneration) return
    editor.focus()
    selectAll(editor)
    copyFailed.value = true
    copyFeedback.value = '自动复制失败，已选中 JSON，请按 ⌘C 或 Ctrl+C 复制'
  } finally {
    if (editor && generation === copyGeneration) copying.value = false
  }
}

onBeforeUnmount(() => {
  clearInputTimer()
  resetCopyFeedback()
  editor?.destroy()
  editor = null
})
</script>

<style scoped>
.json-editor {
  position: relative;
  width: 100%;
  flex: 1;
  display: flex;
  flex-direction: column;
  min-width: 0;
  min-height: 0;
}

.json-code-box {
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

.json-code-box:focus-within { border-color: var(--el-color-primary, #409eff); }
.json-code-editor { display: flex; flex: 1; min-width: 0; min-height: 0; overflow: hidden; }
.error-message, .json-copy-feedback { flex-shrink: 0; margin: 5px 0 0; font-size: 12px; line-height: 18px; }
.error-message, .json-copy-feedback.is-error { color: var(--el-color-danger, #f56c6c); }
.json-copy-feedback { color: var(--el-text-color-secondary, #909399); }
</style>
