"""Rate limiting middleware."""

from fastapi import Request
from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.util import get_remote_address
from slowapi.errors import RateLimitExceeded

from ..core.config import settings


def _get_identifier(request: Request) -> str:
    """Get identifier for rate limiting (IP address)."""
    return get_remote_address(request)


# Create rate limiter instance
limiter = Limiter(key_func=_get_identifier)


def create_rate_limiter():
    """Create and configure rate limiter."""
    return limiter


def get_rate_limit_string(authenticated: bool = False) -> str:
    """Get rate limit string based on authentication status."""
    if authenticated:
        return f"{settings.RATE_LIMIT_PER_MINUTE_AUTHENTICATED}/minute"
    else:
        return f"{settings.RATE_LIMIT_PER_MINUTE}/minute"