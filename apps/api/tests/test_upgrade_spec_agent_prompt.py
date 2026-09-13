"""Upgrade of verbatim-default `spec.agent` prompt overrides (scripts/upgrade_spec_agent_prompt.py).

Guards the safety contract: rows byte-identical to the OLD default get bumped to the current code
default; genuinely-customized prompts are never touched; dry-run mutates nothing; and it's idempotent.
"""

import importlib.util
from pathlib import Path

from app.services import prompt_registry
from app.services.prompt_registry import DEFAULTS

# Load the operational script by path (scripts/ is not an importable package). __name__ is set to the
# module name, so its `if __name__ == "__main__"` entrypoint does not run on import.
_SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "upgrade_spec_agent_prompt.py"
_spec = importlib.util.spec_from_file_location("upgrade_spec_agent_prompt", _SCRIPT)
mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(mod)

KEY = "spec.agent"


def _active_text(db, repo):
    row = prompt_registry.active_override(db, KEY, "repository", repository_id=repo.id)
    return row.system_text if row else None


def _publish(db, repo, text):
    prompt_registry.publish(db, key=KEY, scope_type="repository", repository_id=repo.id,
                            system_text=text, user_preamble=None, created_by_id=repo.owner_id)


def test_upgrades_verbatim_default(db, repo):
    _publish(db, repo, mod.OLD_DEFAULT)
    rows = mod.upgrade(db, apply=True)
    assert len(rows) == 1
    assert _active_text(db, repo) == DEFAULTS[KEY]["system_text"]
    assert _active_text(db, repo) != mod.OLD_DEFAULT


def test_leaves_customized_untouched(db, repo):
    custom = "MY BESPOKE spec.agent prompt — do it my way."
    _publish(db, repo, custom)
    assert mod.upgrade(db, apply=True) == []
    assert _active_text(db, repo) == custom


def test_dry_run_writes_nothing(db, repo):
    _publish(db, repo, mod.OLD_DEFAULT)
    rows = mod.upgrade(db, apply=False)
    assert len(rows) == 1                              # reported…
    assert _active_text(db, repo) == mod.OLD_DEFAULT   # …but not mutated


def test_idempotent(db, repo):
    _publish(db, repo, mod.OLD_DEFAULT)
    assert len(mod.upgrade(db, apply=True)) == 1
    assert mod.upgrade(db, apply=True) == []           # second pass matches nothing
