"""In-process event bus for automation triggers."""

import asyncio
from typing import Callable, Dict, List, Any


class EventBus:
    """Simple in-process event bus for dispatching automation events."""

    def __init__(self):
        self._handlers: Dict[str, List[Callable]] = {}

    def on(self, event_type: str, handler: Callable):
        """Register a handler for an event type. Registering the same handler for the same event
        again is a no-op — modules that both wire the automation engine must not make rules fire
        twice."""
        handlers = self._handlers.setdefault(event_type, [])
        if handler not in handlers:
            handlers.append(handler)

    def off(self, event_type: str, handler: Callable):
        """Unregister a handler for an event type."""
        if event_type in self._handlers:
            self._handlers[event_type] = [
                h for h in self._handlers[event_type] if h != handler
            ]

    async def emit(self, event_type: str, data: dict):
        """Emit an event to all registered handlers."""
        handlers = self._handlers.get(event_type, [])
        for handler in handlers:
            try:
                if asyncio.iscoroutinefunction(handler):
                    await handler(event_type, data)
                else:
                    handler(event_type, data)
            except Exception as e:
                print(f"Event handler error for {event_type}: {e}")


# Global singleton instance
event_bus = EventBus()
