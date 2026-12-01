# -*- coding: utf-8 -*-
"""
Local persistent state store for the Telegram Bot (bot_state.json).
Keeps bot-only settings (such as admin notification on/off and submission logs)
outside Firebase Realtime Database so existing Firebase schema stays 100% untouched.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List


class BotStateStore:
    def __init__(self, path: Path, default_notify: bool = True) -> None:
        self.path = path
        self.default_notify = default_notify
        self.data: Dict[str, Any] = {
            "admin_notify_enabled": default_notify,
            "recent_submissions": [],
        }
        self.load()

    def load(self) -> None:
        if not self.path.exists():
            self.save()
            return
        try:
            with self.path.open("r", encoding="utf-8") as f:
                raw = json.load(f)
            if isinstance(raw, dict):
                if "admin_notify_enabled" in raw:
                    self.data["admin_notify_enabled"] = bool(raw["admin_notify_enabled"])
                if isinstance(raw.get("recent_submissions"), list):
                    self.data["recent_submissions"] = raw["recent_submissions"][-50:]
        except Exception:
            pass

    def save(self) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            with tmp.open("w", encoding="utf-8") as f:
                json.dump(self.data, f, ensure_ascii=False, indent=2)
            tmp.replace(self.path)
        except Exception:
            pass

    def is_admin_notify_enabled(self) -> bool:
        return bool(self.data.get("admin_notify_enabled", self.default_notify))

    def toggle_admin_notify(self) -> bool:
        new_val = not self.is_admin_notify_enabled()
        self.data["admin_notify_enabled"] = new_val
        self.save()
        return new_val

    def record_submission(self, entry: Dict[str, Any]) -> None:
        logs: List[Dict[str, Any]] = self.data.setdefault("recent_submissions", [])
        logs.append(entry)
        if len(logs) > 50:
            self.data["recent_submissions"] = logs[-50:]
        self.save()

    def get_recent_submissions(self, limit: int = 10) -> List[Dict[str, Any]]:
        logs = self.data.get("recent_submissions", [])
        return list(reversed(logs[-limit:]))
