"""Engineering Memory — component knowledge API (atlas #519/#521, P2).

Read-only views over the run→file→component graph: the repo's components (where the agents have
been working) and, per component, everything known about it — the files touched, the Engineering
Memory Records covering it, the runs that worked it, and the lessons distilled from them. Mounted
at ``/repos/{owner}/{repo}/memory`` (see main.py). The record/lesson WRITE + human governance
(verify/promote/supersede) live on the documents + reflection routers; this is the query surface.
"""

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from ..core.database import get_db
from ..middleware.auth import get_current_user_or_api_key
from ..models.user import User
from ..services import run_files
from .documents import get_repository_or_404

router = APIRouter()


@router.get("/components")
async def list_components(owner: str, repo: str,
                         limit: int = Query(100, ge=1, le=500),
                         db: Session = Depends(get_db),
                         current_user: User = Depends(get_current_user_or_api_key)):
    """This repo's components, ranked by how many distinct runs touched each."""
    repository = get_repository_or_404(owner, repo, db, current_user)
    return run_files.list_components(db, repository.id, limit=limit)


@router.get("/components/{component_key:path}")
async def component_knowledge(owner: str, repo: str, component_key: str,
                             db: Session = Depends(get_db),
                             current_user: User = Depends(get_current_user_or_api_key)):
    """Everything known about one component: files touched, records covering it, runs, and the
    lessons distilled from those runs (promoted first)."""
    repository = get_repository_or_404(owner, repo, db, current_user)
    return run_files.component_knowledge(db, repository.id, component_key)
