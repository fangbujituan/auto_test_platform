import { createMemoryHistory, createRouter } from 'vue-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'

const mocks = vi.hoisted(() => ({ context: vi.fn() }))
vi.mock('../api/project', () => ({ getProjectContext: mocks.context }))
import { canManageProjectSettings, projectSettingsGuard } from './projectAccess'

function deferred() { let resolve; const promise = new Promise(done => { resolve = done }); return { promise, resolve } }
const settingsTarget = (projectId = '1') => ({ name: 'ProjectSettings', params: { projectId }, query: { projectName: '当前项目' }, meta: { requiresProjectOwner: true } })
async function router() {
  const target = { render: () => null }
  const result = createRouter({ history: createMemoryHistory(), routes: [
    { path: '/projects', name: 'ProjectList', component: target },
    { path: '/projects/:projectId', name: 'ProjectDetail', component: target },
    { path: '/projects/:projectId/settings', name: 'ProjectSettings', component: target, meta: { requiresProjectOwner: true } },
    { path: '/projects/:projectId/members', name: 'ProjectMembers', redirect: to => ({ name: 'ProjectSettings', params: { projectId: to.params.projectId }, query: { ...to.query, tab: 'members' } }) },
  ] })
  result.beforeEach(projectSettingsGuard)
  await result.push('/projects'); await result.isReady()
  return result
}

beforeEach(() => { mocks.context.mockReset().mockResolvedValue({ data: { can_manage_settings: false } }) })

describe('project settings capability', () => {
  it('uses only the explicit boolean capability, regardless of role labels', () => {
    expect(canManageProjectSettings({ can_manage_settings: true })).toBe(true)
    for (const value of [undefined, null, {}, { role: 'owner' }, { role: 'admin' }, { role: 'platform_admin' }, { can_manage_settings: false }, { can_manage_settings: 'true' }, { can_manage_settings: 1 }]) {
      expect(canManageProjectSettings(value)).toBe(false)
    }
  })

  it('does not query owner context for ordinary project routes', async () => {
    expect(await projectSettingsGuard({ name: 'ProjectDetail', params: { projectId: '1' }, meta: {} })).toBe(true)
    expect(mocks.context).not.toHaveBeenCalled()
  })

  it('permits a protected route only after the project-specific capability succeeds', async () => {
    mocks.context.mockResolvedValue({ data: { can_manage_settings: true } })
    expect(await projectSettingsGuard(settingsTarget())).toBe(true)
    expect(mocks.context.mock.calls[0][0]).toBe('1')
  })

  it.each([false, undefined, 'true', 1])('redirects unpermitted direct access back to the same project: %s', async capability => {
    mocks.context.mockResolvedValue({ data: { can_manage_settings: capability } })
    expect(await projectSettingsGuard(settingsTarget('28'))).toMatchObject({ name: 'ProjectDetail', params: { projectId: '28' } })
  })

  it('fails closed to the project list when permission context cannot be obtained', async () => {
    mocks.context.mockRejectedValue(new Error('context unavailable'))
    expect(await projectSettingsGuard(settingsTarget())).toMatchObject({ name: 'ProjectList' })
  })

  it.each(['/projects/2/settings', '/projects/2/members'])('rejects direct access to each protected project route: %s', async path => {
    const appRouter = await router()
    await appRouter.push(path)
    expect(appRouter.currentRoute.value.name).toBe('ProjectDetail')
    expect(appRouter.currentRoute.value.params.projectId).toBe('2')
  })

  it('checks the destination project again when changing projects from an authorized settings page', async () => {
    mocks.context.mockImplementation(id => Promise.resolve({ data: { can_manage_settings: id === '1' } }))
    const appRouter = await router()
    await appRouter.push('/projects/1/settings')
    expect(appRouter.currentRoute.value.name).toBe('ProjectSettings')
    await appRouter.push('/projects/2/settings')
    expect(appRouter.currentRoute.value.name).toBe('ProjectDetail')
    expect(appRouter.currentRoute.value.params.projectId).toBe('2')
    expect(mocks.context.mock.calls.map(call => call[0])).toEqual(['1', '2'])
  })

  it('does not revive an earlier settings navigation after a newer project was rejected', async () => {
    const first = deferred()
    mocks.context.mockImplementation(id => id === '1' ? first.promise : Promise.resolve({ data: { can_manage_settings: false } }))
    const appRouter = await router()
    const firstNavigation = appRouter.push('/projects/1/settings')
    await vi.waitFor(() => expect(mocks.context).toHaveBeenCalled())
    await appRouter.push('/projects/2/settings')
    first.resolve({ data: { can_manage_settings: true } })
    await firstNavigation
    expect(appRouter.currentRoute.value.name).toBe('ProjectDetail')
    expect(appRouter.currentRoute.value.params.projectId).toBe('2')
  })
})
