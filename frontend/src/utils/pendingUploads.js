/** 未完成上传暂存（关闭页面后可恢复选择继续/取消） */
const DB_NAME = 'kb_pending_uploads'
const STORE = 'files'
const DB_VERSION = 1

function openDb() {
  return new Promise((resolve, reject) => {
    const req = indexedDB.open(DB_NAME, DB_VERSION)
    req.onupgradeneeded = () => {
      const db = req.result
      if (!db.objectStoreNames.contains(STORE)) {
        db.createObjectStore(STORE, { keyPath: 'id' })
      }
    }
    req.onsuccess = () => resolve(req.result)
    req.onerror = () => reject(req.error)
  })
}

export async function savePendingUpload(item) {
  const db = await openDb()
  return new Promise((resolve, reject) => {
    const tx = db.transaction(STORE, 'readwrite')
    tx.objectStore(STORE).put({
      id: item.id || `${item.kbId}_${Date.now()}_${Math.random().toString(16).slice(2)}`,
      kbId: String(item.kbId),
      filename: item.filename,
      file: item.file,
      mode: item.mode || 'upload',
      docId: item.docId || null,
      chunkSize: item.chunkSize,
      chunkOverlap: item.chunkOverlap,
      savedAt: Date.now(),
    })
    tx.oncomplete = () => resolve(true)
    tx.onerror = () => reject(tx.error)
  })
}

export async function listPendingUploads(kbId) {
  const db = await openDb()
  return new Promise((resolve, reject) => {
    const tx = db.transaction(STORE, 'readonly')
    const req = tx.objectStore(STORE).getAll()
    req.onsuccess = () => {
      const rows = req.result || []
      resolve(kbId ? rows.filter((x) => String(x.kbId) === String(kbId)) : rows)
    }
    req.onerror = () => reject(req.error)
  })
}

export async function removePendingUpload(id) {
  const db = await openDb()
  return new Promise((resolve, reject) => {
    const tx = db.transaction(STORE, 'readwrite')
    tx.objectStore(STORE).delete(id)
    tx.oncomplete = () => resolve(true)
    tx.onerror = () => reject(tx.error)
  })
}

export async function clearPendingUploads(kbId) {
  const rows = await listPendingUploads(kbId)
  await Promise.all(rows.map((r) => removePendingUpload(r.id)))
}

export function isNetworkError(err) {
  if (!err) return false
  if (typeof navigator !== 'undefined' && navigator.onLine === false) return true
  if (err.code === 'ERR_NETWORK' || err.message === 'Network Error') return true
  if (err.name === 'AxiosError' && !err.response) return true
  return false
}
