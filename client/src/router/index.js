import { createRouter, createWebHistory } from 'vue-router'
import Login from '../views/Login.vue'
import ProjectList from '../views/ProjectList.vue'
import SystemInit from '../views/SystemInit.vue'
import ProjectDetail from '../views/ProjectDetail.vue'
import TestCaseManagement from '../views/TestCaseManagement.vue'
import BugManagementNew from '../views/BugManagementNew.vue'
import RequirementManagement from '../views/RequirementManagement.vue'
import RequirementDetail from '../views/RequirementDetail.vue'
import Toolbox from '../views/Toolbox.vue'
import AutomationManagement from '../views/AutomationManagement.vue'
import Settings from '../views/Settings.vue'
import { initializeAuth } from '../api/auth'
import { setUnauthorizedHandler } from '../stores/auth'
import { safeReturnPath } from '../utils/auth'
import { projectSettingsGuard } from '../utils/projectAccess'

const routes = [
  {
    path: '/',
    redirect: '/dashboard'
  },
  {
    path: '/login',
    name: 'Login',
    component: Login
  },
  {
    path: '/init',
    name: 'SystemInit',
    component: SystemInit
  },
  {
    path: '/dashboard',
    name: 'Dashboard',
    component: () => import('../views/Dashboard.vue'),
    meta: { requiresAuth: true, title: '质量指标看板' }
  },

  {
    path: '/projects',
    name: 'ProjectList',
    component: ProjectList,
    meta: { requiresAuth: true }
  },
  {
    path: '/projects/:projectId',
    name: 'ProjectDetail',
    component: ProjectDetail,
    meta: { requiresAuth: true }
  },
  {
    path: '/projects/:projectId/settings',
    name: 'ProjectSettings',
    component: () => import('../views/ProjectSettings.vue'),
    meta: { requiresAuth: true, requiresProjectOwner: true, title: '项目设置' }
  },
  {
    path: '/projects/:projectId/members',
    name: 'ProjectMembers',
    redirect: to => ({ name: 'ProjectSettings', params: { projectId: to.params.projectId }, query: { ...to.query, tab: 'members' } }),
    meta: { requiresAuth: true }
  },
  {
    path: '/projects/:projectId/requirements',
    name: 'RequirementManagement',
    component: RequirementManagement,
    meta: { requiresAuth: true }
  },
  {
    path: '/projects/:projectId/requirements/:reqId',
    name: 'RequirementDetail',
    component: RequirementDetail,
    meta: { requiresAuth: true }
  },
  {
    path: '/projects/:projectId/bugs',
    name: 'BugManagement',
    component: BugManagementNew,
    meta: { requiresAuth: true }
  },
  {
    path: '/projects/:projectId/bugs-new',
    name: 'BugManagementNew',
    component: BugManagementNew,
    meta: { requiresAuth: true }
  },
  {
    path: '/projects/:projectId/test-cases',
    name: 'TestCaseManagement',
    component: TestCaseManagement,
    meta: { requiresAuth: true }
  },
  {
    path: '/projects/:projectId/automations',
    name: 'AutomationManagement',
    component: AutomationManagement,
    meta: { requiresAuth: true }
  },
  ...[
    { type: 'skill', name: 'SkillEvaluation', title: 'Skill 测评' },
    { type: 'agent', name: 'AgentEvaluation', title: 'Agent 测评' },
    { type: 'cli', name: 'CliEvaluation', title: 'CLI 测评' }
  ].flatMap(({ type, name, title }) => [
    {
      path: `/evaluations/${type}`,
      name,
      component: type === 'skill' ? () => import('../views/SkillEvaluationWorkbench.vue') : () => import('../views/SkillEvaluationList.vue'),
      meta: { requiresAuth: true, title, evaluationType: type }
    },
    {
      path: `/evaluations/${type}/:evaluationId`,
      name: `${name}Detail`,
      component: type === 'skill' ? () => import('../views/SkillEvaluationWorkbench.vue') : () => import('../views/SkillEvaluation.vue'),
      meta: { requiresAuth: true, title: '测评详情', evaluationType: type }
    }
  ]),
  {
    path: '/files',
    name: 'Files',
    component: () => import('../views/Files.vue'),
    meta: { requiresAuth: true, title: '文件中心' }
  },
  {
    path: '/toolbox',
    name: 'Toolbox',
    component: Toolbox,
    meta: { requiresAuth: true }
  },
  {
    path: '/settings',
    name: 'Settings',
    component: Settings,
    meta: { requiresAuth: true }
  },
  {
    path: '/ai-settings',
    redirect: '/settings?tab=ai'
  }
]

const router = createRouter({
  history: createWebHistory(),
  routes
})

// 路由守卫
router.beforeEach(async to => {
  if (!to.meta.requiresAuth) return true
  try {
    if (await initializeAuth()) return projectSettingsGuard(to)
  } catch {
    // Login displays the service error and a retry button, not a password fallback.
  }
  return { name: 'Login', query: { redirect: safeReturnPath(to.fullPath) } }
})

let loginRedirectPending = false
setUnauthorizedHandler(async () => {
  const current = router.currentRoute.value
  if (current.path !== '/login' && !loginRedirectPending) {
    loginRedirectPending = true
    try {
      await router.replace({ name: 'Login', query: { redirect: safeReturnPath(current.fullPath) } })
    } finally {
      loginRedirectPending = false
    }
  }
})

// 动态页签标题
router.afterEach((to) => {
  const defaultTitle = 'Auto P'
  if (to.params.projectId && to.query.projectName) {
    document.title = `${to.query.projectName}`
  } else {
    document.title = to.meta.title ? `${to.meta.title} - ${defaultTitle}` : defaultTitle
  }
})

export default router
