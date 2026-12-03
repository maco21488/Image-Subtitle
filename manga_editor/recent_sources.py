"""Most recently opened sources (files or folders) kept in a QSettings-like store as one JSON value."""

import json
import os

KEY = "recent_sources"
LIMIT = 10


def _norm(path):
    return os.path.normcase(os.path.normpath(str(path)))


def label_for(paths):
    """Short menu text: the file/folder name, plus how many more were opened with it."""
    first = str(paths[0])
    name = os.path.basename(os.path.normpath(os.path.dirname(first))) if len(paths) > 1 else os.path.basename(first)
    name = name or first
    return f"{name}  (+{len(paths) - 1} file)" if len(paths) > 1 else name


class RecentSources:
    def __init__(self, settings, key=KEY, limit=LIMIT):
        self.settings = settings
        self.key = key
        self.limit = limit

    def _load(self):
        try:
            data = json.loads(str(self.settings.value(self.key, "") or ""))
        except (TypeError, ValueError):
            return []
        return [entry for entry in data if isinstance(entry, list) and entry] if isinstance(data, list) else []

    def add(self, paths):
        paths = [str(path) for path in paths]
        if not paths:
            return
        marker = [_norm(path) for path in paths]
        entries = [entry for entry in self._load() if [_norm(path) for path in entry] != marker]
        entries.insert(0, paths)
        self.settings.setValue(self.key, json.dumps(entries[: self.limit]))

    def items(self):
        """Newest first; entries whose files have since disappeared are left out."""
        return [
            {"paths": entry, "label": label_for(entry)}
            for entry in self._load()
            if all(os.path.exists(path) for path in entry)
        ]
