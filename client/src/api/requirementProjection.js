import request from './request'

export function getRequirementProjection(params, config = {}) {
  return request({...config, url:'/requirements/projection', method:'get', params})
}
