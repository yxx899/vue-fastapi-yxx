import { ElMessage, ElMessageBox } from 'element-plus'
import router from '../router'
import { formatApiError } from '../api/http'

export const MEMBER_FEATURE_TIP = '您还不是会员，升级为会员之后可以查看该功能哦'

export function isMembershipLimitError(err) {
  const detail = err?.response?.data?.detail
  return (
    typeof detail === 'string' &&
    (detail.includes('非会员') || detail.includes('成为会员') || detail.includes('会员专享'))
  )
}

/** 侧栏点击会员专享菜单时的提示 */
export function tipMemberOnlyFeature() {
  ElMessage.warning(MEMBER_FEATURE_TIP)
}

/** 非会员超限时弹窗引导去开通会员；已处理返回 true */
export async function handleMembershipLimit(err) {
  if (!isMembershipLimitError(err)) return false
  const detail = formatApiError(err, '已达非会员上限')
  // 历史问答 / 问答审计：统一友好提示
  if (detail.includes('会员专享') || detail.includes('历史问答') || detail.includes('问答审计')) {
    tipMemberOnlyFeature()
    return true
  }
  try {
    await ElMessageBox.confirm(`${detail}`, '非会员限制', {
      confirmButtonText: '去成为会员',
      cancelButtonText: '知道了',
      type: 'warning',
      distinguishCancelAndClose: true,
    })
    router.push('/app/admin/membership')
  } catch {
    /* 用户点知道了/关闭 */
  }
  return true
}
