<template>
  <section class="response-body-viewer" :aria-label="label">
    <div class="response-viewer-toolbar">
      <span class="response-format">{{ json ? 'JSON' : '文本' }}</span>
      <div class="response-copy-actions">
        <span
          v-if="copyFeedback"
          class="copy-feedback"
          :class="{ 'is-error': copyFailed }"
          role="status"
          aria-live="polite"
        >{{ copyFeedback }}</span>
        <button type="button" class="copy-button" :disabled="copying" @click="copyAll">
          {{ copying ? '复制中…' : '复制' }}
        </button>
      </div>
    </div>
    <div ref="editorHost" class="response-editor"></div>
  </section>
</template>

<script setup>
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { Compartment, EditorState } from '@codemirror/state'
import { drawSelection, EditorView, keymap, lineNumbers } from '@codemirror/view'
import { defaultKeymap, selectAll } from '@codemirror/commands'
import { json as jsonLanguage } from '@codemirror/lang-json'
import { defaultHighlightStyle, syntaxHighlighting } from '@codemirror/language'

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
  ? [jsonLanguage(), syntaxHighlighting(defaultHighlightStyle)]
  : []

const contentAttributes = () => EditorView.contentAttributes.of({
  tabindex: '0',
  role: 'textbox',
  'aria-label': props.label,
  'aria-readonly': 'true',
  'aria-multiline': 'true'
})

const editorTheme = EditorView.theme({
  '&': { height: '100%', width: '100%', color: '#303133', backgroundColor: 'transparent' },
  '&.cm-focused': { outline: 'none' },
  '.cm-scroller': {
    overflow: 'auto',
    fontFamily: "'SFMono-Regular', Menlo, Consolas, 'Liberation Mono', monospace",
    fontSize: '13px',
    lineHeight: '20px'
  },
  '.cm-content': { padding: '8px 0' },
  '.cm-line': { padding: '0 10px' },
  '.cm-gutters': { backgroundColor: 'transparent', color: '#909399', borderRight: '1px solid #ebeef5' },
  '.cm-lineNumbers .cm-gutterElement': { padding: '0 8px', minWidth: '32px', fontWeight: '400' },
  '.cm-selectionBackground, &.cm-focused .cm-selectionBackground': { backgroundColor: '#d9eaff' }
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
        lineNumbers(),
        drawSelection(),
        language.of(languageExtensions(props.json)),
        editorTheme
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
  border: 1px solid var(--el-border-color-light, #e4e7ed);
  border-radius: 6px;
}

.response-body-viewer:focus-within {
  border-color: var(--el-color-primary, #409eff);
}

.response-viewer-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-shrink: 0;
  gap: 12px;
  min-height: 32px;
  padding: 4px 10px;
  border-bottom: 1px solid var(--el-border-color-lighter, #ebeef5);
  font-size: 13px;
  font-weight: 400;
}

.response-format {
  flex-shrink: 0;
  color: var(--el-text-color-secondary, #909399);
}

.response-copy-actions {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
}

.copy-feedback {
  color: var(--el-text-color-regular, #606266);
  font-size: 12px;
  line-height: 18px;
}

.copy-feedback.is-error {
  color: var(--el-color-danger, #f56c6c);
}

.copy-button {
  flex-shrink: 0;
  padding: 3px 6px;
  border: 0;
  border-radius: 4px;
  background: transparent;
  color: var(--el-color-primary, #409eff);
  font: inherit;
  cursor: pointer;
}

.copy-button:hover:not(:disabled) {
  background: var(--el-fill-color-light, #f5f7fa);
}

.copy-button:focus-visible {
  outline: 2px solid var(--el-color-primary, #409eff);
  outline-offset: 1px;
}

.copy-button:disabled {
  opacity: 0.6;
  cursor: wait;
}

.response-editor {
  display: flex;
  flex: 1;
  min-width: 0;
  min-height: 0;
  overflow: hidden;
}
</style>
