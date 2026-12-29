"""Local-only state for the isolated Auto Downloader browser."""
from __future__ import annotations
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import time
import uuid

class BrowserStore:
    """Bookmarks, history, popup policy and extension metadata."""
    def __init__(self, profile):
        self.profile = Path(profile).resolve()
        self.profile.mkdir(parents=True, exist_ok=True)
        self.db = self.profile / "browser-state.sqlite3"
        with closing(sqlite3.connect(self.db, timeout=15)) as conn:
            conn.executescript("""
                CREATE TABLE IF NOT EXISTS bookmarks (id TEXT PRIMARY KEY, title TEXT NOT NULL, url TEXT NOT NULL UNIQUE, created REAL NOT NULL, updated REAL NOT NULL);
                CREATE TABLE IF NOT EXISTS history (id TEXT PRIMARY KEY, title TEXT NOT NULL, url TEXT NOT NULL, visited REAL NOT NULL);
                CREATE INDEX IF NOT EXISTS history_time ON history(visited DESC);
                CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS closed_tabs (id TEXT PRIMARY KEY, title TEXT NOT NULL, url TEXT NOT NULL, closed REAL NOT NULL);
                CREATE TABLE IF NOT EXISTS popup_sites (site TEXT PRIMARY KEY, allowed INTEGER NOT NULL);
                CREATE TABLE IF NOT EXISTS extensions (id TEXT PRIMARY KEY, path TEXT NOT NULL UNIQUE, name TEXT NOT NULL, permissions TEXT NOT NULL, enabled INTEGER NOT NULL, installed REAL NOT NULL);
            """)
            conn.commit()

    def _connect(self):
        conn = sqlite3.connect(self.db, timeout=15)
        conn.row_factory = sqlite3.Row
        return conn

    def setting(self, key, default=False):
        with closing(self._connect()) as conn:
            row = conn.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        return default if row is None else json.loads(row["value"])

    def set_setting(self, key, value):
        with closing(self._connect()) as conn:
            conn.execute("INSERT OR REPLACE INTO settings(key,value) VALUES(?,?)", (key, json.dumps(value)))
            conn.commit()

    def recording(self): return bool(self.setting("history_recording", True))
    def set_recording(self, enabled): self.set_setting("history_recording", bool(enabled))

    def bookmarks(self, query=""):
        query = str(query or "").casefold()
        with closing(self._connect()) as conn:
            rows = conn.execute("SELECT * FROM bookmarks ORDER BY title COLLATE NOCASE").fetchall()
        return [dict(r) for r in rows if not query or query in r["title"].casefold() or query in r["url"].casefold()]

    def save_bookmark(self, url, title=""):
        now, title = time.time(), str(title or url)[:180]
        with closing(self._connect()) as conn:
            row = conn.execute("SELECT id,created FROM bookmarks WHERE url=?", (url,)).fetchone()
            bid, created = (row["id"], row["created"]) if row else (uuid.uuid4().hex, now)
            conn.execute("INSERT OR REPLACE INTO bookmarks VALUES(?,?,?,?,?)", (bid, title, url, created, now)); conn.commit()
        return {"id": bid, "title": title, "url": url}

    def remove_bookmark(self, bookmark_id):
        with closing(self._connect()) as conn:
            conn.execute("DELETE FROM bookmarks WHERE id=?", (bookmark_id,)); conn.commit()

    def record_visit(self, url, title=""):
        if not self.recording(): return
        with closing(self._connect()) as conn:
            conn.execute("INSERT INTO history VALUES(?,?,?,?)", (uuid.uuid4().hex, str(title or url)[:180], url, time.time())); conn.commit()

    def history(self, query="", *, since=None, until=None):
        query = str(query or "").casefold(); clauses, values = [], []
        if since is not None: clauses.append("visited>=?"); values.append(float(since))
        if until is not None: clauses.append("visited<?"); values.append(float(until))
        sql = "SELECT * FROM history" + ((" WHERE " + " AND ".join(clauses)) if clauses else "") + " ORDER BY visited DESC LIMIT 1000"
        with closing(self._connect()) as conn: rows = conn.execute(sql, values).fetchall()
        return [dict(r) for r in rows if not query or query in r["title"].casefold() or query in r["url"].casefold()]

    def delete_history(self, entry_id=None, *, since=None, until=None):
        with closing(self._connect()) as conn:
            if entry_id is not None: conn.execute("DELETE FROM history WHERE id=?", (entry_id,))
            else:
                clauses, values = [], []
                if since is not None: clauses.append("visited>=?"); values.append(float(since))
                if until is not None: clauses.append("visited<?"); values.append(float(until))
                if clauses: conn.execute("DELETE FROM history WHERE " + " AND ".join(clauses), values)
            conn.commit()

    def suggestions(self, query):
        query = str(query or "").casefold(); items = self.bookmarks(query) + self.history(query)[:20] if query else []
        seen, result = set(), []
        for item in items:
            if item["url"] not in seen: seen.add(item["url"]); result.append({"title": item.get("title") or item["url"], "url": item["url"]})
        return result[:20]

    def close_tab(self, title, url):
        if url:
            with closing(self._connect()) as conn:
                conn.execute("INSERT INTO closed_tabs VALUES(?,?,?,?)", (uuid.uuid4().hex, str(title or url)[:180], url, time.time())); conn.commit()

    def closed_tabs(self):
        with closing(self._connect()) as conn: rows = conn.execute("SELECT * FROM closed_tabs ORDER BY closed DESC LIMIT 20").fetchall()
        return [dict(r) for r in rows]

    def popup_allowed(self, site):
        with closing(self._connect()) as conn: row = conn.execute("SELECT allowed FROM popup_sites WHERE site=?", (site,)).fetchone()
        return bool(row and row["allowed"])

    def allow_popup(self, site):
        with closing(self._connect()) as conn:
            conn.execute("INSERT OR REPLACE INTO popup_sites VALUES(?,1)", (site,)); conn.commit()

    def revoke_popup(self, site):
        with closing(self._connect()) as conn:
            conn.execute("DELETE FROM popup_sites WHERE site=?", (site,)); conn.commit()

    def inspect_extension(self, folder):
        root = Path(folder).expanduser().resolve(); manifest = root / "manifest.json"
        if not root.is_dir() or not manifest.is_file(): raise ValueError("Choose a local unpacked extension folder with manifest.json.")
        try: data = json.loads(manifest.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc: raise ValueError("The extension manifest is invalid.") from exc
        if not isinstance(data, dict) or not data.get("name") or not data.get("version"): raise ValueError("The extension manifest needs a name and version.")
        permissions, hosts = data.get("permissions") or [], data.get("host_permissions") or []
        if not all(isinstance(item, str) for item in permissions + hosts): raise ValueError("Extension permissions must be strings.")
        return {"path": str(root), "name": str(data["name"])[:180], "version": str(data["version"])[:64], "permissions": list(dict.fromkeys(permissions + hosts))}

    def extensions(self):
        with closing(self._connect()) as conn: rows = conn.execute("SELECT * FROM extensions ORDER BY name COLLATE NOCASE").fetchall()
        return [{**dict(r), "permissions": json.loads(r["permissions"]), "enabled": bool(r["enabled"])} for r in rows]

    def install_extension(self, folder):
        info = self.inspect_extension(folder)
        with closing(self._connect()) as conn:
            conn.execute("INSERT OR REPLACE INTO extensions VALUES(?,?,?,?,?,?)", (uuid.uuid4().hex, info["path"], info["name"], json.dumps(info["permissions"]), 1, time.time())); conn.commit()
        return next(item for item in self.extensions() if item["path"] == info["path"])

    def set_extension_enabled(self, extension_id, enabled):
        with closing(self._connect()) as conn:
            conn.execute("UPDATE extensions SET enabled=? WHERE id=?", (int(bool(enabled)), extension_id)); conn.commit()

    def remove_extension(self, extension_id):
        with closing(self._connect()) as conn:
            conn.execute("DELETE FROM extensions WHERE id=?", (extension_id,)); conn.commit()
