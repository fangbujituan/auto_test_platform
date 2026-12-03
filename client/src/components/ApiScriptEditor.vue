<template>
  <div class="script-editor">
    <div class="script-toolbar">
      <div class="script-language"><span class="language-dot"></span>Python 3</div>
      <span class="script-stage">{{ phase === 'pre' ? '请求发送前执行' : '收到响应后执行' }}</span>
      <div class="script-actions">
        <el-switch :model-value="modelValue.enabled !== false" @update:model-value="update({ enabled: $event })" active-text="启用" size="small" />
        <el-button size="small" @click="insertExample">插入示例</el-button>
      </div>
    </div>
    <p class="script-help">{{ phase === 'pre' ? '先执行前置脚本，再替换变量占位符。可修改请求头、参数和请求体。' : '读取响应、提取变量和编写断言。使用 print() 或 ctx.log() 输出调试日志。' }}</p>
    <div class="script-workspace" :class="{ 'with-templates': phase === 'pre' }">
      <div ref="host" class="script-code"></div>
      <api-script-templates v-if="phase === 'pre'" :project-id="projectId" :database-connections="databaseConnections" @insert="insertCode" />
    </div>
    <details><summary>可用接口与示例</summary>
      <pre>ctx.variables.get("name", None)
ctx.variables.set("name", value)
ctx.log("日志", value)
ctx.check(condition, "检查名称")
ctx.assert_equal(actual, expected, "检查名称")
ctx.utils.timestamp() / ctx.utils.uuid()
ctx.utils.json_dumps(value) / ctx.utils.json_loads(text)
ctx.utils.sha256(text) / ctx.utils.hmac_sha256(key, text)</pre>
      <pre v-if="phase === 'pre'">ctx.wait(500)  # 毫秒，计入脚本总超时
ctx.db.query("连接 ID", "SELECT :value AS value", {"value": 1})</pre>
      <p>变量仅对本次运行有效，成功后供后续步骤使用；环境配置不会被修改。后置脚本可读取 ctx.response.status_code、headers、elapsed_ms 和 ctx.response.json()。不支持 import、文件或任意网络访问；数据库查询使用项目已配置的连接。</p>
    </details>
  </div>
</template>
<script setup>
import { onMounted, onBeforeUnmount, ref, watch } from 'vue'
import { EditorState } from '@codemirror/state'
import { EditorView, keymap, lineNumbers, drawSelection, placeholder } from '@codemirror/view'
import { defaultKeymap, history, historyKeymap, indentWithTab } from '@codemirror/commands'
import { pythonEditorExtensions } from '../utils/pythonEditorTheme'
import ApiScriptTemplates from './ApiScriptTemplates.vue'
const props = defineProps({
  modelValue: { type: Object, default: () => ({}) }, phase: { type: String, required: true },
  projectId: { type: [Number, String], default: null }, databaseConnections: { type: Array, default: null },
})
const emit = defineEmits(['update:modelValue'])
const host = ref(null)
let editor
const update = changes => emit('update:modelValue', { language: 'python', enabled: true, ...props.modelValue, code: editor?.state.doc.toString() ?? props.modelValue.code ?? '', ...changes })
const insertCode = code => {
  if (!editor) return
  const current = editor.state.doc.toString()
  const insert = `${current && !current.endsWith('\n') ? '\n' : ''}${current ? '\n' : ''}${code}`
  editor.dispatch({
    changes: { from: editor.state.doc.length, insert },
    selection: { anchor: editor.state.doc.length + insert.length },
    scrollIntoView: true,
    userEvent: 'input',
  })
  editor.focus()
}
const insertExample = () => {
  const example = props.phase === 'pre'
    ? 'ctx.variables.set("timestamp", ctx.utils.timestamp())\nctx.request.headers["X-Request-ID"] = ctx.utils.uuid()\nctx.log("前置准备完成")\n'
    : 'body = ctx.response.json()\nctx.assert_equal(ctx.response.status_code, 200, "HTTP 状态码")\nctx.log("响应耗时", ctx.response.elapsed_ms)\n# 按响应结构调整后启用：\n# ctx.variables.set("order_id", body["data"]["id"])\n'
  insertCode(example)
}
onMounted(() => {
  editor = new EditorView({ parent: host.value, state: EditorState.create({ doc: props.modelValue.code || '', extensions: [
    lineNumbers(), history(), drawSelection(), ...pythonEditorExtensions(),
    placeholder(props.phase === 'pre' ? '# 设置请求头\nctx.request.headers["name"] = "admin"' : '# 校验响应\nctx.assert_equal(ctx.response.status_code, 200, "状态码")'),
    EditorView.contentAttributes.of({ 'aria-label': props.phase === 'pre' ? 'Python 前置脚本' : 'Python 后置脚本', spellcheck: 'false' }),
    keymap.of([...defaultKeymap.filter(item => item.key !== 'Mod-Enter'), ...historyKeymap, indentWithTab]),
    EditorView.updateListener.of(transaction => { if (transaction.docChanged) update({ code: transaction.state.doc.toString() }) }),
  ] }) })
})
watch(() => props.modelValue.code, code => {
  if (editor && editor.state.doc.toString() !== (code || '')) editor.dispatch({ changes: { from: 0, to: editor.state.doc.length, insert: code || '' } })
})
onBeforeUnmount(() => editor?.destroy())
</script>
<style scoped>
.script-editor { padding: 2px 0 12px; container-type: inline-size; }
.script-workspace { display: grid; grid-template-columns: minmax(0, 1fr); gap: 14px; }
.script-workspace.with-templates { grid-template-columns: minmax(0, 1fr) 280px; }
.script-toolbar { display: flex; gap: 12px; align-items: center; flex-wrap: wrap; }
.script-language { display: inline-flex; align-items: center; gap: 7px; padding: 5px 10px; border: 1px solid var(--el-border-color-light); border-radius: 6px; background: var(--el-fill-color-light); color: var(--app-accent-text, var(--el-color-primary)); font-size: 13px; font-weight: 600; }
.language-dot { width: 6px; height: 6px; border-radius: 50%; background: var(--el-color-primary); }
.script-stage { color: var(--el-text-color-secondary); font-size: 12px; }
.script-actions { margin-left: auto; display: flex; gap: 14px; align-items: center; }
.script-help { margin: 8px 0 10px; color: var(--el-text-color-secondary); font-size: 12px; line-height: 1.6; }
.script-code { min-width: 0; border: 1px solid var(--el-border-color-light); border-radius: 8px; overflow: hidden; min-height: 260px; box-shadow: 0 1px 3px rgb(21 44 75 / 4%); transition: border-color .15s, box-shadow .15s; }
.with-templates .script-code :deep(.cm-editor) { height: 100%; }
.script-code:focus-within { border-color: var(--el-color-primary); box-shadow: 0 0 0 2px color-mix(in srgb, var(--el-color-primary) 12%, transparent); }
.script-code :deep(.cm-scroller) { max-height: 480px; }
details { margin-top: 10px; color: var(--el-text-color-secondary); font-size: 12px; line-height: 1.7; }
summary { cursor: pointer; } details pre { overflow-x: auto; }
@container (max-width: 680px) { .script-workspace.with-templates { grid-template-columns: minmax(0, 1fr); } }
</style>
