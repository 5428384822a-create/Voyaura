<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import UiButton from './UiButton.vue'
import type { AgentRun, DraftEdit } from '../api/agent'

const props = defineProps<{ run: AgentRun; busy: boolean }>()
const emit = defineEmits<{ apply: [draft: Partial<DraftEdit>]; dirty: [value: boolean] }>()
const categories = [ ['local_transport','市内交通'],['accommodation','住宿'],['meals','餐食'],['round_trip','往返交通'],['other','其他'] ] as const
const amounts = ref<Array<{ category: string; label: string; unit_amount_yuan: number | ''; quantity: number; per_person: boolean; basis: 'estimate'|'user_declared'; note: string }>>([])
const notApplicable = ref<string[]>([]), party = ref(1), budget = ref<number | ''>(''), start = ref(''), changed = ref(false)
const venue = ref<Array<{ candidate_id: string; name: string; valid_on: string; closed: boolean; intervals: Array<{ start:string; end:string }>; ticket_price_yuan: number | ''; reservation: string; source_url: string; note: string; touched: boolean; original_on: string }>>([])

const costs = computed(() => props.run.result.validation?.costs)
const inputError = ref('')
const editable = computed(() => ['awaiting_confirmation','needs_input'].includes(props.run.status))
const coverageLabels: Record<string,string> = { missing:'尚未填写',incomplete:'部分金额未知',declared:'已填写',not_applicable:'本次不涉及' }
const budgetLabels: Record<string,string> = { not_set:'未设置预算',over_budget:'已知费用已超预算',incomplete:'费用尚未补全',within_declared:'按已填费用计算未超预算' }
watch(() => [props.run.id,props.run.revision], () => {
  const request = props.run.request
  party.value = Number(request.party_size ?? 1); budget.value = typeof request.budget_yuan === 'number' ? request.budget_yuan : ''; start.value = String(request.start_date ?? '')
  amounts.value = ((request.expenses ?? []) as Array<Record<string,unknown>>).map(item => ({ category:String(item.category),label:String(item.label),unit_amount_yuan:item.unit_amount_yuan === null ? '' : Number(item.unit_amount_yuan),quantity:Number(item.quantity),per_person:Boolean(item.per_person),basis:item.basis === 'user_declared' ? 'user_declared' : 'estimate',note:String(item.note ?? '') }))
  notApplicable.value = [...(request.not_applicable_categories ?? []) as string[]]
  const rules = (request.venue_rules ?? []) as Array<Record<string,unknown>>
  venue.value = (props.run.result.days ?? []).flatMap(day => day.stops.map(stop => {
    const rule = rules.find(r => r.candidate_id === stop.candidate_id && r.valid_on === day.date)
    const intervals = ((rule?.intervals ?? []) as Array<{start:string;end:string}>).map(interval => ({ ...interval }))
    const candidate = props.run.result.candidates?.find(c => c.id === stop.candidate_id)
    return { touched:false, original_on:day.date, candidate_id:stop.candidate_id,name:stop.name,valid_on:day.date,closed:Boolean(rule?.closed),intervals,ticket_price_yuan:rule?.ticket_price_yuan == null ? (candidate?.cost_yuan ?? '') : Number(rule.ticket_price_yuan), reservation:String(rule?.reservation ?? 'unknown'), source_url:String(rule?.source_url ?? ''),note:String(rule?.note ?? '') }
  }))
  changed.value = false; emit('dirty',false)
}, { immediate:true })
function mark() { changed.value = true; emit('dirty',true) }
function addExpense() { amounts.value.push({category:'accommodation',label:'',unit_amount_yuan:'',quantity:1,per_person:false,basis:'estimate',note:''}); mark() }
function apply() {
  inputError.value = ''
  if (venue.value.some(row => row.touched && !row.closed && row.intervals.some(interval => !interval.start || !interval.end))) { inputError.value = '开放开始与结束请一起填写，或同时留空表示未知。'; return }
  const existing = (props.run.request.venue_rules ?? []) as Array<Record<string,unknown>>
  const updated = venue.value.filter(row => row.touched)
  const keys = new Set(updated.map(row => `${row.candidate_id}:${row.original_on}`))
  emit('apply', { party_size:Number(party.value),budget_yuan:budget.value === '' ? null : Number(budget.value),start_date:start.value,
    expenses:amounts.value.map(item => ({ ...item,unit_amount_yuan:item.unit_amount_yuan === '' ? null : Number(item.unit_amount_yuan),quantity:Number(item.quantity) })),
    not_applicable_categories:notApplicable.value,
    venue_rules:[...existing.filter(rule => !keys.has(`${rule.candidate_id}:${rule.valid_on}`)), ...updated.map(row => ({candidate_id:row.candidate_id,valid_on:row.valid_on,closed:row.closed,intervals:row.closed ? [] : row.intervals,ticket_price_yuan:row.ticket_price_yuan === '' ? null : Number(row.ticket_price_yuan),reservation:row.reservation,source_url:row.source_url || null,note:row.note,checked_at:new Date().toISOString()}))] as DraftEdit['venue_rules'],
  })
}
</script>

<template>
  <section class="plan-assurance" aria-label="费用与日期核对">
    <header><div><h3>把预算与日期，核对清楚。</h3><p>{{ costs ? budgetLabels[costs.budget_status] : '还有费用和开放信息需要核对。' }}</p></div><strong v-if="costs">已知 ¥{{ costs.known_total_yuan }}<small>{{ costs.party_size }} 人 · 人民币</small></strong></header>
    <div v-if="costs" class="assurance-coverage"><div v-for="item in costs.coverage" :key="item.category"><span>{{ item.label }}</span><b>{{ item.status === 'missing' ? '待补充' : `¥${item.known_yuan}` }}</b><small>{{ coverageLabels[item.status] }}</small></div></div>
    <p v-if="costs" class="assurance-note">{{ costs.disclosure }}<span v-if="costs.unknown_item_count"> 仍有 {{ costs.unknown_item_count }} 项或分类待补充。</span></p>
    <details class="assurance-sources"><summary>查看各地点的日期与预约核对</summary><ul><template v-for="day in run.result.days" :key="day.day"><li v-for="stop in day.stops" :key="stop.candidate_id"><strong>{{ stop.name }} · {{ day.date }}</strong><p>{{ ({closed:'该日期闭馆',stale:'资料已过期',declared:'有开放时段资料',unknown:'该日期开放未核实'} as Record<string,string>)[stop.assurance?.opening_status ?? 'unknown'] }} · {{ ({unknown:'预约待核实',required:'需预约，尚未完成',user_confirmed:'用户自行确认预约',unavailable:'已知无法预约',not_required:'用户填写无需预约'} as Record<string,string>)[stop.assurance?.reservation_status ?? 'unknown'] }}</p><small>{{ stop.assurance?.disclosure }}</small><a v-if="stop.assurance?.source_url" :href="stop.assurance.source_url" target="_blank" rel="noopener noreferrer">查看资料来源</a></li></template></ul></details>
    <details v-if="editable" ><summary>补充费用与日期信息</summary>
      <form @submit.prevent="apply" @input="mark" @change="mark">
        <fieldset :disabled="busy"><div class="assurance-fields"><label>同行人数<input v-model.number="party" aria-label="核算同行人数" type="number" min="1" max="20" required /></label><label>全程预算（元）<input v-model="budget" aria-label="核算全程预算" type="number" min="0" step="0.01" /></label><label>出发日期<input v-model="start" aria-label="核对出发日期" type="date" required /></label></div>
          <h4>本次费用</h4><p>门票在地点下填写；其他费用可按每人、份数或晚数计算。空金额表示未知。</p>
          <div v-for="(item,index) in amounts" :key="index" class="expense-row"><label>费用类别<select v-model="item.category" :aria-label="`费用类别${index+1}`"><option v-for="[value,label] in categories" :key="value" :value="value">{{ label }}</option></select></label><label>费用名称<input v-model="item.label" :aria-label="`费用名称${index+1}`" required maxlength="100" /></label><label>单价（元）<input v-model="item.unit_amount_yuan" :aria-label="`费用单价${index+1}`" type="number" min="0" step="0.01" /></label><label>数量<input v-model.number="item.quantity" :aria-label="`费用数量${index+1}`" type="number" min="1" max="1000" required /></label><label class="inline"><input v-model="item.per_person" type="checkbox" />再乘同行人数</label><label>金额依据<select v-model="item.basis"><option value="estimate">估计费用</option><option value="user_declared">我填写的金额</option></select></label><UiButton variant="tertiary" :aria-label="`移除费用${index+1}`" @click="amounts.splice(index,1);mark()">移除</UiButton></div>
          <UiButton :disabled="amounts.length >= 40" @click="addExpense">添加费用</UiButton>
          <div class="not-applicable"><span>本次明确不涉及：</span><label v-for="[value,label] in categories.filter(([v]) => v !== 'other')" :key="value"><input v-model="notApplicable" type="checkbox" :value="value" />{{ label }}</label></div>
          <h4>地点与日期</h4><p>填写你核对过的信息及原文链接。系统保留人工来源，不将其当作官方实时确认。预约状态不代表系统完成了订票。</p>
          <article v-for="(row,index) in venue" :key="row.candidate_id" class="venue-rule" @input="row.touched = true" @change="row.touched = true"><h5>{{ row.name }} <time>{{ row.valid_on }}</time></h5><div class="assurance-fields"><label>资料适用日期<input v-model="row.valid_on" :aria-label="`资料日期${index+1}`" type="date" required /></label><label>每人票价（元）<input v-model="row.ticket_price_yuan" :aria-label="`每人票价${index+1}`" type="number" min="0" step="0.01" /></label><label>预约状态<select v-model="row.reservation" :aria-label="`预约状态${index+1}`"><option value="unknown">尚未核实</option><option value="required">需要预约，尚未完成</option><option value="user_confirmed">我已自行确认预约</option><option value="unavailable">已知无法预约</option><option value="not_required">我核对后认为无需预约</option></select></label></div><label class="inline"><input v-model="row.closed" type="checkbox" :aria-label="`闭馆${index+1}`" />该日期闭馆</label><div v-if="!row.closed"><div v-for="(interval,part) in row.intervals" :key="part" class="assurance-fields"><label>开放开始<input v-model="interval.start" :aria-label="`开放开始${index+1}-${part+1}`" type="time" required /></label><label>开放结束<input v-model="interval.end" :aria-label="`开放结束${index+1}-${part+1}`" type="time" required /></label><UiButton variant="tertiary" :aria-label="`移除开放时段${index+1}-${part+1}`" @click="row.intervals.splice(part,1);row.touched=true;mark()">移除时段</UiButton></div><UiButton :disabled="row.intervals.length >= 8" @click="row.intervals.push({start:'',end:''});row.touched=true;mark()">添加开放时段</UiButton><p v-if="!row.intervals.length">开放时段未知，可在核对后补充；跨午夜时结束时间可早于开始时间。</p></div><label>来源链接<input v-model="row.source_url" :aria-label="`来源链接${index+1}`" type="url" placeholder="https://…" maxlength="1000" /></label><label>核对备注<input v-model="row.note" :aria-label="`核对备注${index+1}`" maxlength="500" /></label></article>
          <p v-if="inputError" role="alert">{{ inputError }}</p><p v-if="changed" role="status">尚未应用。应用后重新检查，旧的保存确认将失效。</p><UiButton variant="primary" type="submit" :disabled="busy || !changed">应用费用与日期核对</UiButton>
        </fieldset>
      </form>
    </details>
    <details v-if="costs?.items.length" class="assurance-line-items"><summary>查看费用明细与计算依据</summary><ul><li v-for="(item,index) in costs.items" :key="index"><span>{{ item.label }}</span><strong>{{ item.amount_yuan == null ? '金额未知' : `¥${item.amount_yuan}` }}</strong><small>{{ item.unit_amount_yuan == null ? '待补充单价' : `单价¥${item.unit_amount_yuan} × ${item.quantity}份${item.per_person ? ` × ${costs.party_size}人` : ''}` }} · {{ item.basis === 'estimate' ? '估计' : '人工填写' }}</small></li></ul></details>
  </section>
</template>

<style scoped>
.plan-assurance{padding:24px 0;border-top:1px solid var(--border-subtle);line-height:1.75}.plan-assurance header{display:flex;gap:20px;justify-content:space-between;align-items:start;flex-wrap:wrap}.plan-assurance h3{font-size:22px;margin:0 0 8px;color:var(--forest)}.plan-assurance header>strong{font-size:24px;color:var(--action)}.plan-assurance header small{display:block;font-size:14px;font-weight:400;color:var(--text-secondary)}.plan-assurance p{font-size:14px;margin:8px 0 16px}.assurance-coverage{display:grid;grid-template-columns:repeat(auto-fit,minmax(110px,1fr));gap:16px;margin:20px 0}.assurance-coverage>div{display:flex;flex-direction:column;border-left:3px solid var(--sand);padding-left:12px}.assurance-coverage span{font-size:14px}.assurance-coverage b{font-size:18px}.assurance-coverage small{font-size:13px;color:var(--text-secondary)}.plan-assurance summary{cursor:pointer;min-height:44px;padding:8px 0;color:var(--action);font-weight:600}.plan-assurance fieldset{border:0;padding:8px 0;margin:0;min-width:0}.assurance-fields{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,150px),1fr));gap:14px}.plan-assurance label{display:flex;flex-direction:column;gap:6px;font-size:14px;min-width:0;margin-bottom:14px}.plan-assurance input,.plan-assurance select{width:100%;min-width:0;min-height:44px;padding:9px 10px;border:1px solid var(--border-control);border-radius:var(--radius-control);background:var(--surface-input);font:inherit;color:var(--text-primary)}.plan-assurance .inline,.not-applicable label{flex-direction:row;align-items:center;gap:8px}.plan-assurance input[type=checkbox]{width:18px;min-height:18px;flex:0 0 auto}.expense-row{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,145px),1fr));gap:12px;border-bottom:1px solid var(--border-subtle);padding:16px 0;margin-bottom:16px}.not-applicable{display:flex;align-items:center;flex-wrap:wrap;gap:12px;margin:22px 0}.not-applicable label{margin:0}.venue-rule{padding:18px 0;border-bottom:1px solid var(--border-subtle);margin-bottom:16px}.venue-rule h5{font-size:17px;margin:0 0 16px}.venue-rule time{font-size:14px;font-weight:400;display:block}.assurance-line-items ul{padding:0;list-style:none}.assurance-line-items li{display:grid;grid-template-columns:minmax(0,1fr) auto;gap:4px 12px;padding:10px 0;border-bottom:1px solid var(--border-subtle)}.assurance-line-items small{grid-column:1/-1;font-size:13px;color:var(--text-secondary)}
</style>
