import copy
import io
import json
import os
import sys
import time
import uuid
from datetime import datetime, timezone
from unittest.mock import patch

import docx
import jwt
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

from backend.app.auth import supabase_auth
from backend.app.main import app
from backend.app.services import supabase_store


def _generate_ec_keypair_and_jwk(kid: str):
    private_key = ec.generate_private_key(ec.SECP256R1())
    public_jwk_json = jwt.algorithms.ECAlgorithm.to_jwk(private_key.public_key())
    jwk_dict = json.loads(public_jwk_json)
    jwk_dict.update({"kid": kid, "alg": "ES256", "use": "sig"})
    return private_key, jwk_dict


def _make_es256_token(
    private_key,
    kid: str,
    sub: str,
    email: str,
    iss: str,
    aud: str = "authenticated",
    exp_offset: int = 3600,
) -> str:
    now = int(time.time())
    payload = {
        "sub": sub,
        "email": email,
        "role": "authenticated",
        "aud": aud,
        "iss": iss,
        "iat": now,
        "exp": now + exp_offset,
    }
    return jwt.encode(payload, private_key, algorithm="ES256", headers={"kid": kid})


class InMemorySupabaseRestSimulator:
    """Simulates Supabase PostgREST + Postgres RLS (user_id isolation) for backend verification."""

    def __init__(self):
        self.tables = {
            "work_items": [],
            "tasks": [],
            "subtasks": [],
            "plans": [],
        }

    def _matches_params(self, row, params):
        if not params:
            return True
        for key, expr in params.items():
            if key in ("select", "order", "limit"):
                continue
            if key == "or":
                inner = expr.strip("()")
                matched = False
                for part in inner.split(","):
                    field, _, rest = part.partition(".ilike.")
                    term = rest.strip("*").lower()
                    if term in str(row.get(field, "")).lower():
                        matched = True
                        break
                if not matched:
                    return False
                continue
            if isinstance(expr, str) and expr.startswith("eq."):
                expected = expr[3:]
                if str(row.get(key)) != str(expected):
                    return False
        return True

    def request(self, method, user, path, context, params=None, json_body=None, prefer=None):
        assert user.access_token, "User access_token must be forwarded to Supabase PostgREST"
        table = path.strip("/")
        rows = self.tables[table]
        now_iso = datetime.now(timezone.utc).isoformat()

        if method == "GET":
            matched = [copy.deepcopy(r) for r in rows if r["user_id"] == user.id and self._matches_params(r, params)]
            if params and "order" in params and "created_at.desc" in params["order"]:
                matched.sort(key=lambda r: r.get("created_at", ""), reverse=True)
            if table == "tasks" and params and "subtasks(" in params.get("select", ""):
                for task_row in matched:
                    task_row["subtasks"] = [
                        copy.deepcopy(st)
                        for st in self.tables["subtasks"]
                        if st["task_id"] == task_row["id"] and st["user_id"] == user.id
                    ]
            if params and "limit" in params:
                matched = matched[: int(params["limit"])]
            return matched

        if method == "POST":
            items = json_body if isinstance(json_body, list) else [json_body]
            inserted = []
            for item in items:
                assert item.get("user_id") == user.id, "RLS violation: user_id mismatch on insert"
                new_row = copy.deepcopy(item)
                new_row.setdefault("id", str(uuid.uuid4()))
                new_row.setdefault("created_at", now_iso)
                new_row.setdefault("updated_at", now_iso)
                if table == "tasks":
                    wi_id = new_row.get("work_item_id")
                    if wi_id is not None:
                        assert any(
                            wi["id"] == wi_id and wi["user_id"] == user.id
                            for wi in self.tables["work_items"]
                        ), "FK/RLS violation: work_item not owned by user"
                if table == "subtasks":
                    assert any(
                        t["id"] == new_row["task_id"] and t["user_id"] == user.id
                        for t in self.tables["tasks"]
                    ), "FK/RLS violation: parent task not owned by user"
                rows.append(new_row)
                inserted.append(copy.deepcopy(new_row))
            return inserted

        if method == "PATCH":
            updated = []
            for r in rows:
                if r["user_id"] == user.id and self._matches_params(r, params):
                    r.update(copy.deepcopy(json_body))
                    r["updated_at"] = now_iso
                    updated.append(copy.deepcopy(r))
            return updated

        if method == "DELETE":
            deleted = []
            remaining = []
            for r in rows:
                if r["user_id"] == user.id and self._matches_params(r, params):
                    deleted.append(copy.deepcopy(r))
                else:
                    remaining.append(r)
            self.tables[table] = remaining
            if table == "tasks" and deleted:
                deleted_ids = {d["id"] for d in deleted}
                self.tables["subtasks"] = [
                    st for st in self.tables["subtasks"] if st["task_id"] not in deleted_ids
                ]
            return deleted

        raise AssertionError(f"Unexpected method {method}")


def run_supabase_phase4_tests():
    print("=" * 68)
    print("   WORKFLOW AI - PHASE 3 & 4 SUPABASE POSTGRESQL + AUTH TESTS")
    print("=" * 68)

    client = TestClient(app)

    supabase_url = os.getenv("SUPABASE_URL", "https://vakzzlocoeehgddcpgwd.supabase.co").rstrip("/")
    expected_iss = f"{supabase_url}/auth/v1"
    os.environ["SUPABASE_URL"] = supabase_url
    os.environ.setdefault("SUPABASE_PUBLISHABLE_KEY", "sb_publishable_test_key")

    kid = "test-ec-kid-1"
    priv_key, public_jwk = _generate_ec_keypair_and_jwk(kid)
    rogue_priv_key, _ = _generate_ec_keypair_and_jwk("rogue-kid")

    user_a_id = str(uuid.uuid4())
    user_b_id = str(uuid.uuid4())

    token_a = _make_es256_token(priv_key, kid, user_a_id, "user_a@example.com", expected_iss)
    token_b = _make_es256_token(priv_key, kid, user_b_id, "user_b@example.com", expected_iss)

    headers_a = {"Authorization": f"Bearer {token_a}"}
    headers_b = {"Authorization": f"Bearer {token_b}"}

    sim = InMemorySupabaseRestSimulator()

    with (
        patch.object(supabase_auth._jwks_cache, "get_keys", return_value=[public_jwk]),
        patch.object(supabase_store, "_rest_request", side_effect=sim.request),
    ):
        # 1. Public health endpoints
        print("\n--- 1. Testing Public Health & Database Engine Info ---")
        root_res = client.get("/")
        assert root_res.status_code == 200
        assert root_res.json().get("database") == "Supabase PostgreSQL"
        health_res = client.get("/api/health")
        assert health_res.status_code == 200
        assert health_res.json().get("database") == "Supabase PostgreSQL"
        print("✓ Root & /api/health report Supabase PostgreSQL cleanly.")

        # 2. Unauthenticated requests return 401
        print("\n--- 2. Testing Unauthenticated Requests Return 401 ---")
        protected_calls = [
            ("GET", "/api/dashboard"),
            ("GET", "/api/tasks"),
            ("POST", "/api/tasks"),
            ("POST", "/api/tasks/batch"),
            ("GET", f"/api/tasks/{uuid.uuid4()}"),
            ("PUT", f"/api/tasks/{uuid.uuid4()}"),
            ("DELETE", f"/api/tasks/{uuid.uuid4()}"),
            ("POST", f"/api/tasks/{uuid.uuid4()}/subtasks/{uuid.uuid4()}/toggle"),
            ("POST", f"/api/tasks/{uuid.uuid4()}/breakdown"),
            ("POST", "/api/analyze"),
            ("POST", "/api/upload"),
            ("GET", "/api/work-items"),
            ("GET", f"/api/work-items/{uuid.uuid4()}"),
            ("DELETE", f"/api/work-items/{uuid.uuid4()}"),
            ("POST", "/api/plan"),
            ("GET", "/api/plan/latest"),
            ("POST", "/api/assistant"),
            ("POST", "/api/assistant/chat"),
            ("POST", "/api/demo/seed"),
        ]
        for method, path in protected_calls:
            resp = client.request(method, path)
            assert resp.status_code == 401, f"{method} {path} returned {resp.status_code}"
            assert "bearer" in resp.headers.get("www-authenticate", "").lower()
        print(f"✓ All {len(protected_calls)} protected routes returned 401 when unauthenticated.")

        # 3. Invalid & expired tokens return 401
        print("\n--- 3. Testing Invalid & Expired Tokens Return 401 ---")
        expired_token = _make_es256_token(priv_key, kid, user_a_id, "a@example.com", expected_iss, exp_offset=-60)
        wrong_sig_token = _make_es256_token(rogue_priv_key, kid, user_a_id, "a@example.com", expected_iss)
        wrong_iss_token = _make_es256_token(priv_key, kid, user_a_id, "a@example.com", "https://evil.supabase.co/auth/v1")
        wrong_aud_token = _make_es256_token(priv_key, kid, user_a_id, "a@example.com", expected_iss, aud="anon")
        non_uuid_token = _make_es256_token(priv_key, kid, "not-a-uuid", "a@example.com", expected_iss)
        unknown_kid_token = _make_es256_token(priv_key, "unknown-kid", user_a_id, "a@example.com", expected_iss)
        alg_none_token = jwt.encode({"sub": user_a_id, "exp": int(time.time()) + 300}, None, algorithm="none")

        for label, bad_headers in [
            ("Malformed", {"Authorization": "Bearer not.a.jwt"}),
            ("Basic", {"Authorization": f"Basic {token_a}"}),
            ("Expired", {"Authorization": f"Bearer {expired_token}"}),
            ("Wrong signature", {"Authorization": f"Bearer {wrong_sig_token}"}),
            ("Wrong issuer", {"Authorization": f"Bearer {wrong_iss_token}"}),
            ("Wrong audience", {"Authorization": f"Bearer {wrong_aud_token}"}),
            ("Non-UUID sub", {"Authorization": f"Bearer {non_uuid_token}"}),
            ("Unknown kid", {"Authorization": f"Bearer {unknown_kid_token}"}),
            ("alg=none", {"Authorization": f"Bearer {alg_none_token}"}),
        ]:
            assert client.get("/api/tasks", headers=bad_headers).status_code == 401, f"{label} did not return 401"
        print("✓ All 9 invalid/expired token checks returned 401.")

        # 4. Text analysis, DOCX upload, and batch task creation scoped to User A
        print("\n--- 4. Testing AI Extraction, DOCX Upload & Normalized Subtasks ---")
        analyze_res = client.post(
            "/api/analyze",
            headers=headers_a,
            json={"text": "User A deliverable: Complete API docs by Friday."},
        )
        assert analyze_res.status_code == 200
        wi_list_a = client.get("/api/work-items", headers=headers_a).json()
        assert len(wi_list_a) == 1
        wi_a_id = wi_list_a[0]["id"]

        # DOCX upload test
        doc = docx.Document()
        doc.add_paragraph("Elena will review Postgres RLS policies tomorrow.")
        docx_buf = io.BytesIO()
        doc.save(docx_buf)
        upload_res = client.post(
            "/api/upload",
            headers=headers_a,
            files={"file": ("brief.docx", io.BytesIO(docx_buf.getvalue()), "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
            data={"auto_analyze": "true"},
        )
        assert upload_res.status_code == 200
        assert len(client.get("/api/work-items", headers=headers_a).json()) == 2

        # Create task with non-UUID frontend subtask ID & spoofed user_id
        create_res = client.post(
            "/api/tasks",
            headers=headers_a,
            json={
                "user_id": user_b_id,
                "work_item_id": wi_a_id,
                "title": "User A Confidential Task",
                "description": "Private description",
                "priority": "high",
                "status": "todo",
                "estimated_minutes": 45,
                "subtasks": [{"id": "short-temp-id", "title": "Private step 1", "completed": False}],
            },
        )
        assert create_res.status_code == 201, f"Create task failed: {create_res.text}"
        task_a = create_res.json()
        task_a_id = task_a["id"]
        subtask_a_id = task_a["subtasks"][0]["id"]
        # Verify subtask ID was normalized to a valid Postgres UUID
        uuid.UUID(subtask_a_id)
        assert sim.tables["tasks"][0]["user_id"] == user_a_id
        assert sim.tables["subtasks"][0]["user_id"] == user_a_id

        # Batch create tasks
        batch_res = client.post(
            "/api/tasks/batch",
            headers=headers_a,
            json={"tasks": [{"title": "Batch Task 1", "priority": "medium", "status": "todo"}]},
        )
        assert batch_res.status_code == 201
        assert len(batch_res.json()) == 1
        print("✓ Extraction, DOCX upload, task creation, and UUID subtask normalization verified.")

        # 5. Task update, subtask toggle, breakdown, plan, assistant, dashboard
        print("\n--- 5. Testing CRUD, Breakdown, Planner, Assistant & Dashboard ---")
        upd_res = client.put(
            f"/api/tasks/{task_a_id}",
            headers=headers_a,
            json={
                "status": "in_progress",
                "subtasks": [
                    {"id": subtask_a_id, "title": "Private step 1", "completed": False},
                    {"id": "", "title": "Private step 2", "completed": False},
                ],
            },
        )
        assert upd_res.status_code == 200
        assert len(upd_res.json()["subtasks"]) == 2

        toggle_res = client.post(
            f"/api/tasks/{task_a_id}/subtasks/{subtask_a_id}/toggle",
            headers=headers_a,
        )
        assert toggle_res.status_code == 200
        assert toggle_res.json()["subtasks"][0]["completed"] is True

        breakdown_res = client.post(f"/api/tasks/{task_a_id}/breakdown", headers=headers_a)
        assert breakdown_res.status_code == 200
        assert len(breakdown_res.json()["suggested_subtasks"]) >= 2

        plan_res = client.post(
            "/api/plan",
            headers=headers_a,
            json={"working_hours": 6.0, "start_time": "09:00 AM"},
        )
        assert plan_res.status_code == 200
        latest_plan = client.get("/api/plan/latest", headers=headers_a)
        assert latest_plan.status_code == 200
        assert len(latest_plan.json()["schedule"]) > 0

        assist_res = client.post(
            "/api/assistant",
            headers=headers_a,
            json={"query": "What should I focus on first?"},
        )
        assert assist_res.status_code == 200
        assert len(assist_res.json()["reply"]) > 5

        dash_a = client.get("/api/dashboard", headers=headers_a).json()
        assert dash_a["total_tasks"] == 2
        assert dash_a["in_progress_tasks"] == 1
        print("✓ All CRUD, breakdown, planner, assistant, and dashboard endpoints verified.")

        # 6. Cross-user isolation checks
        print("\n--- 6. Testing Cross-User Isolation ---")
        assert client.get("/api/tasks", headers=headers_b).json() == []
        assert client.get(f"/api/tasks/{task_a_id}", headers=headers_b).status_code == 404
        assert client.get("/api/tasks/non-uuid-id", headers=headers_b).status_code == 404
        assert client.put(f"/api/tasks/{task_a_id}", headers=headers_b, json={"title": "Hacked"}).status_code == 404
        assert client.delete(f"/api/tasks/{task_a_id}", headers=headers_b).status_code == 404
        assert client.post(f"/api/tasks/{task_a_id}/subtasks/{subtask_a_id}/toggle", headers=headers_b).status_code == 404
        assert client.post(f"/api/tasks/{task_a_id}/breakdown", headers=headers_b).status_code == 404
        assert client.post("/api/tasks", headers=headers_b, json={"title": "Cross", "work_item_id": wi_a_id}).status_code == 404
        assert client.get("/api/work-items", headers=headers_b).json() == []
        assert client.get(f"/api/work-items/{wi_a_id}", headers=headers_b).status_code == 404
        assert client.delete(f"/api/work-items/{wi_a_id}", headers=headers_b).status_code == 404
        assert client.get("/api/plan/latest", headers=headers_b).status_code == 404
        assert client.get("/api/dashboard", headers=headers_b).json()["total_tasks"] == 0

        # User B demo seed must not affect User A's tasks
        seed_b = client.post("/api/demo/seed", headers=headers_b)
        assert seed_b.status_code == 200
        assert seed_b.json()["tasks_count"] == 7
        assert len(client.get("/api/tasks", headers=headers_a).json()) == 2
        assert client.get(f"/api/tasks/{task_a_id}", headers=headers_a).json()["title"] == "User A Confidential Task"

        # Delete task cascades normalized subtasks
        del_res = client.delete(f"/api/tasks/{task_a_id}", headers=headers_a)
        assert del_res.status_code == 200
        assert client.get(f"/api/tasks/{task_a_id}", headers=headers_a).status_code == 404
        assert not any(st["task_id"] == task_a_id for st in sim.tables["subtasks"])
        print("✓ Complete cross-user isolation and cascading delete verified.")

    print("\n" + "=" * 68)
    print("   ALL PHASE 3 & 4 SUPABASE POSTGRESQL TESTS PASSED! 🚀")
    print("=" * 68)


if __name__ == "__main__":
    run_supabase_phase4_tests()
