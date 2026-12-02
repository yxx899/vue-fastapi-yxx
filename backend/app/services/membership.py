"""租户会员状态、签到、非会员额度，以及超额数据锁定/解锁。"""
from __future__ import annotations

import math
from datetime import date, datetime, timedelta

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.models.entities import Document, KnowledgeBase, MembershipOrder, MembershipOrderStatus, Tenant, User, UserRole

# 售后退款原因（类似电商售后）
REFUND_REASONS = [
    "不想要了 / 买多了",
    "与商品描述不符",
    "功能不好用 / 不符合预期",
    "误操作购买",
    "价格太贵",
    "找到了更合适的方案",
    "其他原因",
]

# 非会员限制
FREE_MAX_KNOWLEDGE_BASES = 3
FREE_MAX_DOCS_PER_KB = 2
FREE_MAX_FILE_SIZE_MB = 5
FREE_MAX_USERS = 3
CHECKIN_MAX_DAYS = 7

MEMBER_BENEFITS = [
    "知识库数量不再受非会员 3 个上限限制（按平台配额）",
    "每个知识库文档数不再受非会员 2 个上限限制（按平台配额）",
    "单文件大小不再受非会员 5MB 特限（按平台配额）",
    "用户开通数量不再受非会员 3 人上限限制（按平台配额）",
    "可使用历史问答与问答审计",
    "会员到期后超额数据仅锁定不删除，续费自动解锁",
]

FREE_LIMITS = [
    f"最多创建 {FREE_MAX_KNOWLEDGE_BASES} 个知识库",
    f"每个知识库最多 {FREE_MAX_DOCS_PER_KB} 个文档",
    f"每个文档大小不超过 {FREE_MAX_FILE_SIZE_MB}MB",
    f"用户管理最多开通 {FREE_MAX_USERS} 个用户",
    "不可使用历史问答、问答审计",
    f"新用户可签到领取每日会员，最多 {CHECKIN_MAX_DAYS} 天",
]


def membership_expires_at(tenant: Tenant) -> datetime | None:
    return getattr(tenant, "membership_expires_at", None)


def is_member(tenant: Tenant, *, now: datetime | None = None) -> bool:
    now = now or datetime.utcnow()
    exp = membership_expires_at(tenant)
    return bool(exp and exp > now)


def member_status(tenant: Tenant, user: User | None = None) -> dict:
    exp = membership_expires_at(tenant)
    checkin_count = int(getattr(user, "checkin_count", 0) or 0) if user else 0
    last = getattr(user, "last_checkin_date", None) if user else None
    today = date.today().isoformat()
    can_checkin = bool(user) and checkin_count < CHECKIN_MAX_DAYS and last != today
    return {
        "is_member": is_member(tenant),
        "membership_expires_at": exp.isoformat() if exp else None,
        "free_limits": FREE_LIMITS,
        "member_benefits": MEMBER_BENEFITS,
        "free_max_knowledge_bases": FREE_MAX_KNOWLEDGE_BASES,
        "free_max_docs_per_kb": FREE_MAX_DOCS_PER_KB,
        "free_max_file_size_mb": FREE_MAX_FILE_SIZE_MB,
        "free_max_users": FREE_MAX_USERS,
        "checkin_max_days": CHECKIN_MAX_DAYS,
        "checkin_count": checkin_count,
        "checkin_remaining": max(0, CHECKIN_MAX_DAYS - checkin_count),
        "last_checkin_date": last,
        "can_checkin": can_checkin,
    }


def _member_upsell(detail: str) -> HTTPException:
    return HTTPException(status_code=403, detail=detail)


def require_member(tenant: Tenant, *, feature: str) -> None:
    """非会员不可使用的会员专享能力。"""
    if not is_member(tenant):
        raise _member_upsell(f"{feature}为会员专享功能，快去成为会员吧！")


def extend_membership(tenant: Tenant, days: int) -> None:
    now = datetime.utcnow()
    current = membership_expires_at(tenant)
    base = current if current and current > now else now
    tenant.membership_expires_at = base + timedelta(days=days)
    if not tenant.is_active:
        tenant.is_active = True


def calc_used_days(paid_at: datetime | None, *, now: datetime | None = None) -> int:
    """已使用天数：不足一天按一天计。"""
    now = now or datetime.utcnow()
    if not paid_at:
        return 1
    seconds = max(0.0, (now - paid_at).total_seconds())
    if seconds <= 0:
        return 1
    return max(1, int(math.ceil(seconds / 86400.0)))


def calc_prorated_refund(amount_fen: int, plan_days: int, used_days: int) -> dict:
    """
    按天折算退款：退还 = 总价 - 已用天数对应金额。
    例：月卡 30 天用了 1 天，退 29/30。
    """
    plan_days = max(1, int(plan_days or 1))
    amount_fen = max(0, int(amount_fen or 0))
    used = max(1, int(used_days or 1))
    used = min(used, plan_days)
    remaining = max(0, plan_days - used)
    # 用整数分，避免浮点误差；按比例向下取整给退款，差额算已消费
    refund_fen = (amount_fen * remaining) // plan_days
    deduct_fen = amount_fen - refund_fen
    return {
        "plan_days": plan_days,
        "used_days": used,
        "remaining_days": remaining,
        "amount_fen": amount_fen,
        "deduct_fen": deduct_fen,
        "refund_fen": refund_fen,
        "amount_yuan": round(amount_fen / 100, 2),
        "deduct_yuan": round(deduct_fen / 100, 2),
        "refund_yuan": round(refund_fen / 100, 2),
    }


def latest_refundable_order(db: Session, tenant_id: int) -> MembershipOrder | None:
    return (
        db.query(MembershipOrder)
        .filter(
            MembershipOrder.tenant_id == tenant_id,
            MembershipOrder.status == MembershipOrderStatus.PAID,
        )
        .order_by(MembershipOrder.paid_at.desc(), MembershipOrder.id.desc())
        .first()
    )


def build_refund_preview(db: Session, tenant: Tenant) -> dict:
    order = latest_refundable_order(db, tenant.id)
    reasons = list(REFUND_REASONS)
    if not order:
        return {
            "can_refund": False,
            "is_member": is_member(tenant),
            "reasons": reasons,
            "message": "当前没有可退款的已支付订单（签到获得的会员不可退款，可直接关闭会员）",
            "can_close_only": is_member(tenant),
        }
    used_days = calc_used_days(order.paid_at)
    calc = calc_prorated_refund(order.amount_fen, order.days, used_days)
    return {
        "can_refund": True,
        "can_close_only": False,
        "is_member": is_member(tenant),
        "reasons": reasons,
        "rule_text": "按天折算退款：不足一天按一天计费，已使用天数不退；未使用天数原路退回（演示模式记入退款，不真实打款）。",
        "order": {
            "id": order.id,
            "out_trade_no": order.out_trade_no,
            "plan_code": order.plan_code,
            "plan_name": order.plan_name,
            "days": order.days,
            "amount_fen": order.amount_fen,
            "amount_yuan": round(order.amount_fen / 100, 2),
            "paid_at": order.paid_at.isoformat() if order.paid_at else None,
        },
        **calc,
    }


def sync_membership_locks(db: Session, tenant: Tenant) -> dict:
    """
    会员：解锁全部超额锁定。
    非会员：超额知识库/文档/用户仅锁定不删除（保留最早创建的免费额度内数据可用）。
    """
    kbs = (
        db.query(KnowledgeBase)
        .filter(KnowledgeBase.tenant_id == tenant.id)
        .order_by(KnowledgeBase.id.asc())
        .all()
    )
    users = (
        db.query(User)
        .filter(User.tenant_id == tenant.id)
        .order_by(User.id.asc())
        .all()
    )

    locked_kbs = 0
    locked_docs = 0
    locked_users = 0

    if is_member(tenant):
        for kb in kbs:
            kb.membership_locked = False
        docs = db.query(Document).filter(Document.tenant_id == tenant.id).all()
        for d in docs:
            d.membership_locked = False
        for u in users:
            u.membership_locked = False
        return {"unlocked": True, "locked_kbs": 0, "locked_docs": 0, "locked_users": 0}

    # 非会员：前 N 个知识库可用，其余锁定
    for i, kb in enumerate(kbs):
        should_lock = i >= FREE_MAX_KNOWLEDGE_BASES
        if bool(getattr(kb, "membership_locked", False)) != should_lock:
            kb.membership_locked = should_lock
        if should_lock:
            locked_kbs += 1

        docs = (
            db.query(Document)
            .filter(Document.tenant_id == tenant.id, Document.kb_id == kb.id)
            .order_by(Document.id.asc())
            .all()
        )
        for j, d in enumerate(docs):
            # 被锁的知识库内文档全部锁定；可用知识库仅保留前 2 个文档
            doc_lock = should_lock or j >= FREE_MAX_DOCS_PER_KB
            if bool(getattr(d, "membership_locked", False)) != doc_lock:
                d.membership_locked = doc_lock
            if doc_lock:
                locked_docs += 1

    # 用户：租户管理员始终可用；其余按创建顺序占用免费名额
    free_slots = FREE_MAX_USERS
    for u in users:
        if u.role == UserRole.TENANT_ADMIN:
            if getattr(u, "membership_locked", False):
                u.membership_locked = False
            # 管理员也占一个名额
            free_slots = max(0, free_slots - 1)
            continue
        should_lock = free_slots <= 0
        if bool(getattr(u, "membership_locked", False)) != should_lock:
            u.membership_locked = should_lock
        if should_lock:
            locked_users += 1
        else:
            free_slots -= 1

    return {
        "unlocked": False,
        "locked_kbs": locked_kbs,
        "locked_docs": locked_docs,
        "locked_users": locked_users,
    }


def ensure_kb_unlocked(kb: KnowledgeBase) -> None:
    if getattr(kb, "membership_locked", False):
        raise _member_upsell("该知识库因会员到期已锁定，续费会员后自动解锁（数据不会删除）")


def ensure_doc_unlocked(doc: Document) -> None:
    if getattr(doc, "membership_locked", False):
        raise _member_upsell("该文档因会员到期已锁定，续费会员后自动解锁（数据不会删除）")


def check_kb_quota_with_membership(db: Session, tenant: Tenant) -> None:
    count = db.query(KnowledgeBase).filter(KnowledgeBase.tenant_id == tenant.id).count()
    if is_member(tenant):
        limit = tenant.max_knowledge_bases
        if count >= limit:
            raise HTTPException(status_code=400, detail="已达知识库数量上限")
        return
    # 非会员：按「未锁定 + 可新建」理解——总数达到免费上限就不能再建
    if count >= FREE_MAX_KNOWLEDGE_BASES:
        raise _member_upsell(
            f"非会员最多只能创建 {FREE_MAX_KNOWLEDGE_BASES} 个知识库，快去成为会员吧！"
        )


def check_document_quota_with_membership(db: Session, tenant: Tenant, kb_id: int) -> None:
    kb = db.query(KnowledgeBase).filter(KnowledgeBase.id == kb_id, KnowledgeBase.tenant_id == tenant.id).first()
    if kb:
        ensure_kb_unlocked(kb)
    if is_member(tenant):
        count = db.query(Document).filter(Document.tenant_id == tenant.id).count()
        if count >= tenant.max_documents:
            raise HTTPException(status_code=400, detail="已达文档数量上限")
        return
    count = (
        db.query(Document)
        .filter(Document.tenant_id == tenant.id, Document.kb_id == kb_id)
        .count()
    )
    if count >= FREE_MAX_DOCS_PER_KB:
        raise _member_upsell(
            f"非会员每个知识库最多只能有 {FREE_MAX_DOCS_PER_KB} 个文档，快去成为会员吧！"
        )


def check_file_size_with_membership(tenant: Tenant, size_bytes: int) -> None:
    if is_member(tenant):
        max_mb = tenant.max_file_size_mb or 50
    else:
        max_mb = FREE_MAX_FILE_SIZE_MB
    max_bytes = max_mb * 1024 * 1024
    if size_bytes > max_bytes:
        if is_member(tenant):
            raise HTTPException(status_code=400, detail=f"文件超过 {max_mb}MB 限制")
        raise _member_upsell(
            f"非会员每个文档大小不能超过 {FREE_MAX_FILE_SIZE_MB}MB，快去成为会员吧！"
        )


def check_user_quota_with_membership(db: Session, tenant: Tenant) -> None:
    count = db.query(User).filter(User.tenant_id == tenant.id).count()
    if is_member(tenant):
        limit = getattr(tenant, "max_users", 100) or 100
        if count >= limit:
            raise HTTPException(status_code=400, detail="已达用户数量上限（由平台配置）")
        return
    if count >= FREE_MAX_USERS:
        raise _member_upsell(
            f"非会员用户管理最多只能开通 {FREE_MAX_USERS} 个用户，快去成为会员吧！"
        )


def do_checkin(db: Session, tenant: Tenant, user: User) -> dict:
    """签到领取 1 日会员，每用户最多 7 次，每天一次。"""
    count = int(getattr(user, "checkin_count", 0) or 0)
    if count >= CHECKIN_MAX_DAYS:
        raise HTTPException(status_code=400, detail=f"签到已达上限（共 {CHECKIN_MAX_DAYS} 天），请开通会员套餐")
    today = date.today().isoformat()
    if getattr(user, "last_checkin_date", None) == today:
        raise HTTPException(status_code=400, detail="今天已经签到过了，明天再来吧")
    user.checkin_count = count + 1
    user.last_checkin_date = today
    extend_membership(tenant, 1)
    sync_membership_locks(db, tenant)
    return {
        "message": f"签到成功，已领取 1 日会员（{user.checkin_count}/{CHECKIN_MAX_DAYS}）",
        **member_status(tenant, user),
    }
