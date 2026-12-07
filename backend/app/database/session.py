import os
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker
from .base import Base

DB_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "workflow_ai.db")
DATABASE_URL = f"sqlite:///{DB_PATH}"

engine = create_engine(
    DATABASE_URL,
    connect_args={"check_same_thread": False}
)

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

def _ensure_sqlite_columns():
    """Safely add new ownership columns to existing SQLite tables without losing existing data."""
    with engine.begin() as conn:
        task_cols = {row[1] for row in conn.execute(text("PRAGMA table_info(tasks)")).fetchall()}
        if task_cols:
            if "user_id" not in task_cols:
                conn.execute(text("ALTER TABLE tasks ADD COLUMN user_id VARCHAR(36) NOT NULL DEFAULT ''"))
            if "work_item_id" not in task_cols:
                conn.execute(text("ALTER TABLE tasks ADD COLUMN work_item_id VARCHAR(36)"))
            conn.execute(text("CREATE INDEX IF NOT EXISTS ix_tasks_user_id ON tasks (user_id)"))
            conn.execute(text("CREATE INDEX IF NOT EXISTS ix_tasks_work_item_id ON tasks (work_item_id)"))

        plan_cols = {row[1] for row in conn.execute(text("PRAGMA table_info(daily_plans)")).fetchall()}
        if plan_cols:
            if "user_id" not in plan_cols:
                conn.execute(text("ALTER TABLE daily_plans ADD COLUMN user_id VARCHAR(36) NOT NULL DEFAULT ''"))
            conn.execute(text("CREATE INDEX IF NOT EXISTS ix_daily_plans_user_id ON daily_plans (user_id)"))

def init_db():
    from ..models.task import Task  # noqa: F401
    from ..models.plan import DailyPlan  # noqa: F401
    from ..models.work_item import WorkItem  # noqa: F401
    Base.metadata.create_all(bind=engine)
    _ensure_sqlite_columns()
