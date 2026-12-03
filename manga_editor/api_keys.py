"""Saved API keys with a name, project and local usage statistics."""

import json
import threading
import time
from datetime import datetime, timedelta, timezone

PROVIDERS = {
    "Gemini": ("gemini_api_keys", "gemini_api_key"),
    "OpenAI (Cloud GPT)": ("openai_cloud_api_keys", "openai_cloud_api_key"),
}
META_SETTING = "api_key_meta"
MAX_KEYS = 20


def mask_key(key):
    key = str(key or "")
    if len(key) <= 10:
        return key[:2] + "…" if key else ""
    return f"{key[:4]}…{key[-4:]}"


def quota_day(now=None):
    """Date string of the Google quota day (resets at midnight Pacific time)."""
    stamp = time.time() if now is None else now
    try:
        from zoneinfo import ZoneInfo
        zone = ZoneInfo("America/Los_Angeles")
    except Exception:  # tzdata missing on some Windows installs
        zone = timezone(timedelta(hours=-8))
    return datetime.fromtimestamp(stamp, zone).strftime("%Y-%m-%d")


class ApiKeyStore:
    """Key lists stay in the existing settings entries; names and usage live in one JSON entry.

    `record_usage` only touches memory so worker threads never use QSettings; the UI thread
    persists it through `flush()`.
    """

    def __init__(self, settings, clock=time.time):
        self.settings = settings
        self.clock = clock
        self._lock = threading.Lock()
        self._dirty = False
        self._meta = self._load_meta()

    def _load_meta(self):
        raw = self.settings.value(META_SETTING, "")
        try:
            data = json.loads(raw) if isinstance(raw, str) and raw else {}
        except ValueError:
            data = {}
        return data if isinstance(data, dict) else {}

    def flush(self):
        with self._lock:
            if not self._dirty:
                return
            payload = json.dumps(self._meta, ensure_ascii=False)
            self._dirty = False
        self.settings.setValue(META_SETTING, payload)

    def _entry(self, provider, key):
        return self._meta.setdefault(provider, {}).setdefault(key, {})

    def keys(self, provider):
        list_name, _ = PROVIDERS[provider]
        keys = self.settings.value(list_name, [], type=list) or []
        return [k for k in keys if isinstance(k, str) and k.strip()]

    def active(self, provider):
        _, active_name = PROVIDERS[provider]
        return str(self.settings.value(active_name, "") or "").strip()

    def set_active(self, provider, key):
        _, active_name = PROVIDERS[provider]
        self.settings.setValue(active_name, key)

    def save(self, provider, key, name="", project="", daily_limit=0, make_active=True):
        key = key.strip()
        list_name, _ = PROVIDERS[provider]
        keys = self.keys(provider)
        if key not in keys:
            keys.insert(0, key)
        self.settings.setValue(list_name, keys[:MAX_KEYS])
        self.update_details(provider, key, name, project, daily_limit)
        if make_active:
            self.set_active(provider, key)

    def update_details(self, provider, key, name, project, daily_limit):
        with self._lock:
            entry = self._entry(provider, key)
            entry["name"] = name.strip()
            entry["project"] = project.strip()
            entry["daily_limit"] = max(0, int(daily_limit or 0))
            self._dirty = True
        self.flush()

    def remove(self, provider, key):
        list_name, _ = PROVIDERS[provider]
        keys = [k for k in self.keys(provider) if k != key]
        self.settings.setValue(list_name, keys)
        if self.active(provider) == key:
            self.set_active(provider, keys[0] if keys else "")
        with self._lock:
            self._meta.get(provider, {}).pop(key, None)
            self._dirty = True
        self.flush()

    def info(self, provider, key):
        with self._lock:
            raw = dict(self._meta.get(provider, {}).get(key, {}))
        today_is_current = raw.get("today") == quota_day(self.clock())
        return {
            "name": raw.get("name", ""),
            "project": raw.get("project", ""),
            "daily_limit": int(raw.get("daily_limit", 0) or 0),
            "total_requests": int(raw.get("total_requests", 0) or 0),
            "total_tokens": int(raw.get("total_tokens", 0) or 0),
            "today_requests": int(raw.get("today_requests", 0) or 0) if today_is_current else 0,
            "today_tokens": int(raw.get("today_tokens", 0) or 0) if today_is_current else 0,
            "rate_limited": int(raw.get("rate_limited", 0) or 0),
            "errors": int(raw.get("errors", 0) or 0),
            "last_used": raw.get("last_used", ""),
            "last_error": raw.get("last_error", ""),
        }

    def label(self, provider, key):
        info = self.info(provider, key)
        parts = [part for part in (info["name"], info["project"]) if part]
        return " / ".join(parts) if parts else mask_key(key)

    def record_usage(self, provider, key, ok=True, tokens=0, rate_limited=False, error=""):
        if not key:
            return
        stamp = self.clock()
        today = quota_day(stamp)
        with self._lock:
            entry = self._entry(provider, key)
            if entry.get("today") != today:
                entry["today"] = today
                entry["today_requests"] = 0
                entry["today_tokens"] = 0
            entry["total_requests"] = int(entry.get("total_requests", 0) or 0) + 1
            entry["today_requests"] = int(entry.get("today_requests", 0) or 0) + 1
            if tokens:
                entry["total_tokens"] = int(entry.get("total_tokens", 0) or 0) + int(tokens)
                entry["today_tokens"] = int(entry.get("today_tokens", 0) or 0) + int(tokens)
            if rate_limited:
                entry["rate_limited"] = int(entry.get("rate_limited", 0) or 0) + 1
            elif not ok:
                entry["errors"] = int(entry.get("errors", 0) or 0) + 1
            if not ok:
                entry["last_error"] = str(error)[:200]
            entry["last_used"] = datetime.fromtimestamp(stamp).strftime("%Y-%m-%d %H:%M:%S")
            self._dirty = True

    def reset_usage(self, provider, key):
        with self._lock:
            entry = self._meta.get(provider, {}).get(key)
            if entry:
                for field in ("total_requests", "total_tokens", "today", "today_requests", "today_tokens",
                              "rate_limited", "errors", "last_used", "last_error"):
                    entry.pop(field, None)
                self._dirty = True
        self.flush()
