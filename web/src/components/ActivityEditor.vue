<script setup lang="ts">
import { computed, ref } from 'vue'
import type { ActivityPlacement, AgentRun } from '../api/agent'
import UiButton from './UiButton.vue'

const props = defineProps<{ run: AgentRun; busy: boolean }>()
const emit = defineEmits<{ save: [activities: ActivityPlacement[]]; close: [] }>()
const rows = ref<ActivityPlacement[]>(props.run.result.days?.flatMap(day => day.stops.map(stop => ({
  candidate_id: stop.candidate_id, day: day.day, stay_minutes: stop.stay_minutes,
}))) ?? [])
const candidates = computed(() => props.run.result.candidates ?? [])
const ordered = computed(() => [...rows.value].sort((a,b) => a.day-b.day))
const available = computed(() => candidates.value.filter(c => !rows.value.some(r => r.candidate_id === c.id)))
const addId = ref('')
const pendingRemoval = ref('')
const count = computed(() => props.run.result.days?.length ?? 1)
const name = (id: string) => candidates.value.find(c => c.id===id)?.name ?? id
const required = (id: string) => !!candidates.value.find(c => c.id===id)?.must_visit
function move(row: ActivityPlacement, delta: number) {
  const peers = rows.value.filter(r=>r.day===row.day)
  const peer = peers[peers.indexOf(row)+delta]
  if(!peer) return
  const a=rows.value.indexOf(row), b=rows.value.indexOf(peer)
  ;[rows.value[a],rows.value[b]]=[rows.value[b]!,rows.value[a]!]
}
function add() {
  const place=candidates.value.find(c=>c.id===addId.value)
  if(place) rows.value.push({candidate_id:place.id,day:1,stay_minutes:place.stay_minutes ?? 60})
  addId.value=''
}
</script>

<template>
  <section class="activity-editor" aria-label="编辑每日安排">
    <h3>按你的节奏，调整安排</h3>
    <p>调整日期、先后和停留时间后，会重新检查。新增路段先保留交通未知，查询需要另行授权。</p>
    <form @submit.prevent="emit('save', ordered.map(row=>({...row})))">
      <fieldset v-for="row in ordered" :key="row.candidate_id" :disabled="busy">
        <legend>{{ name(row.candidate_id) }}<span v-if="required(row.candidate_id)"> · 必去</span></legend>
        <div class="activity-fields">
          <label>日期<select v-model.number="row.day" :aria-label="`${name(row.candidate_id)}的日期`"><option v-for="day in count" :key="day" :value="day">第 {{ day }} 天</option></select></label>
          <label>停留分钟<input v-model.number="row.stay_minutes" :aria-label="`${name(row.candidate_id)}的停留分钟`" type="number" min="15" max="480" required></label>
          <UiButton variant="secondary" :disabled="rows.filter(r=>r.day===row.day).indexOf(row)===0" :aria-label="`上移${name(row.candidate_id)}`" @click="move(row,-1)">上移</UiButton>
          <UiButton variant="secondary" :disabled="rows.filter(r=>r.day===row.day).at(-1)===row" :aria-label="`下移${name(row.candidate_id)}`" @click="move(row,1)">下移</UiButton>
          <UiButton variant="tertiary" :disabled="required(row.candidate_id)||rows.length===1" :aria-label="`移除安排中的${name(row.candidate_id)}`" @click="pendingRemoval=row.candidate_id">移除</UiButton>
        </div>
        <div v-if="pendingRemoval===row.candidate_id" class="activity-removal" role="group" aria-label="确认移除安排"><span>从草案移除此地点？</span><UiButton variant="secondary" @click="rows=rows.filter(r=>r!==row);pendingRemoval=''">确认移除</UiButton><UiButton variant="tertiary" @click="pendingRemoval=''">保留</UiButton></div>
      </fieldset>
      <div v-if="available.length" class="activity-fields"><label>补入候选地点<select v-model="addId" aria-label="补入候选地点"><option value="">选择尚未安排的地点</option><option v-for="place in available" :key="place.id" :value="place.id">{{ place.name }}</option></select></label><UiButton variant="secondary" :disabled="!addId||busy" @click="add">加入安排</UiButton></div>
      <div class="activity-actions"><UiButton type="submit" variant="primary" :loading="busy">应用安排并检查</UiButton><UiButton variant="secondary" :disabled="busy" @click="emit('close')">取消编辑</UiButton></div>
    </form>
  </section>
</template>

<style scoped>
.activity-editor{margin:20px 0;padding:20px;background:var(--surface,#fffdf8);border-left:3px solid var(--brand,#bd5537);border-radius:8px}.activity-editor h3{font-size:20px;margin:0 0 10px}.activity-editor p{font-size:15px;line-height:1.7}.activity-editor fieldset{margin:16px 0;padding:14px;border:1px solid var(--border,#d8ded0);border-radius:6px;min-width:0}.activity-editor legend{padding:0 5px;font-weight:600}.activity-fields,.activity-actions,.activity-removal{display:flex;gap:10px;flex-wrap:wrap;align-items:end}.activity-fields label{display:grid;gap:6px;flex:1;min-width:130px;font-size:14px}.activity-fields input,.activity-fields select{width:100%;font:inherit;font-size:16px;min-height:44px;padding:8px;background:#fffefb;color:inherit;border:1px solid #8d9c8b;border-radius:6px}.activity-actions{margin-top:18px}.activity-removal{margin-top:12px;align-items:center}button:focus-visible,input:focus-visible,select:focus-visible{outline:3px solid #ba5939;outline-offset:3px}
</style>
