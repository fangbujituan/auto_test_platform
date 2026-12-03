<template>
  <div ref="root" class="variable-input" :class="[attrs.class, { 'variable-input--plain': plain }]" :style="attrs.style">
    <el-input ref="inputComponent" v-bind="inputAttrs()" :model-value="modelValue" :input-style="inputStyle"
      @update:model-value="$emit('update:modelValue', $event)" @input="$emit('input', $event)"
      @change="$emit('change', $event)" @focus="$emit('focus', $event)" @blur="$emit('blur', $event)"
      @compositionstart.capture="composing = true" @compositionend.capture="finishComposition" />
    <div v-if="showMirror" class="variable-input__mirror" aria-hidden="true" :style="mirrorStyle">
      <span class="variable-input__text" :style="{ transform: `translateX(${-scrollLeft}px)` }"><span
        v-for="(segment, index) in segments" :key="index" :class="{ 'variable-reference': segment.variable }"
      >{{ segment.text }}</span></span>
    </div>
  </div>
</template>

<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, onUpdated, ref, useAttrs, watch } from 'vue'
import { variableReferenceRanges } from '../utils/apiVariables'

defineOptions({ inheritAttrs: false })
const props = defineProps({ modelValue: { type: [String, Number], default: '' }, plain: Boolean })
defineEmits(['update:modelValue', 'input', 'change', 'focus', 'blur'])
const attrs = useAttrs()
const root = ref(null)
const inputComponent = ref(null)
const composing = ref(false)
const mirrorReady = ref(false)
const mirrorStyle = ref({})
const scrollLeft = ref(0)
const displayText = ref(String(props.modelValue ?? ''))
let nativeInput, observer, frame
const inputAttrs = () => Object.fromEntries(Object.entries(attrs).filter(([key]) => !['class', 'style', 'inputStyle', 'input-style'].includes(key)))
const segments = computed(() => {
  const text = displayText.value
  const parts = []
  let position = 0
  for (const range of variableReferenceRanges(text)) {
    if (range.from > position) parts.push({ text: text.slice(position, range.from) })
    parts.push({ text: text.slice(range.from, range.to), variable: true })
    position = range.to
  }
  if (position < text.length) parts.push({ text: text.slice(position) })
  return parts
})
const showMirror = computed(() => mirrorReady.value && !composing.value && attrs.type !== 'password' && segments.value.some(part => part.variable))
const inputStyle = computed(() => ({
  ...(attrs.inputStyle || {}),
  ...(showMirror.value ? { color: 'transparent', caretColor: 'var(--el-text-color-primary)' } : {}),
}))

function syncMirror() {
  if (!nativeInput || !root.value) return
  displayText.value = nativeInput.value
  scrollLeft.value = nativeInput.scrollLeft
  const bounds = nativeInput.getBoundingClientRect()
  const parent = root.value.getBoundingClientRect()
  const style = getComputedStyle(nativeInput)
  const next = {
    left: `${bounds.left - parent.left}px`, top: `${bounds.top - parent.top}px`,
    width: `${bounds.width}px`, height: `${bounds.height}px`,
    fontFamily: style.fontFamily, fontSize: style.fontSize, fontWeight: style.fontWeight,
    fontStyle: style.fontStyle, lineHeight: style.lineHeight, textAlign: style.textAlign,
    textIndent: style.textIndent, direction: style.direction,
    paddingLeft: style.paddingLeft, paddingRight: style.paddingRight,
    letterSpacing: '0px', wordSpacing: 'normal',
  }
  if (JSON.stringify(next) !== JSON.stringify(mirrorStyle.value)) mirrorStyle.value = next
  mirrorReady.value = true
}
function scheduleSync() {
  if (!nativeInput) return
  syncMirror()
  cancelAnimationFrame(frame)
  frame = requestAnimationFrame(syncMirror)
}
function finishComposition() {
  // Element Plus commits composed text after compositionend. Wait for that echo
  // before hiding native text and showing its highlighted mirror again.
  nextTick(() => { composing.value = false; scheduleSync() })
}
watch(() => props.modelValue, value => {
  displayText.value = String(value ?? '')
  nextTick(scheduleSync)
})
onMounted(async () => {
  await nextTick()
  nativeInput = inputComponent.value?.input
  if (!nativeInput) return
  for (const event of ['input', 'scroll', 'select', 'click', 'keyup', 'focus', 'blur']) nativeInput.addEventListener(event, scheduleSync)
  observer = new ResizeObserver(scheduleSync)
  observer.observe(nativeInput)
  observer.observe(root.value)
  syncMirror()
})
onUpdated(syncMirror)
onBeforeUnmount(() => {
  cancelAnimationFrame(frame)
  observer?.disconnect()
  if (nativeInput) for (const event of ['input', 'scroll', 'select', 'click', 'keyup', 'focus', 'blur']) nativeInput.removeEventListener(event, scheduleSync)
  nativeInput = null
})
defineExpose({
  focus: () => inputComponent.value?.focus(), blur: () => inputComponent.value?.blur(),
  select: () => inputComponent.value?.select(), get input() { return inputComponent.value?.input },
})
</script>

<style scoped>
.variable-input { position: relative; min-width: 0; width: 100%; }
.variable-input :deep(.el-input__inner) { font-family: var(--el-font-family, system-ui, sans-serif) !important; letter-spacing: 0 !important; word-spacing: normal !important; font-variant-ligatures: none; }
.variable-input__mirror { position: absolute; z-index: 1; box-sizing: border-box; overflow: hidden; pointer-events: none; user-select: none; display: flex; align-items: center; color: var(--el-text-color-primary); }
.variable-input__text { display: block; flex: none; white-space: pre; font-variant-ligatures: none; }
.variable-reference { color: var(--api-variable-color, light-dark(#2563eb, #79b8ff)); }
.variable-input--plain :deep(.el-input), .variable-input--plain :deep(.el-input__wrapper), .variable-input--plain :deep(.el-input__inner) { height: 100%; }
.variable-input--plain :deep(.el-input__wrapper) { padding: 0; background: transparent; box-shadow: none; border-radius: 0; }
.variable-input--plain :deep(.el-input__inner) { font-size: inherit; }
</style>
