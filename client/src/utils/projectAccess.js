import { getProjectContext } from '../api/project'

// Project ownership is resolved by the server, independently of platform roles.
export const canManageProjectSettings = project => project?.can_manage_settings === true

export async function projectSettingsGuard(to) {
  if (!to.meta.requiresProjectOwner) return true
  try {
    const { data } = await getProjectContext(to.params.projectId)
    if (canManageProjectSettings(data)) return true
    return { name: 'ProjectDetail', params: { projectId: to.params.projectId },
      query: typeof to.query.projectName === 'string' ? { projectName: to.query.projectName } : {} }
  } catch {
    // Do not mount the settings page when ownership could not be verified.
    return { name: 'ProjectList' }
  }
}
