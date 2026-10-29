"""Notification API routes — the notification bell (durable store, services/notifications.py)."""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from ..core.database import get_db
from ..middleware.auth import get_current_user
from ..models.user import User
from ..services import notifications as svc

router = APIRouter()


@router.get("")
async def list_notifications(db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    """The current user's recent notifications, newest first."""
    return svc.get_notifications(db, current_user.id)


@router.get("/unread-count")
async def notifications_unread_count(db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    return {"count": svc.unread_count(db, current_user.id)}


@router.post("/read-all")
async def mark_all_notifications_read(db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    return {"marked": svc.mark_all_read(db, current_user.id)}


@router.post("/{ref}/read")
async def mark_notification_read(ref: str, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    """Mark a notification read — by id (or, for older clients, by its position in the list)."""
    if not svc.mark_read(db, ref, current_user.id):
        raise HTTPException(status_code=404, detail="Notification not found")
    return {"status": "ok"}
