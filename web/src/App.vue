<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { viewPaths } from './router'
import type { DiscoveryIntent } from './content/discovery'
import {
  ApiClientError,
  confirmCheckIn,
  confirmCityMemory,
  confirmCityMemoryDelete,
  confirmCityMemoryUpdate,
  confirmMediaDelete,
  completeMediaUpload,
  createImageJob,
  confirmManualCheckIn,
  createMediaUploadIntent,
  emptyOverview,
  getCityMemories,
  getCityMediaTasks,
  getMediaProcessingStatus,
  getImageJob,
  getImageStyles,
  getMapOverview,
  previewCheckIn,
  previewCityMemory,
  previewCityMemoryDelete,
  previewCityMemoryUpdate,
  previewMediaUpload,
  previewImageJob,
  previewManualCheckIn,
  previewMediaDelete,
  searchPois,
  uploadMediaFile,
} from './api'
import AppNavigation from './components/AppNavigation.vue'
import ProductHeader from './components/ProductHeader.vue'
import DiscoverHomeView from './views/DiscoverHomeView.vue'
import ConnectionPanel from './components/ConnectionPanel.vue'
import AgentWorkspace from './views/AgentWorkspace.vue'
import { hasAccessSession, isAccountMode, getOwnerUsername } from './api/session'
import { initializeAccount } from './api/accounts'
import AccountAccessPanel from './components/AccountAccessPanel.vue'
import CheckInDialog from './components/CheckInDialog.vue'
import CityMemoryPanel from './components/CityMemoryPanel.vue'
import MemoryComposerDialog from './components/MemoryComposerDialog.vue'
import MemoryDeleteDialog from './components/MemoryDeleteDialog.vue'
import MediaDeleteDialog from './components/MediaDeleteDialog.vue'
import MediaUploadDialog from './components/MediaUploadDialog.vue'
import ImageStyleDialog from './components/ImageStyleDialog.vue'
import PoiSearchDialog from './components/PoiSearchDialog.vue'
import { locateCityByIp, searchCities } from './location/amapCity'
import type {
  AppErrorInfo,
  AppView,
  CheckInCoordinates,
  CheckInPreview,
  CityCandidate,
  CityMemoryDeleteDraft,
  CityMemoryDeletePreview,
  CityMemoryDetail,
  CityMemoryDraft,
  CityMemoryItem,
  CityMemoryPreview,
  CityMemoryUpdatePreview,
  ImageJob,
  ImageJobCreateDraft,
  ImageJobPreview,
  ImageStyleCatalog,
  ManualCityCheckIn,
  MapOverview,
  MediaDeleteDraft,
  MediaDeletePreview,
  MediaTaskItem,
  MediaUploadDraft,
  MediaUploadIntent,
  MediaUploadPreview,
  MediaUploadProgress,
  MemoryMediaAsset,
  NewMemoryInput,
  PoiSearchDraft,
  PoiSearchResult,
  VisitedCity,
} from './types'
import EmptyView from './views/EmptyView.vue'
import ImageStudioView from './views/ImageStudioView.vue'
import JourneyPlannerView from './views/JourneyPlannerView.vue'
import MapHomeView from './views/MapHomeView.vue'
import MemoryLibraryView from './views/MemoryLibraryView.vue'
import AccountHomeView from './views/AccountHomeView.vue'
import TripMemoriesView from './views/TripMemoriesView.vue'
import UnsavedChangesDialog from './components/UnsavedChangesDialog.vue'
import type { AgentRun } from './api/agent'
import { manualCityIndex, matchManualCities } from './content/cityIndex'

const route = useRoute()
const router = useRouter()
const activeView = computed<AppView>({
  get: () =>
    typeof route.name === 'string' && route.name in viewPaths
      ? (route.name as AppView)
      : 'discover',
  set: (view) => {
    void router.push(viewPaths[view])
  },
})
const previewCover = computed(() =>
  import.meta.env.DEV && route.query.style === 'immersive'
    ? 'immersive'
    : 'city',
)
const overview = ref<MapOverview>(emptyOverview)
const apiConnected = ref(false)
const connectionOpen = ref(false)
const pendingView = ref<AppView | null>(null)
const pendingDestination = ref<string | null>(null)
const hasSession = ref(hasAccessSession())
const overviewBusy = ref(false)
const agentDirty = ref(false)
const memoryDirty = ref(false)
const discardOpen = ref(false)
let discardDecision: ((allowed: boolean) => void) | null = null
const hasUnsavedChanges = computed(() => agentDirty.value || memoryDirty.value)
function confirmDiscard(): Promise<boolean> {
  if (!hasUnsavedChanges.value) return Promise.resolve(true)
  if (discardDecision) return Promise.resolve(false)
  discardOpen.value = true
  return new Promise((resolve) => {
    discardDecision = resolve
  })
}
function decideDiscard(allowed: boolean) {
  const decision = discardDecision
  discardDecision = null
  discardOpen.value = false
  if (allowed) {
    agentDirty.value = false
    memoryDirty.value = false
  }
  decision?.(allowed)
}
const removeNavigationGuard = router.beforeEach((to, from) =>
  to.fullPath === from.fullPath ? true : confirmDiscard(),
)
function protectUnload(event: BeforeUnloadEvent) {
  if (hasUnsavedChanges.value) {
    event.preventDefault()
    event.returnValue = ''
  }
}
const agentIntent = ref<DiscoveryIntent | null>(
  window.history.state?.discoveryIntent ?? null,
)
const agentCity = ref('440100')
const storyWorkspaceOpen = computed(
  () => activeView.value === 'memories' && route.query.compose === 'story',
)
const tripMemoryId = computed(() => activeView.value === 'memories' && typeof route.query.trip === 'string' ? route.query.trip : '')
const storyCity = computed(() =>
  typeof route.query.city === 'string' && /^\d{6}$/.test(route.query.city)
    ? route.query.city
    : agentCity.value,
)
// Keep an already-created task mounted when only synchronizing its URL. A
// remount here used to reset a fast day/map selection after the result appeared.
const workspaceRenderKey = ref(0)
let synchronizingRunId: string | null = null
watch(() => [activeView.value, route.query.run, storyCity.value, route.query.date], () => {
  if (synchronizingRunId && route.query.run === synchronizingRunId) return
  workspaceRenderKey.value++
})
async function syncCreatedRun(value: AgentRun) {
  synchronizingRunId = value.id
  try {
    await router.replace({ path: value.kind === 'story' ? viewPaths.memories : viewPaths.journeys,
      query: { run: value.id, ...(value.kind === 'story' ? { compose: 'story' } : {}) } })
    await nextTick()
  } finally { synchronizingRunId = null }
}
const routeToolsOpen = ref(false)
const checkInPhase = ref<
  | 'idle'
  | 'locating'
  | 'manual'
  | 'preview'
  | 'confirming'
  | 'success'
  | 'error'
>('idle')
const checkInPayload = ref<CheckInCoordinates | ManualCityCheckIn | null>(null)
const checkInPreview = ref<CheckInPreview | null>(null)
const checkInError = ref<AppErrorInfo | null>(null)
const locationMode = ref<'device-high' | 'device-fallback' | 'ip'>(
  'device-high',
)
const manualResults = ref<CityCandidate[]>([])
const manualBusy = ref(false)
const manualError = ref<AppErrorInfo | null>(null)
const focusPoint = ref<[number, number] | null>(null)
const selectedCity = ref<VisitedCity | null>(null)
const cityMemoryPhase = ref<'loading' | 'ready' | 'error'>('loading')
const cityMemoryDetail = ref<CityMemoryDetail | null>(null)
const cityMemoryError = ref<AppErrorInfo | null>(null)
const cityMediaTasks = ref<MediaTaskItem[]>([])
const mediaTaskBusyId = ref<string | null>(null)
const mediaTaskError = ref<AppErrorInfo | null>(null)
const memoryComposerCity = ref<VisitedCity | null>(null)
const memoryComposerMode = ref<'create' | 'edit'>('create')
const memoryTarget = ref<CityMemoryItem | null>(null)
const memoryComposerPhase = ref<
  'editing' | 'preview' | 'saving' | 'success' | 'error'
>('editing')
const memoryDraft = ref<CityMemoryDraft | null>(null)
const memoryPreview = ref<CityMemoryPreview | CityMemoryUpdatePreview | null>(
  null,
)
const memoryError = ref<AppErrorInfo | null>(null)
const memoryDeleteCity = ref<VisitedCity | null>(null)
const memoryDeleteTarget = ref<CityMemoryItem | null>(null)
const memoryDeletePhase = ref<
  'loading' | 'preview' | 'deleting' | 'success' | 'error'
>('loading')
const memoryDeleteDraft = ref<CityMemoryDeleteDraft | null>(null)
const memoryDeletePreview = ref<CityMemoryDeletePreview | null>(null)
const memoryDeleteError = ref<AppErrorInfo | null>(null)
const mediaDeleteCity = ref<VisitedCity | null>(null)
const mediaDeleteTarget = ref<{ memoryId: string; assetId: string } | null>(
  null,
)
const mediaDeletePhase = ref<
  'loading' | 'preview' | 'deleting' | 'success' | 'error'
>('loading')
const mediaDeleteDraft = ref<MediaDeleteDraft | null>(null)
const mediaDeletePreview = ref<MediaDeletePreview | null>(null)
const mediaDeleteError = ref<AppErrorInfo | null>(null)
const mediaUploadCity = ref<VisitedCity | null>(null)
const mediaUploadMemory = ref<CityMemoryItem | null>(null)
const mediaUploadPhase = ref<
  'selecting' | 'preview' | 'uploading' | 'processing' | 'success' | 'error'
>('selecting')
const mediaUploadFile = ref<File | null>(null)
const mediaUploadDraft = ref<MediaUploadDraft | null>(null)
const mediaUploadPreview = ref<MediaUploadPreview | null>(null)
const mediaUploadIntent = ref<MediaUploadIntent | null>(null)
const mediaUploadTransferred = ref(false)
const mediaUploadCompleted = ref(false)
const mediaUploadError = ref<AppErrorInfo | null>(null)
const mediaUploadProgress = ref<MediaUploadProgress>({
  loaded: 0,
  total: 0,
  percent: 0,
})
const imageStyleCity = ref<VisitedCity | null>(null)
const imageStyleMemory = ref<CityMemoryItem | null>(null)
const imageStyleAsset = ref<MemoryMediaAsset | null>(null)
const imageStyleCatalog = ref<ImageStyleCatalog | null>(null)
const imageStylePhase = ref<
  | 'loading'
  | 'editing'
  | 'preview'
  | 'creating'
  | 'processing'
  | 'success'
  | 'error'
>('loading')
const imageStyleDraft = ref<ImageJobCreateDraft | null>(null)
const imageStylePreview = ref<ImageJobPreview | null>(null)
const imageStyleJob = ref<ImageJob | null>(null)
const imageStyleError = ref<AppErrorInfo | null>(null)
const poiSearchOpen = ref(false)
const poiSearchPhase = ref<'editing' | 'loading' | 'results' | 'error'>(
  'editing',
)
const poiSearchResult = ref<PoiSearchResult | null>(null)
const poiSearchError = ref<AppErrorInfo | null>(null)
let mediaUploadAbortController: AbortController | null = null
let mediaUploadPollVersion = 0
let imageStylePollVersion = 0
const checkInBusy = computed(
  () =>
    checkInPhase.value === 'locating' || checkInPhase.value === 'confirming',
)

const sessionExpired=ref(false)
async function accountState(event:Event){
 const kind=(event as CustomEvent).detail?.kind
 if(kind==='refresh'){try{hasSession.value=await initializeAccount()}catch{hasSession.value=false};return}
 if(kind==='logout'||kind==='switched'){agentDirty.value=false;memoryDirty.value=false;hasSession.value=false;apiConnected.value=false;overview.value=emptyOverview;window.location.assign('/');return}
 if(kind==='expired'){hasSession.value=false;apiConnected.value=false;sessionExpired.value=true;connectionOpen.value=true}
}
onMounted(async () => {
  window.addEventListener('beforeunload', protectUnload)
  window.addEventListener('voyaura-account-state',accountState)
  if(isAccountMode){try{hasSession.value=await initializeAccount()}catch{hasSession.value=false}}
  if (!hasAccessSession()) {
    if (!['discover', 'profile'].includes(activeView.value)) {
      pendingView.value = activeView.value
      pendingDestination.value = route.fullPath
      await router.replace(viewPaths.discover)
      connectionOpen.value = true
    }
    return
  }
  await loadOverview()
})
onBeforeUnmount(() => {
  window.removeEventListener('beforeunload', protectUnload)
  window.removeEventListener('voyaura-account-state',accountState)
  removeNavigationGuard()
  discardDecision?.(false)
  discardDecision = null
})
async function loadOverview() {
  overviewBusy.value = true
  try {
    overview.value = await getMapOverview()
    apiConnected.value = true
  } catch {
    apiConnected.value = false
  } finally {
    overviewBusy.value = false
  }
}
watch(
  () => route.fullPath,
  () => {
    routeToolsOpen.value = false
    closeCityMemory()
    memoryComposerCity.value = null
    memoryDirty.value = false
  },
)

function selectView(view: AppView) {
  if (!['discover', 'profile'].includes(view) && !hasAccessSession()) {
    pendingView.value = view
    pendingDestination.value = viewPaths[view]
    connectionOpen.value = true
    return
  }
  activeView.value = view
  selectedCity.value = null
}

function startDiscoveryPlan(intent: DiscoveryIntent) {
  agentIntent.value = intent
  agentCity.value = intent.cityAdcode ?? '440100'
  routeToolsOpen.value = false
  selectedCity.value = null
  if (!hasAccessSession()) {
    pendingView.value = 'journeys'
    pendingDestination.value = null
    connectionOpen.value = true
    return
  }
  void router.push({
    path: viewPaths.journeys,
    state: { discoveryIntent: JSON.parse(JSON.stringify(intent)) },
  })
}

function closeConnection() {
  connectionOpen.value = false
  pendingView.value = null
  pendingDestination.value = null
}

async function onConnected() {
  connectionOpen.value = false
  hasSession.value = true
  sessionExpired.value=false
  await loadOverview()
  const next = pendingView.value
  const destination = pendingDestination.value
  pendingView.value = null
  pendingDestination.value = null
  if (destination) {
    await router.push(destination)
    return
  }
  if (next === 'journeys' && agentIntent.value) {
    await router.push({
      path: viewPaths.journeys,
      state: { discoveryIntent: JSON.parse(JSON.stringify(agentIntent.value)) },
    })
  } else if (next) activeView.value = next
}
function openAccount() {
  if (hasSession.value) selectView('profile')
  else connectionOpen.value = true
}
function openRecentRun(run: AgentRun) {
  if (run.kind === 'story' && typeof run.request.trip_id === 'string') {
    openTripMemories(run.request.trip_id, run.id)
    return
  }
  const city =
    typeof run.request.city_adcode === 'string'
      ? run.request.city_adcode
      : '440100'
  void router.push({
    path: run.kind === 'plan' ? viewPaths.journeys : viewPaths.memories,
    query: {
      run: run.id,
      ...(run.kind === 'story' ? { compose: 'story', city } : {}),
    },
  })
}
function openTripMemories(id: string, runId?: string) {
  void router.push({ path: viewPaths.memories, query: { trip: id, ...(runId ? { run: runId } : {}) } })
}
function navigateWorkspaceKind(kind: 'plan' | 'story', cityAdcode: string) {
  void router.push({
    path: kind === 'plan' ? viewPaths.journeys : viewPaths.memories,
    query: {
      city: cityAdcode,
      ...(kind === 'story' ? { compose: 'story' } : {}),
    },
  })
}
async function openRouteTools() {
  if (await confirmDiscard()) routeToolsOpen.value = true
}

function reloadDisconnected() {
  if(isAccountMode){window.location.assign('/');return}
  window.location.reload()
}

function localError(
  code: string,
  message: string,
  retryable = true,
): AppErrorInfo {
  return { code, message, details: {}, retryable }
}

function normalizeError(error: unknown): AppErrorInfo {
  if (error instanceof ApiClientError) return error
  return localError('UNKNOWN_CLIENT_ERROR', '发生了未识别的客户端错误。', false)
}

function openPoiSearch() {
  poiSearchOpen.value = true
  poiSearchPhase.value = 'editing'
  poiSearchResult.value = null
  poiSearchError.value = null
}

function closePoiSearch() {
  poiSearchOpen.value = false
  poiSearchResult.value = null
  poiSearchError.value = null
}

async function searchCityPois(draft: PoiSearchDraft) {
  poiSearchPhase.value = 'loading'
  poiSearchError.value = null
  try {
    poiSearchResult.value = await searchPois(draft)
    poiSearchPhase.value = 'results'
  } catch (error) {
    poiSearchError.value = normalizeError(error)
    poiSearchPhase.value = 'error'
  }
}

function geolocationError(error: GeolocationPositionError): AppErrorInfo {
  const errors: Record<number, AppErrorInfo> = {
    1: localError(
      'LOCATION_PERMISSION_DENIED',
      '浏览器没有获得位置权限。',
      false,
    ),
    2: localError('LOCATION_UNAVAILABLE', '设备暂时无法取得当前位置。'),
    3: localError('LOCATION_TIMEOUT', '获取位置超时。'),
  }
  return (
    errors[error.code] ?? localError('LOCATION_UNKNOWN_ERROR', error.message)
  )
}

function isGeolocationError(error: unknown): error is GeolocationPositionError {
  return (
    typeof error === 'object' &&
    error !== null &&
    'code' in error &&
    typeof error.code === 'number'
  )
}

function getBrowserPosition(
  options: PositionOptions,
): Promise<GeolocationPosition> {
  return new Promise((resolve, reject) => {
    navigator.geolocation.getCurrentPosition(resolve, reject, options)
  })
}

async function previewDevicePosition(position: GeolocationPosition) {
  const { coords } = position
  const payload: CheckInCoordinates = {
    username: getOwnerUsername(),
    longitude: coords.longitude,
    latitude: coords.latitude,
    accuracy_meters: Number.isFinite(coords.accuracy) ? coords.accuracy : null,
    coordinate_system: 'WGS84',
  }
  checkInPayload.value = payload
  checkInPreview.value = await previewCheckIn(payload)
  focusPoint.value = checkInPreview.value.map_position
  checkInPhase.value = 'preview'
}

async function startCheckIn() {
  checkInError.value = null
  checkInPreview.value = null
  checkInPayload.value = null
  manualError.value = null
  if (!navigator.geolocation) {
    checkInError.value = localError(
      'LOCATION_NOT_SUPPORTED',
      '当前浏览器不支持位置服务。',
      false,
    )
    checkInPhase.value = 'error'
    return
  }

  checkInPhase.value = 'locating'
  locationMode.value = 'device-high'
  try {
    const position = await getBrowserPosition({
      enableHighAccuracy: true,
      timeout: 12_000,
      maximumAge: 0,
    })
    await previewDevicePosition(position)
  } catch (firstError) {
    if (isGeolocationError(firstError) && firstError.code === 1) {
      checkInError.value = geolocationError(firstError)
      checkInPhase.value = 'error'
      return
    }
    if (firstError instanceof ApiClientError) {
      checkInError.value = firstError
      checkInPhase.value = 'error'
      return
    }

    locationMode.value = 'device-fallback'
    try {
      const position = await getBrowserPosition({
        enableHighAccuracy: false,
        timeout: 25_000,
        maximumAge: 300_000,
      })
      await previewDevicePosition(position)
    } catch (fallbackError) {
      checkInError.value = isGeolocationError(fallbackError)
        ? geolocationError(fallbackError)
        : normalizeError(fallbackError)
      checkInPhase.value = 'error'
    }
  }
}

function manualPayload(candidate: CityCandidate): ManualCityCheckIn {
  return { username: getOwnerUsername(), ...candidate }
}

async function previewCityCandidate(candidate: CityCandidate) {
  const payload = manualPayload(candidate)
  checkInPayload.value = payload
  checkInPreview.value = await previewManualCheckIn(payload)
  focusPoint.value = checkInPreview.value.map_position
  checkInPhase.value = 'preview'
}

async function useIpCity() {
  checkInError.value = null
  locationMode.value = 'ip'
  checkInPhase.value = 'locating'
  try {
    await previewCityCandidate(await locateCityByIp())
  } catch (error) {
    const code = error instanceof Error ? error.message : 'AMAP_IP_CITY_FAILED'
    checkInError.value = localError(
      code.startsWith('AMAP_') ? code : 'AMAP_IP_CITY_FAILED',
      '无法根据当前网络判断城市，请使用手动选城。',
    )
    checkInPhase.value = 'error'
  }
}

function openManualCitySearch() {
  manualResults.value = [...manualCityIndex]
  manualError.value = null
  checkInPhase.value = 'manual'
}

async function searchManualCity(query: string) {
  manualBusy.value = true
  manualError.value = null
  try {
    const local = matchManualCities(query)
    if (local.length) {
      manualResults.value = local
      return
    }
    manualResults.value = await searchCities(query)
    if (!manualResults.value.length) {
      manualError.value = localError(
        'CITY_SEARCH_EMPTY',
        '没有找到对应城市，请输入完整城市名。',
        false,
      )
    }
  } catch (error) {
    const code =
      error instanceof Error ? error.message : 'AMAP_CITY_SEARCH_FAILED'
    manualError.value = localError(
      code.startsWith('AMAP_') ? code : 'AMAP_CITY_SEARCH_FAILED',
      '本地六城索引没有匹配，在线城市搜索暂不可用。可以先选择列表中的城市。',
    )
  } finally {
    manualBusy.value = false
  }
}

async function selectManualCity(candidate: CityCandidate) {
  manualBusy.value = true
  manualError.value = null
  try {
    await previewCityCandidate(candidate)
  } catch (error) {
    manualError.value = normalizeError(error)
  } finally {
    manualBusy.value = false
  }
}

async function confirmCurrentCity() {
  if (!checkInPayload.value) {
    checkInError.value = localError(
      'LOCATION_CONTEXT_LOST',
      '定位上下文已失效，请重新定位。',
    )
    checkInPhase.value = 'error'
    return
  }

  checkInPhase.value = 'confirming'
  try {
    const result =
      'coordinate_system' in checkInPayload.value
        ? await confirmCheckIn(checkInPayload.value)
        : await confirmManualCheckIn(checkInPayload.value)
    overview.value = await getMapOverview()
    focusPoint.value = [result.city.longitude, result.city.latitude]
    checkInPhase.value = 'success'
  } catch (error) {
    checkInError.value = normalizeError(error)
    checkInPhase.value = 'error'
  }
}

function closeCheckIn() {
  checkInPhase.value = 'idle'
  checkInError.value = null
  manualError.value = null
}

function openCheckedInArchive() {
  const city = overview.value.visited_cities.find(
    (item) => item.adcode === checkInPreview.value?.adcode,
  )
  closeCheckIn()
  if (city) void selectCity(city)
}

async function selectCity(city: VisitedCity) {
  focusPoint.value = [city.longitude, city.latitude]
  selectedCity.value = city
  cityMemoryDetail.value = null
  cityMemoryError.value = null
  cityMediaTasks.value = []
  mediaTaskError.value = null
  cityMemoryPhase.value = 'loading'
  const [detailResult, tasksResult] = await Promise.allSettled([
    getCityMemories(city.adcode),
    getCityMediaTasks(city.adcode),
  ])
  if (selectedCity.value?.adcode !== city.adcode) return
  if (detailResult.status === 'rejected') {
    cityMemoryError.value = normalizeError(detailResult.reason)
    cityMemoryPhase.value = 'error'
    return
  }
  cityMemoryDetail.value = detailResult.value
  cityMemoryPhase.value = 'ready'
  if (tasksResult.status === 'fulfilled') {
    cityMediaTasks.value = tasksResult.value.items
  } else {
    mediaTaskError.value = normalizeError(tasksResult.reason)
  }
}

function closeCityMemory() {
  selectedCity.value = null
  cityMemoryDetail.value = null
  cityMemoryError.value = null
  cityMediaTasks.value = []
  mediaTaskError.value = null
}

function openXiaoxi() {
  selectedCity.value = null
  selectView('journeys')
}

function askXiaoxiAboutCity(city: VisitedCity) {
  const latestDate = cityMemoryDetail.value?.memories[0]?.occurred_at.slice(
    0,
    10,
  )
  agentCity.value = city.adcode
  openStoryWorkspace(city.adcode, latestDate)
}

function openStoryWorkspace(cityAdcode = agentCity.value, startDate?: string) {
  closeCityMemory()
  void router.push({
    path: viewPaths.memories,
    query: {
      compose: 'story',
      city: cityAdcode,
      ...(startDate ? { date: startDate } : {}),
    },
  })
}

function openMemoryComposer(city: VisitedCity) {
  memoryComposerCity.value = city
  memoryComposerMode.value = 'create'
  memoryTarget.value = null
  memoryComposerPhase.value = 'editing'
  memoryDraft.value = null
  memoryPreview.value = null
  memoryError.value = null
}

function openMemoryEditor(memory: CityMemoryItem) {
  if (!selectedCity.value) return
  memoryComposerCity.value = selectedCity.value
  memoryComposerMode.value = 'edit'
  memoryTarget.value = memory
  memoryComposerPhase.value = 'editing'
  memoryDraft.value = null
  memoryPreview.value = null
  memoryError.value = null
}

async function closeMemoryComposer() {
  if (memoryDirty.value && !(await confirmDiscard())) return
  memoryDirty.value = false
  memoryComposerCity.value = null
  memoryTarget.value = null
  memoryDraft.value = null
  memoryPreview.value = null
  memoryError.value = null
}

async function previewMemory(input: NewMemoryInput) {
  if (!memoryComposerCity.value) return
  memoryError.value = null
  memoryDraft.value = {
    username: getOwnerUsername(),
    client_request_id: crypto.randomUUID(),
    ...input,
  }
  try {
    if (memoryComposerMode.value === 'edit') {
      if (!memoryTarget.value) {
        memoryError.value = localError(
          'MEMORY_CONTEXT_LOST',
          '找不到要修改的记忆。',
          false,
        )
        memoryComposerPhase.value = 'error'
        return
      }
      memoryPreview.value = await previewCityMemoryUpdate(
        memoryComposerCity.value.adcode,
        memoryTarget.value.id,
        memoryDraft.value,
      )
    } else {
      memoryPreview.value = await previewCityMemory(
        memoryComposerCity.value.adcode,
        memoryDraft.value,
      )
    }
    memoryComposerPhase.value = 'preview'
  } catch (error) {
    memoryError.value = normalizeError(error)
    memoryComposerPhase.value = 'error'
  }
}

async function refreshMemoryViews(adcode: string) {
  overview.value = await getMapOverview()
  if (selectedCity.value?.adcode === adcode) {
    const [detail, tasks] = await Promise.all([
      getCityMemories(adcode),
      getCityMediaTasks(adcode),
    ])
    cityMemoryDetail.value = detail
    cityMediaTasks.value = tasks.items
    mediaTaskError.value = null
    selectedCity.value = cityMemoryDetail.value.city
  }
}

async function confirmMemory() {
  if (!memoryComposerCity.value || !memoryDraft.value) {
    memoryError.value = localError(
      'MEMORY_CONTEXT_LOST',
      '记忆编辑上下文已失效，请重新填写。',
      false,
    )
    memoryComposerPhase.value = 'error'
    return
  }

  memoryComposerPhase.value = 'saving'
  try {
    if (memoryComposerMode.value === 'edit') {
      if (!memoryTarget.value) {
        memoryError.value = localError(
          'MEMORY_CONTEXT_LOST',
          '找不到要修改的记忆。',
          false,
        )
        memoryComposerPhase.value = 'error'
        return
      }
      await confirmCityMemoryUpdate(
        memoryComposerCity.value.adcode,
        memoryTarget.value.id,
        memoryDraft.value,
      )
    } else {
      await confirmCityMemory(
        memoryComposerCity.value.adcode,
        memoryDraft.value,
      )
    }
    await refreshMemoryViews(memoryComposerCity.value.adcode)
    memoryComposerPhase.value = 'success'
  } catch (error) {
    memoryError.value = normalizeError(error)
    memoryComposerPhase.value = 'error'
  }
}

function editMemoryDraft() {
  memoryError.value = null
  memoryComposerPhase.value = 'editing'
}

async function openMemoryDelete(memory: CityMemoryItem) {
  if (!selectedCity.value) return
  memoryDeleteCity.value = selectedCity.value
  memoryDeleteTarget.value = memory
  memoryDeletePhase.value = 'loading'
  memoryDeletePreview.value = null
  memoryDeleteError.value = null
  memoryDeleteDraft.value = {
    username: getOwnerUsername(),
    client_request_id: crypto.randomUUID(),
  }
  try {
    memoryDeletePreview.value = await previewCityMemoryDelete(
      selectedCity.value.adcode,
      memory.id,
      memoryDeleteDraft.value,
    )
    memoryDeletePhase.value = 'preview'
  } catch (error) {
    memoryDeleteError.value = normalizeError(error)
    memoryDeletePhase.value = 'error'
  }
}

function closeMemoryDelete() {
  memoryDeleteCity.value = null
  memoryDeleteTarget.value = null
  memoryDeleteDraft.value = null
  memoryDeletePreview.value = null
  memoryDeleteError.value = null
}

async function confirmMemoryDelete() {
  if (
    !memoryDeleteCity.value ||
    !memoryDeleteTarget.value ||
    !memoryDeleteDraft.value
  ) {
    memoryDeleteError.value = localError(
      'MEMORY_CONTEXT_LOST',
      '删除确认上下文已失效，请重新选择记忆。',
      false,
    )
    memoryDeletePhase.value = 'error'
    return
  }
  memoryDeletePhase.value = 'deleting'
  try {
    await confirmCityMemoryDelete(
      memoryDeleteCity.value.adcode,
      memoryDeleteTarget.value.id,
      memoryDeleteDraft.value,
    )
    await refreshMemoryViews(memoryDeleteCity.value.adcode)
    memoryDeletePhase.value = 'success'
  } catch (error) {
    memoryDeleteError.value = normalizeError(error)
    memoryDeletePhase.value = 'error'
  }
}

async function openMediaDelete(
  memoryId: string,
  asset: MemoryMediaAsset | MediaTaskItem,
) {
  if (!selectedCity.value) return
  const assetId = 'asset_id' in asset ? asset.asset_id : asset.id
  mediaDeleteCity.value = selectedCity.value
  mediaDeleteTarget.value = { memoryId, assetId }
  mediaDeletePhase.value = 'loading'
  mediaDeletePreview.value = null
  mediaDeleteError.value = null
  mediaDeleteDraft.value = {
    username: getOwnerUsername(),
    client_request_id: crypto.randomUUID(),
  }
  try {
    mediaDeletePreview.value = await previewMediaDelete(
      selectedCity.value.adcode,
      memoryId,
      assetId,
      mediaDeleteDraft.value,
    )
    mediaDeletePhase.value = 'preview'
  } catch (error) {
    mediaDeleteError.value = normalizeError(error)
    mediaDeletePhase.value = 'error'
  }
}

function closeMediaDelete() {
  mediaDeleteCity.value = null
  mediaDeleteTarget.value = null
  mediaDeleteDraft.value = null
  mediaDeletePreview.value = null
  mediaDeleteError.value = null
}

async function confirmSelectedMediaDelete() {
  if (
    !mediaDeleteCity.value ||
    !mediaDeleteTarget.value ||
    !mediaDeleteDraft.value
  ) {
    mediaDeleteError.value = localError(
      'MEDIA_DELETE_CONTEXT_LOST',
      '媒体删除上下文已失效，请重新选择文件。',
      false,
    )
    mediaDeletePhase.value = 'error'
    return
  }
  mediaDeletePhase.value = 'deleting'
  try {
    await confirmMediaDelete(
      mediaDeleteCity.value.adcode,
      mediaDeleteTarget.value.memoryId,
      mediaDeleteTarget.value.assetId,
      mediaDeleteDraft.value,
    )
    await refreshMemoryViews(mediaDeleteCity.value.adcode)
    mediaDeletePhase.value = 'success'
  } catch (error) {
    mediaDeleteError.value = normalizeError(error)
    mediaDeletePhase.value = 'error'
  }
}

async function retryMediaTask(task: MediaTaskItem) {
  const city = selectedCity.value
  if (!city || mediaTaskBusyId.value) return
  mediaTaskBusyId.value = task.asset_id
  mediaTaskError.value = null
  try {
    await completeMediaUpload(city.adcode, task.memory_id, task.asset_id)
    let ready = false
    for (let attempt = 0; attempt < 80; attempt += 1) {
      if (selectedCity.value?.adcode !== city.adcode) return
      if (attempt > 0) await wait(1500)
      const status = await getMediaProcessingStatus(
        city.adcode,
        task.memory_id,
        task.asset_id,
      )
      if (status.status === 'ready') {
        ready = true
        break
      }
      if (status.status === 'failed') {
        throw new ApiClientError({
          code: status.failure_code ?? 'MEDIA_PROCESSING_ERROR',
          message: status.failure_message ?? '媒体重新处理失败。',
          details: {
            asset_id: status.asset_id,
            scan_status: status.scan_status,
          },
          retryable: status.retryable,
        })
      }
    }
    if (!ready) {
      throw new ApiClientError({
        code: 'MEDIA_PROCESSING_TIMEOUT',
        message: '媒体仍在处理中，可以稍后再次查看。',
        details: { asset_id: task.asset_id },
        retryable: true,
      })
    }
    await refreshMemoryViews(city.adcode)
  } catch (error) {
    mediaTaskError.value = normalizeError(error)
  } finally {
    mediaTaskBusyId.value = null
  }
}

async function openImageStyle(memory: CityMemoryItem, asset: MemoryMediaAsset) {
  if (!selectedCity.value || asset.kind !== 'photo') return
  imageStylePollVersion += 1
  imageStyleCity.value = selectedCity.value
  imageStyleMemory.value = memory
  imageStyleAsset.value = asset
  imageStyleCatalog.value = null
  imageStyleDraft.value = null
  imageStylePreview.value = null
  imageStyleJob.value = null
  imageStyleError.value = null
  imageStylePhase.value = 'loading'
  try {
    imageStyleCatalog.value = await getImageStyles()
    imageStylePhase.value = 'editing'
  } catch (error) {
    imageStyleError.value = normalizeError(error)
    imageStylePhase.value = 'error'
  }
}

function closeImageStyle() {
  imageStylePollVersion += 1
  imageStyleCity.value = null
  imageStyleMemory.value = null
  imageStyleAsset.value = null
  imageStyleCatalog.value = null
  imageStyleDraft.value = null
  imageStylePreview.value = null
  imageStyleJob.value = null
  imageStyleError.value = null
}

async function previewSelectedImageStyle(draft: {
  style_id: string
  prompt: string
  negative_prompt: string | null
  preservation_level: 'balanced' | 'high'
  caption_mode: 'none' | 'travel_stamp'
  caption_layout: 'archive_band' | 'postcard_corner' | 'vertical_stamp'
  caption_palette: 'coral' | 'forest' | 'ink'
  caption_font_style: 'sans' | 'serif'
  companion_enabled: boolean
  companion_position: 'left' | 'right'
  companion_scale: 'small' | 'medium' | 'large'
}) {
  if (!imageStyleAsset.value) return
  imageStyleError.value = null
  imageStyleDraft.value = {
    username: getOwnerUsername(),
    client_request_id: crypto.randomUUID(),
    source_asset_id: imageStyleAsset.value.id,
    ...draft,
  }
  try {
    imageStylePreview.value = await previewImageJob(imageStyleDraft.value)
    imageStylePhase.value = 'preview'
  } catch (error) {
    imageStyleError.value = normalizeError(error)
    imageStylePhase.value = 'error'
  }
}

function editImageStyle() {
  imageStylePollVersion += 1
  imageStylePreview.value = null
  imageStyleJob.value = null
  imageStyleError.value = null
  imageStylePhase.value = imageStyleCatalog.value ? 'editing' : 'loading'
}

async function confirmImageStyle() {
  if (!imageStyleDraft.value) {
    imageStyleError.value = localError(
      'IMAGE_JOB_CONTEXT_LOST',
      '图片生成上下文已失效，请重新选择风格。',
      false,
    )
    imageStylePhase.value = 'error'
    return
  }
  const pollVersion = ++imageStylePollVersion
  imageStylePhase.value = 'creating'
  imageStyleError.value = null
  try {
    const created = await createImageJob({ ...imageStyleDraft.value, allow_source_processing: true })
    if (pollVersion !== imageStylePollVersion) return
    imageStyleJob.value = created.job
    imageStylePhase.value = 'processing'
    for (let attempt = 0; attempt < 150; attempt += 1) {
      if (pollVersion !== imageStylePollVersion) return
      if (attempt > 0) await wait(2000)
      const job = await getImageJob(created.job.id)
      if (pollVersion !== imageStylePollVersion) return
      imageStyleJob.value = job
      if (job.status === 'succeeded') {
        imageStylePhase.value = 'success'
        return
      }
      if (job.status === 'failed' || job.status === 'unknown') {
        throw new ApiClientError({
          code: job.failure_code ?? 'IMAGE_GENERATION_ERROR',
          message: job.failure_message ?? '图片生成失败。',
          details: { job_id: job.id, provider: job.provider },
          retryable: job.retryable,
        })
      }
    }
    throw new ApiClientError({
      code: 'IMAGE_GENERATION_TIMEOUT',
      message: '图片仍在生成，可以稍后重新查询任务。',
      details: { job_id: created.job.id },
      retryable: true,
    })
  } catch (error) {
    if (pollVersion !== imageStylePollVersion) return
    imageStyleError.value = normalizeError(error)
    imageStylePhase.value = 'error'
  }
}

function openMediaUpload(memory: CityMemoryItem) {
  if (!selectedCity.value) return
  mediaUploadPollVersion += 1
  mediaUploadAbortController?.abort()
  mediaUploadAbortController = null
  mediaUploadCity.value = selectedCity.value
  mediaUploadMemory.value = memory
  mediaUploadPhase.value = 'selecting'
  mediaUploadFile.value = null
  mediaUploadDraft.value = null
  mediaUploadPreview.value = null
  mediaUploadIntent.value = null
  mediaUploadTransferred.value = false
  mediaUploadCompleted.value = false
  mediaUploadError.value = null
  mediaUploadProgress.value = { loaded: 0, total: 0, percent: 0 }
}

function closeMediaUpload() {
  mediaUploadPollVersion += 1
  mediaUploadAbortController?.abort()
  mediaUploadAbortController = null
  mediaUploadCity.value = null
  mediaUploadMemory.value = null
  mediaUploadFile.value = null
  mediaUploadDraft.value = null
  mediaUploadPreview.value = null
  mediaUploadIntent.value = null
  mediaUploadTransferred.value = false
  mediaUploadCompleted.value = false
  mediaUploadError.value = null
  mediaUploadProgress.value = { loaded: 0, total: 0, percent: 0 }
}

async function previewSelectedMedia(file: File) {
  if (!mediaUploadCity.value || !mediaUploadMemory.value) return
  mediaUploadFile.value = file
  mediaUploadError.value = null
  mediaUploadIntent.value = null
  mediaUploadTransferred.value = false
  mediaUploadCompleted.value = false
  mediaUploadProgress.value = { loaded: 0, total: file.size, percent: 0 }
  mediaUploadDraft.value = {
    username: getOwnerUsername(),
    client_request_id: crypto.randomUUID(),
    kind: file.type.startsWith('image/') ? 'photo' : 'vlog',
    filename: file.name,
    mime_type: file.type || 'application/octet-stream',
    byte_size: file.size,
    visibility: 'private',
  }
  try {
    mediaUploadPreview.value = await previewMediaUpload(
      mediaUploadCity.value.adcode,
      mediaUploadMemory.value.id,
      mediaUploadDraft.value,
    )
    mediaUploadPhase.value = 'preview'
  } catch (error) {
    mediaUploadError.value = normalizeError(error)
    mediaUploadPhase.value = 'error'
  }
}

function editMediaSelection() {
  mediaUploadPollVersion += 1
  mediaUploadAbortController?.abort()
  mediaUploadAbortController = null
  mediaUploadPhase.value = 'selecting'
  mediaUploadPreview.value = null
  mediaUploadError.value = null
  mediaUploadDraft.value = null
  mediaUploadIntent.value = null
  mediaUploadTransferred.value = false
  mediaUploadCompleted.value = false
  mediaUploadProgress.value = { loaded: 0, total: 0, percent: 0 }
}

function cancelMediaUpload() {
  mediaUploadPollVersion += 1
  mediaUploadAbortController?.abort()
  mediaUploadAbortController = null
  mediaUploadTransferred.value = false
  mediaUploadCompleted.value = false
  mediaUploadError.value = null
  mediaUploadProgress.value = {
    loaded: 0,
    total: mediaUploadFile.value?.size ?? 0,
    percent: 0,
  }
  mediaUploadPhase.value = mediaUploadPreview.value ? 'preview' : 'selecting'
}

function wait(milliseconds: number): Promise<void> {
  return new Promise((resolve) => window.setTimeout(resolve, milliseconds))
}

async function waitForMediaReady(
  adcode: string,
  memoryId: string,
  assetId: string,
  pollVersion: number,
): Promise<boolean> {
  for (let attempt = 0; attempt < 80; attempt += 1) {
    if (pollVersion !== mediaUploadPollVersion) return false
    if (attempt > 0) await wait(1500)
    if (pollVersion !== mediaUploadPollVersion) return false
    const status = await getMediaProcessingStatus(adcode, memoryId, assetId)
    if (status.status === 'ready') return true
    if (status.status === 'failed') {
      throw new ApiClientError({
        code: status.failure_code ?? 'MEDIA_PROCESSING_ERROR',
        message:
          status.failure_message ??
          '媒体安全处理失败，请重新选择文件或稍后重试。',
        details: { asset_id: status.asset_id, scan_status: status.scan_status },
        retryable: status.retryable,
      })
    }
  }
  throw new ApiClientError({
    code: 'MEDIA_PROCESSING_TIMEOUT',
    message: '媒体仍在处理中，可以稍后重试查询。',
    details: { asset_id: assetId },
    retryable: true,
  })
}

async function confirmMediaUpload() {
  if (
    !mediaUploadCity.value ||
    !mediaUploadMemory.value ||
    !mediaUploadFile.value ||
    !mediaUploadDraft.value
  ) {
    mediaUploadError.value = localError(
      'MEDIA_UPLOAD_CONTEXT_LOST',
      '上传上下文已失效，请重新选择文件。',
      false,
    )
    mediaUploadPhase.value = 'error'
    return
  }
  mediaUploadPhase.value = 'uploading'
  mediaUploadError.value = null
  mediaUploadProgress.value = mediaUploadTransferred.value
    ? {
        loaded: mediaUploadFile.value.size,
        total: mediaUploadFile.value.size,
        percent: 100,
      }
    : { loaded: 0, total: mediaUploadFile.value.size, percent: 0 }
  const pollVersion = ++mediaUploadPollVersion
  try {
    if (!mediaUploadCompleted.value) {
      if (!mediaUploadIntent.value) {
        mediaUploadIntent.value = await createMediaUploadIntent(
          mediaUploadCity.value.adcode,
          mediaUploadMemory.value.id,
          mediaUploadDraft.value,
        )
        if (pollVersion !== mediaUploadPollVersion) return
      }
      if (!mediaUploadTransferred.value) {
        const uploadController = new AbortController()
        mediaUploadAbortController = uploadController
        try {
          await uploadMediaFile(
            mediaUploadIntent.value,
            mediaUploadFile.value,
            {
              signal: uploadController.signal,
              onProgress: (progress) => {
                if (pollVersion === mediaUploadPollVersion)
                  mediaUploadProgress.value = progress
              },
            },
          )
        } finally {
          if (mediaUploadAbortController === uploadController) {
            mediaUploadAbortController = null
          }
        }
        if (pollVersion !== mediaUploadPollVersion) return
        mediaUploadTransferred.value = true
      }
      await completeMediaUpload(
        mediaUploadCity.value.adcode,
        mediaUploadMemory.value.id,
        mediaUploadIntent.value.asset_id,
      )
      if (pollVersion !== mediaUploadPollVersion) return
      mediaUploadCompleted.value = true
    }
    const intent = mediaUploadIntent.value
    if (!intent) {
      throw new ApiClientError({
        code: 'MEDIA_UPLOAD_CONTEXT_LOST',
        message: '上传任务信息已失效，请重新选择文件。',
        details: {},
        retryable: false,
      })
    }
    mediaUploadPhase.value = 'processing'
    const ready = await waitForMediaReady(
      mediaUploadCity.value.adcode,
      mediaUploadMemory.value.id,
      intent.asset_id,
      pollVersion,
    )
    if (!ready) return
    await refreshMemoryViews(mediaUploadCity.value.adcode)
    mediaUploadPhase.value = 'success'
  } catch (error) {
    if (pollVersion !== mediaUploadPollVersion) return
    mediaUploadCompleted.value = false
    mediaUploadError.value = normalizeError(error)
    mediaUploadPhase.value = 'error'
  }
}
</script>

<template>
  <div class="app-shell">
    <ProductHeader
      :active-view="activeView"
      :connected="apiConnected"
      @select="selectView"
      @connect="openAccount"
      @xiaoxi="openXiaoxi"
    />
    <DiscoverHomeView
      v-if="
        activeView === 'discover' || (!hasSession && !sessionExpired && activeView !== 'profile')
      "
      :connected="apiConnected"
      :cover="previewCover"
      :stats="overview.stats"
      @plan="startDiscoveryPlan"
      @map="selectView('map')"
      @stories="selectView('memories')"
      @connect="connectionOpen = true"
    />

    <MapHomeView
      v-show="!isAccountMode || hasSession"
      v-else-if="activeView === 'map'"
      :overview="overview"
      :api-connected="apiConnected"
      :focus-point="focusPoint"
      :check-in-busy="checkInBusy"
      @open-xiaoxi="openXiaoxi"
      @open-stories="selectView('memories')"
      @request-check-in="startCheckIn"
      @manual-check-in="openManualCitySearch"
      @search-poi="openPoiSearch"
      @select-city="selectCity"
    />
    <JourneyPlannerView
      v-show="!isAccountMode || hasSession"
      v-else-if="activeView === 'journeys' && routeToolsOpen"
      :overview="overview"
      @back="routeToolsOpen = false"
    />
    <TripMemoriesView
      v-show="!isAccountMode || hasSession"
      v-else-if="tripMemoryId"
      :key="tripMemoryId"
      :trip-id="tripMemoryId"
      :initial-run-id="typeof route.query.run === 'string' ? route.query.run : undefined"
      :initial-record-id="typeof route.query.record === 'string' ? route.query.record : undefined"
      :confirm-leave="confirmDiscard"
      :inert="discardOpen || undefined"
      @back="selectView('profile')"
      @dirty-change="memoryDirty=$event"
      @changed="loadOverview"
      @story-opened="router.replace({path:viewPaths.memories,query:{trip:tripMemoryId,run:$event}})"
    />
    <MemoryLibraryView
      v-show="!isAccountMode || hasSession"
      v-else-if="activeView === 'memories' && !storyWorkspaceOpen"
      :overview="overview"
      @map="selectView('map')"
      @compose="openStoryWorkspace()"
      @trips="selectView('profile')"
      @select-city="selectCity"
      @manual-check-in="openManualCitySearch"
      @studio="selectView('studio')"
    />
    <AgentWorkspace
      v-show="!isAccountMode || hasSession"
      v-else-if="activeView === 'journeys' || storyWorkspaceOpen"
      :key="workspaceRenderKey"
      :inert="discardOpen || undefined"
      :initial-run-id="
        typeof route.query.run === 'string' ? route.query.run : undefined
      "
      :confirm-leave="confirmDiscard"
      :navigate-kind="navigateWorkspaceKind"
      @dirty-change="agentDirty = $event"
      :initial-kind="activeView === 'memories' ? 'story' : 'plan'"
      :initial-city="storyCity"
      :archive-cities="overview.visited_cities"
      :initial-date="
        typeof route.query.date === 'string' ? route.query.date : undefined
      "
      :initial-intent="
        activeView === 'journeys' && !route.query.run && !route.query.city
          ? agentIntent
          : null
      "
      @back="selectView(activeView === 'memories' ? 'memories' : 'discover')"
      @memories="selectView('memories')"
      @connect="connectionOpen = true"
      @route-tools="openRouteTools"
      @run-created="syncCreatedRun"
      @trip-memories="openTripMemories"
    />
    <ImageStudioView
      v-show="!isAccountMode || hasSession"
      v-else-if="activeView === 'studio'"
      @back="selectView('map')"
      @memories="selectView('memories')"
    />
    <AccountHomeView
      v-show="!isAccountMode || hasSession"
      v-else-if="activeView === 'profile'"
      :overview="overview"
      :connected="apiConnected"
      :has-session="hasSession"
      :refreshing="overviewBusy"
      @connect="connectionOpen = true"
      @refresh="loadOverview"
      @select="selectView"
      @open-run="openRecentRun"
      @open-run-id="router.push({path:viewPaths.journeys,query:{run:$event}})"
      @trip-memories="openTripMemories"
    />
    <EmptyView v-else :view="activeView" @back="activeView = 'map'" />

    <DiscoverHomeView v-if="isAccountMode && sessionExpired && !hasSession && activeView !== 'discover'" :connected="false" :stats="emptyOverview.stats" @plan="connectionOpen=true" @map="connectionOpen=true" @stories="connectionOpen=true" @connect="connectionOpen=true" />

    <AppNavigation
      mode="mobile"
      :active-view="activeView"
      @select="selectView"
    />

    <Transition name="dialog">
      <CheckInDialog
        v-if="(checkInPhase !== 'idle') && (!isAccountMode || hasSession)"
        :phase="checkInPhase"
        :preview="checkInPreview"
        :error="checkInError"
        :location-mode="locationMode"
        :manual-results="manualResults"
        :manual-busy="manualBusy"
        :manual-error="manualError"
        @cancel="closeCheckIn"
        @confirm="confirmCurrentCity"
        @retry="startCheckIn"
        @use-ip="useIpCity"
        @open-manual="openManualCitySearch"
        @search-manual="searchManualCity"
        @select-manual="selectManualCity"
        @open-archive="openCheckedInArchive"
      />
    </Transition>

    <Transition name="dialog">
      <PoiSearchDialog
        v-if="(poiSearchOpen) && (!isAccountMode || hasSession)"
        :cities="overview.visited_cities"
        :phase="poiSearchPhase"
        :result="poiSearchResult"
        :error="poiSearchError"
        @close="closePoiSearch"
        @search="searchCityPois"
      />
    </Transition>

    <Transition name="panel">
      <div
        v-if="(selectedCity) && (!isAccountMode || hasSession)"
        class="city-archive-layer"
        @click.self="closeCityMemory"
      >
        <CityMemoryPanel
          :city="selectedCity"
          :suspended="
            !!memoryComposerCity ||
            !!memoryDeleteCity ||
            !!mediaDeleteCity ||
            !!mediaUploadCity ||
            !!imageStyleCity ||
            discardOpen
          "
          :phase="cityMemoryPhase"
          :detail="cityMemoryDetail"
          :error="cityMemoryError"
          :media-tasks="cityMediaTasks"
          :media-task-busy-id="mediaTaskBusyId"
          :media-task-error="mediaTaskError"
          @close="closeCityMemory"
          @retry="selectCity(selectedCity)"
          @ask-xiaoxi="askXiaoxiAboutCity"
          @create-memory="openMemoryComposer"
          @edit-memory="openMemoryEditor"
          @delete-memory="openMemoryDelete"
          @upload-media="openMediaUpload"
          @retry-media="retryMediaTask"
          @delete-media="openMediaDelete"
          @style-photo="openImageStyle"
        />
      </div>
    </Transition>
    <AccountAccessPanel v-if="connectionOpen && isAccountMode" :return-label="pendingView ? '你的私人旅行档案' : undefined" :session-expired="sessionExpired" @close="closeConnection" @connected="onConnected" @disconnected="reloadDisconnected" />
    <ConnectionPanel
      v-if="connectionOpen && !isAccountMode"
      :return-label="
        pendingView
          ? {
              journeys: '行程规划',
              memories: '旅行记忆与故事',
              map: '旅行足迹',
              studio: '影像创作',
              discover: '旅行发现',
              profile: '我的档案',
            }[pendingView]
          : undefined
      "
      @close="closeConnection"
      @connected="onConnected"
      @disconnected="reloadDisconnected"
    />

    <Transition name="dialog">
      <MediaUploadDialog
        v-if="(mediaUploadCity && mediaUploadMemory) && (!isAccountMode || hasSession)"
        :city="mediaUploadCity"
        :memory="mediaUploadMemory"
        :phase="mediaUploadPhase"
        :file="mediaUploadFile"
        :preview="mediaUploadPreview"
        :upload-progress="mediaUploadProgress"
        :error="mediaUploadError"
        @cancel="closeMediaUpload"
        @preview="previewSelectedMedia"
        @confirm="confirmMediaUpload"
        @cancel-upload="cancelMediaUpload"
        @retry="confirmMediaUpload"
        @edit="editMediaSelection"
      />
    </Transition>

    <Transition name="dialog">
      <ImageStyleDialog
        v-if="(imageStyleCity && imageStyleMemory && imageStyleAsset) && (!isAccountMode || hasSession)"
        :city="imageStyleCity"
        :memory="imageStyleMemory"
        :asset="imageStyleAsset"
        :catalog="imageStyleCatalog"
        :phase="imageStylePhase"
        :preview="imageStylePreview"
        :job="imageStyleJob"
        :error="imageStyleError"
        @close="closeImageStyle"
        @preview="previewSelectedImageStyle"
        @confirm="confirmImageStyle"
        @edit="editImageStyle"
      />
    </Transition>

    <Transition name="dialog">
      <MediaDeleteDialog
        v-if="mediaDeleteCity && (!isAccountMode || hasSession)"
        :city="mediaDeleteCity"
        :phase="mediaDeletePhase"
        :preview="mediaDeletePreview"
        :error="mediaDeleteError"
        @cancel="closeMediaDelete"
        @confirm="confirmSelectedMediaDelete"
      />
    </Transition>

    <Transition name="dialog">
      <MemoryComposerDialog
        v-if="(memoryComposerCity) && (!isAccountMode || hasSession)"
        :key="`${memoryComposerMode}:${memoryTarget?.id ?? 'new'}`"
        :city="memoryComposerCity"
        :mode="memoryComposerMode"
        :initial-memory="memoryTarget"
        :inert="discardOpen || undefined"
        @dirty-change="memoryDirty = $event"
        :phase="memoryComposerPhase"
        :preview="memoryPreview"
        :error="memoryError"
        @cancel="closeMemoryComposer"
        @preview="previewMemory"
        @confirm="confirmMemory"
        @edit="editMemoryDraft"
      />
    </Transition>

    <Transition name="dialog">
      <MemoryDeleteDialog
        v-if="memoryDeleteCity && memoryDeleteTarget && (!isAccountMode || hasSession)"
        :city="memoryDeleteCity"
        :phase="memoryDeletePhase"
        :preview="memoryDeletePreview"
        :error="memoryDeleteError"
        @cancel="closeMemoryDelete"
        @confirm="confirmMemoryDelete"
      />
    </Transition>
    <UnsavedChangesDialog
      v-if="discardOpen"
      @stay="decideDiscard(false)"
      @discard="decideDiscard(true)"
    />
  </div>
</template>
