<script setup lang="ts">
import {
  computed,
  nextTick,
  onBeforeUnmount,
  onMounted,
  ref,
  watch,
} from "vue";
import { Camera, RefreshCw, Trash2, WandSparkles, X } from "lucide-vue-next";
import UiButton from "./UiButton.vue";
import MediaUploadDialog from "./MediaUploadDialog.vue";
import MediaDeleteDialog from "./MediaDeleteDialog.vue";
import ImageStyleDialog from "./ImageStyleDialog.vue";
import { ApiClientError, request } from "../api/http";
import { getOwnerUsername } from "../api/session";
import {
  completeMediaUpload,
  createMediaUploadIntent,
  getMediaProcessingStatus,
  previewMediaUpload,
  uploadMediaFile,
  previewMediaDelete,
  confirmMediaDelete,
} from "../api/media";
import {
  getImageStyles,
  previewImageJob,
  createImageJob,
  getImageJob,
} from "../api/images";
import type {
  AppErrorInfo,
  ImageJob,
  ImageJobCreateDraft,
  ImageJobPreview,
  ImageStyleCatalog,
  MediaDeleteDraft,
  MediaDeletePreview,
  MediaTaskItem,
  MediaUploadDraft,
  MediaUploadIntent,
  MediaUploadPreview,
  MemoryMediaAsset,
} from "../types";

interface RecordMedia {
  trip_id: string;
  record_id: string;
  record_revision: number;
  city_adcode: string;
  city_name: string;
  record_title: string;
  media: MemoryMediaAsset[];
  tasks: MediaTaskItem[];
}
const props = defineProps<{ tripId: string; recordId: string }>();
const emit = defineEmits<{ close: []; changed: [] }>();
const modalRoot = ref<HTMLElement | null>(null);
const root = ref<HTMLElement | null>(null),
  heading = ref<HTMLElement | null>(null);
const data = ref<RecordMedia | null>(null),
  loading = ref(false),
  error = ref(""),
  notice = ref("");
const city = computed(() => ({
  adcode: data.value?.city_adcode ?? "",
  name_zh: data.value?.city_name ?? "",
}));
const memory = computed(() => ({ title: data.value?.record_title ?? "" }));
let alive = true,
  poll: ReturnType<typeof setTimeout> | undefined,
  uploadAbort: AbortController | undefined;
let loadSequence = 0;
let sequence = 0,
  dialogFocus: HTMLElement | null = null;
const uploadOpen = ref(false),
  uploadPhase = ref<
    "selecting" | "preview" | "uploading" | "processing" | "success" | "error"
  >("selecting");
const file = ref<File | null>(null),
  uploadPreview = ref<MediaUploadPreview | null>(null),
  uploadError = ref<AppErrorInfo | null>(null);
const progress = ref({ loaded: 0, total: 0, percent: 0 });
let uploadDraft: MediaUploadDraft | undefined,
  intent: MediaUploadIntent | undefined,
  transferred = false;
const deleteOpen = ref(false),
  deletePhase = ref<"loading" | "preview" | "deleting" | "success" | "error">(
    "loading",
  );
const deletePreview = ref<MediaDeletePreview | null>(null),
  deleteError = ref<AppErrorInfo | null>(null);
let deleteId = "",
  deleteDraft: MediaDeleteDraft;
const styleAsset = ref<MemoryMediaAsset | null>(null),
  catalog = ref<ImageStyleCatalog | null>(null);
const stylePhase = ref<
  | "loading"
  | "editing"
  | "preview"
  | "creating"
  | "processing"
  | "success"
  | "error"
>("loading");
const stylePreview = ref<ImageJobPreview | null>(null),
  styleJob = ref<ImageJob | null>(null),
  styleError = ref<AppErrorInfo | null>(null);
let styleDraft: ImageJobCreateDraft | undefined;
const busy = computed(
  () =>
    (uploadOpen.value && uploadPhase.value === "uploading") ||
    (deleteOpen.value && deletePhase.value === "deleting") ||
    (!!styleAsset.value && stylePhase.value === "creating"),
);
const asError = (value: unknown): AppErrorInfo =>
  value instanceof ApiClientError
    ? value
    : {
        code: "MEDIA_ACTION_INCOMPLETE",
        message:
          value instanceof Error ? value.message : "操作未完成，请重试。",
        details: {},
        retryable: true,
      };
const pause = () => new Promise<void>((resolve) => setTimeout(resolve, 1500));
const path = () =>
  `/trips/${encodeURIComponent(props.tripId)}/records/${encodeURIComponent(props.recordId)}/media`;

async function load(silent = false) {
  const current = ++loadSequence;
  if (!silent) loading.value = true;
  error.value = "";
  try {
    const result = await request<RecordMedia>(path());
    if (!alive || current !== loadSequence) return;
    data.value = result;
    if (poll) clearTimeout(poll);
    if (result.tasks.some((task) => task.upload_status === "processing"))
      poll = setTimeout(() => void load(true), 2500);
  } catch (value) {
    if (alive && current === loadSequence) error.value = asError(value).message;
  } finally {
    if (alive && current === loadSequence) loading.value = false;
  }
}
async function focusDialog() {
  dialogFocus = document.activeElement as HTMLElement;
  await nextTick();
  modalRoot.value
    ?.querySelector<HTMLElement>('[role="dialog"] button')
    ?.focus();
}
function closeDialog() {
  if (deletePhase.value === "deleting" || stylePhase.value === "creating")
    return;
  sequence++;
  uploadAbort?.abort();
  uploadOpen.value = false;
  deleteOpen.value = false;
  styleAsset.value = null;
  void load(true);
  dialogFocus?.focus();
}
function keyboard(event: KeyboardEvent) {
  const dialog = modalRoot.value?.querySelector<HTMLElement>('[role="dialog"]');
  if (!dialog) return;
  if (event.key === "Escape") {
    event.preventDefault();
    event.stopPropagation();
    closeDialog();
  }
  if (event.key !== "Tab") return;
  const controls = [
    ...dialog.querySelectorAll<HTMLElement>(
      'button:not(:disabled),a[href],input:not(:disabled),textarea:not(:disabled),select:not(:disabled),[tabindex="0"]',
    ),
  ].filter((el) => el.getClientRects().length);
  const first = controls[0],
    last = controls.at(-1);
  if (event.shiftKey && document.activeElement === first) {
    event.preventDefault();
    last?.focus();
  } else if (!event.shiftKey && document.activeElement === last) {
    event.preventDefault();
    first?.focus();
  }
}
function openUpload() {
  sequence++;
  uploadDraft = undefined;
  intent = undefined;
  transferred = false;
  file.value = null;
  uploadPreview.value = null;
  uploadError.value = null;
  uploadPhase.value = "selecting";
  uploadOpen.value = true;
  void focusDialog();
}
async function previewUpload(selected: File) {
  file.value = selected;
  uploadError.value = null;
  intent = undefined;
  transferred = false;
  uploadDraft = {
    username: getOwnerUsername(),
    client_request_id: crypto.randomUUID(),
    kind: selected.type.startsWith("video/") ? "vlog" : "photo",
    filename: selected.name,
    mime_type: selected.type,
    byte_size: selected.size,
    visibility: "private",
  };
  try {
    uploadPreview.value = await previewMediaUpload(
      city.value.adcode,
      props.recordId,
      uploadDraft,
    );
    uploadPhase.value = "preview";
  } catch (value) {
    uploadError.value = asError(value);
    uploadPhase.value = "error";
  }
}
async function upload() {
  if (!uploadDraft || !file.value) return;
  const current = ++sequence;
  uploadError.value = null;
  uploadPhase.value = "uploading";
  try {
    intent ??= await createMediaUploadIntent(
      city.value.adcode,
      props.recordId,
      uploadDraft,
    );
    if (!alive || current !== sequence) return;
    if (!transferred) {
      uploadAbort = new AbortController();
      await uploadMediaFile(intent, file.value, {
        signal: uploadAbort.signal,
        onProgress: (value) => {
          if (current === sequence) progress.value = value;
        },
      });
      transferred = true;
    }
    if (!alive || current !== sequence) return;
    await completeMediaUpload(
      city.value.adcode,
      props.recordId,
      intent.asset_id,
    );
    uploadPhase.value = "processing";
    void load(true);
    for (let i = 0; i < 120 && alive && current === sequence; i++) {
      const status = await getMediaProcessingStatus(
        city.value.adcode,
        props.recordId,
        intent.asset_id,
      );
      if (!alive || current !== sequence) return;
      if (status.status === "ready") {
        uploadPhase.value = "success";
        await load(true);
        emit("changed");
        return;
      }
      if (status.status === "failed")
        throw new ApiClientError({
          code: status.failure_code ?? "MEDIA_PROCESSING_FAILED",
          message: status.failure_message ?? "处理未完成。",
          details: {},
          retryable: status.retryable,
        });
      await pause();
    }
    if (current === sequence) {
      notice.value = "文件仍在处理中，可稍后刷新查看。";
      closeDialog();
    }
  } catch (value) {
    if (alive && current === sequence) {
      uploadError.value = asError(value);
      uploadPhase.value = "error";
      void load(true);
    }
  }
}
async function retryProcessing(task: MediaTaskItem) {
  try {
    await completeMediaUpload(city.value.adcode, props.recordId, task.asset_id);
    await load();
    emit("changed");
  } catch (value) {
    error.value = asError(value).message;
  }
}
async function openDelete(id: string) {
  deleteId = id;
  deleteDraft = {
    username: getOwnerUsername(),
    client_request_id: crypto.randomUUID(),
  };
  deleteError.value = null;
  deletePhase.value = "loading";
  deleteOpen.value = true;
  void focusDialog();
  try {
    deletePreview.value = await previewMediaDelete(
      city.value.adcode,
      props.recordId,
      id,
      deleteDraft,
    );
    deletePhase.value = "preview";
  } catch (value) {
    deleteError.value = asError(value);
    deletePhase.value = "error";
  }
}
async function remove() {
  deletePhase.value = "deleting";
  deleteError.value = null;
  try {
    await confirmMediaDelete(
      city.value.adcode,
      props.recordId,
      deleteId,
      deleteDraft,
    );
    deletePhase.value = "success";
    await load(true);
    emit("changed");
  } catch (value) {
    deleteError.value = asError(value);
    deletePhase.value = "error";
    void load(true);
  }
}
async function openStyle(asset: MemoryMediaAsset) {
  styleAsset.value = asset;
  styleJob.value = null;
  stylePreview.value = null;
  styleError.value = null;
  stylePhase.value = "loading";
  void focusDialog();
  try {
    catalog.value = await getImageStyles();
    stylePhase.value = "editing";
  } catch (value) {
    styleError.value = asError(value);
    stylePhase.value = "error";
  }
}
async function previewStyle(
  draft: Omit<
    ImageJobCreateDraft,
    "username" | "source_asset_id" | "client_request_id"
  >,
) {
  if (!styleAsset.value) return;
  styleDraft = {
    ...draft,
    username: getOwnerUsername(),
    source_asset_id: styleAsset.value.id,
    client_request_id: crypto.randomUUID(),
  };
  try {
    stylePreview.value = await previewImageJob(styleDraft);
    stylePhase.value = "preview";
  } catch (value) {
    styleError.value = asError(value);
    stylePhase.value = "error";
  }
}
async function createStyle() {
  if (!styleDraft) return;
  const current = ++sequence;
  stylePhase.value = "creating";
  styleError.value = null;
  try {
    const created = await createImageJob({
      ...styleDraft,
      allow_source_processing: true,
    });
    styleJob.value = created.job;
    stylePhase.value = "processing";
    for (let i = 0; i < 240 && alive && current === sequence; i++) {
      const job = await getImageJob(created.job.id);
      if (!alive || current !== sequence) return;
      styleJob.value = job;
      if (job.status === "succeeded") {
        stylePhase.value = "success";
        return;
      }
      if (job.status === "failed" || job.status === "unknown")
        throw new ApiClientError({
          code: job.failure_code ?? "IMAGE_JOB_FAILED",
          message: job.failure_message ?? "本次创作尚未完成。",
          details: {},
          retryable: false,
        });
      await pause();
    }
    throw new Error(
      "仍在等待创作结果，可关闭窗口后从「创作」页查询；请勿重复生成。",
    );
  } catch (value) {
    if (alive && current === sequence) {
      styleError.value = asError(value);
      stylePhase.value = "error";
    }
  }
}
let suspended: HTMLElement | null = null;
watch(
  () => uploadOpen.value || deleteOpen.value || !!styleAsset.value,
  (open) => {
    const shell = root.value?.closest<HTMLElement>(".app-shell");
    if (open && shell && !shell.inert) {
      suspended = shell;
      shell.inert = true;
    } else if (!open && suspended) {
      suspended.inert = false;
      suspended = null;
    }
  },
  { flush: "post" },
);
function closeExpiredDialogs(event: Event) {
  if ((event as CustomEvent).detail?.kind === 'expired') {
    uploadOpen.value = false; deleteOpen.value = false; styleAsset.value = null;
  }
}
onMounted(async () => {
  window.addEventListener('voyaura-account-state', closeExpiredDialogs);
  await load();
  await nextTick();
  heading.value?.focus();
  root.value?.scrollIntoView({ block: "start" });
});
onBeforeUnmount(() => {
  window.removeEventListener('voyaura-account-state', closeExpiredDialogs);
  if (suspended) suspended.inert = false;
  alive = false;
  sequence++;
  uploadAbort?.abort();
  if (poll) clearTimeout(poll);
});
</script>

<template>
  <section
    ref="root"
    class="record-media-panel"
    aria-labelledby="record-media-title"
    @keydown="keyboard"
  >
    <header class="record-media-header">
      <div>
        <span>这条旅行记录</span>
        <h2 id="record-media-title" ref="heading" tabindex="-1">
          {{ data?.record_title ?? "照片与 Vlog" }}
        </h2>
      </div>
      <UiButton
        variant="tertiary"
        :disabled="busy"
        aria-label="收起记录媒体"
        @click="emit('close')"
        ><X :size="18"
      /></UiButton>
    </header>
    <p v-if="error" role="alert">
      {{ error }}
      <UiButton :disabled="loading" @click="load()">重新读取</UiButton>
    </p>
    <p v-if="notice" role="status">{{ notice }}</p>
    <p v-if="loading && !data" role="status">正在读取这条记录的媒体…</p>
    <template v-if="data">
      <div class="record-media-toolbar">
        <p>仅自己可见。创作前，先选定一张照片。</p>
        <UiButton :disabled="busy || loading" @click="load()"
          ><RefreshCw :size="15" />刷新</UiButton
        ><UiButton variant="primary" :disabled="busy" @click="openUpload"
          ><Camera :size="17" />添加照片或 Vlog</UiButton
        >
      </div>
      <p
        v-if="!data.media.length && !data.tasks.length"
        class="record-media-empty"
      >
        把这一天的光，留在这条记录里。
      </p>
      <ul v-if="data.media.length" class="record-media-grid">
        <li v-for="asset in data.media" :key="asset.id">
          <img
            v-if="asset.kind === 'photo' && asset.content_url"
            :src="asset.thumbnail_url || asset.content_url"
            :alt="asset.original_filename"
            loading="lazy"
          />
          <video
            v-else-if="asset.content_url"
            :src="asset.content_url"
            :poster="asset.thumbnail_url || undefined"
            controls
            preload="metadata"
            :aria-label="asset.original_filename"
          ></video>
          <strong>{{ asset.original_filename }}</strong>
          <p>
            安全处理完成 · 私有{{ asset.kind === "photo" ? "照片" : "视频" }}
          </p>
          <details>
            <summary>文件保留说明</summary>
            <p>
              保存去元数据的隐私副本{{
                asset.original_cleanup_status === "deleted"
                  ? "，上传暂存已清理"
                  : "；上传暂存正在核对清理"
              }}。{{
                asset.source_sha256
                  ? "已记录上传字节与处理副本的校验值。"
                  : "历史文件没有原始上传校验值。"
              }}
            </p>
          </details>
          <div class="record-media-actions">
            <UiButton v-if="asset.kind === 'photo'" @click="openStyle(asset)"
              ><WandSparkles :size="15" />创作这张照片</UiButton
            ><UiButton
              variant="tertiary"
              :aria-label="`删除媒体：${asset.original_filename}`"
              @click="openDelete(asset.id)"
              ><Trash2 :size="15" />删除</UiButton
            >
          </div>
        </li>
      </ul>
      <ul
        v-if="data.tasks.length"
        class="record-media-tasks"
        aria-label="媒体处理任务"
      >
        <li v-for="task in data.tasks" :key="task.asset_id">
          <div>
            <strong>{{ task.original_filename }}</strong>
            <p>
              {{
                task.deletion_pending
                  ? "删除尚未完成，请重试核对"
                  : task.upload_status === "processing"
                    ? "安全扫描与隐私处理进行中"
                    : task.upload_status === "failed" ||
                        task.upload_status === "ready"
                      ? task.failure_message
                      : "等待文件上传；关闭窗口前未完成的文件可删除后重新选择"
              }}
            </p>
          </div>
          <UiButton
            v-if="task.retryable && !task.deletion_pending"
            @click="retryProcessing(task)"
            >重试处理</UiButton
          ><UiButton
            v-if="task.upload_status !== 'processing'"
            variant="tertiary"
            :aria-label="`删除媒体：${task.original_filename}`"
            @click="openDelete(task.asset_id)"
            >{{ task.deletion_pending ? "核对删除" : "删除" }}</UiButton
          >
        </li>
      </ul>
    </template>
    <Teleport to="body"
      ><div ref="modalRoot" class="record-media-modals" @keydown="keyboard">
        <MediaUploadDialog
          v-if="uploadOpen"
          :city="city"
          :memory="memory"
          :phase="uploadPhase"
          :file="file"
          :preview="uploadPreview"
          :upload-progress="progress"
          :error="uploadError"
          @cancel="closeDialog"
          @cancel-upload="closeDialog"
          @preview="previewUpload"
          @confirm="upload"
          @retry="upload"
          @edit="uploadPhase = 'selecting'"
        />
        <MediaDeleteDialog
          v-if="deleteOpen"
          :city="city"
          :phase="deletePhase"
          :preview="deletePreview"
          :error="deleteError"
          @cancel="closeDialog"
          @confirm="remove"
        />
        <ImageStyleDialog
          v-if="styleAsset"
          :city="city"
          :memory="memory"
          :asset="styleAsset"
          :catalog="catalog"
          :phase="stylePhase"
          :preview="stylePreview"
          :job="styleJob"
          :error="styleError"
          @close="closeDialog"
          @preview="previewStyle"
          @confirm="createStyle"
          @edit="stylePhase = 'editing'"
        /></div
    ></Teleport>
  </section>
</template>

<style scoped>
.record-media-modals :deep(.dialog-backdrop) {
  position: fixed;
  z-index: 100;
}
.record-media-modals :deep(.style-options label:focus-within) {
  outline: 2px solid var(--focus);
  outline-offset: 2px;
}
.record-media-panel {
  margin: 28px 0;
  padding: 28px;
  background: var(--surface);
  border-radius: 16px;
  box-shadow: 0 6px 28px #263b330d;
  scroll-margin-top: 24px;
  color: var(--text-primary);
}
.record-media-header,
.record-media-toolbar,
.record-media-actions {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
}
.record-media-header {
  justify-content: space-between;
}
.record-media-header span {
  font-size: 14px;
}
.record-media-header h2 {
  font-size: 24px;
  margin: 8px 0 20px;
}
.record-media-toolbar p {
  flex: 1;
  font-size: 15px;
  line-height: 1.7;
}
.record-media-empty {
  padding: 32px 0;
  font-size: 18px;
  line-height: 1.8;
}
.record-media-grid,
.record-media-tasks {
  list-style: none;
  padding: 0;
  margin: 24px 0;
  display: grid;
  gap: 24px;
}
.record-media-grid {
  grid-template-columns: repeat(auto-fit, minmax(min(100%, 260px), 1fr));
}
.record-media-grid li {
  min-width: 0;
}
.record-media-grid img,
.record-media-grid video {
  display: block;
  width: 100%;
  height: 240px;
  object-fit: contain;
  background: var(--surface-soft);
  border-radius: 8px;
  margin-bottom: 16px;
}
.record-media-grid strong {
  display: block;
  overflow-wrap: anywhere;
  font-size: 16px;
}
.record-media-grid p,
.record-media-grid details {
  font-size: 14px;
  line-height: 1.7;
}
.record-media-grid summary {
  cursor: pointer;
  min-height: 32px;
}
.record-media-actions {
  margin-top: 12px;
}
.record-media-tasks li {
  display: flex;
  gap: 12px;
  align-items: center;
  flex-wrap: wrap;
  border-top: 1px solid var(--border-subtle);
  padding-top: 18px;
}
.record-media-tasks li > div {
  flex: 1;
  min-width: 160px;
}
.record-media-tasks p {
  font-size: 14px;
  line-height: 1.7;
  overflow-wrap: anywhere;
}
h2:focus {
  outline: 2px solid var(--focus);
  outline-offset: 4px;
}
@media (max-width: 600px) {
  .record-media-panel {
    padding: 20px 16px;
  }
  .record-media-header h2 {
    font-size: 22px;
  }
  .record-media-toolbar p {
    flex-basis: 100%;
  }
  .record-media-grid img,
  .record-media-grid video {
    height: 220px;
  }
}
</style>
