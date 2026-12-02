from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.core.deps import TenantUserContext, get_current_tenant_user, require_tenant_admin
from app.core.permissions import list_accessible_kb_ids, user_can_access_kb, user_can_manage_kb
from app.database import get_db
from app.models.entities import Document, KBPermissionType, KnowledgeBase, KnowledgeBasePermission, UserRole
from app.services.document_pipeline import delete_document_vectors
from app.services.tenant_features import ensure_tenant_feature
from app.services.membership import check_kb_quota_with_membership, sync_membership_locks
from app.services.tenant_limits import ensure_tenant_active

router = APIRouter(prefix="/knowledge-bases", tags=["知识库"])


def _like_pattern(keyword: str) -> str:
    """模糊匹配模式；去掉通配符，避免用户输入破坏 LIKE。"""
    safe = (keyword or "").strip().replace("%", "").replace("_", "")
    return f"%{safe}%" if safe else "%"


class KBIn(BaseModel):
    name: str
    description: str | None = None
    is_public_in_tenant: bool = False


class KBOut(BaseModel):
    id: int
    name: str
    description: str | None
    is_public_in_tenant: bool
    is_active: bool
    can_manage: bool = False
    membership_locked: bool = False

    model_config = {"from_attributes": True}


class PermissionIn(BaseModel):
    user_id: int | None = None
    department_id: int | None = None
    permission: KBPermissionType


@router.get("")
def list_kbs(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    q: str | None = Query(None, max_length=100, description="模糊搜索知识库名/描述或文件名"),
    ctx: TenantUserContext = Depends(get_current_tenant_user),
    db: Session = Depends(get_db),
):
    ensure_tenant_feature(ctx.tenant, "knowledge_base")
    # 到期自动锁定超额数据；会员续费后自动解锁（不删数据）
    sync_membership_locks(db, ctx.tenant)
    db.commit()
    ids = list_accessible_kb_ids(db, ctx.user, include_inactive_for_admin=True)
    if not ids:
        return {"total": 0, "items": [], "matched_docs": []}

    query = db.query(KnowledgeBase).filter(KnowledgeBase.id.in_(ids))
    keyword = (q or "").strip()
    matched_docs: list[dict] = []

    if keyword:
        like = _like_pattern(keyword)
        doc_rows = (
            db.query(Document, KnowledgeBase)
            .join(KnowledgeBase, KnowledgeBase.id == Document.kb_id)
            .filter(
                Document.tenant_id == ctx.tenant.id,
                Document.kb_id.in_(ids),
                Document.filename.like(like),
            )
            .order_by(Document.id.desc())
            .limit(40)
            .all()
        )
        matched_docs = [
            {
                "id": doc.id,
                "filename": doc.filename,
                "kb_id": kb.id,
                "kb_name": kb.name,
                "status": doc.status.value if hasattr(doc.status, "value") else str(doc.status),
            }
            for doc, kb in doc_rows
        ]
        kb_ids_from_docs = {doc.kb_id for doc, _ in doc_rows}
        conds = [
            KnowledgeBase.name.like(like),
            KnowledgeBase.description.like(like),
        ]
        if kb_ids_from_docs:
            conds.append(KnowledgeBase.id.in_(kb_ids_from_docs))
        query = query.filter(or_(*conds))

    total = query.count()
    items = query.order_by(KnowledgeBase.id.desc()).offset((page - 1) * page_size).limit(page_size).all()
    out = []
    for kb in items:
        out.append(
            KBOut(
                id=kb.id,
                name=kb.name,
                description=kb.description,
                is_public_in_tenant=kb.is_public_in_tenant,
                is_active=kb.is_active,
                can_manage=user_can_manage_kb(db, ctx.user, kb),
                membership_locked=bool(getattr(kb, "membership_locked", False)),
            )
        )
    return {"total": total, "items": out, "matched_docs": matched_docs}


@router.post("", response_model=KBOut)
def create_kb(body: KBIn, ctx: TenantUserContext = Depends(require_tenant_admin), db: Session = Depends(get_db)):
    ensure_tenant_active(ctx.tenant)
    ensure_tenant_feature(ctx.tenant, "knowledge_base")
    check_kb_quota_with_membership(db, ctx.tenant)
    kb = KnowledgeBase(
        tenant_id=ctx.tenant.id,
        name=body.name,
        description=body.description,
        is_public_in_tenant=body.is_public_in_tenant,
    )
    db.add(kb)
    db.commit()
    db.refresh(kb)
    return KBOut(
        id=kb.id,
        name=kb.name,
        description=kb.description,
        is_public_in_tenant=kb.is_public_in_tenant,
        is_active=kb.is_active,
        can_manage=True,
        membership_locked=bool(getattr(kb, "membership_locked", False)),
    )


@router.put("/{kb_id}", response_model=KBOut)
def update_kb(
    kb_id: int,
    body: KBIn,
    ctx: TenantUserContext = Depends(require_tenant_admin),
    db: Session = Depends(get_db),
):
    kb = db.query(KnowledgeBase).filter(KnowledgeBase.id == kb_id, KnowledgeBase.tenant_id == ctx.tenant.id).first()
    if not kb:
        raise HTTPException(status_code=404, detail="知识库不存在")
    kb.name = body.name
    kb.description = body.description
    kb.is_public_in_tenant = body.is_public_in_tenant
    db.commit()
    db.refresh(kb)
    return KBOut(
        id=kb.id,
        name=kb.name,
        description=kb.description,
        is_public_in_tenant=kb.is_public_in_tenant,
        is_active=kb.is_active,
        can_manage=True,
        membership_locked=bool(getattr(kb, "membership_locked", False)),
    )


@router.post("/{kb_id}/toggle")
def toggle_kb(kb_id: int, active: bool, ctx: TenantUserContext = Depends(require_tenant_admin), db: Session = Depends(get_db)):
    kb = db.query(KnowledgeBase).filter(KnowledgeBase.id == kb_id, KnowledgeBase.tenant_id == ctx.tenant.id).first()
    if not kb:
        raise HTTPException(status_code=404, detail="知识库不存在")
    kb.is_active = active
    db.commit()
    return {"message": "ok", "is_active": kb.is_active}


@router.delete("/{kb_id}")
def delete_kb(kb_id: int, ctx: TenantUserContext = Depends(require_tenant_admin), db: Session = Depends(get_db)):
    kb = db.query(KnowledgeBase).filter(KnowledgeBase.id == kb_id, KnowledgeBase.tenant_id == ctx.tenant.id).first()
    if not kb:
        raise HTTPException(status_code=404, detail="知识库不存在")
    docs = db.query(Document).filter(Document.kb_id == kb.id).all()
    for doc in docs:
        delete_document_vectors(db, doc)
        db.delete(doc)
    db.query(KnowledgeBasePermission).filter(KnowledgeBasePermission.kb_id == kb.id).delete()
    db.delete(kb)
    db.commit()
    return {"message": "知识库已删除"}


def _ensure_kb_manage(db: Session, ctx: TenantUserContext, kb_id: int) -> KnowledgeBase:
    kb = db.query(KnowledgeBase).filter(KnowledgeBase.id == kb_id, KnowledgeBase.tenant_id == ctx.tenant.id).first()
    if not kb:
        raise HTTPException(status_code=404, detail="知识库不存在")
    if not user_can_manage_kb(db, ctx.user, kb):
        raise HTTPException(status_code=403, detail="需要该知识库的管理权限")
    return kb


@router.get("/{kb_id}/permissions")
def list_permissions(kb_id: int, ctx: TenantUserContext = Depends(get_current_tenant_user), db: Session = Depends(get_db)):
    _ensure_kb_manage(db, ctx, kb_id)
    perms = db.query(KnowledgeBasePermission).filter(KnowledgeBasePermission.kb_id == kb_id).all()
    return [
        {
            "id": p.id,
            "user_id": p.user_id,
            "department_id": p.department_id,
            "permission": p.permission.value,
        }
        for p in perms
    ]


@router.post("/{kb_id}/permissions")
def add_permission(
    kb_id: int,
    body: PermissionIn,
    ctx: TenantUserContext = Depends(get_current_tenant_user),
    db: Session = Depends(get_db),
):
    _ensure_kb_manage(db, ctx, kb_id)
    if not body.user_id and not body.department_id:
        raise HTTPException(status_code=400, detail="需指定 user_id 或 department_id")
    perm = KnowledgeBasePermission(
        tenant_id=ctx.tenant.id,
        kb_id=kb_id,
        user_id=body.user_id,
        department_id=body.department_id,
        permission=body.permission,
    )
    db.add(perm)
    db.commit()
    return {"message": "已添加"}


@router.delete("/permissions/{perm_id}")
def remove_permission(perm_id: int, ctx: TenantUserContext = Depends(get_current_tenant_user), db: Session = Depends(get_db)):
    perm = (
        db.query(KnowledgeBasePermission)
        .filter(KnowledgeBasePermission.id == perm_id, KnowledgeBasePermission.tenant_id == ctx.tenant.id)
        .first()
    )
    if not perm:
        raise HTTPException(status_code=404, detail="权限记录不存在")
    _ensure_kb_manage(db, ctx, perm.kb_id)
    db.delete(perm)
    db.commit()
    return {"message": "已删除"}


def _get_kb_or_403(db: Session, ctx: TenantUserContext, kb_id: int, manage: bool = False) -> KnowledgeBase:
    kb = db.query(KnowledgeBase).filter(KnowledgeBase.id == kb_id, KnowledgeBase.tenant_id == ctx.tenant.id).first()
    if not kb:
        raise HTTPException(status_code=404, detail="知识库不存在")
    ok = user_can_manage_kb(db, ctx.user, kb) if manage else user_can_access_kb(db, ctx.user, kb)
    if not ok:
        raise HTTPException(status_code=403, detail="无权限访问该知识库")
    return kb
