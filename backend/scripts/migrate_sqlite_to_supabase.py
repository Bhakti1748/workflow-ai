"""
Legacy SQLite -> Supabase PostgreSQL Migration Script

Preserves backend/workflow_ai.db intact while migrating existing SQLite records
(tasks, subtasks, work_items, daily_plans) into Supabase PostgreSQL under a
verified Supabase Auth user UUID.

Usage:
  # Preview records without writing to Supabase:
  python backend/scripts/migrate_sqlite_to_supabase.py --user-id <SUPABASE_AUTH_USER_UUID> --dry-run

  # Perform idempotent migration (requires server-side SUPABASE_SECRET_KEY or SUPABASE_SERVICE_ROLE_KEY):
  set SUPABASE_SECRET_KEY=sb_secret_...
  python backend/scripts/migrate_sqlite_to_supabase.py --user-id <SUPABASE_AUTH_USER_UUID>
"""

import argparse
import json
import os
import sqlite3
import sys
import uuid
from typing import Any, Dict, List, Optional

import httpx
from dotenv import load_dotenv

BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_SQLITE_PATH = os.path.join(BACKEND_DIR, "workflow_ai.db")


def _normalize_uuid(val: Optional[str]) -> str:
    if val:
        try:
            return str(uuid.UUID(val))
        except ValueError:
            pass
    return str(uuid.uuid4())


def _safe_json_list(raw: Optional[str]) -> List[Any]:
    if not raw:
        return []
    try:
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, list) else []
    except Exception:
        return []


def read_sqlite_records(db_path: str) -> Dict[str, List[Dict[str, Any]]]:
    if not os.path.exists(db_path):
        raise FileNotFoundError(f"SQLite database not found at: {db_path}")

    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        existing_tables = {
            row[0]
            for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
        tasks = (
            [dict(r) for r in conn.execute("SELECT * FROM tasks ORDER BY created_at ASC").fetchall()]
            if "tasks" in existing_tables
            else []
        )
        plans = (
            [dict(r) for r in conn.execute("SELECT * FROM daily_plans ORDER BY created_at ASC").fetchall()]
            if "daily_plans" in existing_tables
            else []
        )
        work_items = (
            [dict(r) for r in conn.execute("SELECT * FROM work_items ORDER BY created_at ASC").fetchall()]
            if "work_items" in existing_tables
            else []
        )
        return {"tasks": tasks, "plans": plans, "work_items": work_items}
    finally:
        conn.close()


def _upsert_rows(
    client: httpx.Client,
    rest_url: str,
    headers: Dict[str, str],
    table: str,
    rows: List[Dict[str, Any]],
) -> None:
    if not rows:
        return
    resp = client.post(
        f"{rest_url}/{table}",
        headers={**headers, "Prefer": "resolution=merge-duplicates,return=minimal"},
        params={"on_conflict": "id"},
        json=rows,
    )
    if not resp.is_success:
        raise RuntimeError(f"Failed to migrate {table}: {resp.status_code} {resp.text}")


def migrate(sqlite_path: str, target_user_id: str, dry_run: bool = False) -> None:
    target_user_uuid = str(uuid.UUID(target_user_id))
    data = read_sqlite_records(sqlite_path)

    print(
        f"Found in SQLite ({sqlite_path}): "
        f"{len(data['work_items'])} work_items, "
        f"{len(data['tasks'])} tasks, "
        f"{len(data['plans'])} plans."
    )

    work_item_rows: List[Dict[str, Any]] = []
    work_item_id_map: Dict[str, str] = {}
    for wi in data["work_items"]:
        new_id = _normalize_uuid(wi.get("id"))
        if wi.get("id"):
            work_item_id_map[wi["id"]] = new_id
        work_item_rows.append({
            "id": new_id,
            "user_id": target_user_uuid,
            "source_type": wi.get("source_type") or "text",
            "source_filename": wi.get("source_filename") or "",
            "raw_content": wi.get("raw_content") or "(migrated)",
            "summary": wi.get("summary") or "",
            "reasoning_summary": wi.get("reasoning_summary") or "",
            "people_detected": _safe_json_list(wi.get("people_detected_json")),
        })

    task_rows: List[Dict[str, Any]] = []
    subtask_rows: List[Dict[str, Any]] = []
    for t in data["tasks"]:
        task_uuid = _normalize_uuid(t.get("id"))
        raw_wi_id = t.get("work_item_id")
        mapped_wi_id = work_item_id_map.get(raw_wi_id) if raw_wi_id else None

        priority = t.get("priority") if t.get("priority") in ("high", "medium", "low") else "medium"
        status = t.get("status") if t.get("status") in ("todo", "in_progress", "completed") else "todo"

        task_rows.append({
            "id": task_uuid,
            "user_id": target_user_uuid,
            "work_item_id": mapped_wi_id,
            "title": (t.get("title") or "Untitled Task").strip() or "Untitled Task",
            "description": t.get("description") or "",
            "priority": priority,
            "status": status,
            "deadline": t.get("deadline") or "",
            "estimated_minutes": max(1, int(t.get("estimated_minutes") or 30)),
            "category": t.get("category") or "General",
            "assignee": t.get("assignee") or "Me",
            "dependencies": _safe_json_list(t.get("dependencies_json")),
        })

        for idx, st in enumerate(_safe_json_list(t.get("subtasks_json"))):
            if not isinstance(st, dict):
                continue
            title = (st.get("title") or "").strip()
            if not title:
                continue
            subtask_rows.append({
                "id": _normalize_uuid(st.get("id")),
                "task_id": task_uuid,
                "user_id": target_user_uuid,
                "title": title,
                "completed": bool(st.get("completed", False)),
                "position": idx,
            })

    plan_rows: List[Dict[str, Any]] = []
    for p in data["plans"]:
        plan_uuid = _normalize_uuid(p.get("id"))
        raw_schedule = p.get("schedule_json")
        schedule_list: List[Any] = []
        recommendations: List[Any] = []
        working_hours = float(p.get("working_hours") or 8.0)
        working_hours = min(16.0, max(1.0, working_hours))
        total_planned_minutes = int(working_hours * 60)

        if raw_schedule:
            try:
                parsed = json.loads(raw_schedule)
                if isinstance(parsed, dict):
                    schedule_list = parsed.get("schedule", [])
                    recommendations = parsed.get("recommendations", [])
                    total_planned_minutes = int(parsed.get("total_planned_minutes", total_planned_minutes))
                elif isinstance(parsed, list):
                    schedule_list = parsed
            except Exception:
                pass

        plan_rows.append({
            "id": plan_uuid,
            "user_id": target_user_uuid,
            "plan_date": p.get("plan_date") or "",
            "start_time": "09:00 AM",
            "working_hours": working_hours,
            "total_planned_minutes": max(0, total_planned_minutes),
            "summary": p.get("summary") or "",
            "schedule": schedule_list if isinstance(schedule_list, list) else [],
            "recommendations": recommendations if isinstance(recommendations, list) else [],
        })

    print(
        f"Prepared payload for user {target_user_uuid}: "
        f"{len(work_item_rows)} work_items, {len(task_rows)} tasks, "
        f"{len(subtask_rows)} subtasks, {len(plan_rows)} plans."
    )

    if dry_run:
        print("Dry-run complete. No changes written to Supabase.")
        return

    load_dotenv(os.path.join(BACKEND_DIR, ".env"))
    supabase_url = os.getenv("SUPABASE_URL", "").strip().rstrip("/")
    secret_key = (
        os.getenv("SUPABASE_SECRET_KEY", "").strip()
        or os.getenv("SUPABASE_SERVICE_ROLE_KEY", "").strip()
    )
    if not supabase_url or not secret_key:
        raise RuntimeError(
            "SUPABASE_URL and SUPABASE_SECRET_KEY (or SUPABASE_SERVICE_ROLE_KEY) "
            "must be set in server environment to run migration."
        )

    rest_url = f"{supabase_url}/rest/v1"
    headers = {
        "apikey": secret_key,
        "Authorization": f"Bearer {secret_key}",
        "Content-Type": "application/json",
    }

    with httpx.Client(timeout=20.0) as client:
        _upsert_rows(client, rest_url, headers, "work_items", work_item_rows)
        _upsert_rows(client, rest_url, headers, "tasks", task_rows)
        _upsert_rows(client, rest_url, headers, "subtasks", subtask_rows)
        _upsert_rows(client, rest_url, headers, "plans", plan_rows)

    print("SQLite -> Supabase PostgreSQL migration completed successfully!")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Migrate legacy WorkFlow AI SQLite data to Supabase PostgreSQL.")
    parser.add_argument("--sqlite-path", default=DEFAULT_SQLITE_PATH, help="Path to workflow_ai.db")
    parser.add_argument("--user-id", required=True, help="Target Supabase auth.users(id) UUID")
    parser.add_argument("--dry-run", action="store_true", help="Inspect records without writing to Supabase")
    args = parser.parse_args()

    try:
        migrate(args.sqlite_path, args.user_id, dry_run=args.dry_run)
    except Exception as exc:
        print(f"Migration failed: {exc}", file=sys.stderr)
        sys.exit(1)
