<template>
  <div v-if="hasContent" class="requirement-description" v-html="safeHtml" />
  <p v-else class="empty-description">暂无描述</p>
</template>

<script setup>
import { computed } from 'vue'
import { cleanRequirementHtml, hasRequirementContent } from './requirementRichText'

const props = defineProps({ content: { type: String, default: '' } })
const safeHtml = computed(() => cleanRequirementHtml(props.content))
const hasContent = computed(() => hasRequirementContent(props.content))
</script>

<style scoped>
.requirement-description { color: #1f2329; font-size: 14px; line-height: 1.75; overflow-wrap: anywhere; }
.requirement-description :deep(p) { margin: 0 0 12px; }
.requirement-description :deep(img) { max-width: 100%; height: auto; }
.requirement-description :deep(a) { color: #3370ff; text-decoration: underline; }
.requirement-description :deep(blockquote) { margin: 12px 0; padding: 8px 16px; background: #f5f6f8; border-left: 3px solid #d4d7dd; }
.requirement-description :deep(pre) { white-space: pre-wrap; padding: 12px; border-radius: 6px; background: #f5f6f8; }
.requirement-description :deep(table) { width: 100%; border-collapse: collapse; margin: 12px 0; }
.requirement-description :deep(td), .requirement-description :deep(th) { border: 1px solid #e5e6eb; padding: 6px 10px; }
.requirement-description :deep(th) { background: #f5f6f8; }
.empty-description { margin: 0; color: #8f959e; font-size: 14px; }
</style>
