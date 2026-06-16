"""Notification API routes."""

from fastapi import APIRouter, Depends

from ..middleware.auth import get_current_user
from ..models.user import User
from ..services.notifications import get_notifications, mark_read

router = APIRouter()


@router.get("")
async def list_notifications(current_user: User = Depends(get_current_user)):
    """Get recent notifications for the current user."""
    return get_notifications(user_id=current_user.id)


@router.post("/{index}/read")
async def mark_notification_read(index: int, current_user: User = Depends(get_current_user)):
    """Mark a notification as read."""
    mark_read(index, user_id=current_user.id)
    return {"status": "ok"}
