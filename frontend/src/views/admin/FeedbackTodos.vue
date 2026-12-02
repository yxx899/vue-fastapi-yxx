<template>
  <div class="page-shell">
    <PageBanner
      title="反馈待办"
      subtitle="员工点「无用」后自动生成待办，并提示该补什么文档，形成知识改进闭环。"
      eyebrow="管理"
      :icon="List"
    >
      <template #actions>
        <el-radio-group v-model="statusFilter" size="small" @change="onFilter">
          <el-radio-button value="open">待处理 {{ openCount }}</el-radio-button>
          <el-radio-button value="done">已完成</el-radio-button>
          <el-radio-button value="dismissed">已忽略</el-radio-button>
          <el-radio-button value="">全部</el-radio-button>
        </el-radio-group>
        <el-button round :loading="loading" @click="load">刷新</el-button>
      </template>
    </PageBanner>

    <el-card class="page-panel" shadow="never">
      <el-empty v-if="!loading && !items.length" :description="emptyText" />
      <el-table v-else :data="items" v-loading="loading">
        <el-table-column label="问题" min-width="200" show-overflow-tooltip>
          <template #default="{ row }">{{ row.question }}</template>
        </el-table-column>
        <el-table-column label="用户反馈" min-width="160" show-overflow-tooltip>
          <template #default="{ row }">
            <div>{{ row.feedback_reason || '（未填原因）' }}</div>
            <div class="meta">{{ row.username || ('用户#' + row.user_id) }} · {{ formatTime(row.created_at) }}</div>
          </template>
        </el-table-column>
        <el-table-column label="建议补充" min-width="260" show-overflow-tooltip>
          <template #default="{ row }">
            <span class="suggestion">{{ row.suggestion }}</span>
          </template>
        </el-table-column>
        <el-table-column label="知识库" width="140" show-overflow-tooltip>
          <template #default="{ row }">{{ row.kb_names || '—' }}</template>
        </el-table-column>
        <el-table-column label="状态" width="90">
          <template #default="{ row }">
            <el-tag :type="statusType(row.status)" size="small">{{ statusLabel(row.status) }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="220" fixed="right">
          <template #default="{ row }">
            <el-button
              v-if="row.kb_ids?.length"
              link
              type="primary"
              @click="$router.push(`/app/docs/${row.kb_ids[0]}`)"
            >
              去补文档
            </el-button>
            <el-button v-else link type="primary" @click="$router.push('/app/kbs')">去知识库</el-button>
            <el-button v-if="row.status === 'open'" link type="success" @click="setStatus(row, 'done')">完成</el-button>
            <el-button v-if="row.status === 'open'" link @click="setStatus(row, 'dismissed')">忽略</el-button>
            <el-button v-if="row.status !== 'open'" link @click="setStatus(row, 'open')">重开</el-button>
          </template>
        </el-table-column>
      </el-table>
      <el-pagination
        v-if="total > pageSize"
        layout="total, prev, pager, next"
        :total="total"
        :page-size="pageSize"
        v-model:current-page="page"
        style="margin-top: 12px"
        @current-change="load"
      />
    </el-card>
  </div>
</template>

<script setup>
import { computed, onMounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { List } from '@element-plus/icons-vue'
import PageBanner from '../../components/PageBanner.vue'
import http, { formatApiError } from '../../api/http'

const items = ref([])
const total = ref(0)
const page = ref(1)
const pageSize = 20
const loading = ref(false)
const statusFilter = ref('open')
const openCount = ref(0)

const emptyText = computed(() => {
  if (statusFilter.value === 'open') return '暂无待处理反馈，知识库暂时风平浪静。'
  if (statusFilter.value === 'done') return '还没有已完成的待办。'
  if (statusFilter.value === 'dismissed') return '没有被忽略的待办。'
  return '还没有任何反馈待办。'
})

function statusLabel(s) {
  return { open: '待处理', done: '已完成', dismissed: '已忽略' }[s] || s
}
function statusType(s) {
  return { open: 'warning', done: 'success', dismissed: 'info' }[s] || 'info'
}
function formatTime(v) {
  if (!v) return ''
  return String(v).replace('T', ' ').slice(0, 19)
}

async function loadSummary() {
  const { data } = await http.get('/feedback-todos/summary')
  openCount.value = data.open_count || 0
  window.dispatchEvent(
    new CustomEvent('feedback-todos-changed', { detail: { open_count: openCount.value } }),
  )
}

async function load() {
  loading.value = true
  try {
    const params = { page: page.value, page_size: pageSize }
    if (statusFilter.value) params.status = statusFilter.value
    const { data } = await http.get('/feedback-todos', { params })
    items.value = data.items || []
    total.value = data.total || 0
    await loadSummary()
  } catch (e) {
    ElMessage.error(formatApiError(e, '加载失败'))
  } finally {
    loading.value = false
  }
}

function onFilter() {
  page.value = 1
  load()
}

async function setStatus(row, status) {
  try {
    await http.post(`/feedback-todos/${row.id}/status`, { status })
    ElMessage.success(status === 'done' ? '已标记完成' : status === 'dismissed' ? '已忽略' : '已重开')
    load()
  } catch (e) {
    ElMessage.error(formatApiError(e, '更新失败'))
  }
}

onMounted(load)
</script>

<style scoped>
.meta {
  margin-top: 4px;
  font-size: 12px;
  color: var(--color-text-soft);
}
.suggestion {
  color: var(--color-accent-deep);
  font-weight: 500;
}
</style>
