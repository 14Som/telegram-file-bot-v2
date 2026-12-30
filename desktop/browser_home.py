"""Trusted local dashboard for the native website browser."""
from __future__ import annotations
import json, sys
from pathlib import Path
from typing import Any, Callable
ALLOWED_ACTIONS = {"ready", "open", "bookmarks", "history", "downloads", "extensions", "restore", "autoRestore", "animations", "focusAddress", "newTab", "closeTab"}
def asset_path() -> Path:
    root = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[1]))
    bundled = root / "desktop" / "ui" / "browser-home.html"
    source = Path(__file__).resolve().parent / "ui" / "browser-home.html"
    return bundled if bundled.is_file() else source
def load_asset() -> str:
    path = asset_path()
    if not path.is_file(): raise FileNotFoundError(path)
    return path.read_text(encoding="utf-8")
def safe_state(store, downloads=None, restore_count=None):
    def rows(items):
        result = []
        for item in items or []:
            if isinstance(item, dict):
                url = item.get("url")
                if isinstance(url, str) and url.startswith(("http://", "https://")):
                    result.append({"title": str(item.get("title", url))[:200], "url": url[:8192]})
        return result[:50]
    bookmarks = store.bookmarks() if hasattr(store, "bookmarks") else []
    recent = store.history() if hasattr(store, "history") else []
    records = []
    for item in (downloads() if downloads else []) or []:
        if isinstance(item, dict):
            records.append({"name": str(item.get("name", ""))[:200], "received": max(0, int(item.get("received", 0) or 0)), "total": max(0, int(item.get("total", 0) or 0)), "state": str(item.get("state", ""))[:40]})
    if restore_count is None: restore_count = len(store.setting("session_tabs", []) or [])
    return {"type": "state", "bookmarks": rows(bookmarks), "recent": rows(recent), "downloads": records[:50], "restoreCount": max(0, int(restore_count)), "autoRestore": bool(store.setting("restore_tabs", False)), "animations": bool(store.setting("browser_animations", True)), "searchProvider": str(store.setting("search_provider", ""))[:40]}

def parse_message(raw):
    if not isinstance(raw, str) or len(raw) > 16384: return None
    try: value = json.loads(raw)
    except (TypeError, ValueError): return None
    if not isinstance(value, dict) or not isinstance(value.get("action"), str): return None
    action = value["action"]
    schemas = {"ready": set(), "bookmarks": set(), "history": set(), "downloads": set(), "extensions": set(), "restore": set(), "focusAddress": set(), "closeTab": set(), "autoRestore": {"value"}, "animations": {"value"}, "open": {"value", "search"}, "newTab": {"value"}}
    if action not in schemas or set(value) - {"action", "value", "search"} or set(value) - schemas[action] - {"action"}: return None
    if action in {"open", "autoRestore", "animations"} and "value" not in value: return None
    if "value" in value:
        expected = bool if action in {"autoRestore", "animations"} else str
        if type(value["value"]) is not expected or (isinstance(value["value"], str) and len(value["value"]) > 8192): return None
    if "search" in value and type(value["search"]) is not bool: return None
    if action != "open" and "search" in value: return None
    return action, {key: value[key] for key in ("value", "search") if key in value}

def post(view, payload):
    view.CoreWebView2.PostWebMessageAsJson(json.dumps(payload, ensure_ascii=True))
