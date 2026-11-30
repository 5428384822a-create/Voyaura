<script setup lang="ts">
import { nextTick, onMounted, onBeforeUnmount, ref } from 'vue'
import UiButton from './UiButton.vue'
import { request } from '../api/http'
import { getOwnerUsername } from '../api/session'
const props = defineProps<{ jobId:string }>()
const emit = defineEmits<{ close:[]; completed:[] }>()
const dialog = ref<HTMLDialogElement | null>(null), evidence = ref<{ confirmation_token:string;notice:string;reason:string } | null>(null)
const error = ref(''), acknowledged = ref(false), working = ref(false)
const returnFocus = document.activeElement as HTMLElement | null
async function check() {
  error.value = ''; evidence.value = null; acknowledged.value = false; working.value = true
  try { evidence.value = await request(`/image-jobs/${encodeURIComponent(props.jobId)}/close-preview`, { method:'POST',body:JSON.stringify({username:getOwnerUsername()}) }) }
  catch (value) { error.value = value instanceof Error ? value.message : '本次核对未完成。' }
  finally { working.value = false }
}
async function closeTracking() {
  if (!evidence.value || !acknowledged.value) return
  working.value = true; error.value = ''
  try { await request(`/image-jobs/${encodeURIComponent(props.jobId)}/close-confirm`, {method:'POST',body:JSON.stringify({username:getOwnerUsername(),confirmation_token:evidence.value.confirmation_token,acknowledge:true})}); emit('completed') }
  catch (value) { error.value = value instanceof Error ? value.message : '结束跟踪尚未完成。'; evidence.value = null }
  finally { working.value = false }
}
onMounted(async () => { await nextTick(); dialog.value?.showModal(); void check() })
onBeforeUnmount(() => { dialog.value?.close(); returnFocus?.focus() })
</script>
<template><Teleport to="body"><dialog ref="dialog" class="task-close-dialog" aria-labelledby="task-close-title" @cancel.prevent="!working && emit('close')"><h2 id="task-close-title">核对并结束本次跟踪</h2><p v-if="working" role="status">正在核对原任务…</p><p v-if="error" role="alert">{{ error }}</p><template v-if="evidence"><p>{{ ({provider_reported_error:'生成服务已报告执行结束并失败。',prompt_not_submitted:'已核对：本次只进入文件上传阶段，没有提交生成。',original_local_process_replaced:'已核对原本机生成进程已被替换，当前服务没有这项在途任务。'} as Record<string,string>)[evidence.reason] }}</p><p>{{ evidence.notice }}</p><label><input v-model="acknowledged" type="checkbox" :disabled="working" />我理解结束跟踪后可删除相关媒体，不会重新生成。</label></template><footer><UiButton :disabled="working" @click="emit('close')">保留任务</UiButton><UiButton v-if="error" :disabled="working" @click="check">重新核对</UiButton><UiButton v-if="evidence" variant="primary" :disabled="working || !acknowledged" @click="closeTracking">确认结束跟踪</UiButton></footer></dialog></Teleport></template>
<style scoped>.task-close-dialog{width:min(520px,calc(100vw - 32px));max-height:calc(100svh - 40px);overflow:auto;padding:28px;color:var(--text-primary);border:1px solid var(--border-subtle);border-radius:var(--radius-surface);background:var(--surface);box-shadow:var(--shadow-float)}.task-close-dialog::backdrop{background:#263b3366}.task-close-dialog h2{font-size:24px;margin:0 0 20px}.task-close-dialog p,.task-close-dialog label{font-size:16px;line-height:1.75}.task-close-dialog label{display:flex;gap:10px;align-items:start}.task-close-dialog input{width:20px;height:20px;flex:0 0 auto;margin-top:5px}.task-close-dialog footer{display:flex;flex-wrap:wrap;gap:12px;justify-content:flex-end;margin-top:28px}</style>
