<script setup lang="ts">
import { onMounted, onBeforeUnmount, ref } from 'vue'
import { getTrip, getTrips, getTripVersions, type TripVersions } from '../api/trips'
import type { TripDetail, TripSummary } from '../types'
import UiButton from './UiButton.vue'

const emit=defineEmits<{ openRun:[id:string]; openMemories:[id:string] }>()
const trips=ref<TripSummary[]>([]), detail=ref<TripDetail|null>(null)
const versions=ref<TripVersions|null>(null)
const loading=ref(false), error=ref(''), versionError=ref('')
const offset=ref(0), total=ref(0)
let alive=true, generation=0
onBeforeUnmount(()=>{alive=false;generation++})
async function load(next=0) {
 const id=++generation; loading.value=true;error.value=''
 try {const result=await getTrips(undefined,{limit:10,offset:next});if(!Array.isArray(result.items)||!Number.isFinite(result.total))throw new Error('行程服务返回格式不正确，请检查服务版本后重试。');if(alive&&id===generation){trips.value=result.items;total.value=result.total;offset.value=next;detail.value=null}}
 catch(e){if(alive&&id===generation)error.value=e instanceof Error?e.message:'行程暂时无法读取。'}
 finally{if(alive&&id===generation)loading.value=false}
}
async function inspect(id:string){
 const version=++generation;loading.value=true;error.value='';versionError.value='';versions.value=null
 const results=await Promise.allSettled([getTrip(id),getTripVersions(id)])
 if(!alive||version!==generation)return
 if(results[0].status==='fulfilled'&&Array.isArray(results[0].value.days))detail.value=results[0].value
 else error.value=results[0].status==='rejected'&&results[0].reason instanceof Error?results[0].reason.message:'行程详情暂时无法读取或格式不正确。'
 if(results[1].status==='fulfilled'&&Array.isArray(results[1].value.items))versions.value=results[1].value
 else versionError.value='版本记录暂时无法读取。'
 loading.value=false
}
onMounted(()=>load())
</script>

<template>
 <section class="trip-library" aria-label="我的行程">
  <header><div><h2>我的行程</h2><p>把期待留在这里，出发前再回来看看。</p></div><UiButton variant="tertiary" :disabled="loading" aria-label="刷新我的行程" @click="load(offset)">刷新行程</UiButton></header>
  <p v-if="loading" role="status">正在读取行程…</p>
  <div v-else-if="error" role="alert"><p>{{error}}</p><UiButton variant="secondary" @click="load(offset)">重新读取行程</UiButton></div>
  <template v-else-if="detail">
   <UiButton variant="tertiary" @click="detail=null">返回行程列表</UiButton><h3>{{detail.title}}</h3>
   <p>{{detail.destination_city_name}} · {{detail.start_date??'日期待定'}} · {{detail.day_count}}天 · 行程第{{detail.revision??1}}版</p>
   <UiButton variant="secondary" @click="emit('openMemories',detail.id)">记录这次旅行</UiButton>
   <p v-if="detail.verification_status==='conditional'" class="trip-notice">已保存条件草案，仍需核实开放、完整费用及交通条件。</p>
   <UiButton v-if="detail.source_run_id" variant="primary" @click="emit('openRun',detail.source_run_id)">打开行程与地图</UiButton>
   <p v-else>这份行程尚未关联规划任务，已保留原有内容。</p>
   <article v-for="day in detail.days" :key="day.id"><h4>第{{day.day_number}}天 · {{day.travel_date??'日期待定'}}</h4><ol v-if="day.stops.length"><li v-for="stop in day.stops" :key="stop.id">{{stop.start_time?.slice(0,5)}} {{stop.name}} · {{stop.suggested_duration_minutes??'待定'}}分钟</li></ol><p v-else>这一天还没有安排地点。</p></article>
   <details v-if="versions?.items.length"><summary>已保存版本</summary><ul><li v-for="version in versions.items" :key="version.run_id">行程第{{version.revision}}版 · {{version.title}} <UiButton variant="tertiary" @click="emit('openRun',version.run_id)">查看此版本</UiButton></li></ul></details><p v-if="versionError" role="alert">{{versionError}}</p>
  </template>
  <template v-else>
   <p v-if="!trips.length">还没有保存行程。规划完成并确认后，就能在这里找到。</p>
   <ul v-else class="trip-items"><li v-for="trip in trips" :key="trip.id"><button type="button" :data-trip-id="trip.id" :aria-label="`查看行程：${trip.title}`" @click="inspect(trip.id)"><strong>{{trip.title}}</strong><span>{{trip.destination_city_name}} · {{trip.start_date??'日期待定'}} · {{trip.day_count}}天</span><span>{{trip.source_run_id?'已保存':'草稿'}} · 行程第{{trip.revision??1}}版{{trip.verification_status==='conditional'?' · 含待核实信息':''}}</span><span>查看行程 →</span></button></li></ul>
   <nav v-if="total>10" aria-label="行程分页"><UiButton variant="secondary" :disabled="offset===0" @click="load(offset-10)">上一页</UiButton><span>{{offset+1}}—{{Math.min(offset+10,total)}} / {{total}}</span><UiButton variant="secondary" :disabled="offset+10>=total" @click="load(offset+10)">下一页</UiButton></nav>
  </template>
 </section>
</template>

<style scoped>
.trip-library{padding:22px;background:var(--surface,#fffdf8);border-radius:10px;margin:20px 0;min-width:0}.trip-library header{display:flex;gap:16px;justify-content:space-between;align-items:start;flex-wrap:wrap}.trip-library h2{font-size:24px;margin:0}.trip-library h3{font-size:22px}.trip-library p{font-size:15px;line-height:1.7}.trip-items{list-style:none;padding:0;display:grid;gap:12px}.trip-items button{font:inherit;text-align:left;color:inherit;background:var(--canvas,#faf8f4);border:1px solid #bdc9b7;border-radius:7px;padding:17px;display:grid;gap:8px;width:100%;cursor:pointer}.trip-items strong{font-size:18px}.trip-items span{font-size:14px}.trip-items button:focus-visible{outline:3px solid #b84d31;outline-offset:3px}.trip-library nav{display:flex;align-items:center;gap:12px;flex-wrap:wrap}.trip-notice{padding:12px;background:#fff2d9;border-left:3px solid #946715}.trip-library article{border-top:1px solid #dfe3d7;margin-top:18px}.trip-library li{line-height:1.8;overflow-wrap:anywhere}.trip-library summary{cursor:pointer;min-height:44px;padding:10px 0}
</style>
