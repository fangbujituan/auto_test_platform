<template>
  <div v-for="(script, index) in scripts" :key="index" class="script-result">
    <strong>{{ script.phase === 'pre' ? '前置脚本' : '后置脚本' }}</strong>
    <span> · {{ ({ completed: '执行完成', error: '执行错误', skipped: '已跳过' })[script.status] || script.status }} · {{ script.duration_ms ?? 0 }} ms</span>
    <pre v-for="(log, n) in script.logs" :key="n">第 {{ log.line }} 行：{{ log.message }}</pre>
    <p v-if="script.error" class="script-error">{{ script.error }}</p>
    <p v-if="script.reason">{{ script.reason }}</p>
  </div>
  <el-empty v-if="!scripts.length" description="暂无脚本执行记录" :image-size="50" />
</template>
<script setup>
defineProps({ scripts: { type: Array, default: () => [] } })
</script>
<style scoped>
.script-result { padding: 10px; }
pre { font-size: 12px; line-height: 20px; white-space: pre-wrap; overflow-wrap: anywhere; }
.script-error { color: var(--el-color-danger); }
</style>
