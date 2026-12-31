"""Single-use plans. A plan is a replay guard, not a user consent mechanism."""
from copy import deepcopy
from dataclasses import dataclass
import os
import secrets
from threading import Lock
import time

READS = {"capabilities", "volume.get", "audio.sessions", "media.status", "brightness.list",
         "wifi.list", "input.list"}
WRITES = {"volume.set", "volume.mute", "audio.set", "audio.mute", "brightness.set", "media.play",
          "media.pause", "media.next", "media.previous", "media.toggle",
          "wifi.connect", "input.set"}


def denied(reason):
    return {"ok": False, "error": reason}


@dataclass(frozen=True)
class Plan:
    action: str
    params: dict
    deadline: float


class Plans:
    def __init__(self, execute, clock=time.monotonic):
        self.execute = execute
        self.clock = clock
        self.entries = {}
        self.lock = Lock()

    @staticmethod
    def enabled():
        items = os.getenv("BCU_ALLOW_ACTIONS", "").split(",")
        return WRITES.intersection(s.strip() for s in items)

    def preview(self, action, params):
        if action not in WRITES:
            return denied("UNKNOWN_WRITE")
        frozen = deepcopy(params)
        with self.lock:
            result = self.execute(action, deepcopy(frozen), apply=False)
            if not result.get("ok"):
                return result
            info = {"preview": result, "enabled": action in self.enabled(),
                    "action": action, "params": frozen, "ok": True}
            if info["enabled"]:
                now = self.clock()
                self.entries = {k: p for k, p in self.entries.items() if p.deadline > now}
                if len(self.entries) >= 32:
                    return denied("TOO_MANY_PENDING_PLANS")
                token = secrets.token_urlsafe(24)
                self.entries[token] = Plan(action, deepcopy(frozen), now + 60)
                info.update(plan=token, expires_in=60)
            return info

    def apply(self, token):
        with self.lock:
            item = self.entries.pop(token, None)
            if not item or self.clock() >= item.deadline:
                return denied("INVALID_OR_EXPIRED_PLAN")
            if item.action not in self.enabled():
                return denied("ACTION_DISABLED")
            return self.execute(item.action, item.params, apply=True)
