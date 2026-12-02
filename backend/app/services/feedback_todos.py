"""差评反馈 → 管理员待办，并生成「该补什么文档」建议。"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy.orm import Session

from app.models.entities import (
    ChatMessage,
    ChatSession,
    FeedbackTodo,
    FeedbackTodoStatus,
    KnowledgeBase,
    QALog,
    User,
)


def build_doc_suggestion(question: str, reason: str | None, kb_names: list[str]) -> str:
    q = (question or "").strip() or "（未记录问题）"
    r = reason or ""
    scope = "、".join(kb_names) if kb_names else "相关知识库"
    topic = q if len(q) <= 60 else q[:57] + "…"

    if "过时" in r or "制度不符" in r:
        return f"建议在「{scope}」更新现行制度/说明文档，核对并覆盖问题：「{topic}」。"
    if "缺少" in r or "没有相关" in r or "知识库缺少" in r:
        return f"建议在「{scope}」新建专题文档，专门回答：「{topic}」。"
    if "不完整" in r:
        return f"建议在「{scope}」补充更完整材料（流程/细则/附件），补齐问题：「{topic}」。"
    if "没有依据" in r or "引用不准" in r:
        return f"建议在「{scope}」上传可引用的原始制度/手册，并确保能支撑问题：「{topic}」。"
    if "不准确" in r or "答非所问" in r:
        return f"建议修订「{scope}」中易混淆内容，或补充权威口径，避免再答偏问题：「{topic}」。"
    return f"建议检查「{scope}」资料覆盖面，补充与问题「{topic}」直接相关的文档。"


def _kb_names(db: Session, tenant_id: int, kb_ids_raw: str) -> tuple[str, list[str]]:
    ids: list[int] = []
    for part in (kb_ids_raw or "").split(","):
        part = part.strip()
        if part.isdigit():
            ids.append(int(part))
    if not ids:
        return "", []
    rows = (
        db.query(KnowledgeBase)
        .filter(KnowledgeBase.tenant_id == tenant_id, KnowledgeBase.id.in_(ids))
        .all()
    )
    names = [r.name for r in rows]
    return "、".join(names), names


def upsert_todo_from_feedback(
    db: Session,
    *,
    tenant_id: int,
    user: User,
    message: ChatMessage,
    session: ChatSession,
    feedback: int,
    reason: str | None,
    qa_log: QALog | None,
) -> FeedbackTodo | None:
    """差评生成/更新待办；改为好评时自动关闭未处理待办。"""
    existing = (
        db.query(FeedbackTodo)
        .filter(
            FeedbackTodo.tenant_id == tenant_id,
            FeedbackTodo.message_id == message.id,
            FeedbackTodo.status == FeedbackTodoStatus.OPEN,
        )
        .order_by(FeedbackTodo.id.desc())
        .first()
    )

    if feedback == 1:
        if existing:
            existing.status = FeedbackTodoStatus.DISMISSED
            existing.resolved_at = datetime.utcnow()
            existing.resolved_by = user.id
        return existing

    if feedback != -1:
        return None

    prev_user = (
        db.query(ChatMessage)
        .filter(
            ChatMessage.session_id == message.session_id,
            ChatMessage.id < message.id,
            ChatMessage.role == "user",
        )
        .order_by(ChatMessage.id.desc())
        .first()
    )
    question = (qa_log.question if qa_log else None) or (prev_user.content if prev_user else "") or "（未知问题）"
    kb_ids = (qa_log.kb_ids if qa_log else None) or session.kb_ids or ""
    kb_names_str, kb_name_list = _kb_names(db, tenant_id, kb_ids)
    suggestion = build_doc_suggestion(question, reason, kb_name_list)
    answer = (qa_log.answer if qa_log else None) or message.content or ""
    preview = answer if len(answer) <= 240 else answer[:237] + "…"

    if existing:
        existing.question = question
        existing.answer_preview = preview
        existing.feedback = -1
        existing.feedback_reason = reason
        existing.kb_ids = kb_ids
        existing.kb_names = kb_names_str or None
        existing.suggestion = suggestion
        existing.qa_log_id = qa_log.id if qa_log else existing.qa_log_id
        return existing

    todo = FeedbackTodo(
        tenant_id=tenant_id,
        user_id=user.id,
        message_id=message.id,
        qa_log_id=qa_log.id if qa_log else None,
        question=question,
        answer_preview=preview,
        feedback=-1,
        feedback_reason=reason,
        kb_ids=kb_ids,
        kb_names=kb_names_str or None,
        suggestion=suggestion,
        status=FeedbackTodoStatus.OPEN,
    )
    db.add(todo)
    return todo
