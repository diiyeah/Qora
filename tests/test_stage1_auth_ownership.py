"""Stage 1 acceptance tests: invite-only privileged registration, CLI bootstrap, production secret checks, ownership, strict auth, and demo scope."""

from pathlib import Path

from fastapi.testclient import TestClient
import pytest

from scripts.bootstrap_auth import main as bootstrap_cli_main
from services.api.adaptive.auth import validate_auth_configuration
from services.api.adaptive.storage import LearnerStorage
from services.api.main import app


def test_production_secret_validation_rejects_default_or_weak_secret(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("QORA_ENV", "production")
    monkeypatch.delenv("QORA_AUTH_SECRET", raising=False)
    with pytest.raises(RuntimeError, match="QORA_AUTH_SECRET"):
        validate_auth_configuration()

    monkeypatch.setenv("QORA_AUTH_SECRET", "too-short-secret")
    with pytest.raises(RuntimeError, match="32"):
        validate_auth_configuration()

    monkeypatch.setenv("QORA_AUTH_SECRET", "prod-super-strong-secret-key-at-least-32-chars")
    validate_auth_configuration()


def test_privileged_registration_requires_valid_invite_and_cli_bootstrap_works(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db_file = tmp_path / "stage1_invites.db"
    monkeypatch.setenv("QORA_DB_PATH", str(db_file))

    # 1. Bootstrap admin via CLI and generate a single-use instructor invite via CLI
    rc_admin = bootstrap_cli_main(
        [
            "--db-path",
            str(db_file),
            "create-user",
            "--username",
            "sys_admin",
            "--display-name",
            "System Admin",
            "--role",
            "admin",
            "--password",
            "AdminSecret123",
        ]
    )
    assert rc_admin == 0

    with TestClient(app) as client:
        # Uninvited privileged registrations rejected
        no_code = client.post(
            "/v1/auth/register",
            json={
                "username": "fake_prof",
                "display_name": "Fake Prof",
                "password": "StrongPassword123",
                "role": "instructor",
            },
        )
        assert no_code.status_code == 403

        admin_reg = client.post(
            "/v1/auth/register",
            json={
                "username": "fake_admin",
                "display_name": "Fake Admin",
                "password": "StrongPassword123",
                "role": "admin",
            },
        )
        assert admin_reg.status_code == 422

        # Reserved demo learner ID cannot be hijacked via /auth/register
        reserved = client.post(
            "/v1/auth/register",
            json={
                "username": "demo-learner",
                "display_name": "Hijack Demo",
                "password": "StrongPassword123",
                "role": "learner",
            },
        )
        assert reserved.status_code == 409

        # Admin logs in and creates single-use instructor invite via API
        admin_login = client.post(
            "/v1/auth/login",
            json={"username_or_email": "sys_admin", "password": "AdminSecret123"},
        )
        assert admin_login.status_code == 200
        admin_token = admin_login.json()["access_token"]
        admin_headers = {"Authorization": f"Bearer {admin_token}"}

        inv_resp = client.post(
            "/v1/auth/invites",
            headers=admin_headers,
            json={"role": "instructor", "max_uses": 1, "ttl_hours": 24},
        )
        assert inv_resp.status_code == 201
        invite_code = inv_resp.json()["invite_code"]
        invite_id = inv_resp.json()["invite"]["invite_id"]

        # Valid registration consumes invite
        prof_ok = client.post(
            "/v1/auth/register",
            json={
                "username": "real_prof",
                "display_name": "Real Prof",
                "password": "StrongPassword123",
                "role": "instructor",
                "invite_code": invite_code,
            },
        )
        assert prof_ok.status_code == 201
        assert prof_ok.json()["user"]["role"] == "instructor"
        prof_headers = {"Authorization": f"Bearer {prof_ok.json()['access_token']}"}

        # Reusing single-use invite fails (403)
        prof_reuse = client.post(
            "/v1/auth/register",
            json={
                "username": "second_prof",
                "display_name": "Second Prof",
                "password": "StrongPassword123",
                "role": "instructor",
                "invite_code": invite_code,
            },
        )
        assert prof_reuse.status_code == 403

        # Non-admin (instructor) cannot create or list invites
        assert client.post("/v1/auth/invites", headers=prof_headers, json={"role": "instructor"}).status_code == 403
        assert client.get("/v1/auth/invites", headers=prof_headers).status_code == 403

        # Revoked invite rejected
        inv2 = client.post(
            "/v1/auth/invites",
            headers=admin_headers,
            json={"role": "researcher", "max_uses": 2},
        ).json()
        assert client.delete(f"/v1/auth/invites/{inv2['invite']['invite_id']}", headers=admin_headers).status_code == 204
        assert client.delete(f"/v1/auth/invites/{invite_id}", headers=admin_headers).status_code == 204
        revoked_reg = client.post(
            "/v1/auth/register",
            json={
                "username": "late_researcher",
                "display_name": "Late Researcher",
                "password": "StrongPassword123",
                "role": "researcher",
                "invite_code": inv2["invite_code"],
            },
        )
        assert revoked_reg.status_code == 403


def test_strict_auth_ownership_and_scoped_demo_learner(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db_file = tmp_path / "stage1_strict.db"
    monkeypatch.setenv("QORA_DB_PATH", str(db_file))
    monkeypatch.setenv("QORA_STRICT_AUTH", "true")
    monkeypatch.setenv("QORA_ALLOW_DEMO_LEARNER", "true")

    storage = LearnerStorage(db_file)
    storage.create_role_invite(role="instructor", created_by="test")
    env_invite = "secret-env-instructor-invite"
    monkeypatch.setenv("QORA_INSTRUCTOR_INVITE_CODE", env_invite)

    with TestClient(app) as client:
        alice = client.post(
            "/v1/auth/register",
            json={
                "username": "alice_owned",
                "display_name": "Alice Owned",
                "password": "Password1234",
                "role": "learner",
            },
        ).json()
        bob = client.post(
            "/v1/auth/register",
            json={
                "username": "bob_owned",
                "display_name": "Bob Owned",
                "password": "Password1234",
                "role": "learner",
            },
        ).json()
        prof = client.post(
            "/v1/auth/register",
            json={
                "username": "prof_owned",
                "display_name": "Prof Owned",
                "password": "Password1234",
                "role": "instructor",
                "invite_code": env_invite,
            },
        ).json()

        alice_h = {"Authorization": f"Bearer {alice['access_token']}"}
        bob_h = {"Authorization": f"Bearer {bob['access_token']}"}
        prof_h = {"Authorization": f"Bearer {prof['access_token']}"}

        # Strict mode blocks unauthenticated access to regular users
        assert client.get("/v1/learners/alice_owned").status_code == 401
        assert client.get("/v1/learners/alice_owned/analytics").status_code == 401
        assert client.get("/v1/workspaces", params={"learner_id": "alice_owned"}).status_code == 401
        assert (
            client.post(
                "/v1/lessons/lesson_qubits_and_states/progress",
                json={"learner_id": "alice_owned", "stage": "explanation"},
            ).status_code
            == 401
        )

        # Learner ownership: Alice can read/write Alice, forbidden on Bob (403)
        assert client.get("/v1/learners/alice_owned", headers=alice_h).status_code == 200
        assert client.get("/v1/learners/bob_owned", headers=alice_h).status_code == 403
        assert client.get("/v1/learners/bob_owned/analytics", headers=alice_h).status_code == 403
        assert (
            client.post(
                "/v1/lessons/lesson_qubits_and_states/progress",
                headers=alice_h,
                json={"learner_id": "bob_owned", "stage": "explanation"},
            ).status_code
            == 403
        )
        assert (
            client.post(
                "/v1/learning/challenges/task_bit_flip_x/hint",
                headers=alice_h,
                json={"learner_id": "bob_owned", "level": 1},
            ).status_code
            == 403
        )
        assert (
            client.post(
                "/v1/workspaces",
                headers=alice_h,
                json={"name": "Hijack WS", "learner_id": "bob_owned"},
            ).status_code
            == 403
        )

        # list_learners scopes to self for students
        alice_list = client.get("/v1/learners", headers=alice_h).json()
        assert [x["learner_id"] for x in alice_list] == ["alice_owned"]

        # Instructor can read Bob's analytics (200) but cannot mutate/delete Bob (403)
        assert client.get("/v1/learners/bob_owned/analytics", headers=prof_h).status_code == 200
        assert client.delete("/v1/learners/bob_owned", headers=prof_h).status_code == 403
        assert len(client.get("/v1/learners", headers=prof_h).json()) >= 3

        # Explicitly scoped demo-learner works unauthenticated when QORA_ALLOW_DEMO_LEARNER=true
        demo_create = client.post(
            "/v1/learners",
            json={"learner_id": "demo-learner", "display_name": "Demo Learner"},
        )
        assert demo_create.status_code == 201
        assert client.get("/v1/learners/demo-learner").status_code == 200
        assert (
            client.post(
                "/v1/lessons/lesson_qubits_and_states/progress",
                json={"learner_id": "demo-learner", "stage": "explanation"},
            ).status_code
            == 200
        )

        # Disabling demo compatibility blocks even demo-learner in strict auth mode
        monkeypatch.setenv("QORA_ALLOW_DEMO_LEARNER", "false")
        assert client.get("/v1/learners/demo-learner").status_code == 401
        assert client.get("/v1/learners/bob_owned", headers=bob_h).status_code == 200
