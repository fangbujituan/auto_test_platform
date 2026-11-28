import request from './request'

const base = '/managed-case-executions'
export const getManagedExecutionMetadata = (params, config = {}) => request.get(`${base}/metadata`, { ...config, params })
export const getManagedExecutionRounds = (params, config = {}) => request.get(`${base}/rounds`, { ...config, params })
export const createManagedExecutionRound = (data, config = {}) => request.post(`${base}/rounds`, data, config)
export const getManagedExecutions = (params, config = {}) => request.get(base, { ...config, params })
export const createManagedExecution = (data, config = {}) => request.post(base, data, config)
export const getManagedExecution = (id, params, config = {}) => request.get(`${base}/${id}`, { ...config, params })
