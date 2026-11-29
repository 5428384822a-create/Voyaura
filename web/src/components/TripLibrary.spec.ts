import { mount,flushPromises } from '@vue/test-utils'
import { beforeEach,expect,it,vi } from 'vitest'
import TripLibrary from './TripLibrary.vue'
import { getTrips } from '../api/trips'

vi.mock('../api/trips',()=>({getTrips:vi.fn(),getTrip:vi.fn(),getTripVersions:vi.fn()}))
beforeEach(()=>vi.resetAllMocks())
it('旧服务或无效返回显示错误，不能把格式错误伪装成空行程',async()=>{
 vi.mocked(getTrips).mockResolvedValueOnce({available:false} as never)
 const wrapper=mount(TripLibrary)
 await flushPromises()
 expect(wrapper.get('[role=alert]').text()).toContain('格式不正确')
 expect(wrapper.text()).not.toContain('还没有保存行程')
 vi.mocked(getTrips).mockResolvedValueOnce({items:[],total:0,limit:10,offset:0})
 await wrapper.get('[role=alert] button').trigger('click')
 await flushPromises()
 expect(wrapper.text()).toContain('还没有保存行程')
 wrapper.unmount()
})
