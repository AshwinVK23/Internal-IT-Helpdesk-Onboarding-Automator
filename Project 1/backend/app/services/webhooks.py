from collections import deque
import json
import logging

from app.db.models import utcnow

WEBHOOK_EVENTS: deque[dict] = deque(maxlen=50)
logger = logging.getLogger("app.webhooks")


def dispatch_webhook(event: str, payload: dict) -> dict:
    record = {
        "event": event,
        "payload": payload,
        "timestamp": utcnow().isoformat(),
    }
    WEBHOOK_EVENTS.append(record)
    logger.info(json.dumps(record))
    return record


def get_recent_webhook_events() -> list[dict]:
    return list(WEBHOOK_EVENTS)


def clear_webhook_events() -> None:
    WEBHOOK_EVENTS.clear()
