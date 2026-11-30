import { mount } from '@vue/test-utils'
import { expect, it } from 'vitest'
import PlanAssurancePanel from './PlanAssurancePanel.vue'
import type { AgentRun, DraftEdit } from '../api/agent'

function run() {
 return {id:'r4-test',revision:1,status:'awaiting_confirmation',request:{start_date:'2026-12-01',party_size:2,budget_yuan:500,expenses:[],venue_rules:[{candidate_id:'p1',valid_on:'2026-12-01',closed:false,intervals:[{start:'09:00',end:'12:00'},{start:'14:00',end:'18:00'}],ticket_price_yuan:20,reservation:'required',source_url:'https://example.org/test',checked_at:'2026-11-30T01:00:00Z',note:'[TEST]'}]},result:{candidates:[],days:[{day:1,date:'2026-12-01',stops:[{candidate_id:'p1',name:'[TEST]馆'}]}],validation:{costs:{known_total_yuan:40,party_size:2,budget_status:'incomplete',coverage:[],unknown_item_count:4,disclosure:'未知项未按免费计算。',items:[]}}}} as unknown as AgentRun
}
function emitted(wrapper: ReturnType<typeof mount>) { return wrapper.emitted('apply')![0]![0] as Partial<DraftEdit> }
it('费用修改会标记未应用，但不刷新无关地点的证据时间',async()=>{
 const data=run(), wrapper=mount(PlanAssurancePanel,{props:{run:data,busy:false}})
 await wrapper.get('input[aria-label="核算全程预算"]').setValue('900')
 expect(wrapper.emitted('dirty')!.at(-1)).toEqual([true])
 await wrapper.get('form').trigger('submit')
 expect(emitted(wrapper).venue_rules).toEqual(data.request.venue_rules)
 expect(emitted(wrapper).budget_yuan).toBe(900)
 wrapper.unmount()
})
it('修改票价保留午休前后的多段开放时间',async()=>{
 const wrapper=mount(PlanAssurancePanel,{props:{run:run(),busy:false}})
 await wrapper.get('input[aria-label="每人票价1"]').setValue('0')
 await wrapper.get('form').trigger('submit')
 expect(emitted(wrapper).venue_rules![0]!.intervals).toEqual([{start:'09:00',end:'12:00'},{start:'14:00',end:'18:00'}])
 expect(emitted(wrapper).venue_rules![0]!.ticket_price_yuan).toBe(0)
 wrapper.unmount()
})
it('不完整开放区间不能应用；清空预算表示不设置',async()=>{
 const wrapper=mount(PlanAssurancePanel,{props:{run:run(),busy:false}})
 await wrapper.get('input[aria-label="开放结束1-1"]').setValue('')
 await wrapper.get('form').trigger('submit')
 expect(wrapper.emitted('apply')).toBeUndefined()
 expect(wrapper.get('[role=alert]').text()).toContain('一起填写')
 await wrapper.get('input[aria-label="开放结束1-1"]').setValue('12:00')
 await wrapper.get('input[aria-label="核算全程预算"]').setValue('')
 await wrapper.get('form').trigger('submit')
 expect(emitted(wrapper).budget_yuan).toBeNull()
 wrapper.unmount()
})
it('保存后的行程只读，保留未知费用说明',()=>{
 const data=run();data.status='confirmed'
 const wrapper=mount(PlanAssurancePanel,{props:{run:data,busy:false}})
 expect(wrapper.find('form').exists()).toBe(false)
 expect(wrapper.text()).toContain('未知项未按免费计算')
 wrapper.unmount()
})
