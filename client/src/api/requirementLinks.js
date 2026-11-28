import request from './request'
import { parseRequirementId } from '../utils/requirementWorkbench'

export function getLinkedRequirements(kind, targetId, params, config = {}) {
  if (!['managed', 'api', 'bugs'].includes(kind) || !parseRequirementId(targetId) || !parseRequirementId(params?.project_id)) {
    return Promise.reject(new Error('关联对象地址无效'))
  }
  return request({ ...config, url: `/requirement-links/${kind}/${parseRequirementId(targetId)}`, method: 'get', params })
}
