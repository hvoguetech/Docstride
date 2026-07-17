"""Repository.project_type — the stack that drives code-gen scaffolding (atlas #259).

Create-time: an allowed stack is stored + echoed back; unknown stacks are rejected; omitting it
leaves the project stack-less (no scaffold).
"""

import uuid as _u


def _uniq(p):
    return f"{p}{_u.uuid4().hex[:8]}"


def test_create_repo_with_project_type(client):
    resp = client.post("/api/v1/repos", json={"name": _uniq("py-"), "project_type": "nextjs"})
    assert resp.status_code == 201, resp.text
    assert resp.json()["project_type"] == "nextjs"


def test_create_repo_without_project_type_is_null(client):
    resp = client.post("/api/v1/repos", json={"name": _uniq("plain-")})
    assert resp.status_code == 201, resp.text
    assert resp.json()["project_type"] is None


def test_create_repo_rejects_unknown_stack(client):
    resp = client.post("/api/v1/repos", json={"name": _uniq("bad-"), "project_type": "rust"})
    assert resp.status_code == 422, resp.text
    assert "project_type" in resp.text


def test_all_documented_stacks_accepted(client):
    for stack in ("python", "nextjs", "java-spring-boot"):
        resp = client.post("/api/v1/repos", json={"name": _uniq(f"{stack[:4]}-"), "project_type": stack})
        assert resp.status_code == 201, resp.text
        assert resp.json()["project_type"] == stack
