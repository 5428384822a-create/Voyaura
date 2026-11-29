<script setup lang="ts">
import { onBeforeUnmount, ref, watch } from "vue";
import { getCityMemories } from "../api/memories";
import type { CityMemoryItem } from "../types";
import UiButton from "./UiButton.vue";
const props = defineProps<{
  cityAdcode: string;
  startDate: string;
  days: number;
  modelValue: string[];
  disabled?: boolean;
}>();
const emit = defineEmits<{ "update:modelValue": [ids: string[]] }>();
const items = ref<CityMemoryItem[]>([]),
  loaded = ref(false),
  busy = ref(false),
  error = ref("");
let generation = 0,
  alive = true;
watch(
  () => [props.cityAdcode, props.startDate, props.days],
  () => {
    generation++;
    loaded.value = false;
    busy.value = false;
    items.value = [];
    error.value = "";
    emit("update:modelValue", []);
  },
);
onBeforeUnmount(() => {
  alive = false;
  generation++;
});
async function load() {
  emit("update:modelValue", []);
  const version = ++generation;
  busy.value = true;
  error.value = "";
  try {
    const data = await getCityMemories(props.cityAdcode);
    if (!alive || version !== generation) return;
    const end =
      new Date(`${props.startDate}T00:00:00+08:00`).getTime() +
      Number(props.days) * 86400000;
    items.value = data.memories.filter((item) => {
      const date =
        item.occurred_on ??
        new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Shanghai" }).format(
          new Date(item.occurred_at),
        );
      return (
        date >= props.startDate &&
        new Date(`${date}T00:00:00+08:00`).getTime() < end
      );
    });
    loaded.value = true;
  } catch (e) {
    if (alive && version === generation)
      error.value = e instanceof Error ? e.message : "记录暂时无法读取。";
  } finally {
    if (alive && version === generation) busy.value = false;
  }
}
function toggle(id: string, checked: boolean) {
  emit(
    "update:modelValue",
    checked
      ? [...props.modelValue.filter((value) => value !== id), id]
      : props.modelValue.filter((value) => value !== id),
  );
}
</script>
<template>
  <section class="story-source-picker" aria-label="选择故事来源">
    <div>
      <strong>选择放进故事的记录</strong
      ><UiButton
        variant="secondary"
        :loading="busy"
        :disabled="disabled"
        @click="load"
        >读取可选记录</UiButton
      >
    </div>
    <p v-if="error" role="alert">{{ error }}</p>
    <p v-if="loaded && !items.length">
      这个日期范围没有记录。可以调整日期，或先去记录旅行。
    </p>
    <label v-for="item in items" :key="item.id"
      ><input
        type="checkbox"
        :checked="modelValue.includes(item.id)"
        :disabled="
          disabled || (modelValue.length >= 40 && !modelValue.includes(item.id))
        "
        :aria-label="`故事来源：${item.title}`"
        @change="toggle(item.id, ($event.target as HTMLInputElement).checked)"
      /><span
        >{{ item.title
        }}<small>{{
          item.occurred_on ?? item.occurred_at.slice(0, 10)
        }}</small></span
      ></label
    >
    <p>已选 {{ modelValue.length }} / 40 条 · 仅整理勾选材料</p>
  </section>
</template>
<style scoped>
.story-source-picker {
  padding: 20px;
  background: var(--surface-soft);
  border-radius: var(--radius-surface);
  margin: 20px 0;
}
.story-source-picker > div {
  display: flex;
  gap: 16px;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
}
.story-source-picker label {
  display: flex;
  align-items: start;
  gap: 12px;
  padding: 12px 0;
  border-bottom: 1px solid var(--border-subtle);
}
.story-source-picker input {
  width: 18px;
  height: 18px;
  accent-color: var(--action);
  margin-top: 4px;
}
.story-source-picker label span {
  display: grid;
  gap: 3px;
}
.story-source-picker small,
.story-source-picker p {
  font-size: 14px;
  color: var(--text-secondary);
}
</style>
