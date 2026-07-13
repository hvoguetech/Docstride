"""#141: the issue `type` (task|bug|epic|...) is exposed on the issue API.

The column has always existed on the model but was omitted from IssueResponse, so
the web UI never received epic-ness. These tests pin that `type` is serialized on
both the detail and list endpoints, with the stored value.
"""


def _detail_url(repo, owner, number):
    return f"/api/v1/repos/{owner.username}/{repo.name}/issues/{number}"


def _list_url(repo, owner):
    return f"/api/v1/repos/{owner.username}/{repo.name}/issues"


def test_issue_detail_includes_type_epic_vs_task(client, db, repo, owner, make_issue):
    task = make_issue()  # model default type == "task"
    epic = make_issue()
    epic.type = "epic"
    db.flush()

    task_resp = client.get(_detail_url(repo, owner, task.number))
    epic_resp = client.get(_detail_url(repo, owner, epic.number))
    assert task_resp.status_code == 200
    assert epic_resp.status_code == 200
    assert task_resp.json()["type"] == "task"
    assert epic_resp.json()["type"] == "epic"


def test_issue_list_includes_type(client, db, repo, owner, make_issue):
    epic = make_issue()
    epic.type = "epic"
    db.flush()

    resp = client.get(_list_url(repo, owner))
    assert resp.status_code == 200
    issues = resp.json()["issues"]
    by_number = {i["number"]: i for i in issues}
    assert by_number[epic.number]["type"] == "epic"
