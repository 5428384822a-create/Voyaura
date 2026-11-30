import { mount,flushPromises } from '@vue/test-utils'
import { beforeEach,expect,it,vi } from 'vitest'
import AccountAccessPanel from './AccountAccessPanel.vue'
import { signIn,signUp } from '../api/accounts'
import { request } from '../api/client'
vi.mock('../api/accounts',()=>({signIn:vi.fn(),signUp:vi.fn(),signOut:vi.fn(),getDevices:vi.fn(),revokeDevice:vi.fn(),revokeOtherDevices:vi.fn()}))
vi.mock('../api/client',()=>({request:vi.fn()}))
vi.mock('../api/session',()=>({getSessionUser:()=>null}))
beforeEach(()=>{vi.resetAllMocks();HTMLDialogElement.prototype.showModal=vi.fn(function(this:HTMLDialogElement){this.setAttribute('open','')});HTMLDialogElement.prototype.close=vi.fn();vi.mocked(request).mockResolvedValue({mode:'accounts',registration_enabled:true})})
it('账号入口使用用户名和密码，未把密码存到浏览器会话',async()=>{
 const wrapper=mount(AccountAccessPanel,{props:{returnLabel:'行程规划'},global:{stubs:{Teleport:true}}})
 await flushPromises()
 expect(wrapper.text()).not.toContain('访问令牌')
 await wrapper.get('input[autocomplete=username]').setValue('TravelerOne')
 await wrapper.get('input[type=password]').setValue('explicit-test-password-123')
 vi.mocked(signIn).mockResolvedValue({} as never)
 await wrapper.get('form').trigger('submit');await flushPromises()
 expect(signIn).toHaveBeenCalledWith('TravelerOne','explicit-test-password-123')
 expect(wrapper.get('input[type=password]').element).toHaveProperty('value','')
 expect(wrapper.emitted('connected')).toHaveLength(1)
 expect(JSON.stringify(sessionStorage)).not.toContain('explicit-test-password')
 wrapper.unmount()
})
it('注册失败保留可修改表单，不显示伪造成功',async()=>{
 const wrapper=mount(AccountAccessPanel,{global:{stubs:{Teleport:true}}});await flushPromises()
 await wrapper.findAll('button').find(b=>b.text()==='注册')!.trigger('click')
 await wrapper.get('input[autocomplete=username]').setValue('ExistingOwner')
 await wrapper.get('input[autocomplete=nickname]').setValue('旅行者')
 await wrapper.get('input[type=password]').setValue('explicit-test-password-123')
 vi.mocked(signUp).mockRejectedValue(new Error('这个用户名暂不可用'))
 await wrapper.get('form').trigger('submit');await flushPromises()
 expect(wrapper.get('[role=alert]').text()).toContain('暂不可用')
 expect(wrapper.emitted('connected')).toBeUndefined()
 expect(wrapper.get('input[autocomplete=username]').element).toHaveProperty('value','ExistingOwner')
 wrapper.unmount()
})
