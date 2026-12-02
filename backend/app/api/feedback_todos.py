from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.deps import TenantUserContext, require_tenant_admin
from app.database import get_db
from app.models.entities import FeedbackTodo, FeedbackTodoStatus, User

router = APIRouter(prefix="/feedback-todos", tags=["反馈待办"])


class TodoStatusIn(BaseModel):
    status: FeedbackTodoStatus = Field(description="open / done / dismissed")


def _item(todo: FeedbackTodo, username: str | None = None) -> dict:
    return {
        "id": todo.id,
        "user_id": todo.user_id,
        "username": username,
        "message_id": todo.message_id,
        "qa_log_id": todo.qa_log_id,
        "question": todo.question,
        "answer_preview": todo.answer_preview,
        "feedback": todo.feedback,
        "feedback_reason": todo.feedback_reason,
        "kb_ids": [int(x) for x in (todo.kb_ids or "").split(",") if x.strip().isdigit()],
        "kb_names": todo.kb_names,
        "suggestion": todo.suggestion,
        "status": todo.status.value if hasattr(todo.status, "value") else str(todo.status),
        "created_at": todo.created_at.isoformat() if todo.created_at else None,
        "resolved_at": todo.resolved_at.isoformat() if todo.resolved_at else None,
    }


@router.get("")
def list_todos(
    status: FeedbackTodoStatus | None = Query(None),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    ctx: TenantUserContext = Depends(require_tenant_admin),
    db: Session = Depends(get_db),
):
    q = db.query(FeedbackTodo).filter(FeedbackTodo.tenant_id == ctx.tenant.id)
    if status is not None:
        q = q.filter(FeedbackTodo.status == status)
    total = q.count()
    rows = q.order_by(FeedbackTodo.id.desc()).offset((page - 1) * page_size).limit(page_size).all()
    user_ids = {r.user_id for r in rows}
    users = {
        u.id: u.username
        for u in db.query(User).filter(User.tenant_id == ctx.tenant.id, User.id.in_(user_ids)).all()
    } if user_ids else {}
    return {
        "total": total,
        "items": [_item(r, users.get(r.user_id)) for r in rows],
    }


@router.get("/summary")
def todos_summary(
    ctx: TenantUserContext = Depends(require_tenant_admin),
    db: Session = Depends(get_db),
):
    open_count = (
        db.query(FeedbackTodo)
        .filter(
            FeedbackTodo.tenant_id == ctx.tenant.id,
            FeedbackTodo.status == FeedbackTodoStatus.OPEN,
        )
        .count()
    )
    return {"open_count": open_count}


@router.post("/{todo_id}/status")
def update_todo_status(
    todo_id: int,
    body: TodoStatusIn,
    ctx: TenantUserContext = Depends(require_tenant_admin),
    db: Session = Depends(get_db),
):
    todo = (
        db.query(FeedbackTodo)
        .filter(FeedbackTodo.id == todo_id, FeedbackTodo.tenant_id == ctx.tenant.id)
        .first()
    )
    if not todo:
        raise HTTPException(status_code=404, detail="待办不存在")
    todo.status = body.status
    if body.status in (FeedbackTodoStatus.DONE, FeedbackTodoStatus.DISMISSED):
        todo.resolved_at = datetime.utcnow()
        todo.resolved_by = ctx.user.id
    else:
        todo.resolved_at = None
        todo.resolved_by = None
    db.commit()
    return {"message": "已更新", "id": todo.id, "status": todo.status.value}
