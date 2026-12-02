<template>
  <div class="page-shell">
    <PageBanner
      :title="`文档 · ${kbName || ('KB #' + kbId)}`"
      subtitle="上传 PDF / Word / Markdown 等文档，系统将异步解析并写入向量库。"
      eyebrow="知识库"
      :icon="FolderOpened"
    >
      <template #actions>
        <el-button round @click="goBack">返回知识库</el-button>
        <template v-if="canManage && !kbLocked">
          <el-input-number v-model="chunkSize" :min="100" :max="2000" size="small" />
          <el-input-number v-model="chunkOverlap" :min="0" :max="500" size="small" title="重叠" />
          <el-upload :http-request="upload" :show-file-list="false" multiple :disabled="uploading || networkPaused">
            <el-button type="primary" round :loading="uploading">上传文档</el-button>
          </el-upload>
        </template>
      </template>
    </PageBanner>

    <el-card class="page-panel" shadow="never">
    <el-alert
      v-if="kbLocked"
      type="warning"
      :closable="false"
      show-icon
      title="该知识库因会员到期已锁定"
      description="数据不会删除，续费会员后自动解锁。"
      style="margin-bottom:8px"
    />

    <el-alert
      v-if="networkPaused"
      type="warning"
      :closable="false"
      show-icon
      class="net-alert"
      :title="online ? '网络已恢复，可继续或取消当前任务' : '网络已断开，上传/解析进度已暂停'"
      :description="pauseHint"
    />

    <div v-if="progress.visible" class="upload-progress" :class="{ 'is-paused': networkPaused }">
      <div class="upload-progress__left">{{ progress.loadedText }}/{{ progress.totalText }}</div>
      <div class="upload-progress__right">
        <div class="upload-progress__meta">
          <span v-if="networkPaused" class="upload-progress__paused">已暂停</span>
          <span v-else-if="isMember" class="upload-progress__boost">急速上传中</span>
          <span>{{ progress.speedText }}</span>
          <span>剩余数量：{{ progress.remaining }}</span>
        </div>
        <div class="upload-progress__track">
          <div class="upload-progress__bar" :style="{ width: progress.percent + '%' }" />
        </div>
      </div>
    </div>

    <div v-if="parseProgress.visible" class="upload-progress" :class="{ 'is-paused': networkPaused }">
      <div class="upload-progress__left">{{ parseProgress.label }}</div>
      <div class="upload-progress__right">
        <div class="upload-progress__meta">
          <span v-if="networkPaused" class="upload-progress__paused">已暂停</span>
          <span v-else-if="isMember" class="upload-progress__boost">急速解析中</span>
          <span>{{ parseProgress.percent }}%</span>
          <span>剩余数量：{{ parseProgress.remaining }}</span>
        </div>
        <div class="upload-progress__track">
          <div class="upload-progress__bar upload-progress__bar--parse" :style="{ width: parseProgress.percent + '%' }" />
        </div>
      </div>
    </div>

    <div v-if="networkPaused" class="net-actions">
      <el-button type="primary" round :disabled="!online" :loading="resuming" @click="continuePaused">
        继续
      </el-button>
      <el-button round @click="cancelPaused">取消</el-button>
      <span v-if="!online" class="net-actions__tip">请先恢复网络后再点继续</span>
    </div>

    <el-table :data="items" v-loading="loading">
      <el-table-column prop="filename" label="文件名" show-overflow-tooltip />
      <el-table-column label="大小" width="100">
        <template #default="{ row }">{{ formatSize(row.file_size) }}</template>
      </el-table-column>
      <el-table-column label="状态" width="160">
        <template #default="{ row }">
          <div v-if="row.status === 'pending'" class="row-parse">
            <el-tag type="warning">解析中 {{ row.parse_progress || 0 }}%</el-tag>
            <div class="row-parse__track">
              <div class="row-parse__bar" :style="{ width: (row.parse_progress || 0) + '%' }" />
            </div>
          </div>
          <el-tag v-else :type="statusType(row.status)">{{ statusLabel(row.status) }}</el-tag>
        </template>
      </el-table-column>
      <el-table-column label="锁定" width="90">
        <template #default="{ row }">
          <el-tag v-if="row.membership_locked" size="small" type="danger">已锁定</el-tag>
          <span v-else>—</span>
        </template>
      </el-table-column>
      <el-table-column prop="created_at" label="上传时间" width="180" />
      <el-table-column prop="error_message" label="失败原因" show-overflow-tooltip />
      <el-table-column label="操作" width="200" fixed="right">
        <template #default="{ row }">
          <el-upload
            v-if="canManage && !row.membership_locked && !kbLocked"
            :show-file-list="false"
            :disabled="uploading || networkPaused"
            :http-request="(o) => replaceDoc(row.id, o)"
          >
            <el-button link :disabled="uploading || networkPaused">更新</el-button>
          </el-upload>
          <el-button v-if="canDelete(row)" link type="danger" @click="remove(row.id)">删除</el-button>
        </template>
      </el-table-column>
    </el-table>
    <el-pagination
      v-if="total > pageSize"
      layout="total, prev, pager, next"
      :total="total"
      :page-size="pageSize"
      v-model:current-page="page"
      @current-change="load"
      style="margin-top:12px"
    />
    </el-card>
  </div>
</template>

<script setup>
import { computed, onMounted, onUnmounted, reactive, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { FolderOpened } from '@element-plus/icons-vue'
import PageBanner from '../components/PageBanner.vue'
import http, { formatApiError } from '../api/http'
import { handleMembershipLimit } from '../utils/membershipGate'
import {
  clearPendingUploads,
  isNetworkError,
  listPendingUploads,
  removePendingUpload,
  savePendingUpload,
} from '../utils/pendingUploads'

const router = useRouter()
const NON_MEMBER_EXTRA_MS = 10000
const INTERRUPT_KEY = 'kb_upload_interrupt'

function pausedError() {
  return Object.assign(new Error('paused'), { __paused: true })
}

function goBack() {
  router.push('/app/kbs')
}

const props = defineProps({ kbId: String })
const items = ref([])
const total = ref(0)
const page = ref(1)
const pageSize = 20
const canManage = ref(false)
const myUserId = ref(null)
const kbName = ref('')
const kbLocked = ref(false)
const isMember = ref(false)
const loading = ref(false)
const polling = ref(false)
const uploading = ref(false)
const chunkSize = ref(500)
const chunkOverlap = ref(50)
const queueRemaining = ref(0)
const online = ref(typeof navigator === 'undefined' ? true : navigator.onLine)
const networkPaused = ref(false)
const resuming = ref(false)
const pauseReason = ref('')
const uploadQueue = []
let uploadPumpRunning = false
let timer = null
let lastProgressAt = 0
let lastLoaded = 0
let currentAbort = null
let pausedTask = null
let pollPausedByNetwork = false

const progress = reactive({
  visible: false,
  loaded: 0,
  total: 0,
  percent: 0,
  loadedText: '0 B',
  totalText: '0 B',
  speedText: '0 B/S',
  remaining: 0,
})

const parseProgress = reactive({
  visible: false,
  percent: 0,
  remaining: 0,
  label: '解析中',
  filename: '',
})

const pauseHint = computed(() => {
  if (pauseReason.value) return pauseReason.value
  if (!online.value) return '已暂停等待网络恢复。恢复后可点击「继续」，或「取消」放弃当前未完成上传。'
  return '可点击「继续」重试未完成任务，或「取消」放弃。'
})

function statusLabel(s) {
  return { pending: '待解析', success: '解析成功', failed: '解析失败' }[s] || s
}
function statusType(s) {
  return { pending: 'warning', success: 'success', failed: 'danger' }[s] || 'info'
}
function formatSize(n) {
  const x = Number(n) || 0
  if (x < 1024) return x.toFixed(0) + ' B'
  if (x < 1048576) return (x / 1024).toFixed(2) + ' KB'
  if (x < 1073741824) return (x / 1048576).toFixed(2) + ' MB'
  return (x / 1073741824).toFixed(2) + ' GB'
}

function formatSpeed(bps) {
  const x = Math.max(0, Number(bps) || 0)
  if (x < 1024) return x.toFixed(0) + ' B/S'
  if (x < 1048576) return (x / 1024).toFixed(2) + ' KB/S'
  return (x / 1048576).toFixed(2) + ' MB/S'
}

function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms))
}

function markInterrupt(active) {
  try {
    if (active) {
      sessionStorage.setItem(
        INTERRUPT_KEY,
        JSON.stringify({ kbId: String(props.kbId), at: Date.now() }),
      )
    } else {
      sessionStorage.removeItem(INTERRUPT_KEY)
    }
  } catch {
    /* ignore */
  }
}

function beginProgress(fileSize, remaining) {
  progress.visible = true
  progress.loaded = 0
  progress.total = fileSize || 0
  progress.percent = 0
  progress.loadedText = formatSize(0)
  progress.totalText = formatSize(fileSize || 0)
  progress.speedText = '0 B/S'
  progress.remaining = remaining
  lastProgressAt = Date.now()
  lastLoaded = 0
}

function updateProgress(loaded, totalBytes) {
  const now = Date.now()
  const dt = Math.max(1, now - lastProgressAt) / 1000
  const delta = Math.max(0, loaded - lastLoaded)
  const speed = delta / dt
  progress.loaded = loaded
  progress.total = totalBytes || progress.total
  progress.percent = progress.total ? Math.min(99, Math.round((loaded / progress.total) * 100)) : 0
  progress.loadedText = formatSize(loaded)
  progress.totalText = formatSize(progress.total)
  if (delta > 0) progress.speedText = formatSpeed(speed)
  lastProgressAt = now
  lastLoaded = loaded
}

function finishProgress() {
  progress.percent = 100
  progress.loaded = progress.total
  progress.loadedText = formatSize(progress.total)
  progress.remaining = Math.max(0, queueRemaining.value)
}

function hideProgressSoon() {
  setTimeout(() => {
    if (queueRemaining.value <= 0 && !networkPaused.value) progress.visible = false
  }, 600)
}

async function slowDownIfNeeded(startedAt) {
  if (isMember.value) return
  const endAt = startedAt + NON_MEMBER_EXTRA_MS
  while (Date.now() < endAt) {
    if (networkPaused.value) throw pausedError()
    if (!online.value) {
      await enterNetworkPause('网络已断开，上传已暂停')
      throw pausedError()
    }
    const ratio = Math.min(1, (Date.now() - startedAt) / NON_MEMBER_EXTRA_MS)
    const fakeLoaded = Math.floor(progress.total * (0.15 + ratio * 0.8))
    updateProgress(Math.max(progress.loaded, fakeLoaded), progress.total)
    progress.speedText = formatSpeed((progress.total || 1024 * 100) / 12)
    await sleep(200)
  }
}

function syncParseProgress(list) {
  const pending = (list || []).filter((x) => x.status === 'pending')
  if (!pending.length) {
    if (parseProgress.visible && parseProgress.percent < 100) {
      parseProgress.percent = 100
      setTimeout(() => {
        if (!items.value.some((x) => x.status === 'pending')) parseProgress.visible = false
      }, 500)
    } else {
      parseProgress.visible = false
    }
    parseProgress.remaining = 0
    markInterrupt(uploading.value || networkPaused.value)
    return
  }
  const current = pending[0]
  const avg = Math.round(
    pending.reduce((s, x) => s + (Number(x.parse_progress) || 0), 0) / pending.length,
  )
  parseProgress.visible = true
  parseProgress.remaining = pending.length
  parseProgress.filename = current.filename || ''
  parseProgress.label = current.filename ? `解析 ${current.filename}` : '解析中'
  parseProgress.percent = Math.min(99, Math.max(avg, Number(current.parse_progress) || 0))
  markInterrupt(true)
}

async function load(silent = false) {
  if (!silent) loading.value = true
  try {
    const { data } = await http.get('/documents', {
      params: { kb_id: props.kbId, page: page.value, page_size: pageSize },
    })
    items.value = data.items
    total.value = data.total
    canManage.value = data.can_manage
    kbLocked.value = !!data.membership_locked
    polling.value = data.items.some((x) => x.status === 'pending')
    syncParseProgress(data.items)
  } catch (e) {
    if (isNetworkError(e) && (uploading.value || polling.value || parseProgress.visible)) {
      await enterNetworkPause('网络异常，进度查询已暂停')
      return
    }
    if (!silent) throw e
  } finally {
    if (!silent) loading.value = false
  }
}

async function loadKbName() {
  const { data } = await http.get('/knowledge-bases', { params: { page: 1, page_size: 100 } })
  const kb = data.items.find((x) => String(x.id) === String(props.kbId))
  kbName.value = kb?.name || ''
  if (kb && typeof kb.membership_locked === 'boolean') {
    kbLocked.value = kb.membership_locked
  }
}

function uploadParams() {
  return `kb_id=${props.kbId}&chunk_size=${chunkSize.value}&chunk_overlap=${chunkOverlap.value}`
}

async function enterNetworkPause(reason) {
  pauseReason.value = reason || '网络已断开，任务已暂停'
  networkPaused.value = true
  markInterrupt(true)
  if (currentAbort) {
    try {
      currentAbort.abort()
    } catch {
      /* ignore */
    }
    currentAbort = null
  }
  stopPoll(true)
  progress.speedText = '已暂停'
}

async function waitIfOffline() {
  if (online.value && !networkPaused.value) return
  if (!online.value) {
    await enterNetworkPause('网络已断开，上传已暂停')
  }
  throw pausedError()
}

async function requestWithProgress(method, url, file, pendingId) {
  await waitIfOffline()
  const fd = new FormData()
  fd.append('file', file)
  const startedAt = Date.now()
  beginProgress(file.size || 0, queueRemaining.value)
  markInterrupt(true)

  if (!isMember.value) {
    await slowDownIfNeeded(startedAt)
  }

  const controller = new AbortController()
  currentAbort = controller
  try {
    await http.request({
      url,
      method,
      data: fd,
      signal: controller.signal,
      onUploadProgress: (e) => {
        if (networkPaused.value) return
        const totalBytes = e.total || file.size || progress.total
        updateProgress(e.loaded || 0, totalBytes)
        if (isMember.value) {
          progress.percent = Math.min(99, Math.round(progress.percent * 1.05))
        }
      },
    })
    finishProgress()
    if (pendingId) await removePendingUpload(pendingId)
  } catch (e) {
    if (e?.code === 'ERR_CANCELED' || e?.name === 'CanceledError' || e?.__paused) {
      throw pausedError()
    }
    if (isNetworkError(e) || !online.value) {
      await enterNetworkPause('网络中断，上传已暂停，可在恢复后继续')
      throw pausedError()
    }
    throw e
  } finally {
    if (currentAbort === controller) currentAbort = null
  }
}

function enqueueUpload(taskMeta) {
  queueRemaining.value += 1
  progress.remaining = queueRemaining.value
  uploading.value = true
  markInterrupt(true)
  uploadQueue.push(taskMeta)
  pumpUploadQueue()
}

async function runUploadTask(task) {
  pausedTask = task
  if (!task.pendingId) {
    task.pendingId = `${props.kbId}_${Date.now()}_${Math.random().toString(16).slice(2)}`
  }
  await savePendingUpload({
    id: task.pendingId,
    kbId: props.kbId,
    filename: task.file.name,
    file: task.file,
    mode: task.mode,
    docId: task.docId,
    chunkSize: chunkSize.value,
    chunkOverlap: chunkOverlap.value,
  })

  if (task.mode === 'replace') {
    await requestWithProgress(
      'put',
      `/documents/${task.docId}/replace?chunk_size=${chunkSize.value}&chunk_overlap=${chunkOverlap.value}`,
      task.file,
      task.pendingId,
    )
    ElMessage.success(isMember.value ? '急速更新完成，正在解析' : '已更新，正在重新解析')
  } else {
    await requestWithProgress('post', `/documents/upload?${uploadParams()}`, task.file, task.pendingId)
    ElMessage.success(isMember.value ? '急速上传完成，正在解析' : '已上传，后台异步解析中')
  }
  pausedTask = null
  load()
  startPoll()
}

async function pumpUploadQueue() {
  if (uploadPumpRunning) return
  uploadPumpRunning = true
  while (uploadQueue.length) {
    if (networkPaused.value) break
    const task = uploadQueue.shift()
    progress.remaining = queueRemaining.value
    try {
      await runUploadTask(task)
      queueRemaining.value = Math.max(0, queueRemaining.value - 1)
      progress.remaining = queueRemaining.value
    } catch (e) {
      if (e?.__paused) {
        // 放回队首，等待用户继续
        uploadQueue.unshift(task)
        break
      }
      queueRemaining.value = Math.max(0, queueRemaining.value - 1)
      progress.remaining = queueRemaining.value
      if (!(await handleMembershipLimit(e))) {
        ElMessage.error(formatApiError(e, '上传失败'))
      }
      if (task.pendingId) await removePendingUpload(task.pendingId)
      pausedTask = null
    }
  }
  if (!uploadQueue.length && !networkPaused.value) {
    uploading.value = false
    markInterrupt(polling.value)
    hideProgressSoon()
  }
  uploadPumpRunning = false
}

function upload(option) {
  enqueueUpload({
    mode: 'upload',
    file: option.file,
    pendingId: `${props.kbId}_${Date.now()}_${Math.random().toString(16).slice(2)}`,
  })
}

function replaceDoc(docId, option) {
  enqueueUpload({
    mode: 'replace',
    docId,
    file: option.file,
    pendingId: `${props.kbId}_r_${docId}_${Date.now()}`,
  })
}

async function continuePaused() {
  if (!online.value) {
    ElMessage.warning('当前仍处于离线，请先恢复网络')
    return
  }
  resuming.value = true
  try {
    networkPaused.value = false
    pauseReason.value = ''
    if (uploadQueue.length || pausedTask) {
      uploading.value = true
      await pumpUploadQueue()
    }
    if (pollPausedByNetwork || items.value.some((x) => x.status === 'pending')) {
      pollPausedByNetwork = false
      await load(true)
      startPoll()
    }
    ElMessage.success('已继续')
  } finally {
    resuming.value = false
  }
}

async function cancelPaused() {
  try {
    await ElMessageBox.confirm('确定取消当前未完成的上传吗？已在服务器解析中的文档不会中断。', '取消任务', {
      type: 'warning',
      confirmButtonText: '取消任务',
      cancelButtonText: '返回',
    })
  } catch {
    return
  }
  networkPaused.value = false
  pauseReason.value = ''
  if (currentAbort) {
    try {
      currentAbort.abort()
    } catch {
      /* ignore */
    }
    currentAbort = null
  }
  uploadQueue.length = 0
  pausedTask = null
  queueRemaining.value = 0
  uploading.value = false
  progress.visible = false
  await clearPendingUploads(props.kbId)
  markInterrupt(false)
  pollPausedByNetwork = false
  if (items.value.some((x) => x.status === 'pending')) startPoll()
  ElMessage.info('已取消未完成上传')
}

async function remove(id) {
  await http.delete(`/documents/${id}`)
  ElMessage.success('已删除')
  load()
}

function canDelete(row) {
  return canManage.value || row.uploader_id === myUserId.value
}

function stopPoll(byNetwork = false) {
  if (byNetwork) pollPausedByNetwork = true
  if (timer) {
    clearInterval(timer)
    timer = null
  }
}

function startPoll() {
  if (timer || networkPaused.value) return
  timer = setInterval(() => {
    if (!online.value) {
      enterNetworkPause('网络已断开，解析进度同步已暂停')
      return
    }
    if (polling.value) load(true)
    else stopPoll()
  }, 1200)
}

function onOnline() {
  online.value = true
  if (networkPaused.value) {
    pauseReason.value = '网络已恢复，请选择继续或取消'
  }
}

function onOffline() {
  online.value = false
  if (uploading.value || uploadQueue.length || polling.value || parseProgress.visible) {
    enterNetworkPause('网络已断开，上传/解析进度已暂停')
  }
}

function onBeforeUnload(e) {
  if (uploading.value || uploadQueue.length || networkPaused.value || items.value.some((x) => x.status === 'pending')) {
    markInterrupt(true)
    e.preventDefault()
    e.returnValue = '有未完成的上传或解析，离开可能中断上传'
  }
}

async function restorePendingAfterReopen() {
  const rows = await listPendingUploads(props.kbId)
  let interrupted = null
  try {
    interrupted = JSON.parse(sessionStorage.getItem(INTERRUPT_KEY) || 'null')
  } catch {
    interrupted = null
  }
  if (!rows.length && !(interrupted && String(interrupted.kbId) === String(props.kbId))) return

  if (rows.length) {
    pauseReason.value = `检测到 ${rows.length} 个未完成上传，网络可用时可继续`
    networkPaused.value = true
    uploading.value = true
    progress.visible = true
    progress.remaining = rows.length
    queueRemaining.value = rows.length
    progress.totalText = formatSize(rows[0].file?.size || 0)
    progress.loadedText = '0 B'
    progress.speedText = '已暂停'
    for (const row of rows) {
      uploadQueue.push({
        mode: row.mode || 'upload',
        docId: row.docId,
        file: row.file,
        pendingId: row.id,
      })
    }
    return
  }

  ElMessage.warning('上次离开时有未完成任务。解析中的文档会自动继续；未完成上传请重新选择文件。')
  sessionStorage.removeItem(INTERRUPT_KEY)
}

onMounted(async () => {
  window.addEventListener('online', onOnline)
  window.addEventListener('offline', onOffline)
  window.addEventListener('beforeunload', onBeforeUnload)
  const me = await http.get('/auth/me')
  myUserId.value = me.data.id
  isMember.value = !!me.data.is_member
  loadKbName()
  await load()
  await restorePendingAfterReopen()
  if (polling.value && !networkPaused.value) startPoll()
})

onUnmounted(() => {
  window.removeEventListener('online', onOnline)
  window.removeEventListener('offline', onOffline)
  window.removeEventListener('beforeunload', onBeforeUnload)
  stopPoll()
  if (currentAbort) {
    try {
      currentAbort.abort()
    } catch {
      /* ignore */
    }
  }
})

watch(() => props.kbId, async () => {
  page.value = 1
  networkPaused.value = false
  uploadQueue.length = 0
  loadKbName()
  await load()
  await restorePendingAfterReopen()
})
</script>

<style scoped>
.upload-progress {
  display: flex;
  align-items: flex-end;
  gap: 16px;
  margin-bottom: 14px;
  padding: 4px 2px 10px;
}
.upload-progress.is-paused {
  opacity: 0.78;
}
.upload-progress__left {
  flex: 0 0 auto;
  min-width: 120px;
  font-size: 14px;
  color: #1f2937;
  line-height: 1.2;
  padding-bottom: 2px;
}
.upload-progress__right {
  flex: 1;
  min-width: 0;
}
.upload-progress__meta {
  display: flex;
  justify-content: flex-end;
  align-items: center;
  gap: 10px;
  margin-bottom: 6px;
  color: #4080d0;
  font-size: 13px;
  line-height: 1.2;
}
.upload-progress__boost {
  color: #e11d48;
  font-weight: 700;
  letter-spacing: 0.02em;
}
.upload-progress__paused {
  color: #d97706;
  font-weight: 700;
}
.upload-progress__track {
  height: 8px;
  border-radius: 999px;
  background: #e8e8e8;
  overflow: hidden;
}
.upload-progress__bar {
  height: 100%;
  border-radius: 999px;
  background: #4080d0;
  transition: width 0.18s linear;
}
.upload-progress__bar--parse {
  background: #36a3ff;
}
.row-parse {
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.row-parse__track {
  height: 4px;
  border-radius: 999px;
  background: #e8e8e8;
  overflow: hidden;
}
.row-parse__bar {
  height: 100%;
  border-radius: 999px;
  background: #4080d0;
  transition: width 0.25s linear;
}
.net-alert {
  margin-bottom: 10px;
}
.net-actions {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-bottom: 14px;
}
.net-actions__tip {
  font-size: 12px;
  color: #b45309;
}
</style>
