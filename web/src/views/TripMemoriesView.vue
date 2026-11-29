<script setup lang="ts">
import {
  computed,
  nextTick,
  onBeforeUnmount,
  onMounted,
  ref,
  watch,
} from "vue";
import { ArrowLeft, BookOpen, MapPin, Plus, RefreshCw } from "lucide-vue-next";
import RecordMediaPanel from "../components/RecordMediaPanel.vue";
import UiButton from "../components/UiButton.vue";
import { getTrip } from "../api/trips";
import {
  confirmAgentRun,
  editAgentDraft,
  forkAgentPlan,
  getAgentRun,
  previewAgentConfirmation,
  type AgentRun,
  type Confirmation,
} from "../api/agent";
import {
  confirmTripRecord,
  createTripStory,
  getStoryVersions,
  getTripRecord,
  getTripRecords,
  getTripStories,
  previewTripRecord,
  type RecordDraft,
  type RecordPreview,
  type StorySummary,
  type StoryVersions,
  type TripRecord,
} from "../api/trip-memories";
import type { TripDetail } from "../types";
import { ApiClientError } from "../api/client";

const mediaRecord = ref<string | null>(null);
const props = defineProps<{
  tripId: string;
  initialRunId?: string;
  initialRecordId?: string;
  confirmLeave?: () => Promise<boolean>;
}>();
const emit = defineEmits<{
  back: [];
  dirtyChange: [dirty: boolean];
  changed: [];
  storyOpened: [id: string];
}>();
const trip = ref<TripDetail | null>(null),
  booting = ref(true),
  working = ref(false),
  error = ref(""),
  notice = ref("");
const records = ref<TripRecord[]>([]),
  total = ref(0),
  offset = ref(0),
  recordError = ref("");
const stories = ref<StorySummary[]>([]),
  storyTotal = ref(0),
  storyOffset = ref(0),
  storyError = ref("");
const unlinked = ref<TripRecord[]>([]),
  unlinkedTotal = ref(0),
  unlinkedOffset = ref(0),
  showUnlinked = ref(false);
const selected = ref<TripRecord[]>([]),
  consent = ref(false),
  focused = ref<TripRecord | null>(null);
const run = ref<AgentRun | null>(null),
  storyTitle = ref(""),
  storyBody = ref(""),
  proof = ref<Confirmation | null>(null);
const storyAck = ref(false),
  versions = ref<StoryVersions | null>(null),
  showEvents = ref(false);
const preview = ref<RecordPreview | null>(null),
  pendingDraft = ref<RecordDraft | null>(null),
  cityAck = ref(false);
const composer = ref<{
  record: TripRecord | null;
  title: string;
  body: string;
  date: string;
  precision: "date" | "minute";
  time: string;
  stop: string;
} | null>(null);
const previewHeading = ref<HTMLElement | null>(null),
  composerHeading = ref<HTMLElement | null>(null);
let alive = true,
  listGeneration = 0,
  storyGeneration = 0,
  requestKey = "",
  requestId = "",
  storyRequestId = "",
  revisionRequestId = "";
const message = (value: unknown) =>
  value instanceof Error ? value.message : "暂时没有完成，请稍后重试。";
const stops = computed(
  () =>
    trip.value?.days.flatMap((day) =>
      day.stops.map((stop) => ({ ...stop, day: day.day_number })),
    ) ?? [],
);
const today = computed(() =>
  new Intl.DateTimeFormat("en-CA", {
    timeZone: trip.value?.timezone ?? "Asia/Shanghai",
  }).format(new Date()),
);
const storyDirty = computed(
  () =>
    !!run.value &&
    (storyTitle.value !== run.value.title ||
      storyBody.value !== (run.value.result.story_body ?? "")),
);
const dirty = computed(
  () => !!composer.value || !!preview.value || storyDirty.value,
);
watch(dirty, (value) => emit("dirtyChange", value), { immediate: true });
onBeforeUnmount(() => {
  alive = false;
  listGeneration++;
  storyGeneration++;
  emit("dirtyChange", false);
});
const pendingKey = computed(() => `voyaura.r2.pending.${props.tripId}`);
const hasUnresolvedSave = ref(false);

async function loadRecords(next = offset.value) {
  const version = ++listGeneration;
  recordError.value = "";
  try {
    const data = await getTripRecords(props.tripId, next);
    if (!alive || version !== listGeneration) return;
    records.value = data.items;
    total.value = data.total;
    offset.value = next;
  } catch (e) {
    if (alive && version === listGeneration) recordError.value = message(e);
  }
}
async function loadStories(next = storyOffset.value) {
  const version = ++storyGeneration;
  storyError.value = "";
  try {
    const data = await getTripStories(props.tripId, next);
    if (!alive || version !== storyGeneration) return;
    stories.value = data.items;
    storyTotal.value = data.total;
    storyOffset.value = next;
  } catch (e) {
    if (alive && version === storyGeneration) storyError.value = message(e);
  }
}
async function perform(action: () => Promise<void>) {
  if (working.value) return;
  working.value = true;
  error.value = "";
  notice.value = "";
  try {
    await action();
  } catch (e) {
    if (alive) error.value = message(e);
  } finally {
    if (alive) working.value = false;
  }
}
async function load() {
  booting.value = true;
  error.value = "";
  try {
    const detail = await getTrip(props.tripId);
    if (!Number.isInteger(detail.revision) || !detail.revision)
      throw new Error("旅行服务版本不匹配，请先更新后端。");
    if (!alive) return;
    trip.value = detail;
    await Promise.all([loadRecords(0), loadStories(0)]);
    if (props.initialRunId) await openStory(props.initialRunId, false);
    if (props.initialRecordId)
      focused.value = await getTripRecord(props.tripId, props.initialRecordId);
    const unresolved = sessionStorage.getItem(pendingKey.value);
    if (unresolved) {
      const value = JSON.parse(unresolved) as {
        draft: RecordDraft;
        preview: RecordPreview;
      };
      pendingDraft.value = value.draft;
      preview.value = value.preview;
      hasUnresolvedSave.value = true;
    }
  } catch (e) {
    if (alive) error.value = message(e);
  } finally {
    if (alive) booting.value = false;
  }
}
onMounted(load);

async function refreshTrip() {
  if (hasUnresolvedSave.value || !(await mayDiscard())) return;
  composer.value = null;
  preview.value = null;
  pendingDraft.value = null;
  selected.value = [];
  consent.value = false;
  run.value = null;
  await perform(load);
}

async function mayDiscard() {
  return !dirty.value || !props.confirmLeave || (await props.confirmLeave());
}
async function beginRecord(record: TripRecord | null = null) {
  if (!(await mayDiscard())) return;
  if (hasUnresolvedSave.value) {
    error.value = "请先重试上次未确认结果的保存，再开始新的记录。";
    return;
  }
  preview.value = null;
  pendingDraft.value = null;
  error.value = "";
  notice.value = "";
  composer.value = {
    record,
    title: record?.title ?? "",
    body: record?.body ?? "",
    date: record?.occurred_on ?? today.value,
    precision: record?.time_precision === "date" || !record ? "date" : "minute",
    time: record?.local_time ?? "12:00",
    stop: "",
  };
  await nextTick();
  composerHeading.value?.focus();
}
async function cancelRecord() {
  if (hasUnresolvedSave.value) {
    error.value = "上次保存可能已经完成。请重试核对结果，避免新建重复记录。";
    return;
  }
  if (!(await mayDiscard())) return;
  composer.value = null;
  preview.value = null;
  pendingDraft.value = null;
}
async function showPreview(draft: RecordDraft) {
  const key = JSON.stringify({ ...draft, client_request_id: undefined });
  if (key !== requestKey) {
    requestKey = key;
    requestId = crypto.randomUUID();
  }
  draft.client_request_id = requestId;
  const value = await previewTripRecord(props.tripId, draft);
  if (!alive) return;
  pendingDraft.value = structuredClone(draft);
  preview.value = value;
  cityAck.value = false;
  await nextTick();
  previewHeading.value?.focus();
}
async function previewContent() {
  if (!composer.value || !trip.value) return;
  const form = composer.value;
  const draft: RecordDraft = {
    client_request_id: "",
    operation: form.record ? "update" : "create",
    expected_trip_revision: trip.value.revision!,
    title: form.title,
    body: form.body,
    occurred_on: form.date,
    time_precision: form.precision,
    local_time: form.precision === "minute" ? form.time : null,
    mark_city_visited: true,
  };
  if (form.record) {
    draft.record_id = form.record.id;
    draft.expected_revision = form.record.revision;
  }
  if (form.stop) draft.stop_id = form.stop;
  await perform(() => showPreview(draft));
}
async function previewAction(record: TripRecord, operation: "link" | "delete") {
  if (!trip.value || !(await mayDiscard())) return;
  composer.value = null;
  await perform(() =>
    showPreview({
      client_request_id: "",
      operation,
      record_id: record.id,
      expected_revision: record.revision,
      expected_trip_revision: trip.value!.revision!,
    }),
  );
}
async function saveRecord() {
  if (
    !pendingDraft.value ||
    !preview.value ||
    (preview.value.city_will_be_added &&
      !cityAck.value &&
      !hasUnresolvedSave.value)
  )
    return;
  await perform(async () => {
    const draft = pendingDraft.value!,
      confirmation = preview.value!;
    sessionStorage.setItem(
      pendingKey.value,
      JSON.stringify({ draft, preview: confirmation }),
    );
    hasUnresolvedSave.value = true;
    let result;
    try {
      result = await confirmTripRecord(
        props.tripId,
        draft,
        confirmation.confirmation_token,
      );
    } catch (e) {
      if (
        e instanceof ApiClientError &&
        e.code !== "API_NETWORK_ERROR" &&
        !e.retryable
      ) {
        sessionStorage.removeItem(pendingKey.value);
        hasUnresolvedSave.value = false;
      }
      throw e;
    }
    sessionStorage.removeItem(pendingKey.value);
    hasUnresolvedSave.value = false;
    if (!alive) return;
    composer.value = null;
    preview.value = null;
    pendingDraft.value = null;
    requestKey = "";
    selected.value = [];
    consent.value = false;
    focused.value = result.record;
    notice.value =
      result.status === "existing"
        ? "已核对上次保存结果，没有重复创建。"
        : result.status === "deleted"
          ? "记录已删除。已保存故事副本保留。"
          : "已保存到这次旅行。";
    await loadRecords(0);
    if (showUnlinked.value) await loadUnlinked(unlinkedOffset.value);
    emit("changed");
  });
}
async function repreview() {
  if (!pendingDraft.value) return;
  await perform(async () => {
    const value = await previewTripRecord(props.tripId, pendingDraft.value!);
    preview.value = value;
    cityAck.value = false;
    if (hasUnresolvedSave.value)
      sessionStorage.setItem(
        pendingKey.value,
        JSON.stringify({ draft: pendingDraft.value, preview: value }),
      );
  });
}
async function loadUnlinked(next = 0) {
  const data = await getTripRecords(props.tripId, next, true);
  if (!alive) return;
  unlinked.value = data.items;
  unlinkedTotal.value = data.total;
  unlinkedOffset.value = next;
  showUnlinked.value = true;
}
function unlinkedToggled(event: Event) {
  if ((event.target as HTMLDetailsElement).open && !showUnlinked.value)
    void perform(() => loadUnlinked());
}
function toggleSource(record: TripRecord, checked: boolean) {
  consent.value = false;
  storyRequestId = "";
  selected.value = checked
    ? [...selected.value.filter((item) => item.id !== record.id), record]
    : selected.value.filter((item) => item.id !== record.id);
}
async function useStory(value: AgentRun, updateUrl = true) {
  if (value.kind !== "story" || value.request.trip_id !== props.tripId)
    throw new Error("这份故事不属于当前旅行。");
  run.value = value;
  storyTitle.value = value.title;
  storyBody.value = value.result.story_body ?? "";
  proof.value = null;
  storyAck.value = false;
  await nextTick();
  document.getElementById("r2-story-editor")?.focus();
  if (updateUrl) emit("storyOpened", value.id);
}
async function makeStory() {
  if (!consent.value || !selected.value.length || !(await mayDiscard())) return;
  composer.value = null;
  preview.value = null;
  await perform(async () => {
    if (!storyRequestId) storyRequestId = crypto.randomUUID();
    await useStory(
      await createTripStory(props.tripId, selected.value, storyRequestId),
    );
  });
}
async function openStory(id: string, updateUrl = true) {
  if (!(await mayDiscard())) return;
  composer.value = null;
  preview.value = null;
  const value = await getAgentRun(id);
  if (!alive) return;
  await useStory(value, updateUrl);
  if (value.saved_story_id)
    versions.value = await getStoryVersions(props.tripId, value.saved_story_id);
  else versions.value = null;
}
async function saveStoryEdits() {
  await perform(async () => {
    await useStory(
      await editAgentDraft(run.value!.id, {
        expected_revision: run.value!.revision,
        title: storyTitle.value,
        story_body: storyBody.value,
      }),
      false,
    );
    notice.value = "已更新草案，之前的保存确认已失效。";
  });
}
async function getStoryProof() {
  await perform(async () => {
    proof.value = await previewAgentConfirmation(run.value!);
    storyAck.value = false;
  });
}
async function confirmStory() {
  if (!proof.value || !storyAck.value) return;
  await perform(async () => {
    await useStory(
      await confirmAgentRun(run.value!, proof.value!, true),
      false,
    );
    await loadStories(0);
    if (run.value?.saved_story_id)
      versions.value = await getStoryVersions(
        props.tripId,
        run.value.saved_story_id,
      );
    notice.value = "故事已保存，仅自己可见。";
  });
}
async function reviseStory() {
  await perform(async () => {
    if (!revisionRequestId) revisionRequestId = crypto.randomUUID();
    await useStory(await forkAgentPlan(run.value!, revisionRequestId));
    revisionRequestId = "";
    versions.value = null;
  });
}
async function openSource(id: string) {
  await perform(async () => {
    focused.value = await getTripRecord(props.tripId, id);
    await nextTick();
    document.getElementById("r2-source-record")?.focus();
  });
}
</script>

<template>
  <main class="trip-memories" aria-label="这次旅行的记忆">
    <UiButton variant="tertiary" @click="emit('back')"
      ><ArrowLeft :size="18" />我的行程</UiButton
    >
    <p v-if="booting" role="status">正在翻开这次旅行…</p>
    <div v-if="error" class="r2-alert" role="alert">
      <p>{{ error }}</p>
      <UiButton v-if="!trip" @click="load">重新读取旅行</UiButton>
      <UiButton
        v-else
        :disabled="working || hasUnresolvedSave"
        @click="refreshTrip"
        >刷新旅行与记录</UiButton
      >
    </div>
    <p v-if="notice" class="r2-notice" role="status">{{ notice }}</p>
    <template v-if="trip">
      <header class="r2-hero">
        <div>
          <p>
            {{ trip.destination_city_name }} ·
            {{ trip.start_date ?? "日期待定" }} · {{ trip.day_count }}天的计划
          </p>
          <h1>{{ trip.title }}</h1>
          <p>计划之外，留下属于你的那一刻。</p>
        </div>
        <UiButton
          variant="primary"
          :disabled="working || hasUnresolvedSave"
          @click="beginRecord()"
          ><Plus :size="18" />记一笔实际经历</UiButton
        >
      </header>
      <div class="r2-workspace">
        <section class="r2-record-column" aria-label="旅行记录">
          <header class="r2-section-heading">
            <h2>
              这次的记忆 <span v-if="!recordError">{{ total }}</span>
            </h2>
            <UiButton
              variant="tertiary"
              :disabled="working"
              @click="
                perform(async () => {
                  await loadRecords();
                  selected = [];
                  consent = false;
                })
              "
              ><RefreshCw :size="16" />刷新记录</UiButton
            >
          </header>
          <p v-if="recordError" role="alert">
            {{ recordError }}
            <UiButton @click="loadRecords()">重新读取记录</UiButton>
          </p>
          <p v-else-if="!records.length" class="r2-empty">
            还没有实际记录。去过以后，写下日期、地点和感受；保存计划不会自动留下足迹。
          </p>
          <ol v-else class="r2-record-list">
            <li
              v-for="record in records"
              :key="record.id"
              :data-record-id="record.id"
            >
              <label class="r2-source-select"
                ><input
                  type="checkbox"
                  :checked="selected.some((item) => item.id === record.id)"
                  :disabled="
                    working ||
                    (selected.length >= 40 &&
                      !selected.some((item) => item.id === record.id))
                  "
                  :aria-label="`选择素材：${record.title}`"
                  @change="
                    toggleSource(
                      record,
                      ($event.target as HTMLInputElement).checked,
                    )
                  "
                /><span>用于故事</span></label
              >
              <time :datetime="record.occurred_on"
                >{{ record.occurred_on
                }}{{
                  record.local_time ? ` · ${record.local_time}` : " · 仅记日期"
                }}</time
              >
              <h3>{{ record.title }}</h3>
              <p v-if="record.place" class="r2-place">
                <MapPin :size="15" />{{ record.place.name }}
              </p>
              <p v-if="record.body" class="r2-record-body">{{ record.body }}</p>
              <footer>
                <span
                  >亲自记录 · 仅自己可见{{
                    record.media_count ? ` · ${record.media_count}份媒体` : ""
                  }}</span
                >
                <div>
                  <UiButton
                    variant="tertiary"
                    :disabled="working"
                    :aria-label="`查看照片与 Vlog：${record.title}`"
                    @click="mediaRecord = record.id"
                    >照片与 Vlog</UiButton
                  ><UiButton
                    variant="tertiary"
                    :disabled="working"
                    :aria-label="`编辑记录：${record.title}`"
                    @click="beginRecord(record)"
                    >编辑</UiButton
                  ><UiButton
                    variant="tertiary"
                    :disabled="working"
                    :aria-label="`删除记录：${record.title}`"
                    @click="previewAction(record, 'delete')"
                    >删除</UiButton
                  >
                </div>
              </footer>
            </li>
          </ol>
          <RecordMediaPanel v-if="mediaRecord" :key="mediaRecord" :trip-id="tripId" :record-id="mediaRecord" @close="mediaRecord = null" @changed="loadRecords(); emit('changed')" />
          <nav
            v-if="total > 20"
            class="r2-pagination"
            aria-label="旅行记忆分页"
          >
            <UiButton
              :disabled="offset === 0 || working"
              @click="loadRecords(offset - 20)"
              >上一页</UiButton
            ><span
              >{{ offset + 1 }}—{{ Math.min(offset + 20, total) }} /
              {{ total }}</span
            ><UiButton
              :disabled="offset + 20 >= total || working"
              @click="loadRecords(offset + 20)"
              >下一页</UiButton
            >
          </nav>
          <details class="r2-legacy" @toggle="unlinkedToggled">
            <summary>从已有城市记忆中选择</summary>
            <p>只列出同城、尚未关联旅行的记录。核对后才加入本次旅行。</p>
            <article v-for="record in unlinked" :key="record.id">
              <div>
                <strong>{{ record.title }}</strong>
                <p>{{ record.occurred_on }}</p>
              </div>
              <UiButton
                :disabled="working"
                @click="previewAction(record, 'link')"
                >核对并加入</UiButton
              >
            </article>
            <p v-if="showUnlinked && !unlinked.length">
              没有待关联的城市记忆。
            </p>
            <nav v-if="unlinkedTotal > 20" class="r2-pagination">
              <UiButton
                :disabled="unlinkedOffset === 0 || working"
                @click="perform(() => loadUnlinked(unlinkedOffset - 20))"
                >上一页</UiButton
              ><span>{{ unlinkedOffset + 1 }} / {{ unlinkedTotal }}</span
              ><UiButton
                :disabled="unlinkedOffset + 20 >= unlinkedTotal || working"
                @click="perform(() => loadUnlinked(unlinkedOffset + 20))"
                >下一页</UiButton
              >
            </nav>
          </details>
        </section>
        <aside class="r2-story-column">
          <section
            v-if="composer && !preview"
            class="r2-paper"
            aria-label="写下实际经历"
          >
            <h2 ref="composerHeading" tabindex="-1">
              {{ composer.record ? "修改这一刻" : "留下一段怎样的回忆？" }}
            </h2>
            <form @submit.prevent="previewContent">
              <label
                >给这一刻起个名字<input
                  v-model="composer.title"
                  required
                  maxlength="160"
                  :disabled="working"
                  placeholder="例如：在江边等到了日落"
              /></label>
              <label
                >实际发生日期<input
                  v-model="composer.date"
                  type="date"
                  :max="today"
                  required
                  :disabled="working"
              /></label>
              <label
                >时间记到什么程度<select
                  v-model="composer.precision"
                  aria-label="时间记到什么程度"
                  :disabled="working"
                >
                  <option value="date">只记得日期</option>
                  <option value="minute">记得具体时间</option>
                </select></label
              >
              <label v-if="composer.precision === 'minute'"
                >当地时间<input
                  v-model="composer.time"
                  type="time"
                  required
                  :disabled="working"
              /></label>
              <p class="r2-secondary">
                {{ trip.timezone }} · 由你填写的经历，未经设备定位核实。
              </p>
              <label v-if="stops.length"
                >关联计划地点<select
                  v-model="composer.stop"
                  aria-label="关联计划地点"
                  :disabled="working"
                >
                  <option value="">
                    {{
                      composer.record?.place
                        ? `保留：${composer.record.place.name}`
                        : "这次旅行，不指定地点"
                    }}
                  </option>
                  <option v-for="stop in stops" :key="stop.id" :value="stop.id">
                    第{{ stop.day }}天 · {{ stop.name }}
                  </option>
                </select></label
              >
              <label
                >当时的感受<textarea
                  v-model="composer.body"
                  rows="6"
                  maxlength="8000"
                  :disabled="working"
                  placeholder="声音、味道，或者一个想记住的人。"
                ></textarea>
              </label>
              <div class="r2-actions">
                <UiButton type="submit" variant="primary" :loading="working"
                  >预览这条记录</UiButton
                ><UiButton
                  variant="tertiary"
                  :disabled="working"
                  @click="cancelRecord"
                  >取消</UiButton
                >
              </div>
            </form>
          </section>
          <section
            v-if="preview"
            class="r2-paper r2-record-preview"
            aria-label="核对实际记录"
          >
            <h2 ref="previewHeading" tabindex="-1">
              {{
                preview.operation === "delete"
                  ? "删除这条记录？"
                  : preview.operation === "link"
                    ? "加入这次旅行？"
                    : "核对这一刻"
              }}
            </h2>
            <p>{{ preview.trip_title }} · {{ preview.city_name }}</p>
            <h3>{{ preview.title }}</h3>
            <p>
              {{ preview.occurred_on
              }}{{
                preview.local_time ? ` · ${preview.local_time}` : " · 仅记日期"
              }}
              · {{ preview.timezone }}
            </p>
            <p v-if="preview.place">{{ preview.place.name }}</p>
            <p v-if="preview.body" class="r2-record-body">{{ preview.body }}</p>
            <p
              v-if="preview.operation === 'delete' && preview.media_count"
              class="r2-alert"
            >
              仍有{{ preview.media_count }}份媒体。请先通过记录下的「照片与 Vlog」确认删除媒体。
            </p>
            <p
              v-if="
                preview.operation === 'delete' || preview.operation === 'update'
              "
              class="r2-secondary"
            >
              {{ preview.saved_story_policy }}
            </p>
            <label
              v-if="preview.city_will_be_added && !hasUnresolvedSave"
              class="r2-consent"
              ><input v-model="cityAck" type="checkbox" />我确认去过{{
                preview.city_name
              }}，并将它加入去过的城市。</label
            >
            <p v-if="hasUnresolvedSave" role="status">
              上次保存结果尚未确认。重试会核对同一请求，避免重复创建。
            </p>
            <div class="r2-actions">
              <UiButton
                :variant="
                  preview.operation === 'delete' ? 'destructive' : 'primary'
                "
                :loading="working"
                :disabled="
                  (preview.city_will_be_added &&
                    !cityAck &&
                    !hasUnresolvedSave) ||
                  (preview.operation === 'delete' && preview.media_count > 0)
                "
                @click="saveRecord"
                >{{
                  hasUnresolvedSave
                    ? "核对上次保存"
                    : preview.operation === "delete"
                      ? "确认删除记录"
                      : "确认保存记录"
                }}</UiButton
              ><UiButton
                variant="tertiary"
                :disabled="working"
                @click="repreview"
                >重新预览</UiButton
              ><UiButton
                v-if="!hasUnresolvedSave"
                variant="tertiary"
                :disabled="working"
                @click="preview = null"
                >返回修改</UiButton
              >
            </div>
          </section>
          <section class="r2-selection r2-paper" aria-label="整理旅行故事">
            <BookOpen :size="24" />
            <h2>把这一程，写成故事。</h2>
            <p>先勾选想放进故事的记忆。</p>
            <p class="r2-selection-count">已选 {{ selected.length }} / 40 条</p>
            <ul v-if="selected.length">
              <li v-for="item in selected" :key="item.id">
                {{ item.occurred_on }} · {{ item.title }}
                <button
                  type="button"
                  :aria-label="`移除素材：${item.title}`"
                  :disabled="working"
                  @click="toggleSource(item, false)"
                >
                  移除
                </button>
              </li>
            </ul>
            <label class="r2-consent"
              ><input
                v-model="consent"
                type="checkbox"
                :disabled="!selected.length || working"
              />允许本次在本地读取这{{ selected.length }}条记录</label
            >
            <p class="r2-secondary">
              整理已有文字与日期，不调用外部模型、不识别照片。
            </p>
            <UiButton
              variant="primary"
              :loading="working"
              :disabled="!selected.length || !consent"
              @click="makeStory"
              >整理所选记录</UiButton
            >
          </section>
          <section class="r2-saved-stories" aria-label="已保存故事">
            <h2>已保存的故事</h2>
            <p v-if="storyError" role="alert">
              {{ storyError }}
              <UiButton @click="loadStories()">重新读取故事</UiButton>
            </p>
            <p v-else-if="!stories.length">
              还没有故事。你亲自写下的细节，会成为它的开头。
            </p>
            <button
              v-for="story in stories"
              :key="story.id"
              type="button"
              :disabled="working"
              @click="perform(() => openStory(story.run_id))"
            >
              <strong>{{ story.title }}</strong
              ><span>第{{ story.revision }}版 · 打开故事 →</span>
            </button>
            <nav v-if="storyTotal > 20" class="r2-pagination">
              <UiButton
                :disabled="storyOffset === 0 || working"
                @click="loadStories(storyOffset - 20)"
                >上一页</UiButton
              ><UiButton
                :disabled="storyOffset + 20 >= storyTotal || working"
                @click="loadStories(storyOffset + 20)"
                >下一页</UiButton
              >
            </nav>
          </section>
        </aside>
      </div>
      <section
        v-if="run"
        id="r2-story-editor"
        tabindex="-1"
        class="r2-story-editor r2-paper"
        aria-label="旅行故事草案"
      >
        <header class="r2-section-heading">
          <h2>
            {{
              run.status === "confirmed"
                ? `私人故事 · 第${run.saved_story_revision ?? 1}版`
                : "故事草案"
            }}
          </h2>
          <UiButton
            variant="tertiary"
            :disabled="working"
            @click="perform(() => openStory(run!.id, false))"
            >重新读取当前草案</UiButton
          >
        </header>
        <p
          v-if="run.status === 'needs_input' || run.status === 'failed'"
          class="r2-alert"
        >
          {{ run.result.summary }} 请重新选择当前记录整理。
        </p>
        <template v-else
          ><p class="r2-secondary">
            本地整理 · {{ run.result.source_memories?.length ?? 0 }}条所选记忆{{
              run.result.edited_by_user ? " · 你已编辑正文" : ""
            }}
          </p>
          <label
            >故事标题<input
              v-model="storyTitle"
              maxlength="160"
              :readonly="run.status === 'confirmed'"
              :disabled="working"
              required /></label
          ><label
            >故事正文<textarea
              v-model="storyBody"
              rows="12"
              maxlength="16000"
              :readonly="run.status === 'confirmed'"
              :disabled="working"
            ></textarea>
          </label>
          <div class="r2-actions">
            <UiButton
              v-if="run.status !== 'confirmed'"
              :disabled="!storyDirty || !storyTitle.trim() || !storyBody.trim()"
              :loading="working"
              @click="saveStoryEdits"
              >应用正文修改</UiButton
            ><UiButton
              v-if="run.status === 'awaiting_confirmation'"
              variant="primary"
              :disabled="storyDirty"
              :loading="working"
              @click="getStoryProof"
              >核对并保存故事</UiButton
            ><UiButton
              v-if="run.status === 'confirmed'"
              :loading="working"
              @click="reviseStory"
              >继续修改故事</UiButton
            >
          </div>
          <section
            v-if="proof"
            class="r2-story-confirm"
            aria-label="确认保存故事"
          >
            <h3>保存到私人档案</h3>
            <p>{{ proof.summary }}</p>
            <p>保存后成为独立副本；删除来源不会自动删除副本文字。</p>
            <label class="r2-consent"
              ><input
                v-model="storyAck"
                type="checkbox"
                :disabled="storyDirty || working"
              />我已核对正文，知悉记录未经设备到访核实及副本保留规则。</label
            ><UiButton
              variant="primary"
              :disabled="!storyAck || storyDirty"
              :loading="working"
              @click="confirmStory"
              >确认保存私人故事</UiButton
            >
          </section>
          <details class="r2-story-sources" open>
            <summary>
              本篇素材 · {{ run.result.source_memories?.length ?? 0 }}条
            </summary>
            <p v-if="run.result.edited_by_user">
              正文已由你编辑，保留整篇素材清单供核对。
            </p>
            <article
              v-for="source in run.result.source_memories"
              :key="source.id"
            >
              <div>
                <strong>{{ source.title }}</strong>
                <p>{{ source.date }} · {{ source.city }}</p>
              </div>
              <UiButton
                variant="tertiary"
                :disabled="working"
                :aria-label="`查看来源：${source.title}`"
                @click="openSource(source.id)"
                >查看原记录</UiButton
              >
            </article>
          </details>
        </template>
        <details v-if="versions" class="r2-story-versions">
          <summary>故事历史 · {{ versions.current_revision }}版</summary>
          <article v-for="version in versions.items" :key="version.run_id">
            <UiButton
              variant="tertiary"
              :disabled="working"
              @click="perform(() => openStory(version.run_id))"
              >第{{ version.revision }}版 · {{ version.title }}</UiButton
            >
            <p
              v-for="source in version.sources.filter(
                (item) => item.status !== 'current',
              )"
              :key="source.id"
            >
              {{ source.title }}：{{
                source.status === "deleted" ? "原记录已删除" : "原记录已更新"
              }}，本故事副本保留。
            </p>
          </article>
          <nav v-if="versions.total > 20" class="r2-pagination">
            <UiButton
              :disabled="versions.offset === 0 || working"
              @click="
                perform(async () => {
                  versions = await getStoryVersions(
                    tripId,
                    versions!.story_id,
                    versions!.offset - 20,
                  );
                })
              "
              >上一页</UiButton
            ><UiButton
              :disabled="versions.offset + 20 >= versions.total || working"
              @click="
                perform(async () => {
                  versions = await getStoryVersions(
                    tripId,
                    versions!.story_id,
                    versions!.offset + 20,
                  );
                })
              "
              >下一页</UiButton
            >
          </nav>
        </details>
        <details
          @toggle="showEvents = ($event.target as HTMLDetailsElement).open"
        >
          <summary>本次执行记录</summary>
          <ol v-if="showEvents">
            <li v-for="event in run.events" :key="event.sequence">
              {{ event.message }} · {{ event.status }}
            </li>
          </ol>
        </details>
      </section>
      <section
        v-if="focused"
        id="r2-source-record"
        tabindex="-1"
        class="r2-paper r2-source-detail"
        aria-label="来源记录详情"
      >
        <h2>{{ focused.title }}</h2>
        <p>
          {{ focused.occurred_on
          }}{{
            focused.local_time ? ` · ${focused.local_time}` : " · 仅记日期"
          }}
          · {{ focused.timezone }}
        </p>
        <p v-if="focused.place">{{ focused.place.name }}</p>
        <p class="r2-record-body">{{ focused.body }}</p>
        <p class="r2-secondary">
          亲自记录 · 第{{ focused.revision }}版 · 仅自己可见
        </p>
        <UiButton variant="tertiary" @click="focused = null"
          >收起原记录</UiButton
        >
      </section>
    </template>
  </main>
</template>

<style scoped src="../styles/trip-memories.css"></style>
