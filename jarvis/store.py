"""Umumiy saqlash: eslatmalar."""
from __future__ import annotations

import json
import threading
import uuid
from datetime import datetime
from typing import Any

from . import config

WEEKDAYS = ["dushanba", "seshanba", "chorshanba", "payshanba", "juma", "shanba", "yakshanba"]
TIME_FMT = "%Y-%m-%d %H:%M"


class ReminderStore:
    def __init__(self, path):
        self.path = path
        self._lock = threading.Lock()
        self.items: list[dict[str, Any]] = []
        if path.exists():
            try:
                self.items = json.loads(path.read_text(encoding="utf-8"))
            except (json.JSONDecodeError, OSError):
                self.items = []

    def _save(self) -> None:
        self.path.write_text(json.dumps(self.items, ensure_ascii=False, indent=2), encoding="utf-8")

    def add(self, when: datetime, text: str) -> dict[str, Any]:
        with self._lock:
            item = {"id": uuid.uuid4().hex[:6], "vaqt": when.strftime(TIME_FMT), "matn": text}
            self.items.append(item)
            self.items.sort(key=lambda i: i["vaqt"])
            self._save()
            return item

    def remove(self, rid: str) -> bool:
        with self._lock:
            before = len(self.items)
            self.items = [i for i in self.items if i["id"] != rid]
            self._save()
            return len(self.items) != before

    def pop_due(self, now: datetime) -> list[dict[str, Any]]:
        with self._lock:
            stamp = now.strftime(TIME_FMT)
            due = [i for i in self.items if i["vaqt"] <= stamp]
            if due:
                self.items = [i for i in self.items if i["vaqt"] > stamp]
                self._save()
            return due


reminders = ReminderStore(config.DATA / "reminders.json")
