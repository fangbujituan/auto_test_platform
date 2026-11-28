// @vitest-environment jsdom
import { afterEach, describe, expect, it } from 'vitest'
import { createApp, defineComponent, h, nextTick, ref } from 'vue'
import { ElConfigProvider, ElDialog, ElMessageBox } from 'element-plus'
import { REQUIREMENT_Z_INDEX, useRequirementConfirm } from './requirementConfirmation'

let app, host
const flush = async () => { for (let i = 0; i < 8; i++) { await Promise.resolve(); await nextTick() } }
afterEach(async () => {
  ElMessageBox.close()
  app?.unmount()
  await flush()
  host?.remove()
})

describe('requirement confirmations over nested dialogs', () => {
  it('uses a higher, increasing layer than the real provider dialogs and preserves cancellation', async () => {
    let confirm
    const nested = ref(false)
    const Content = defineComponent({setup() {
      confirm = useRequirementConfirm()
      return () => h(ElDialog, {modelValue: true, title: '需求详情', appendToBody: true}, {
        default: () => h(ElDialog, {modelValue: nested.value, title: '人工执行', appendToBody: true}),
      })
    }})
    host = document.createElement('div')
    document.body.append(host)
    app = createApp({render: () => h(ElConfigProvider, {zIndex: REQUIREMENT_Z_INDEX}, {default: () => h(Content)})})
    app.mount(host)
    await flush()
    nested.value = true
    await flush()
    const dialogs = [...document.querySelectorAll('.el-dialog')]
    expect(dialogs).toHaveLength(2)
    const highestDialog = Math.max(...dialogs.map(dialog => Number(dialog.closest('.el-overlay').style.zIndex)))
    expect(highestDialog).toBeGreaterThan(REQUIREMENT_Z_INDEX)

    const result = confirm('未保存的执行记录', '放弃修改', {cancelButtonText: '继续填写'})
      .then(() => 'confirmed', reason => reason)
    await flush()
    const box = document.querySelector('.el-message-box')
    const firstLayer = Number(box.closest('.el-overlay').style.zIndex)
    expect(firstLayer).toBeGreaterThan(highestDialog)
    const cancel = [...box.querySelectorAll('button')].find(button => button.textContent === '继续填写')
    cancel.click()
    expect(await result).toBe('cancel')

    const next = confirm('再次确认', '放弃修改').catch(reason => reason)
    await flush()
    const boxes = [...document.querySelectorAll('.el-message-box')]
    const topBox = boxes.reduce((top, current) => Number(current.closest('.el-overlay').style.zIndex) > Number(top.closest('.el-overlay').style.zIndex) ? current : top)
    expect(Number(topBox.closest('.el-overlay').style.zIndex)).toBeGreaterThan(firstLayer)
    topBox.querySelector('.el-button--primary').click()
    expect(await next).toBe('confirm')
  })
})
