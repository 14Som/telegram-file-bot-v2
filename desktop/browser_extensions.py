"""User-approved WebView2 browser extension management.

The manifest inspection in this module is deliberately independent of WebView2
so it can be tested on every platform.  Installation is always an explicit
folder selection followed by a confirmation dialog; there is no marketplace,
download, or silent installation path.
"""
from __future__ import annotations

import ipaddress
import json
import re
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlsplit


_PRIVILEGED = {
    "nativeMessaging", "nativeMessagingPrivate", "debugger", "proxy",
    "management", "webRequestBlocking", "enterprise.deviceAttributes",
    "enterprise.platformKeys", "downloads.open",
}
_BROAD_HOSTS = {
    "<all_urls>", "*://*/*", "http://*/*", "https://*/*", "*://*/",
    "file://*/*", "file:///*", "filesystem:*",
}
_LOCAL_HOSTS = {
    "localhost", "localhost.localdomain", "broadcasthost", "ip6-localhost",
    "ip6-loopback", "ip6-allnodes", "ip6-allrouters",
}
_PROTECTED_SCHEMES = {
    "file", "chrome", "chrome-extension", "edge", "devtools", "about",
    "view-source", "data", "javascript", "vbscript", "ws", "wss",
}
_NAME_RE = re.compile(r"^[\w .-]{1,160}$", re.UNICODE)


class ExtensionManifestError(ValueError):
    """A selected extension is not safe or compatible with the manager."""


def _strings(value: Any) -> list[str]:
    if value is None:
        return []
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise ExtensionManifestError("Manifest permissions must be a list of strings.")
    return value


def _host_pattern_is_safe(pattern: str) -> bool:
    value = pattern.strip()
    if not value or value in _BROAD_HOSTS:
        return False
    try:
        parsed = urlsplit(value)
        scheme = parsed.scheme.lower()
        host = (parsed.hostname or "").rstrip(".").lower()
        port = parsed.port
    except ValueError:
        return False
    if (scheme in _PROTECTED_SCHEMES or scheme not in {"http", "https"} or
            parsed.username is not None or parsed.password is not None or
            port not in (None, 80 if scheme == "http" else 443)):
        return False
    if not host or "*" in host or host in _LOCAL_HOSTS or "." not in host:
        return False
    # Host permissions must never target an IP literal, including public IPs.
    try:
        ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        return False
    if host.endswith((".local", ".localhost", ".internal", ".home.arpa", ".lan")):
        return False
    # A wildcard path is acceptable for one explicitly named public host.
    labels = host.split(".")
    return all(bool(re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label))
               for label in labels)


def _validate_manifest(manifest: dict[str, Any]) -> tuple[list[str], list[str], list[str]]:
    permissions = _strings(manifest.get("permissions"))
    optional = _strings(manifest.get("optional_permissions"))
    hosts = _strings(manifest.get("host_permissions"))
    hosts.extend(_strings(manifest.get("optional_host_permissions")))
    for script in manifest.get("content_scripts", []) or []:
        if not isinstance(script, dict):
            raise ExtensionManifestError("Content script entry is invalid.")
        hosts.extend(_strings(script.get("matches")))
    all_permissions = permissions + optional
    forbidden = sorted({item for item in all_permissions if item in _PRIVILEGED})
    if forbidden:
        raise ExtensionManifestError("Privileged capability is not allowed: " + ", ".join(forbidden))
    # Some dangerous permissions are represented with a namespace or wildcard.
    if any(item.lower().startswith(("native", "debugger", "proxy", "management")) for item in all_permissions):
        raise ExtensionManifestError("Privileged browser capabilities are not allowed.")
    for permission in all_permissions:
        if permission in _BROAD_HOSTS or "://" in permission:
            if not _host_pattern_is_safe(permission):
                raise ExtensionManifestError("Broad, local, or protected site access is not allowed: " + permission)
            if "://" in permission:
                hosts.append(permission)
    for pattern in hosts:
        if pattern in _BROAD_HOSTS or not _host_pattern_is_safe(pattern):
            raise ExtensionManifestError("Broad, local, or protected site access is not allowed: " + pattern)
    # WebView2 does not provide a safe extension equivalent for these services.
    background = manifest.get("background")
    if isinstance(background, dict):
        for key in ("page", "scripts"):
            if key in background:
                raise ExtensionManifestError("Legacy background pages are not supported.")
        service_worker = background.get("service_worker")
        if service_worker is not None and not isinstance(service_worker, str):
            raise ExtensionManifestError("The background service worker entry is invalid.")
    return permissions, optional, hosts


def inspect_extension(folder: str | Path) -> dict[str, Any]:
    """Read and validate an unpacked extension, returning safe display metadata.

    The result intentionally contains no source paths or executable content.
    """
    root = Path(folder).expanduser()
    manifest_path = root / "manifest.json"
    try:
        with manifest_path.open("r", encoding="utf-8") as stream:
            manifest = json.load(stream)
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ExtensionManifestError("Could not read manifest.json.") from exc
    if not isinstance(manifest, dict):
        raise ExtensionManifestError("manifest.json must contain an object.")
    version = manifest.get("manifest_version")
    if version not in (2, 3):
        raise ExtensionManifestError("Only manifest versions 2 and 3 are supported.")
    name = manifest.get("name")
    extension_version = manifest.get("version")
    if not isinstance(name, str) or not name.strip() or not _NAME_RE.fullmatch(name.strip()):
        raise ExtensionManifestError("The extension name is invalid.")
    if not isinstance(extension_version, str) or not extension_version.strip() or len(extension_version) > 64:
        raise ExtensionManifestError("The extension version is invalid.")
    permissions, optional, hosts = _validate_manifest(manifest)
    host_permissions = tuple(_strings(manifest.get("host_permissions")))
    optional_host_permissions = tuple(_strings(manifest.get("optional_host_permissions")))
    # Do not expose arbitrary manifest values in UI or logs.
    return {
        "name": name.strip(),
        "version": extension_version.strip(),
        "manifest_version": version,
        "description": str(manifest.get("description", "")).strip()[:500],
        "permissions": tuple(permissions),
        "optional_permissions": tuple(optional),
        "host_permissions": host_permissions,
        "optional_host_permissions": optional_host_permissions,
        "site_access": tuple(hosts),
    }


def _runtime_value(extension: Any, *names: str, default: Any = "") -> Any:
    for name in names:
        try:
            value = getattr(extension, name)
            return value() if callable(value) else value
        except Exception:
            continue
    return default


def runtime_extension_metadata(extension: Any) -> dict[str, Any]:
    """Return display-safe metadata from a CoreWebView2BrowserExtension object."""
    return {
        "id": str(_runtime_value(extension, "Id", "id", default="")),
        "name": str(_runtime_value(extension, "Name", "name", default="")),
        "version": str(_runtime_value(extension, "Version", "version", default="")),
        "enabled": bool(_runtime_value(extension, "IsEnabled", "is_enabled", default=False)),
    }


def _state_file(state_dir: str | Path) -> Path:
    directory = Path(state_dir).expanduser()
    directory.mkdir(parents=True, exist_ok=True)
    return directory / "browser_extensions.json"


def _read_ids(state_dir: str | Path) -> set[str]:
    try:
        value = json.loads(_state_file(state_dir).read_text(encoding="utf-8"))
        ids = value.get("ids", []) if isinstance(value, dict) else []
        return {item for item in ids if isinstance(item, str) and item}
    except (OSError, UnicodeError, json.JSONDecodeError):
        return set()


def _write_ids(state_dir: str | Path, ids: set[str]) -> None:
    path = _state_file(state_dir)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps({"ids": sorted(ids)}, indent=2), encoding="utf-8")
    temporary.replace(path)


def _begin_async(form: Any, task: Any, callback: Callable[[Any, Exception | None], None]) -> None:
    """Poll a .NET Task from the WinForms UI loop without blocking it."""
    from System.Windows.Forms import Timer
    timer = Timer()
    timer.Interval = 50

    def tick(*_args: Any) -> None:
        try:
            if not task.IsCompleted:
                return
            timer.Stop()
            try:
                callback(task.Result, None)
            except Exception as exc:
                callback(None, exc)
        except Exception as exc:
            timer.Stop()
            callback(None, exc)
        finally:
            if getattr(timer, "IsDisposed", False) is False and not task.IsCompleted:
                return
            timer.Dispose()

    timer.Tick += tick
    timer.Start()


def show_extensions(form: Any, profile: Any, state_dir: str | Path) -> None:
    """Open the native manager for extensions previously approved by this app."""
    try:
        from System.Drawing import Size
        from System.Windows.Forms import (Button, DialogResult, DockStyle, FlowLayoutPanel,
                                          FolderBrowserDialog, Form, Label, ListBox,
                                          MessageBox, MessageBoxButtons)
    except ImportError as exc:
        raise OSError("The browser extension manager requires Windows WebView2.") from exc

    manager = Form()
    manager.Text = "Browser extensions"
    manager.Size = Size(640, 430)
    manager.MinimumSize = Size(500, 300)
    listing = ListBox()
    listing.Dock = DockStyle.Fill
    footer = FlowLayoutPanel()
    footer.Dock = DockStyle.Bottom
    footer.Height = 42
    status = Label()
    status.AutoSize = True
    add = Button()
    add.Text = "Add unpacked…"
    toggle = Button()
    toggle.Text = "Enable"
    remove = Button()
    remove.Text = "Remove"
    footer.Controls.Add(add)
    footer.Controls.Add(toggle)
    footer.Controls.Add(remove)
    footer.Controls.Add(status)
    manager.Controls.Add(listing)
    manager.Controls.Add(footer)
    tracked = _read_ids(state_dir)
    runtime: list[Any] = []
    busy = False

    def report_error(exc: Exception) -> None:
        status.Text = "Runtime error"
        set_busy(False)
        MessageBox.Show(manager, str(exc), "Browser extensions", MessageBoxButtons.OK)

    def selected() -> Any | None:
        index = listing.SelectedIndex
        return runtime[index] if index is not None and index >= 0 and index < len(runtime) else None

    def update_actions(*_args: Any) -> None:
        item = selected()
        toggle.Enabled = item is not None and not busy
        remove.Enabled = item is not None and not busy
        toggle.Text = ("Disable" if bool(_runtime_value(item, "IsEnabled", default=False))
                       else "Enable") if item is not None else "Enable"

    def set_busy(value: bool) -> None:
        nonlocal busy
        busy = value
        add.Enabled = not busy
        update_actions()

    def refresh() -> None:
        selected_item = selected()
        selected_id = str(_runtime_value(selected_item, "Id", "id", default="")) if selected_item else ""
        set_busy(True)
        try:
            _begin_async(manager, profile.GetBrowserExtensionsAsync(),
                         lambda result, exc: _populate(result, exc, selected_id))
        except Exception as exc:
            report_error(exc)

    def _populate(result: Any, exc: Exception | None, selected_id: str = "") -> None:
        if exc:
            report_error(exc)
            return
        runtime[:] = [item for item in result if str(_runtime_value(item, "Id", "id", default="")) in tracked]
        listing.Items.Clear()
        selected_index = -1
        for item in runtime:
            info = runtime_extension_metadata(item)
            listing.Items.Add("%s %s  [%s]" % (info["name"], info["version"],
                                               "enabled" if info["enabled"] else "disabled"))
            if info["id"] == selected_id:
                selected_index = listing.Items.Count - 1
        if selected_index >= 0:
            listing.SelectedIndex = selected_index
        status.Text = "%d extension(s)" % len(runtime)
        set_busy(False)

    def add_extension(*_args: Any) -> None:
        picker = FolderBrowserDialog()
        try:
            if picker.ShowDialog(manager) != DialogResult.OK:
                return
            folder = picker.SelectedPath
            try:
                info = inspect_extension(folder)
            except ExtensionManifestError as exc:
                MessageBox.Show(manager, str(exc), "Extension not allowed", MessageBoxButtons.OK)
                return
            sites = ", ".join(info["site_access"]) if info["site_access"] else "no site access"
            prompt = "%s %s\nSite access: %s\n\nInstall this unpacked extension?" % (
                info["name"], info["version"], sites)
            if MessageBox.Show(manager, prompt, "Confirm extension",
                               MessageBoxButtons.YesNo) != DialogResult.Yes:
                return
            set_busy(True)
            _begin_async(manager, profile.AddBrowserExtensionAsync(str(Path(folder).resolve())),
                         lambda result, exc: _added(result, exc))
        except Exception as exc:
            report_error(exc)
        finally:
            picker.Dispose()

    def _added(result: Any, exc: Exception | None) -> None:
        if exc:
            report_error(exc)
            return
        extension_id = str(_runtime_value(result, "Id", "id", default=""))
        if not extension_id:
            report_error(RuntimeError("WebView2 returned an extension without an ID."))
            return
        tracked.add(extension_id)
        _write_ids(state_dir, tracked)
        refresh()

    def toggle_extension(*_args: Any) -> None:
        item = selected()
        if item is None:
            return
        set_busy(True)
        enabled = bool(_runtime_value(item, "IsEnabled", default=False))
        try:
            task = item.EnableAsync(not enabled)
            _begin_async(manager, task, lambda result, exc: _toggled(exc))
        except Exception as exc:
            report_error(exc)

    def _toggled(exc: Exception | None) -> None:
        if exc:
            report_error(exc)
            return
        refresh()

    def remove_extension(*_args: Any) -> None:
        item = selected()
        if item is None:
            return
        if MessageBox.Show(manager, "Remove the selected extension?", "Confirm removal",
                           MessageBoxButtons.YesNo) != DialogResult.Yes:
            return
        extension_id = str(_runtime_value(item, "Id", "id", default=""))
        set_busy(True)
        try:
            task = item.RemoveAsync()
            _begin_async(manager, task,
                         lambda result, exc: _removed(extension_id, exc))
        except Exception as exc:
            report_error(exc)

    def _removed(extension_id: str, exc: Exception | None) -> None:
        if exc:
            report_error(exc)
            return
        tracked.discard(extension_id)
        _write_ids(state_dir, tracked)
        refresh()

    add.Click += add_extension
    toggle.Click += toggle_extension
    remove.Click += remove_extension
    listing.SelectedIndexChanged += update_actions
    update_actions()
    manager.Shown += lambda *_: refresh()
    manager.FormClosed += lambda *_: manager.Dispose()
    manager.ShowDialog(form)
