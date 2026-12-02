<template>
  <div class="page-shell">
    <PageBanner
      title="成为会员"
      subtitle="对比非会员限制与会员权益；演示支付可开通，支持售后退款（按天折算）。"
      eyebrow="会员"
      :icon="Trophy"
    >
      <template #actions>
        <el-tag :type="isMember ? 'success' : 'info'" effect="plain" round>
          {{ isMember ? `会员有效至 ${formatTime(expiresAt)}` : '当前：非会员' }}
        </el-tag>
        <el-button
          round
          type="primary"
          :disabled="!canCheckin"
          :loading="checkingIn"
          @click="doCheckin"
        >
          签到领1日会员（{{ checkinCount }}/{{ checkinMax }}）
        </el-button>
        <el-button v-if="isMember" round type="danger" plain @click="openRefund">售后退款</el-button>
      </template>
    </PageBanner>

    <el-alert
      v-if="demoPay"
      type="info"
      show-icon
      :closable="false"
      class="pay-alert"
      title="当前为演示支付模式"
      description="没有营业执照无法开通微信商户号。演示模式下不会真实扣款；售后退款按天折算记账。会员到期后超额数据会锁定，续费自动解锁。"
    />

    <el-alert
      v-if="lockedKbs > 0 || lockedDocs > 0"
      type="warning"
      show-icon
      :closable="false"
      class="pay-alert"
      :title="`当前有 ${lockedKbs} 个知识库、${lockedDocs} 个文档处于锁定`"
      description="数据不会删除。开通/续费会员后将自动解锁。"
    />

    <div class="compare-grid">
      <el-card class="compare-card" shadow="never">
        <div class="compare-card__title">非会员限制</div>
        <ul>
          <li v-for="(t, i) in freeLimits" :key="'f'+i">{{ t }}</li>
        </ul>
      </el-card>
      <el-card class="compare-card compare-card--pro" shadow="never">
        <div class="compare-card__title">会员优势</div>
        <ul>
          <li v-for="(t, i) in memberBenefits" :key="'m'+i">{{ t }}</li>
        </ul>
      </el-card>
    </div>

    <div class="section-title">选择商品</div>
    <div class="product-grid" v-loading="loading">
      <article v-for="p in plans" :key="p.code" class="product-card" @click="buy(p)">
        <div class="product-card__hero">
          <img :src="p.cover || '/membership/hero.jpg'" alt="" class="product-card__img" />
          <div class="product-card__badge">{{ p.badge }}</div>
        </div>
        <div class="product-card__body">
          <h3 class="product-card__name">{{ p.name }}</h3>
          <div class="product-card__row">
            <div class="product-card__price">¥ {{ formatPrice(p.price_yuan) }}</div>
            <span class="product-card__stock">{{ p.stock_label || '库存充足' }}</span>
          </div>
        </div>
      </article>
    </div>

    <el-dialog
      v-model="refundVisible"
      title="申请售后退款"
      width="480px"
      destroy-on-close
      class="refund-dialog"
    >
      <div v-loading="refundLoading" class="refund-box">
        <template v-if="refundPreview">
          <div v-if="refundPreview.can_refund" class="refund-summary">
            <div class="refund-summary__row">
              <span>商品</span>
              <strong>{{ refundPreview.order?.plan_name }}</strong>
            </div>
            <div class="refund-summary__row">
              <span>实付</span>
              <strong>¥ {{ formatMoney(refundPreview.amount_yuan) }}</strong>
            </div>
            <div class="refund-summary__row">
              <span>已使用</span>
              <strong>{{ refundPreview.used_days }} / {{ refundPreview.plan_days }} 天</strong>
            </div>
            <div class="refund-summary__row">
              <span>已使用扣款</span>
              <strong>¥ {{ formatMoney(refundPreview.deduct_yuan) }}</strong>
            </div>
            <div class="refund-summary__row refund-summary__row--em">
              <span>预计退款</span>
              <strong class="refund-money">¥ {{ formatMoney(refundPreview.refund_yuan) }}</strong>
            </div>
            <p class="refund-rule">{{ refundPreview.rule_text }}</p>
          </div>
          <el-alert
            v-else
            type="warning"
            :closable="false"
            show-icon
            :title="refundPreview.message || '暂无可退订单'"
            style="margin-bottom: 12px"
          />

          <div class="refund-reason-title">请选择退款原因</div>
          <el-radio-group v-model="refundReason" class="refund-reasons">
            <el-radio
              v-for="r in refundPreview.reasons || []"
              :key="r"
              :label="r"
              class="refund-reason-item"
            >
              {{ r }}
            </el-radio>
          </el-radio-group>
        </template>
      </div>
      <template #footer>
        <el-button @click="refundVisible = false">取消</el-button>
        <el-button
          type="danger"
          :loading="refunding"
          :disabled="!refundReason || (!refundPreview?.can_refund && !refundPreview?.can_close_only)"
          @click="submitRefund"
        >
          {{ refundPreview?.can_refund ? '提交退款申请' : '关闭会员' }}
        </el-button>
      </template>
    </el-dialog>

    <el-dialog
      v-model="payVisible"
      :title="currentOrder?.demo ? '演示支付' : '微信扫码支付'"
      width="420px"
      destroy-on-close
      @closed="stopPoll"
    >
      <div v-if="currentOrder" class="pay-box">
        <p class="pay-box__desc">
          {{ currentOrder.plan_name }} · ¥ {{ formatPrice(currentOrder.amount_yuan) }}
        </p>

        <template v-if="currentOrder.demo">
          <p class="pay-box__hint">演示环境：点击下方按钮模拟支付成功（不会真实扣款）</p>
          <el-button
            type="primary"
            round
            :loading="paying"
            :disabled="currentOrder.status === 'paid'"
            @click="confirmDemoPay"
          >
            {{ currentOrder.status === 'paid' ? '已支付' : '确认支付（演示）' }}
          </el-button>
        </template>

        <template v-else>
          <img
            v-if="currentOrder.code_url"
            class="pay-box__qr"
            :src="qrImg(currentOrder.code_url)"
            alt="微信支付二维码"
          />
          <p class="pay-box__hint">请使用微信扫一扫完成支付，到账后自动续期</p>
        </template>

        <el-tag :type="currentOrder.status === 'paid' ? 'success' : 'warning'">
          {{ currentOrder.status === 'paid' ? '支付成功' : '等待支付…' }}
        </el-tag>
      </div>
    </el-dialog>
  </div>
</template>

<script setup>
import { onMounted, onUnmounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { Trophy } from '@element-plus/icons-vue'
import PageBanner from '../../components/PageBanner.vue'
import http, { formatApiError } from '../../api/http'

const plans = ref([])
const loading = ref(false)
const demoPay = ref(false)
const isMember = ref(false)
const expiresAt = ref(null)
const freeLimits = ref([])
const memberBenefits = ref([])
const payVisible = ref(false)
const currentOrder = ref(null)
const paying = ref(false)
const checkingIn = ref(false)
const canCheckin = ref(false)
const checkinCount = ref(0)
const checkinMax = ref(7)
const lockedKbs = ref(0)
const lockedDocs = ref(0)
const refundVisible = ref(false)
const refundLoading = ref(false)
const refunding = ref(false)
const refundPreview = ref(null)
const refundReason = ref('')
let pollTimer = null

function formatPrice(n) {
  const x = Number(n)
  if (Number.isNaN(x)) return n
  return x.toFixed(1).replace(/\.0$/, '.0')
}

function formatMoney(n) {
  const x = Number(n)
  if (Number.isNaN(x)) return n
  return x.toFixed(2)
}

function formatTime(v) {
  if (!v) return ''
  return String(v).replace('T', ' ').slice(0, 19)
}

function qrImg(codeUrl) {
  return `https://api.qrserver.com/v1/create-qr-code/?size=220x220&data=${encodeURIComponent(codeUrl)}`
}

async function load() {
  loading.value = true
  try {
    const { data } = await http.get('/membership/plans')
    plans.value = data.items || []
    demoPay.value = !!data.demo_pay
    isMember.value = !!data.is_member
    expiresAt.value = data.membership_expires_at
    freeLimits.value = data.free_limits || []
    memberBenefits.value = data.member_benefits || []
    canCheckin.value = !!data.can_checkin
    checkinCount.value = data.checkin_count || 0
    checkinMax.value = data.checkin_max_days || 7
    lockedKbs.value = data.locked_kbs || 0
    lockedDocs.value = data.locked_docs || 0
  } catch (e) {
    ElMessage.error(formatApiError(e, '加载套餐失败'))
  } finally {
    loading.value = false
  }
}

async function doCheckin() {
  checkingIn.value = true
  try {
    const { data } = await http.post('/membership/checkin')
    ElMessage.success(data.message || '签到成功')
    load()
  } catch (e) {
    ElMessage.error(formatApiError(e, '签到失败'))
  } finally {
    checkingIn.value = false
  }
}

function stopPoll() {
  if (pollTimer) {
    clearInterval(pollTimer)
    pollTimer = null
  }
}

function startPoll(outTradeNo) {
  stopPoll()
  pollTimer = setInterval(async () => {
    try {
      const { data } = await http.get(`/membership/orders/${outTradeNo}`)
      currentOrder.value = data
      if (data.status === 'paid') {
        stopPoll()
        ElMessage.success('支付成功，会员已开通')
        payVisible.value = false
        load()
      }
    } catch {
      /* ignore */
    }
  }, 2000)
}

async function buy(p) {
  try {
    const { data } = await http.post('/membership/orders', { plan_code: p.code })
    currentOrder.value = data
    payVisible.value = true
    if (!data.demo && data.code_url) startPoll(data.out_trade_no)
  } catch (e) {
    ElMessage.error(formatApiError(e, '下单失败'))
  }
}

async function confirmDemoPay() {
  if (!currentOrder.value?.out_trade_no) return
  paying.value = true
  try {
    const { data } = await http.post(`/membership/orders/${currentOrder.value.out_trade_no}/demo-pay`)
    currentOrder.value = data
    ElMessage.success('演示支付成功，会员已开通')
    payVisible.value = false
    load()
  } catch (e) {
    ElMessage.error(formatApiError(e, '演示支付失败'))
  } finally {
    paying.value = false
  }
}

async function openRefund() {
  refundVisible.value = true
  refundReason.value = ''
  refundPreview.value = null
  refundLoading.value = true
  try {
    const { data } = await http.get('/membership/refund/preview')
    refundPreview.value = data
  } catch (e) {
    ElMessage.error(formatApiError(e, '加载退款信息失败'))
    refundVisible.value = false
  } finally {
    refundLoading.value = false
  }
}

async function submitRefund() {
  if (!refundReason.value) {
    ElMessage.warning('请选择退款原因')
    return
  }
  refunding.value = true
  try {
    const { data } = await http.post('/membership/refund', { reason: refundReason.value })
    ElMessage.success(data.message || '售后已受理')
    refundVisible.value = false
    load()
  } catch (e) {
    ElMessage.error(formatApiError(e, '退款失败'))
  } finally {
    refunding.value = false
  }
}

onMounted(load)
onUnmounted(stopPoll)
</script>

<style scoped>
.pay-alert {
  margin-bottom: 16px;
}
.refund-box {
  min-height: 120px;
}
.refund-summary {
  background: #f8fafc;
  border: 1px solid var(--color-border);
  border-radius: 12px;
  padding: 12px 14px;
  margin-bottom: 14px;
}
.refund-summary__row {
  display: flex;
  justify-content: space-between;
  gap: 12px;
  padding: 6px 0;
  font-size: 13px;
  color: var(--color-text-muted);
}
.refund-summary__row--em {
  border-top: 1px dashed var(--color-border);
  margin-top: 4px;
  padding-top: 10px;
  color: var(--color-text);
  font-size: 14px;
}
.refund-money {
  color: #e11d48;
  font-size: 18px;
}
.refund-rule {
  margin: 8px 0 0;
  font-size: 12px;
  color: var(--color-text-soft);
  line-height: 1.5;
}
.refund-reason-title {
  font-weight: 600;
  margin-bottom: 10px;
}
.refund-reasons {
  display: flex;
  flex-direction: column;
  align-items: stretch;
  gap: 4px;
  width: 100%;
}
.refund-reason-item {
  margin: 0;
  padding: 10px 12px;
  border: 1px solid var(--color-border);
  border-radius: 10px;
  height: auto;
  width: 100%;
}
.refund-reason-item:hover {
  border-color: rgba(37, 99, 235, 0.45);
}
.compare-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(260px, 1fr));
  gap: 14px;
  margin-bottom: 18px;
}
.compare-card {
  border: 1px solid var(--color-border);
  border-radius: 14px;
}
.compare-card--pro {
  border-color: rgba(37, 99, 235, 0.35);
  background: linear-gradient(180deg, rgba(37, 99, 235, 0.06), #fff 42%);
}
.compare-card__title {
  font-weight: 700;
  margin-bottom: 8px;
}
.compare-card ul {
  margin: 0;
  padding-left: 18px;
  color: var(--color-text-muted);
  line-height: 1.7;
}
.section-title {
  font-size: 16px;
  font-weight: 700;
  margin: 4px 0 14px;
  color: var(--color-text);
}
.product-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(240px, 1fr));
  gap: 16px;
}
.product-card {
  border-radius: 14px;
  overflow: hidden;
  background: #fff;
  border: 1px solid var(--color-border);
  box-shadow: var(--shadow-sm);
  cursor: pointer;
  transition: transform 0.16s ease, box-shadow 0.16s ease;
}
.product-card:hover {
  transform: translateY(-3px);
  box-shadow: var(--shadow-md);
}
.product-card__hero {
  position: relative;
  height: 168px;
  background: #0a0a0a;
}
.product-card__img {
  width: 100%;
  height: 100%;
  object-fit: cover;
  display: block;
  opacity: 0.95;
}
.product-card__badge {
  position: absolute;
  left: 12px;
  bottom: 12px;
  color: #fff;
  font-size: 14px;
  font-weight: 600;
  text-shadow: 0 1px 8px rgba(0, 0, 0, 0.55);
}
.product-card__body {
  padding: 14px 14px 16px;
}
.product-card__name {
  margin: 0 0 14px;
  font-size: 14px;
  font-weight: 500;
  color: var(--color-text-muted);
  line-height: 1.4;
  min-height: 40px;
}
.product-card__row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}
.product-card__price {
  color: #2563eb;
  font-size: 22px;
  font-weight: 700;
  letter-spacing: -0.02em;
}
.product-card__stock {
  font-size: 12px;
  color: #2563eb;
  background: rgba(37, 99, 235, 0.1);
  border-radius: 999px;
  padding: 4px 10px;
}
.pay-box {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 12px;
  padding: 8px 0 4px;
}
.pay-box__desc {
  margin: 0;
  font-weight: 600;
}
.pay-box__qr {
  width: 220px;
  height: 220px;
  border-radius: 8px;
  background: #fff;
  border: 1px solid var(--color-border);
}
.pay-box__hint {
  margin: 0;
  font-size: 13px;
  color: var(--color-text-soft);
  text-align: center;
}
</style>
