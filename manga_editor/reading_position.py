"""Remembers where each comic was left, so the Reader can pick up from the same page and scroll offset."""

import json
import os

KEY = "reading_positions"
MAX_ENTRIES = 100


def source_key(kind, path):
    return f"{kind}:{os.path.normcase(os.path.normpath(str(path)))}"


class ReadingPositions:
    """Per-comic reading positions kept as one JSON value in a QSettings-like store (value / setValue)."""

    def __init__(self, settings):
        self.settings = settings

    def _load(self):
        try:
            data = json.loads(str(self.settings.value(KEY, "") or ""))
        except (TypeError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    def save(self, kind, path, index, offset=0.0, total=0):
        entries = self._load()
        sequence = max((e.get("seq", 0) for e in entries.values() if isinstance(e, dict)), default=0) + 1
        entries[source_key(kind, path)] = {
            "kind": kind,
            "path": str(path),
            "index": max(0, int(index)),
            "offset": min(1.0, max(0.0, float(offset))),
            "total": int(total),
            "seq": sequence,
        }
        if len(entries) > MAX_ENTRIES:
            newest = sorted(entries.items(), key=lambda item: item[1].get("seq", 0), reverse=True)
            entries = dict(newest[:MAX_ENTRIES])
        self.settings.setValue(KEY, json.dumps(entries))

    def get(self, kind, path):
        return self._load().get(source_key(kind, path))

    def last(self):
        entries = self.recent()
        return entries[0] if entries else None

    def recent(self):
        """Every remembered comic, most recently read first."""
        entries = [entry for entry in self._load().values() if isinstance(entry, dict) and entry.get("path")]
        return sorted(entries, key=lambda entry: entry.get("seq", 0), reverse=True)
