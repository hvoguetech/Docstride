"""Real DB/API regression coverage for draft recovery and branching history."""
import pytest
from app.models.document import DocumentRevision


@pytest.fixture(params=['workspace', 'repository'])
def document_api(request, client, support_ws, repo, owner, monkeypatch):
    from app.api import documents
    from app.services import chunking
    for name in dir(documents):
        if name.startswith('_schedule_'):
            monkeypatch.setattr(documents, name, lambda *a, **k: None)
    monkeypatch.setattr(chunking, 'reindex_document', lambda *a, **k: None)
    root = (f'/api/v1/workspaces/{support_ws.slug}/documents' if request.param == 'workspace'
            else f'/api/v1/repos/{owner.username}/{repo.name}/documents')
    created = client.post(root, json={'title': 'Version regression', 'content_text': 'Initial body',
        'content_html': '<p>Initial body</p>', 'content_json': {'type': 'doc'}})
    assert created.status_code == 201, created.text
    return root + '/' + created.json()['id']


def stage(client, url, text, base):
    response = client.post(url + '/revisions', json={'draft': True,
        'base_revision_number': base, 'content_text': text,
        'content_html': '<p>' + text + '</p>', 'content_json': {'type': 'doc', 'source': text}})
    assert response.status_code == 201, response.text
    return response.json()


def publish(client, url):
    response = client.post(url + '/publish', json={})
    assert response.status_code == 200, response.text
    return response.json()


def test_v0_autosave_publish_and_branch(client, document_api):
    url = document_api
    assert client.get(url).json()['current_revision']['revision_number'] == 0
    first = stage(client, url, 'First edit', 0)
    second = stage(client, url, 'Final v1', 0)
    assert first['id'] == second['id']  # autosave never mints another snapshot
    reopened = client.get(url).json()
    assert reopened['current_revision']['content_text'] == 'Initial body'
    assert reopened['draft_revision']['content_text'] == 'Final v1'
    assert publish(client, url)['revision_number'] == 1
    for n in range(2, 5):
        stage(client, url, f'Body v{n}', n - 1)
        assert publish(client, url)['revision_number'] == n
    # Reading v1 is side-effect free, then its edit becomes v5, based on v1.
    before = client.get(url).json()
    v1 = next(r for r in before['revisions'] if r['revision_number'] == 1)
    assert client.get(url + '/revisions/' + v1['id']).json()['content_text'] == 'Final v1'
    assert len(client.get(url).json()['revisions']) == len(before['revisions'])
    stage(client, url, 'Final v1 plus a branch edit', 1)
    assert client.get(url).json()['draft_revision']['base_revision_number'] == 1
    result = publish(client, url)
    assert (result['revision_number'], result['base_revision_number']) == (5, 1)
    assert result['content_text'] == 'Final v1 plus a branch edit'
    history = client.get(url).json()['revisions']
    assert next(r for r in history if r['revision_number'] == 5)['base_revision_number'] == 1
    assert client.get(url + '/revisions/' + v1['id']).json()['content_text'] == 'Final v1'
    assert client.post(url + '/publish', json={}).status_code == 400


def test_discard_and_invalid_base(client, document_api):
    url = document_api
    stage(client, url, 'Disposable draft', 0)
    assert client.delete(url + '/draft').status_code == 204
    restored = client.get(url).json()
    assert restored['draft_revision'] is None
    assert restored['current_revision']['content_text'] == 'Initial body'
    assert len(restored['revisions']) == 1
    response = client.post(url + '/revisions', json={'draft': True, 'base_revision_number': 999})
    assert response.status_code == 400


def test_publish_allocates_after_newer_live_revision(client, document_api):
    url = document_api
    stage(client, url, 'Saved draft', 0)
    live = client.post(url + '/revisions', json={'content_text': 'Concurrent live edit',
        'content_html': '<p>Concurrent live edit</p>', 'content_json': {'type': 'doc'}})
    assert live.status_code == 201, live.text
    result = publish(client, url)
    assert result['revision_number'] == live.json()['revision_number'] + 1
    assert result['base_revision_number'] == 0
