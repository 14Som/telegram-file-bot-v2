"""Small WinForms panels used by the website browser.

The controls in this module deliberately know nothing about the browser store
implementation.  The browser supplies the store and the few callbacks needed
to open a tab or operate a download.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any, Callable


def _forms():
    import clr
    clr.AddReference("System.Windows.Forms")
    clr.AddReference("System.Drawing")
    from System.Drawing import Size
    from System.Windows.Forms import (
        Button, CheckBox, ComboBox, DockStyle, FlowLayoutPanel, Form, Label,
        ListBox, ListView, ListViewGroup, ListViewItem, MessageBox, Panel, TextBox,
        Timer, View,
    )
    return locals()


def _text(value: Any) -> str:
    return "" if value is None else str(value)


def _valid_address(validate_url: Callable[[str], Any], value: str) -> str | None:
    value = value.strip()
    if not value:
        return None
    try:
        result = validate_url(value)
    except (ValueError, TypeError):
        return None
    if result is False or result is None:
        return None
    return value if result is True else _text(result)


def _button(forms, text, callback, width=82):
    button = forms["Button"]()
    button.Text = text
    button.Width = width
    button.Click += lambda *_: callback()
    return button


def build_start_page(store, open_address, restore_session):
    """Build the browser's local start panel without opening any website."""
    f = _forms()
    panel = f["Panel"]()

    bookmarks_label = f["Label"]()
    bookmarks_label.Text = "Bookmarks"
    bookmarks_label.Dock = f["DockStyle"].Top
    bookmarks_label.Height = 22
    bookmarks = f["ListBox"]()
    bookmarks.Dock = f["DockStyle"].Top
    bookmarks.Height = 115

    recent_label = f["Label"]()
    recent_label.Text = "Recent pages"
    recent_label.Dock = f["DockStyle"].Top
    recent_label.Height = 22
    recent = f["ListBox"]()
    recent.Dock = f["DockStyle"].Fill

    controls = f["FlowLayoutPanel"]()
    controls.Dock = f["DockStyle"].Bottom
    controls.Height = 34
    restore = _button(f, "Restore previous tabs", restore_session, 145)
    auto_restore = f["CheckBox"]()
    auto_restore.Text = "Restore tabs automatically"
    auto_restore.Checked = bool(store.setting("restore_tabs", False))
    auto_restore.CheckedChanged += lambda *_: store.set_setting(
        "restore_tabs", bool(auto_restore.Checked)
    )
    controls.Controls.Add(restore)
    controls.Controls.Add(auto_restore)
    state = {"bookmarks": [], "recent": []}

    def fill():
        state["bookmarks"] = list(store.bookmarks() or [])
        bookmarks.Items.Clear()
        for record in state["bookmarks"]:
            text = _text(record.get("title") or record.get("url", ""))
            bookmarks.Items.Add(text)
        state["recent"] = list(store.history() or [])[:12]
        recent.Items.Clear()
        for record in state["recent"]:
            text = _text(record.get("title") or record.get("url", ""))
            recent.Items.Add(text)

    def open_bookmark(*_):
        if bookmarks.SelectedIndex >= 0:
            url = state["bookmarks"][bookmarks.SelectedIndex].get("url")
            if url:
                open_address(_text(url))

    def open_recent(*_):
        if recent.SelectedIndex >= 0:
            url = state["recent"][recent.SelectedIndex].get("url")
            if url:
                open_address(_text(url))

    bookmarks.DoubleClick += open_bookmark
    recent.DoubleClick += open_recent
    panel.Controls.Add(recent)
    panel.Controls.Add(recent_label)
    panel.Controls.Add(bookmarks)
    panel.Controls.Add(bookmarks_label)
    panel.Controls.Add(controls)
    fill()
    return panel


def show_find(owner, core):
    """Show a modeless WebView2 find bar using the native Find API."""
    f = _forms()
    form = f["Form"]()
    form.Text = "Find in page"
    form.Size = f["Size"](410, 105)
    form.MinimumSize = f["Size"](330, 105)
    query_label = f["Label"]()
    query_label.Text = "Find:"
    query_label.Width = 38
    query = f["TextBox"]()
    query.Width = 170
    status = f["Label"]()
    status.AutoSize = True
    status.Text = ""
    line = f["FlowLayoutPanel"]()
    line.Dock = f["DockStyle"].Fill
    line.WrapContents = True
    line.Controls.Add(query_label)
    line.Controls.Add(query)

    def start():
        try:
            from Microsoft.Web.WebView2.Core import CoreWebView2FindOptions
            options = CoreWebView2FindOptions()
            options.FindTerm = query.Text
            core.Find.StartAsync(options)
            status.Text = ""
        except Exception as exc:
            status.Text = "Find unavailable: " + _text(exc)

    def next_match():
        try:
            core.Find.FindNext()
            status.Text = ""
        except Exception as exc:
            status.Text = "Find unavailable: " + _text(exc)

    def previous_match():
        try:
            core.Find.FindPrevious()
            status.Text = ""
        except Exception as exc:
            status.Text = "Find unavailable: " + _text(exc)

    def close():
        try:
            core.Find.Stop()
        except Exception:
            pass
        form.Close()

    def stop():
        try:
            core.Find.Stop()
        except Exception:
            pass

    query.KeyDown += lambda _, event: (
        next_match() if str(event.KeyCode) == "Enter" else None
    )
    line.Controls.Add(_button(f, "Next", next_match, 58))
    line.Controls.Add(_button(f, "Previous", previous_match, 72))
    line.Controls.Add(_button(f, "Close", close, 58))
    line.Controls.Add(status)
    query.TextChanged += lambda *_: start()
    form.FormClosed += lambda *_: stop()
    form.Controls.Add(line)
    form.Show(owner)
    query.Focus()
    return form


def show_bookmarks(owner, store, open_tab, validate_url, current_url="", current_title=""):
    """Show the bookmark manager and return its form after it is closed."""
    f = _forms()
    form = f["Form"]()
    form.Text = "Bookmarks"
    form.Size = f["Size"](700, 460)
    form.MinimumSize = f["Size"](430, 300)

    search_bar = f["FlowLayoutPanel"]()
    search_bar.Dock = f["DockStyle"].Top
    search_bar.Height = 30
    search_label = f["Label"]()
    search_label.Text = "Search:"
    search_label.Width = 52
    search = f["TextBox"]()
    search.Width = 300
    search_bar.Controls.Add(search_label)
    search_bar.Controls.Add(search)
    rows = f["ListView"]()
    rows.Dock = f["DockStyle"].Fill
    rows.View = f["View"].Details
    rows.FullRowSelect = True
    rows.HideSelection = False
    rows.Columns.Add("Title", 220)
    rows.Columns.Add("Address", 390)

    editor = f["FlowLayoutPanel"]()
    editor.Dock = f["DockStyle"].Bottom
    editor.Height = 74
    editor.WrapContents = True
    title_label = f["Label"]()
    title_label.Text = "Title:"
    title_label.Width = 38
    title = f["TextBox"]()
    title.Width = 180
    address_label = f["Label"]()
    address_label.Text = "Address:"
    address_label.Width = 55
    address = f["TextBox"]()
    address.Width = 300
    state = {"records": [], "selected": None}

    def reload(*_):
        state["selected"] = None
        rows.Items.Clear()
        state["records"] = list(store.bookmarks(search.Text.strip()))
        for record in state["records"]:
            item = f["ListViewItem"](_text(record.get("title", "")))
            item.SubItems.Add(_text(record.get("url", "")))
            item.Tag = record
            rows.Items.Add(item)

    def selected():
        return rows.SelectedItems[0].Tag if rows.SelectedItems.Count else None

    def edit_selection(*_):
        record = selected()
        state["selected"] = record
        if record:
            title.Text = _text(record.get("title", ""))
            address.Text = _text(record.get("url", ""))

    def save():
        normalized = _valid_address(validate_url, address.Text)
        if not normalized:
            f["MessageBox"].Show(form, "Enter a valid website address.", "Bookmarks")
            return
        record = state["selected"]
        # A URL-only edit keeps the existing title rather than replacing it
        # with an accidental empty value.
        new_title = title.Text.strip()
        if record is not None and not new_title:
            new_title = _text(record.get("title", ""))
        old_id = record.get("id") if record is not None else None
        old_url = _text(record.get("url", "")) if record is not None else ""
        store.save_bookmark(normalized, new_title)
        if old_id is not None and old_url != normalized:
            store.remove_bookmark(old_id)
        state["selected"] = None
        reload()

    def remove():
        record = selected()
        if record is not None and record.get("id") is not None:
            store.remove_bookmark(record["id"])
            reload()

    def open_selected():
        record = selected()
        if record and record.get("url"):
            open_tab(_text(record["url"]))

    rows.SelectedIndexChanged += edit_selection
    search.TextChanged += reload
    editor.Controls.Add(title_label)
    editor.Controls.Add(title)
    editor.Controls.Add(address_label)
    editor.Controls.Add(address)
    editor.Controls.Add(_button(f, "Save", save))
    editor.Controls.Add(_button(f, "Open tab", open_selected))
    editor.Controls.Add(_button(f, "Remove", remove))
    form.Controls.Add(rows)
    form.Controls.Add(editor)
    form.Controls.Add(search_bar)
    if current_url:
        address.Text = current_url
        title.Text = current_title
    reload()
    form.Show(owner)
    return form


def show_history(owner, store, open_tab):
    """Show searchable, grouped browser history."""
    f = _forms()
    form = f["Form"]()
    form.Text = "Browsing history"
    form.Size = f["Size"](760, 500)
    form.MinimumSize = f["Size"](450, 320)
    search_bar = f["FlowLayoutPanel"]()
    search_bar.Dock = f["DockStyle"].Top
    search_bar.Height = 30
    search_label = f["Label"]()
    search_label.Text = "Search:"
    search_label.Width = 52
    search = f["TextBox"]()
    search.Width = 300
    search_bar.Controls.Add(search_label)
    search_bar.Controls.Add(search)
    rows = f["ListView"]()
    rows.Dock = f["DockStyle"].Fill
    rows.View = f["View"].Details
    rows.FullRowSelect = True
    rows.Columns.Add("Page", 280)
    rows.Columns.Add("Address", 350)
    rows.Columns.Add("Visited", 110)
    footer = f["FlowLayoutPanel"]()
    footer.Dock = f["DockStyle"].Bottom
    footer.Height = 42
    recording = f["CheckBox"]()
    recording.Text = "Record history"
    recording.Checked = bool(store.recording())
    clear_range = f["ComboBox"]()
    clear_range.Width = 110
    clear_range.Items.Add("All history")
    clear_range.Items.Add("Today")
    clear_range.Items.Add("Last 7 days")
    clear_range.Items.Add("Last 30 days")
    clear_range.SelectedIndex = 0

    def when(record):
        raw = record.get("visited", record.get("visited_at", record.get("timestamp", record.get("date", ""))))
        if isinstance(raw, datetime):
            return raw
        if isinstance(raw, (int, float)):
            try:
                return datetime.fromtimestamp(float(raw))
            except (OverflowError, OSError, ValueError):
                return datetime.min
        try:
            return datetime.fromisoformat(_text(raw).replace("Z", "+00:00")).replace(tzinfo=None)
        except (TypeError, ValueError):
            return datetime.min

    def reload(*_):
        rows.Groups.Clear()
        rows.Items.Clear()
        groups = {}
        records = list(store.history(search.Text.strip()))
        for record in sorted(records, key=when, reverse=True):
            stamp = when(record)
            day = stamp.strftime("%Y-%m-%d") if stamp != datetime.min else "Unknown date"
            group = groups.get(day)
            if group is None:
                group = f["ListViewGroup"](day)
                groups[day] = group
                rows.Groups.Add(group)
            item = f["ListViewItem"](_text(record.get("title", "")), group)
            item.SubItems.Add(_text(record.get("url", "")))
            item.SubItems.Add(stamp.strftime("%H:%M") if stamp != datetime.min else "")
            item.Tag = record
            rows.Items.Add(item)

    def selected():
        return rows.SelectedItems[0].Tag if rows.SelectedItems.Count else None

    def open_selected():
        record = selected()
        if record and record.get("url"):
            open_tab(_text(record["url"]))

    def delete_selected():
        record = selected()
        if record is not None and record.get("id") is not None:
            store.delete_history(entry_id=record.get("id"))
            reload()

    def clear():
        index = clear_range.SelectedIndex
        if index == 0:
            store.delete_history(since=0)
            reload()
            return
        now = datetime.now()
        if index == 1:
            since = now.replace(hour=0, minute=0, second=0, microsecond=0)
        else:
            since = now - timedelta(days=(7, 30)[index - 2])
        store.delete_history(since=since.timestamp(), until=now.timestamp())
        reload()

    def toggle():
        store.set_recording(bool(recording.Checked))

    search.TextChanged += reload
    recording.CheckedChanged += lambda *_: toggle()
    footer.Controls.Add(_button(f, "Open", open_selected))
    footer.Controls.Add(_button(f, "Delete selected", delete_selected, 110))
    footer.Controls.Add(clear_range)
    footer.Controls.Add(_button(f, "Clear range", clear, 100))
    footer.Controls.Add(recording)
    form.Controls.Add(rows)
    form.Controls.Add(footer)
    form.Controls.Add(search_bar)
    reload()
    form.Show(owner)
    return form


def _size_text(value):
    if value is None or value == "":
        return "—"
    try:
        value = int(value)
    except (TypeError, ValueError):
        return _text(value)
    units = ("B", "KB", "MB", "GB")
    number = float(value)
    unit = 0
    while number >= 1024 and unit < len(units) - 1:
        number /= 1024
        unit += 1
    return f"{number:.1f} {units[unit]}" if unit else f"{value} B"


def _number(value, default=0.0):
    try:
        result = float(value)
        return result if result == result else default
    except (TypeError, ValueError):
        return default


def show_downloads(owner, get_rows, download_action, clear_finished=None):
    """Show a modeless, timer-refreshed website-download status window."""
    f = _forms()
    form = f["Form"]()
    form.Text = "Website downloads"
    form.Size = f["Size"](820, 430)
    form.MinimumSize = f["Size"](470, 280)
    rows = f["ListView"]()
    rows.Dock = f["DockStyle"].Fill
    rows.View = f["View"].Details
    rows.FullRowSelect = True
    for name, width in (("Name", 210), ("State", 105), ("Progress", 180), ("Speed", 90), ("ETA", 75), ("Action", 90)):
        rows.Columns.Add(name, width)
    footer = f["FlowLayoutPanel"]()
    footer.Dock = f["DockStyle"].Bottom
    footer.Height = 38
    pause = _button(f, "Pause", lambda: operate("pause"), 76)
    resume = _button(f, "Resume", lambda: operate("resume"), 82)
    cancel = _button(f, "Cancel", lambda: operate("cancel"), 76)
    label = f["Label"]()
    label.Text = "Website downloads (not vault uploads)"
    label.Width = 240
    footer.Controls.Add(label)
    footer.Controls.Add(pause)
    footer.Controls.Add(resume)
    footer.Controls.Add(cancel)
    def clear_display():
        try:
            clear_finished()
            refresh()
        except Exception as exc:
            label.Text = "Clear finished failed: " + _text(exc)

    if clear_finished is not None:
        clear = _button(f, "Clear finished", clear_display, 105)
        footer.Controls.Add(clear)
    timer = f["Timer"]()
    timer.Interval = 500
    state = {"records": []}

    def operate(command):
        if rows.SelectedIndices.Count:
            record = state["records"][rows.SelectedIndices[0]]
            try:
                download_action(record.get("id"), command)
            except Exception as exc:
                label.Text = "Download action failed: " + _text(exc)
            refresh()

    def refresh():
        selected_id = None
        if rows.SelectedIndices.Count:
            selected_id = rows.SelectedItems[0].Tag
        rows.Items.Clear()
        try:
            state["records"] = list(get_rows() or [])
        except Exception as exc:
            state["records"] = []
            label.Text = "Download status failed: " + _text(exc)
        for record in state["records"]:
            received = record.get("received")
            total = record.get("total")
            total_number = _number(total, 0)
            received_number = max(0, _number(received, 0))
            if total_number > 0:
                progress = f"{min(100, int(received_number * 100 / total_number))}% ({_size_text(received)} / {_size_text(total)})"
            else:
                progress = f"{_size_text(received)} / unknown"
            item = f["ListViewItem"](_text(record.get("name", "")))
            item.Tag = record.get("id")
            item.SubItems.Add(_text(record.get("state", "")))
            item.SubItems.Add(progress)
            speed = _size_text(record.get("speed"))
            item.SubItems.Add(speed + "/s" if speed != "—" else "—")
            item.SubItems.Add(_text(record.get("eta") or "—"))
            state_name = _text(record.get("state")).lower()
            actions = []
            if state_name not in {"done", "completed", "cancelled", "failed", "error"}:
                if record.get("can_pause"):
                    actions.append("Pause")
                if record.get("can_resume"):
                    actions.append("Resume")
                if record.get("can_cancel"):
                    actions.append("Cancel")
            item.SubItems.Add(", ".join(actions) if actions else "—")
            rows.Items.Add(item)
        if selected_id is not None:
            for index, record in enumerate(state["records"]):
                if record.get("id") == selected_id:
                    rows.Items[index].Selected = True
                    rows.Items[index].Focused = True
                    break
        update_actions()

    def update_actions():
        has_selection = bool(rows.SelectedIndices.Count)
        record = state["records"][rows.SelectedIndices[0]] if has_selection else {}
        pause.Enabled = has_selection and bool(record.get("can_pause"))
        resume.Enabled = has_selection and bool(record.get("can_resume"))
        cancel.Enabled = has_selection and bool(record.get("can_cancel"))

    timer.Tick += lambda *_: refresh()
    form.FormClosed += lambda *_: timer.Stop()
    def selection_changed(*_):
        update_actions()
    rows.SelectedIndexChanged += selection_changed
    form.Controls.Add(rows)
    form.Controls.Add(footer)
    refresh()
    timer.Start()
    form.Show(owner)
    return form
