"""Tests for the ConnectedRepo model (atlas #303, epic #302).

Round-trips a connected repo carrying a detected run recipe (#304) and checks the additive defaults.
"""

import json

from app.models.connected_repo import ConnectedRepo
from app.services.repo_scan import detect_recipe


def test_connected_repo_create_and_defaults(db, repo):
    recipe = detect_recipe({
        "package.json": json.dumps({"dependencies": {"next": "14"}, "scripts": {"dev": "next dev"}}),
        "pnpm-lock.yaml": "lockfileVersion: 6.0",
    })
    cr = ConnectedRepo(
        repository_id=repo.id,
        workspace_id=getattr(repo, "workspace_id", None),
        installation_id=1234567,
        github_full_name="acme/widgets",
        default_branch="main",
        run_recipe=recipe.model_dump(),
        recipe_confidence=recipe.confidence,
        scan_status="detected",
    )
    db.add(cr)
    db.commit()
    db.refresh(cr)

    assert cr.id is not None
    assert cr.scan_status == "detected"
    assert cr.index_status == "pending"          # additive server default
    assert cr.recipe_confidence == 0.9
    # Recipe round-trips through JSONB.
    assert cr.run_recipe["project_type"] == "nextjs"
    assert cr.run_recipe["package_manager"] == "pnpm"
    assert cr.run_recipe["dev"] == "pnpm run dev"

    got = db.query(ConnectedRepo).filter(ConnectedRepo.repository_id == repo.id).first()
    assert got is not None
    assert got.github_full_name == "acme/widgets"
    assert got.installation_id == 1234567
    assert got.active_vm_id is None              # warm-VM slot empty until first provision (#308)


def test_connected_repo_minimal_defaults(db, repo):
    cr = ConnectedRepo(repository_id=repo.id)
    db.add(cr)
    db.commit()
    db.refresh(cr)
    assert cr.scan_status == "pending"
    assert cr.index_status == "pending"
    assert cr.run_recipe is None
