<template>
  <div class="chart-wrap" :class="{ 'chart-empty': empty }">
    <div ref="element" class="chart-canvas" role="img" :aria-label="label" />
    <div v-if="empty" class="chart-placeholder">
      <el-icon :size="30"><DataLine /></el-icon>
      <span>{{ emptyText }}</span>
      <small>执行测试后，指标将在这里更新</small>
    </div>
  </div>
</template>

<script setup>
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { init, use } from 'echarts/core'
import { BarChart, LineChart, PieChart } from 'echarts/charts'
import {
  GridComponent,
  TooltipComponent,
  LegendComponent,
  AriaComponent,
} from 'echarts/components'
import { CanvasRenderer } from 'echarts/renderers'
import { DataLine } from '@element-plus/icons-vue'
use([
  BarChart,
  LineChart,
  PieChart,
  GridComponent,
  TooltipComponent,
  LegendComponent,
  AriaComponent,
  CanvasRenderer,
])
const props = defineProps({
  option: { type: Object, required: true },
  empty: Boolean,
  label: String,
  emptyText: { type: String, default: '当前范围暂无执行数据' },
})
const element = ref(null)
let chart
let observer
let themeObserver
function draw() {
  if (!chart) return
  const dark = document.documentElement.classList.contains('dark')
  chart.setOption(
    {
      ...props.option,
      backgroundColor: 'transparent',
      textStyle: { color: dark ? '#b8c0d1' : '#7a879c', fontFamily: 'inherit' },
      aria: {
        enabled: true,
        description: props.empty ? props.emptyText : props.label,
      },
      animation: !window.matchMedia('(prefers-reduced-motion: reduce)').matches,
      animationDuration: 500,
      animationDurationUpdate: 450,
    },
    { notMerge: true },
  )
}
watch(() => props.option, draw, { deep: true })
onMounted(() => {
  chart = init(element.value)
  draw()
  observer = new ResizeObserver(() => chart?.resize())
  observer.observe(element.value)
  themeObserver = new MutationObserver(draw)
  themeObserver.observe(document.documentElement, {
    attributes: true,
    attributeFilter: ['class'],
  })
})
onBeforeUnmount(() => {
  observer?.disconnect()
  themeObserver?.disconnect()
  chart?.dispose()
  chart = null
})
</script>

<style scoped>
.chart-wrap {
  position: relative;
  height: 100%;
  min-height: 200px;
}
.chart-canvas {
  width: 100%;
  height: 100%;
  min-height: inherit;
}
.chart-empty .chart-canvas {
  opacity: 0.18;
}
.chart-placeholder {
  position: absolute;
  inset: 0;
  display: flex;
  align-items: center;
  justify-content: center;
  flex-direction: column;
  gap: 12px;
  color: var(--el-text-color-secondary);
  pointer-events: none;
}
.chart-placeholder .el-icon {
  color: #a1adca;
}
.chart-placeholder small {
  font-size: 12px;
  color: var(--el-text-color-placeholder);
}
@media (prefers-reduced-motion: reduce) {
  .chart-canvas {
    transition: none;
  }
}
</style>
