from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api import (
    audit,
    auth,
    chat,
    departments,
    documents,
    feedback_todos,
    knowledge_bases,
    membership,
    platform,
    users,
)
from app.config import settings
from app.database import Base, SessionLocal, engine
from app.models.entities import PlatformAdmin
from app.core.security import hash_password


def seed_platform_admin():
    db = SessionLocal()
    try:
        if not db.query(PlatformAdmin).first():
            db.add(
                PlatformAdmin(
                    username="platform",
                    password_hash=hash_password("platform123"),
                )
            )
            db.commit()
    finally:
        db.close()


def _migrate_tenant_columns():
    """SQLite 等无 Alembic 时补列，避免旧库缺字段。"""
    from sqlalchemy import inspect, text

    insp = inspect(engine)
    if "tenants" not in insp.get_table_names():
        return
    cols = {c["name"] for c in insp.get_columns("tenants")}
    with engine.begin() as conn:
        if "max_users" not in cols:
            conn.execute(text("ALTER TABLE tenants ADD COLUMN max_users INTEGER DEFAULT 100"))
        if "features_json" not in cols:
            conn.execute(text("ALTER TABLE tenants ADD COLUMN features_json TEXT"))
        if "membership_expires_at" not in cols:
            conn.execute(text("ALTER TABLE tenants ADD COLUMN membership_expires_at DATETIME"))


def _migrate_membership_lock_columns():
    from sqlalchemy import inspect, text

    insp = inspect(engine)
    with engine.begin() as conn:
        if "knowledge_bases" in insp.get_table_names():
            cols = {c["name"] for c in insp.get_columns("knowledge_bases")}
            if "membership_locked" not in cols:
                conn.execute(text("ALTER TABLE knowledge_bases ADD COLUMN membership_locked BOOLEAN DEFAULT 0"))
        if "documents" in insp.get_table_names():
            cols = {c["name"] for c in insp.get_columns("documents")}
            if "membership_locked" not in cols:
                conn.execute(text("ALTER TABLE documents ADD COLUMN membership_locked BOOLEAN DEFAULT 0"))
        if "users" in insp.get_table_names():
            cols = {c["name"] for c in insp.get_columns("users")}
            if "membership_locked" not in cols:
                conn.execute(text("ALTER TABLE users ADD COLUMN membership_locked BOOLEAN DEFAULT 0"))
            if "checkin_count" not in cols:
                conn.execute(text("ALTER TABLE users ADD COLUMN checkin_count INTEGER DEFAULT 0"))
            if "last_checkin_date" not in cols:
                conn.execute(text("ALTER TABLE users ADD COLUMN last_checkin_date VARCHAR(20)"))
        if "membership_orders" in insp.get_table_names():
            cols = {c["name"] for c in insp.get_columns("membership_orders")}
            if "refund_fen" not in cols:
                conn.execute(text("ALTER TABLE membership_orders ADD COLUMN refund_fen INTEGER"))
            if "refund_reason" not in cols:
                conn.execute(text("ALTER TABLE membership_orders ADD COLUMN refund_reason VARCHAR(200)"))
            if "refunded_at" not in cols:
                conn.execute(text("ALTER TABLE membership_orders ADD COLUMN refunded_at DATETIME"))
        if "documents" in insp.get_table_names():
            cols = {c["name"] for c in insp.get_columns("documents")}
            if "parse_progress" not in cols:
                conn.execute(text("ALTER TABLE documents ADD COLUMN parse_progress INTEGER DEFAULT 0"))


def _migrate_feedback_reason_columns():
    """为消息与审计日志补反馈原因字段。"""
    from sqlalchemy import inspect, text

    insp = inspect(engine)
    with engine.begin() as conn:
        for table in ("chat_messages", "qa_logs"):
            if table not in insp.get_table_names():
                continue
            cols = {c["name"] for c in insp.get_columns(table)}
            if "feedback_reason" not in cols:
                conn.execute(text(f"ALTER TABLE {table} ADD COLUMN feedback_reason TEXT"))


@asynccontextmanager
async def lifespan(_: FastAPI):
    Base.metadata.create_all(bind=engine)
    _migrate_tenant_columns()
    _migrate_membership_lock_columns()
    _migrate_feedback_reason_columns()
    Path(settings.upload_dir).mkdir(parents=True, exist_ok=True)
    Path(settings.chroma_persist_dir).mkdir(parents=True, exist_ok=True)
    seed_platform_admin()
    yield


app = FastAPI(title="企业多租户智能知识库", version="1.0.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth.router, prefix="/api")
app.include_router(platform.router, prefix="/api")
app.include_router(departments.router, prefix="/api")
app.include_router(users.router, prefix="/api")
app.include_router(knowledge_bases.router, prefix="/api")
app.include_router(documents.router, prefix="/api")
app.include_router(chat.router, prefix="/api")
app.include_router(feedback_todos.router, prefix="/api")
app.include_router(membership.router, prefix="/api")
app.include_router(audit.router, prefix="/api")


@app.get("/api/health")
def health():
    db_kind = "postgresql" if settings.database_url.startswith("postgresql") else "sqlite"
    return {"status": "ok", "db": db_kind}


@app.get("/api/health/qwen")
def health_qwen():
    from app.services.qwen_client import probe_qwen

    return probe_qwen()
