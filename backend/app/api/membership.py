from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.config import settings
from app.core.deps import TenantUserContext, require_tenant_admin
from app.database import get_db
from app.models.entities import MembershipOrder, MembershipOrderStatus, Tenant
from app.models.entities import User
from app.services.membership import (
    REFUND_REASONS,
    build_refund_preview,
    do_checkin,
    extend_membership,
    is_member,
    member_status,
    sync_membership_locks,
)
from app.services.membership_plans import PLANS, get_plan
from app.services.wechat_pay import (
    WeChatPayError,
    create_native_order,
    new_out_trade_no,
    notify_fail_xml,
    notify_success_xml,
    verify_and_parse_notify,
    wechat_pay_configured,
)

router = APIRouter(prefix="/membership", tags=["会员"])


class CreateOrderIn(BaseModel):
    plan_code: str = Field(min_length=1, max_length=40)


class RefundIn(BaseModel):
    reason: str = Field(min_length=1, max_length=200)


def _extend_tenant_membership(db: Session, tenant: Tenant, days: int) -> None:
    extend_membership(tenant, days)
    sync_membership_locks(db, tenant)


def _reset_tenant_membership(db: Session, tenant: Tenant) -> None:
    tenant.membership_expires_at = None
    # 早期演示曾把会员写到 expires_at，重置时一并清掉，避免租户被误锁
    if settings.membership_demo_pay:
        tenant.expires_at = None
    sync_membership_locks(db, tenant)


def _demo_enabled() -> bool:
    """无商户号时可用演示支付；若已配置微信则走真实支付。"""
    if wechat_pay_configured():
        return False
    return bool(settings.membership_demo_pay)


def _order_out(o: MembershipOrder, *, demo: bool | None = None) -> dict:
    return {
        "id": o.id,
        "out_trade_no": o.out_trade_no,
        "plan_code": o.plan_code,
        "plan_name": o.plan_name,
        "amount_fen": o.amount_fen,
        "amount_yuan": round(o.amount_fen / 100, 2),
        "days": o.days,
        "status": o.status.value if hasattr(o.status, "value") else str(o.status),
        "code_url": o.code_url,
        "demo": bool(demo) if demo is not None else (not o.code_url and _demo_enabled()),
        "created_at": o.created_at.isoformat() if o.created_at else None,
        "paid_at": o.paid_at.isoformat() if o.paid_at else None,
        "refund_fen": getattr(o, "refund_fen", None),
        "refund_yuan": round((o.refund_fen or 0) / 100, 2) if getattr(o, "refund_fen", None) is not None else None,
        "refund_reason": getattr(o, "refund_reason", None),
        "refunded_at": o.refunded_at.isoformat() if getattr(o, "refunded_at", None) else None,
    }


def _clear_membership_and_checkin(db: Session, tenant: Tenant, user: User | None) -> None:
    _reset_tenant_membership(db, tenant)
    if user:
        user.checkin_count = 0
        user.last_checkin_date = None


def _mark_paid(db: Session, order: MembershipOrder, transaction_id: str | None = None) -> None:
    if order.status == MembershipOrderStatus.PAID:
        return
    order.status = MembershipOrderStatus.PAID
    order.transaction_id = transaction_id
    order.paid_at = datetime.utcnow()
    tenant = db.query(Tenant).filter(Tenant.id == order.tenant_id).first()
    if tenant:
        _extend_tenant_membership(db, tenant, order.days)


@router.get("/plans")
def list_plans(
    ctx: TenantUserContext = Depends(require_tenant_admin),
    db: Session = Depends(get_db),
):
    from app.models.entities import Document, KnowledgeBase

    tenant = db.query(Tenant).filter(Tenant.id == ctx.tenant.id).first() or ctx.tenant
    user = db.query(User).filter(User.id == ctx.user.id).first() or ctx.user
    # 每次进入会员页时同步锁定状态（到期自动锁、续费自动解）
    sync_membership_locks(db, tenant)
    db.commit()
    status = member_status(tenant, user)
    return {
        "pay_configured": wechat_pay_configured(),
        "demo_pay": _demo_enabled(),
        "items": PLANS,
        "locked_kbs": db.query(KnowledgeBase)
        .filter(KnowledgeBase.tenant_id == tenant.id, KnowledgeBase.membership_locked.is_(True))
        .count(),
        "locked_docs": db.query(Document)
        .filter(Document.tenant_id == tenant.id, Document.membership_locked.is_(True))
        .count(),
        **status,
    }


@router.post("/checkin")
def checkin(
    ctx: TenantUserContext = Depends(require_tenant_admin),
    db: Session = Depends(get_db),
):
    """新用户签到领取 1 日会员，每账号最多 7 天。"""
    tenant = db.query(Tenant).filter(Tenant.id == ctx.tenant.id).first()
    user = db.query(User).filter(User.id == ctx.user.id).first()
    if not tenant or not user:
        raise HTTPException(status_code=404, detail="用户或租户不存在")
    result = do_checkin(db, tenant, user)
    db.commit()
    return result


@router.get("/refund/preview")
def refund_preview(
    ctx: TenantUserContext = Depends(require_tenant_admin),
    db: Session = Depends(get_db),
):
    """售后退款预览：按天折算可退金额 + 退款原因列表。"""
    tenant = db.query(Tenant).filter(Tenant.id == ctx.tenant.id).first()
    if not tenant:
        raise HTTPException(status_code=404, detail="租户不存在")
    if not is_member(tenant):
        raise HTTPException(status_code=400, detail="当前不是会员，无需退款")
    return build_refund_preview(db, tenant)


@router.post("/refund")
def apply_refund(
    body: RefundIn,
    ctx: TenantUserContext = Depends(require_tenant_admin),
    db: Session = Depends(get_db),
):
    """
    售后退款：选择原因后按天折算退款，并结束会员（超额数据锁定保留）。
    演示模式仅记账，不真实打款。
    """
    from app.services.membership import calc_prorated_refund, calc_used_days, latest_refundable_order

    tenant = db.query(Tenant).filter(Tenant.id == ctx.tenant.id).first()
    user = db.query(User).filter(User.id == ctx.user.id).first()
    if not tenant:
        raise HTTPException(status_code=404, detail="租户不存在")
    if not is_member(tenant):
        raise HTTPException(status_code=400, detail="当前不是会员，无需退款")

    reason = (body.reason or "").strip()
    if not reason:
        raise HTTPException(status_code=400, detail="请选择退款原因")
    if reason not in REFUND_REASONS and len(reason) < 2:
        raise HTTPException(status_code=400, detail="退款原因无效")

    order = latest_refundable_order(db, tenant.id)
    refund_fen = 0
    used_days = 0
    if order:
        used_days = calc_used_days(order.paid_at)
        calc = calc_prorated_refund(order.amount_fen, order.days, used_days)
        refund_fen = calc["refund_fen"]
        order.status = MembershipOrderStatus.REFUNDED
        order.refund_fen = refund_fen
        order.refund_reason = reason
        order.refunded_at = datetime.utcnow()

    _clear_membership_and_checkin(db, tenant, user)
    db.commit()
    db.refresh(tenant)
    if user:
        db.refresh(user)

    if order:
        msg = (
            f"售后已受理：已使用 {used_days} 天，退还 ¥{refund_fen / 100:.2f}"
            + ("（演示记账，未真实打款）" if _demo_enabled() else "（将原路退回）")
        )
    else:
        msg = "已关闭签到会员（无支付订单，无可退金额）"

    return {
        "message": msg,
        "refund_fen": refund_fen,
        "refund_yuan": round(refund_fen / 100, 2),
        "used_days": used_days,
        "reason": reason,
        "demo": _demo_enabled(),
        **member_status(tenant, user),
    }


@router.post("/reset")
def reset_membership(
    ctx: TenantUserContext = Depends(require_tenant_admin),
    db: Session = Depends(get_db),
):
    """兼容旧接口：等同无金额关闭会员（请优先使用售后退款）。"""
    tenant = db.query(Tenant).filter(Tenant.id == ctx.tenant.id).first()
    user = db.query(User).filter(User.id == ctx.user.id).first()
    if not tenant:
        raise HTTPException(status_code=404, detail="租户不存在")
    _clear_membership_and_checkin(db, tenant, user)
    db.commit()
    db.refresh(tenant)
    if user:
        db.refresh(user)
    return {
        "message": "已关闭会员，签到进度已清空，超额数据已锁定（未删除）",
        **member_status(tenant, user),
    }


@router.post("/orders")
def create_order(
    body: CreateOrderIn,
    request: Request,
    ctx: TenantUserContext = Depends(require_tenant_admin),
    db: Session = Depends(get_db),
):
    plan = get_plan(body.plan_code)
    if not plan:
        raise HTTPException(status_code=400, detail="套餐不存在")

    use_demo = _demo_enabled()
    if not use_demo and not wechat_pay_configured():
        raise HTTPException(
            status_code=503,
            detail=(
                "尚未配置微信支付，且演示支付已关闭。"
                "请设置 MEMBERSHIP_DEMO_PAY=true，或填写微信商户参数。"
            ),
        )

    out_trade_no = new_out_trade_no()
    order = MembershipOrder(
        tenant_id=ctx.tenant.id,
        user_id=ctx.user.id,
        out_trade_no=out_trade_no,
        plan_code=plan["code"],
        plan_name=plan["name"],
        amount_fen=plan["amount_fen"],
        days=plan["days"],
        status=MembershipOrderStatus.PENDING,
    )
    db.add(order)
    db.flush()

    if use_demo:
        order.code_url = None
        db.commit()
        db.refresh(order)
        return _order_out(order, demo=True)

    client_ip = request.client.host if request.client else "127.0.0.1"
    try:
        code_url = create_native_order(
            out_trade_no=out_trade_no,
            body=f"知识库会员-{plan['name']}",
            total_fee_fen=plan["amount_fen"],
            client_ip=client_ip,
        )
    except WeChatPayError as e:
        db.rollback()
        raise HTTPException(status_code=502, detail=str(e)) from e

    order.code_url = code_url
    db.commit()
    db.refresh(order)
    return _order_out(order, demo=False)


@router.get("/orders/{out_trade_no}")
def get_order(
    out_trade_no: str,
    ctx: TenantUserContext = Depends(require_tenant_admin),
    db: Session = Depends(get_db),
):
    order = (
        db.query(MembershipOrder)
        .filter(
            MembershipOrder.out_trade_no == out_trade_no,
            MembershipOrder.tenant_id == ctx.tenant.id,
        )
        .first()
    )
    if not order:
        raise HTTPException(status_code=404, detail="订单不存在")
    return _order_out(order)


@router.get("/orders")
def list_orders(
    ctx: TenantUserContext = Depends(require_tenant_admin),
    db: Session = Depends(get_db),
):
    rows = (
        db.query(MembershipOrder)
        .filter(MembershipOrder.tenant_id == ctx.tenant.id)
        .order_by(MembershipOrder.id.desc())
        .limit(50)
        .all()
    )
    return {"items": [_order_out(r) for r in rows]}


@router.post("/orders/{out_trade_no}/demo-pay")
def demo_pay(
    out_trade_no: str,
    ctx: TenantUserContext = Depends(require_tenant_admin),
    db: Session = Depends(get_db),
):
    """无商户号时的演示支付：不扣款，直接标记成功并续期。"""
    if not _demo_enabled():
        raise HTTPException(status_code=400, detail="当前未开启演示支付")
    order = (
        db.query(MembershipOrder)
        .filter(
            MembershipOrder.out_trade_no == out_trade_no,
            MembershipOrder.tenant_id == ctx.tenant.id,
        )
        .first()
    )
    if not order:
        raise HTTPException(status_code=404, detail="订单不存在")
    if order.code_url:
        raise HTTPException(status_code=400, detail="该订单为真实微信支付单，不能演示支付")
    _mark_paid(db, order, transaction_id=f"DEMO{out_trade_no[-10:]}")
    db.commit()
    db.refresh(order)
    return _order_out(order, demo=True)


@router.post("/wechat/notify")
async def wechat_notify(request: Request, db: Session = Depends(get_db)):
    """微信支付异步回调（无需登录）。"""
    raw = (await request.body()).decode("utf-8", errors="ignore")
    try:
        data = verify_and_parse_notify(raw)
    except WeChatPayError:
        return Response(content=notify_fail_xml("sign"), media_type="application/xml")

    out_trade_no = data.get("out_trade_no") or ""
    order = db.query(MembershipOrder).filter(MembershipOrder.out_trade_no == out_trade_no).first()
    if not order:
        return Response(content=notify_fail_xml("order"), media_type="application/xml")

    # 金额校验（分）
    try:
        total_fee = int(data.get("total_fee") or "0")
    except ValueError:
        total_fee = 0
    if total_fee != order.amount_fen:
        return Response(content=notify_fail_xml("fee"), media_type="application/xml")

    _mark_paid(db, order, transaction_id=data.get("transaction_id"))
    db.commit()

    return Response(content=notify_success_xml(), media_type="application/xml")
