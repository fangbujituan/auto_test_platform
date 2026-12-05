<template>
  <section class="project-members-panel" aria-label="项目成员管理">
    <div class="members-toolbar">
      <el-input v-model="search" :prefix-icon="Search" placeholder="搜索成员或角色" aria-label="搜索成员或角色" clearable class="member-search" />
      <div class="member-actions">
        <span class="member-count">{{ members.length }} 位成员</span>
        <el-button :icon="Refresh" :disabled="loading || busy" aria-label="刷新成员" @click="loadMembers">刷新</el-button>
        <el-button v-if="canManage" type="primary" :icon="Plus" :disabled="loading || busy || !!loadError" @click="openAdd">添加成员</el-button>
      </div>
    </div>

    <div v-if="loadError" class="member-feedback" role="alert">
      <p>{{ loadError }}</p>
      <el-button type="primary" plain @click="loadMembers">重新加载</el-button>
    </div>
    <div v-else class="members-table-wrap" v-loading="loading" :aria-busy="loading">
      <table class="members-table">
        <thead><tr><th>成员</th><th>项目角色</th><th>加入时间</th><th v-if="canManage" class="actions-column">操作</th></tr></thead>
        <tbody>
          <tr v-for="member in filteredMembers" :key="member.id" :data-member-id="member.id">
            <td><div class="member-identity"><span class="member-avatar" aria-hidden="true">{{ (member.username || '?').slice(0, 1).toUpperCase() }}</span><strong>{{ member.username || '未命名用户' }}</strong></div></td>
            <td><el-tag :type="roleTypes[member.role_name] || 'info'" effect="light" size="small">{{ roleLabels[member.role_name] || member.role_name }}</el-tag></td>
            <td class="member-date">{{ member.created_at || '—' }}</td>
            <td v-if="canManage" class="actions-column">
              <template v-if="editableMember(member)">
                <el-button link type="primary" :disabled="busy" @click="openRole(member)">修改角色</el-button>
                <el-button link type="danger" :disabled="busy" @click="confirmRemove(member)">移除</el-button>
              </template>
              <span v-else class="protected-role">受保护角色</span>
            </td>
          </tr>
        </tbody>
      </table>
      <el-empty v-if="!loading && !filteredMembers.length" :description="search ? '没有匹配的成员' : '暂无项目成员'" :image-size="72" />
    </div>

    <div class="role-guide">
      <div><el-icon><Lock /></el-icon><strong>协作权限说明</strong></div>
      <p>仅项目负责人可访问项目设置；负责人和管理员可管理成员，项目成员参与需求、接口、用例和缺陷协作，只读用户可查看项目内容。</p>
      <p v-if="!canManage" class="read-only-note">当前账号仅可查看成员，请联系项目负责人调整成员与权限。</p>
    </div>

    <el-dialog v-model="addVisible" title="添加项目成员" width="min(520px, calc(100vw - 32px))" :close-on-click-modal="!busy" :close-on-press-escape="!busy" :show-close="!busy" destroy-on-close>
      <p class="dialog-intro">选择已注册的平台账号，为当前项目分配协作权限。</p>
      <div v-if="usersError" class="users-error" role="alert">{{ usersError }} <el-button link type="primary" @click="loadUsers">重试</el-button></div>
      <el-form label-position="top" :disabled="busy">
        <el-form-item label="选择成员" required>
          <el-select v-model="selectedUsers" multiple filterable :loading="usersLoading" placeholder="搜索并选择用户" aria-label="选择成员" style="width:100%" :disabled="usersLoading || !!usersError" no-data-text="没有可添加的账号">
            <el-option v-for="user in availableUsers" :key="user.id" :label="user.username" :value="user.id"><span>{{ user.username }}</span><span class="user-email">{{ user.email }}</span></el-option>
          </el-select>
        </el-form-item>
        <el-form-item label="项目角色">
          <el-radio-group v-model="selectedRole" class="role-options" aria-label="新成员角色">
            <el-radio value="member" border><strong>项目成员</strong><span>参与编辑和测试执行</span></el-radio>
            <el-radio value="viewer" border><strong>只读用户</strong><span>查看项目内容</span></el-radio>
          </el-radio-group>
        </el-form-item>
      </el-form>
      <el-alert v-if="addResult" :title="addResult" type="warning" :closable="false" show-icon class="add-result" />
      <template #footer><el-button :disabled="busy" @click="addVisible = false">取消</el-button><el-button type="primary" :loading="busy" :disabled="!selectedUsers.length || usersLoading || !!usersError" @click="addMembers">添加所选成员</el-button></template>
    </el-dialog>

    <el-dialog v-model="roleVisible" title="修改成员角色" width="min(460px, calc(100vw - 32px))" :close-on-click-modal="!busy" :close-on-press-escape="!busy" :show-close="!busy" destroy-on-close>
      <p class="dialog-intro">调整 <strong>{{ roleMember?.username }}</strong> 在当前项目中的权限。</p>
      <el-radio-group v-model="newRole" class="role-options" :disabled="busy" aria-label="成员角色">
        <el-radio value="member" border><strong>项目成员</strong><span>参与编辑和测试执行</span></el-radio>
        <el-radio value="viewer" border><strong>只读用户</strong><span>查看项目内容</span></el-radio>
      </el-radio-group>
      <p v-if="roleError" class="users-error" role="alert">{{ roleError }}</p>
      <template #footer><el-button :disabled="busy" @click="roleVisible = false">取消</el-button><el-button type="primary" :loading="busy" :disabled="newRole === roleMember?.role_name" @click="saveRole">保存角色</el-button></template>
    </el-dialog>
  </section>
</template>

<script setup>
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { Lock, Plus, Refresh, Search } from '@element-plus/icons-vue'
import { addProjectMember, getProjectMembers, removeMember, updateMemberRole } from '../../api/member'
import { getUsers } from '../../api/user'

const props = defineProps({ projectId: { type: [Number, String], required: true }, canManage: { type: Boolean, default: false } })
const emit = defineEmits(['changed'])
const members = ref([])
const search = ref('')
const loading = ref(false)
const loadError = ref('')
const busy = ref(false)
const addVisible = ref(false)
const allUsers = ref([])
const usersLoading = ref(false)
const usersError = ref('')
const selectedUsers = ref([])
const selectedRole = ref('member')
const addResult = ref('')
const roleVisible = ref(false)
const roleMember = ref(null)
const newRole = ref('member')
const roleError = ref('')
let scopeVersion = 0
let listRequest = 0
let usersRequest = 0
const roleLabels = { owner: '项目负责人', admin: '管理员', platform_admin: '平台管理员', member: '项目成员', viewer: '只读用户' }
const roleTypes = { owner: 'warning', admin: 'danger', platform_admin: 'danger', member: 'primary', viewer: 'info' }
const editableMember = member => ['member', 'viewer'].includes(member.role_name)
const messageOf = (error, fallback) => error?.response?.data?.message || error?.message || fallback
const isCurrent = version => version === scopeVersion
const filteredMembers = computed(() => {
  const query = search.value.trim().toLocaleLowerCase()
  return members.value.filter(member => `${member.username || ''} ${roleLabels[member.role_name] || member.role_name}`.toLocaleLowerCase().includes(query))
})
const availableUsers = computed(() => {
  const existing = new Set(members.value.map(member => String(member.user_id)))
  return allUsers.value.filter(user => !existing.has(String(user.id)))
})

async function loadMembers() {
  const version = scopeVersion
  const requestId = ++listRequest
  loading.value = true
  loadError.value = ''
  try {
    const response = await getProjectMembers(props.projectId)
    if (isCurrent(version) && requestId === listRequest) members.value = response.data || []
  } catch (error) {
    if (isCurrent(version) && requestId === listRequest) {
      members.value = []
      loadError.value = messageOf(error, '成员加载失败，请重试')
    }
  } finally {
    if (isCurrent(version) && requestId === listRequest) loading.value = false
  }
}

async function loadUsers() {
  const version = scopeVersion
  const requestId = ++usersRequest
  usersLoading.value = true
  usersError.value = ''
  try {
    const response = await getUsers()
    if (isCurrent(version) && requestId === usersRequest) allUsers.value = response.data || []
  } catch (error) {
    if (isCurrent(version) && requestId === usersRequest) usersError.value = messageOf(error, '可选账号加载失败')
  } finally {
    if (isCurrent(version) && requestId === usersRequest) usersLoading.value = false
  }
}

function openAdd() {
  if (!props.canManage || busy.value || loadError.value) return
  selectedUsers.value = []
  selectedRole.value = 'member'
  addResult.value = ''
  addVisible.value = true
  loadUsers()
}

async function addMembers() {
  if (!props.canManage || busy.value || !selectedUsers.value.length || usersError.value) return
  const version = scopeVersion
  const projectId = Number(props.projectId)
  const role = selectedRole.value
  if (!['member', 'viewer'].includes(role)) return
  const ids = [...new Set(selectedUsers.value)]
  const failedIds = []
  let succeeded = 0
  busy.value = true
  addResult.value = ''
  try {
    for (const userId of ids) {
      if (!isCurrent(version) || !props.canManage) return
      try {
        await addProjectMember({ project_id: projectId, user_id: userId, role })
        succeeded += 1
      } catch {
        failedIds.push(userId)
      }
    }
    if (!isCurrent(version)) return
    if (succeeded) {
      emit('changed')
      await loadMembers()
    }
    if (!isCurrent(version)) return
    if (failedIds.length) {
      selectedUsers.value = failedIds
      addResult.value = `已添加 ${succeeded} 名成员，${failedIds.length} 名添加失败。可检查所选账号后重试。`
    } else {
      addVisible.value = false
      ElMessage.success(`已添加 ${succeeded} 名成员`)
    }
  } finally {
    if (isCurrent(version)) busy.value = false
  }
}

function openRole(member) {
  if (!props.canManage || busy.value || !editableMember(member)) return
  roleMember.value = member
  newRole.value = member.role_name
  roleError.value = ''
  roleVisible.value = true
}

async function saveRole() {
  if (!props.canManage || busy.value || !roleMember.value || !editableMember(roleMember.value) || !['member', 'viewer'].includes(newRole.value)) return
  const version = scopeVersion
  busy.value = true
  roleError.value = ''
  try {
    await updateMemberRole(roleMember.value.id, { role: newRole.value })
    if (!isCurrent(version)) return
    roleVisible.value = false
    ElMessage.success('成员角色已更新')
    emit('changed')
    await loadMembers()
  } catch (error) {
    if (isCurrent(version)) roleError.value = messageOf(error, '角色更新失败，请重试')
  } finally {
    if (isCurrent(version)) busy.value = false
  }
}

async function confirmRemove(member) {
  if (!props.canManage || busy.value || !editableMember(member)) return
  const version = scopeVersion
  try {
    await ElMessageBox.confirm(`移除后，${member.username} 将无法访问当前项目。已有协作数据会保留。`, '移除项目成员', { type: 'warning', confirmButtonText: '确认移除', cancelButtonText: '取消' })
  } catch { return }
  if (!isCurrent(version) || !props.canManage || busy.value) return
  busy.value = true
  try {
    await removeMember(member.id)
    if (!isCurrent(version)) return
    ElMessage.success('成员已移除')
    emit('changed')
    await loadMembers()
  } catch (error) {
    if (isCurrent(version)) ElMessage.error(messageOf(error, '移除失败，请重试'))
  } finally {
    if (isCurrent(version)) busy.value = false
  }
}

watch(() => props.projectId, () => {
  scopeVersion += 1
  members.value = []
  allUsers.value = []
  search.value = ''
  busy.value = false
  addVisible.value = false
  roleVisible.value = false
  selectedUsers.value = []
  loadMembers()
}, { immediate: true })
watch(() => props.canManage, value => {
  if (!value) {
    addVisible.value = false
    roleVisible.value = false
  }
})
onBeforeUnmount(() => { scopeVersion += 1 })
</script>

<style scoped>
.project-members-panel { min-width: 0; }
.members-toolbar, .member-actions { display: flex; align-items: center; gap: 12px; }
.members-toolbar { justify-content: space-between; margin-bottom: 20px; flex-wrap: wrap; }
.member-search { width: 260px; max-width: 100%; }
.member-count { white-space: nowrap; color: var(--el-text-color-secondary); font-size: 13px; }
.member-actions .el-button + .el-button { margin-left: 0; }
.members-table-wrap { border: 1px solid var(--el-border-color-light); border-radius: 10px; overflow: auto; min-height: 160px; background: var(--el-bg-color); }
.members-table { width: 100%; border-collapse: collapse; font-size: 13px; text-align: left; }
.members-table th { padding: 14px 20px; background: var(--el-fill-color-lighter); color: var(--el-text-color-secondary); font-weight: 500; white-space: nowrap; }
.members-table td { padding: 17px 20px; border-top: 1px solid var(--el-border-color-lighter); }
.member-identity { display: flex; align-items: center; gap: 10px; }
.member-identity strong { font-weight: 500; overflow-wrap: anywhere; min-width: 70px; }
.member-avatar { display: grid; place-items: center; width: 32px; height: 32px; flex-shrink: 0; border-radius: 50%; background: var(--el-color-primary-light-9); color: var(--app-accent-text, var(--el-color-primary)); font-weight: 600; }
.member-date, .protected-role { color: var(--el-text-color-secondary); white-space: nowrap; }
.actions-column { text-align: right; white-space: nowrap; }
.protected-role { font-size: 12px; }
.member-feedback { text-align: center; padding: 32px; border: 1px solid var(--el-border-color-light); border-radius: 10px; color: var(--el-text-color-secondary); }
.role-guide { padding: 18px 20px; margin-top: 24px; background: var(--el-fill-color-lighter); border-radius: 10px; color: var(--el-text-color-secondary); font-size: 13px; }
.role-guide > div { display: flex; align-items: center; gap: 8px; color: var(--el-text-color-primary); }
.role-guide strong { font-weight: 500; }
.role-guide p { margin: 9px 0 0; line-height: 1.8; }
.role-guide .read-only-note { color: var(--app-accent-text, var(--el-color-primary)); }
.dialog-intro { margin: 0 0 24px; font-size: 14px; color: var(--el-text-color-secondary); line-height: 1.7; }
.users-error { color: var(--el-color-danger); font-size: 13px; margin-bottom: 12px; }
.user-email { margin-left: 12px; font-size: 12px; color: var(--el-text-color-secondary); }
.role-options { display: flex; flex-direction: column; align-items: stretch; gap: 10px; width: 100%; }
.role-options .el-radio { margin: 0; height: auto; min-height: 58px; }
.role-options strong { display: block; font-size: 14px; font-weight: 500; line-height: 1.6; }
.role-options span { font-size: 12px; color: var(--el-text-color-secondary); }
.add-result { margin-top: 16px; }
@media (max-width: 700px) {
  .members-toolbar { align-items: flex-start; }
  .member-search { width: 100%; }
  .member-actions { width: 100%; }
  .member-count { margin-right: auto; }
  .members-table td, .members-table th { padding: 12px; }
}
</style>
