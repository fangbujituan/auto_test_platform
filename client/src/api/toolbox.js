import request from './request'

/**
 * 生成测试用例
 * @param {Object} data - 生成参数
 * @returns {Promise}
 */
export function generateTestCases(data) {
  return request({
    url: '/toolbox/generate-test-cases',
    method: 'post',
    data
  })
}

/** Excel 与数据库数据比对，文件由统一文件服务上传。 */
export function compareExcelDB(data, signal) {
  return request({ url: '/toolbox/compare-excel-db', method: 'post', data, signal, silentError: true, timeout: 120000 })
}

/**
 * 哈希转明文（字典破解）
 * @param {Object} data - { hash, extra_passwords? }
 * @returns {Promise}
 */
export function crackHash(data) {
  return request({
    url: '/toolbox/crack-hash',
    method: 'post',
    data
  })
}
