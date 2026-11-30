import { mount, flushPromises } from '@vue/test-utils'
import { beforeEach, expect, it, vi } from 'vitest'
import ImageTaskCloseDialog from './ImageTaskCloseDialog.vue'
import { request } from '../api/http'
vi.mock('../api/http',()=>({request:vi.fn()}))
beforeEach(()=>{vi.resetAllMocks(); HTMLDialogElement.prototype.showModal=vi.fn(function(this:HTMLDialogElement){this.setAttribute('open','')});HTMLDialogElement.prototype.close=vi.fn()})
it('必须先取得核对证据并主动勾选，才会提交结束跟踪',async()=>{
 vi.mocked(request).mockResolvedValueOnce({confirmation_token:'test-only-token',notice:'不会重新生成',reason:'prompt_not_submitted'}).mockResolvedValueOnce({status:'closed'})
 const wrapper=mount(ImageTaskCloseDialog,{props:{jobId:'test-job'},global:{stubs:{Teleport:true}}})
 await flushPromises()
 const button=wrapper.findAll('button').find(b=>b.text()==='确认结束跟踪')!
 expect(button.attributes('disabled')).toBeDefined()
 await wrapper.get('input[type=checkbox]').setValue(true);await flushPromises()
 await wrapper.findAll('button').find(b=>b.text()==='确认结束跟踪')!.trigger('click');await flushPromises()
 expect(request).toHaveBeenLastCalledWith('/image-jobs/test-job/close-confirm',expect.objectContaining({method:'POST',body:expect.stringContaining('"acknowledge":true')}))
 expect(wrapper.emitted('completed')).toHaveLength(1)
 wrapper.unmount()
})
it('服务不可达时只展示错误，不伪造成功或提供结束按钮',async()=>{
 vi.mocked(request).mockRejectedValueOnce(new Error('服务不可连接，无法证明任务已停止'))
 const wrapper=mount(ImageTaskCloseDialog,{props:{jobId:'test-job'},global:{stubs:{Teleport:true}}})
 await flushPromises()
 expect(wrapper.get('[role=alert]').text()).toContain('无法证明')
 expect(wrapper.text()).not.toContain('确认结束跟踪')
 expect(wrapper.emitted('completed')).toBeUndefined()
 wrapper.unmount()
})
