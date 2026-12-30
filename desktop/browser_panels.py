"""Small WinForms panels used by the website browser.

The controls in this module deliberately know nothing about the browser store
implementation.  The browser supplies the store and the few callbacks needed
to open a tab or operate a download.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any, Callable

try:
    from desktop.browser_motion import (
        style_button, style_surface, style_list, reveal,
        _animations_enabled as _motion_enabled,
    )
except ImportError:
    def style_button(button, variant="secondary"):
        return button
    def style_surface(panel, variant="card"):
        return panel
    def style_list(list_control):
        return list_control
    def reveal(control):
        return control
    def _motion_enabled():
        return False


_START_STATES = {}


def _forms():
    import clr
    clr.AddReference("System.Windows.Forms")
    clr.AddReference("System.Drawing")
    from System.Drawing import Size, Color, Font, Rectangle, Region, ContentAlignment, Pen
    from System.Windows.Forms import (
        Button, CheckBox, ComboBox, DockStyle, FlowLayoutPanel, Form, Label,
        ListBox, ListView, ListViewGroup, ListViewItem, MessageBox, Panel, TextBox,
        ColumnStyle, SizeType, TableLayoutPanel, Timer, View, FlatStyle, BorderStyle, Padding,
    )
    from System.Drawing.Drawing2D import GraphicsPath
    return locals()


def _round(control, f, radius=8):
    def reshape(*_):
        width, height = max(2, int(control.Width)), max(2, int(control.Height))
        diameter = min(radius * 2, width, height)
        path = f["GraphicsPath"]()
        path.AddArc(f["Rectangle"](0, 0, diameter, diameter), 180, 90)
        path.AddArc(f["Rectangle"](width - diameter, 0, diameter, diameter), 270, 90)
        path.AddArc(f["Rectangle"](width - diameter, height - diameter, diameter, diameter), 0, 90)
        path.AddArc(f["Rectangle"](0, height - diameter, diameter, diameter), 90, 90)
        path.CloseFigure()
        previous = control.Region
        control.Region = f["Region"](path)
        path.Dispose()
        if previous is not None:
            previous.Dispose()
    control.Resize += reshape
    reshape()
    return control


def _style_form(form, f):
    form.BackColor = f["Color"].FromArgb(9, 14, 28)
    form.ForeColor = f["Color"].FromArgb(239, 244, 255)
    form.Font = f["Font"]("Segoe UI", 9.0)
    style_surface(form, "chrome")


def _style_button(button, f, primary=False):
    button.Height = max(int(button.Height or 23), 28)
    button.FlatStyle = f["FlatStyle"].Flat
    button.UseVisualStyleBackColor = False
    button.FlatAppearance.BorderSize = 1
    button.FlatAppearance.BorderColor = f["Color"].FromArgb(78, 105, 145)
    button.BackColor = f["Color"].FromArgb(48, 111, 191) if primary else f["Color"].FromArgb(29, 42, 70)
    button.ForeColor = f["Color"].FromArgb(250, 252, 255)
    button.FlatAppearance.MouseOverBackColor = f["Color"].FromArgb(67, 91, 136)
    button.FlatAppearance.MouseDownBackColor = f["Color"].FromArgb(50, 76, 180)
    return _round(button, f)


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
    return _style_button(button, forms)


def build_start_page(
    store, open_address, restore_session, focus_address=None, *,
    actions=None, get_downloads=None
):
    """Build the local bento-style dashboard without opening any website."""
    f = _forms()
    actions = actions or {}
    panel = f["Panel"]()
    panel.Padding = f["Padding"](16)
    style_surface(panel, "start")
    state = {"bookmarks": [], "recent": [], "cards": [], "timer": None, "animated": False}
    _START_STATES[id(panel)] = state

    def card(title, height=None):
        box = f["Panel"]()
        box.Dock = f["DockStyle"].Fill if height is None else f["DockStyle"].Top
        if height is not None:
            box.Height = height
        box.Padding = f["Padding"](10)
        style_surface(box, "card")
        label = f["Label"]()
        label.Text = title
        label.Dock = f["DockStyle"].Top
        label.Height = 24
        label.Font = f["Font"]("Segoe UI Semibold", 9.0)
        label.ForeColor = f["Color"].FromArgb(211, 224, 250)
        box.Controls.Add(label)
        state["cards"].append(box)
        return box

    hero = card("NEW TAB", 64)
    hero.Dock = f["DockStyle"].Top
    title = f["Label"]()
    title.Text = "Pick up where you left off"
    title.Font = f["Font"]("Segoe UI Semibold", 15.0)
    title.ForeColor = f["Color"].FromArgb(245, 248, 255)
    title.Dock = f["DockStyle"].Fill
    title.Padding = f["Padding"](2, 8, 150, 0)
    hero.Controls.Add(title)
    if focus_address is not None:
        browse = _button(f, "Enter a website", focus_address, 138)
        style_button(browse, "primary")
        browse.Dock = f["DockStyle"].Right
        hero.Controls.Add(browse)
    hero.Controls[0].BringToFront()

    def draw_hero_accent(_, event):
        width, height = int(hero.Width), int(hero.Height)
        if width <= 0 or height <= 0:
            return
        x = max(0, width - 210)
        y = -max(18, height // 2)
        for color, offset, sweep in (
            ((116, 71, 199), 0, 185),
            ((83, 218, 184), 18, 145),
        ):
            pen = f["Pen"](f["Color"].FromArgb(92, *color), 2.0)
            try:
                event.Graphics.DrawArc(pen, f["Rectangle"](x + offset, y, 190, 150), 205, sweep)
            finally:
                pen.Dispose()
    hero.Paint += draw_hero_accent

    quick = f["FlowLayoutPanel"]()
    quick.Dock = f["DockStyle"].Top
    quick.Height = 46
    quick.WrapContents = False
    quick.Padding = f["Padding"](0, 6, 0, 4)
    for key, label in (
        ("downloads", "Downloads"), ("bookmarks", "Bookmarks"),
        ("history", "History"), ("extensions", "Extensions")
    ):
        callback = actions.get(key)
        if callback is None:
            continue
        button = _button(f, label, callback, 116)
        style_button(button, "tab")
        quick.Controls.Add(button)
    state["cards"].append(quick)

    body = f["TableLayoutPanel"]()
    body.Dock = f["DockStyle"].Fill
    body.ColumnCount = 2
    body.RowCount = 1
    body.ColumnStyles.Add(f["ColumnStyle"](f["SizeType"].Percent, 56.0))
    body.ColumnStyles.Add(f["ColumnStyle"](f["SizeType"].Percent, 44.0))
    body.Padding = f["Padding"](0, 0, 0, 8)

    def section(parent, heading, empty_text):
        box = card(heading)
        listing = f["ListBox"]()
        listing.AccessibleName = heading
        listing.Dock = f["DockStyle"].Fill
        listing.IntegralHeight = False
        listing.ItemHeight = 25
        style_list(listing)
        box.Controls.Add(listing)
        box.Controls[0].BringToFront()
        return box, listing, empty_text

    left = f["Panel"]()
    left.Dock = f["DockStyle"].Fill
    left.Padding = f["Padding"](0, 0, 8, 0)
    saved_box, bookmarks, saved_empty = section(left, "Saved sites", "Use the star button to save a page")
    recent_box, recent, recent_empty = section(left, "Recent pages", "Pages you open appear here")
    saved_box.Dock = f["DockStyle"].Top
    saved_box.Height = 72
    recent_box.Dock = f["DockStyle"].Fill
    left.Controls.Add(recent_box)
    left.Controls.Add(saved_box)

    right = f["Panel"]()
    right.Dock = f["DockStyle"].Fill
    right.Padding = f["Padding"](8, 0, 0, 0)
    session = card("SESSION RESUME", 72)
    session.Dock = f["DockStyle"].Top
    session_text = f["Label"]()
    session_text.Text = "No previous tabs saved."
    session_text.Dock = f["DockStyle"].Fill
    session_text.ForeColor = f["Color"].FromArgb(168, 184, 211)
    session.Controls.Add(session_text)
    activity = card("DOWNLOAD ACTIVITY")
    activity.Dock = f["DockStyle"].Fill
    activity_list = f["ListBox"]()
    activity_list.AccessibleName = "Download activity"
    activity_list.Dock = f["DockStyle"].Fill
    activity_list.IntegralHeight = False
    activity_list.ItemHeight = 24
    style_list(activity_list)
    activity.Controls.Add(activity_list)
    activity.Controls[0].BringToFront()
    state["activity_list"] = activity_list
    session.Controls[0].BringToFront()
    right.Controls.Add(activity)
    right.Controls.Add(session)
    body.Controls.Add(left, 0, 0)
    body.Controls.Add(right, 1, 0)

    footer = f["FlowLayoutPanel"]()
    footer.Dock = f["DockStyle"].Bottom
    footer.Height = 38
    footer.WrapContents = False
    restore = _button(f, "Restore previous tabs", restore_session, 150)
    style_button(restore, "primary")
    auto_restore = f["CheckBox"]()
    auto_restore.Text = "Restore tabs automatically"
    auto_restore.AutoSize = True
    auto_restore.Checked = bool(store.setting("restore_tabs", False))
    auto_restore.CheckedChanged += lambda *_: store.set_setting(
        "restore_tabs", bool(auto_restore.Checked)
    )
    auto_restore.ForeColor = f["Color"].FromArgb(239, 244, 255)
    footer.Controls.Add(restore)
    footer.Controls.Add(auto_restore)

    def fill_list(listing, records, empty_text):
        listing.Items.Clear()
        for record in records:
            listing.Items.Add(_text(record.get("title") or record.get("url") or "Untitled page"))
        if not records:
            listing.Items.Add(empty_text)

    def fill():
        state["bookmarks"] = list(store.bookmarks() or [])
        state["recent"] = list(store.history() or [])[:12]
        fill_list(bookmarks, state["bookmarks"], saved_empty)
        fill_list(recent, state["recent"], recent_empty)
        session_tabs = list(store.setting("session_tabs", []) or [])
        session_text.Text = (
            "{} tab{} ready to restore".format(
                len(session_tabs), "" if len(session_tabs) == 1 else "s"
            )
            if session_tabs else "No previous tabs saved."
        )
        try:
            current = list(get_downloads() or []) if get_downloads else []
        except Exception:
            current = []
        activity_list.Items.Clear()
        if not current:
            activity_list.Items.Add("No active downloads")
        else:
            for record in current:
                if isinstance(record, dict):
                    title = _text(record.get("title") or record.get("name") or record.get("url"))
                    status = _text(record.get("status") or record.get("state") or "Active")
                    progress = _text(record.get("progress"))
                    suffix = (" · " + progress) if progress else ""
                    activity_list.Items.Add((title or "Download") + " · " + status + suffix)
                else:
                    activity_list.Items.Add(_text(record))

    def open_item(listing, records, *_):
        index = listing.SelectedIndex
        if 0 <= index < len(records):
            url = records[index].get("url")
            if url:
                open_address(_text(url))

    bookmarks.Click += lambda *_: open_item(bookmarks, state["bookmarks"])
    recent.Click += lambda *_: open_item(recent, state["recent"])
    bookmarks.KeyDown += lambda _, event: open_item(bookmarks, state["bookmarks"]) if str(event.KeyCode) == "Enter" else None
    recent.KeyDown += lambda _, event: open_item(recent, state["recent"]) if str(event.KeyCode) == "Enter" else None
    state["fill"] = fill
    def resize_start(*_):
        compact = panel.ClientSize.Height < 600
        panel.Padding = f["Padding"](12 if compact else 16)
        hero.Height = 64 if compact else 112
        title.Font = f["Font"]("Segoe UI Semibold", 15.0 if compact else 17.0)
        quick.Height = 46 if compact else 62
        quick.Padding = f["Padding"](0, 6 if compact else 10, 0, 4 if compact else 8)
        footer.Height = 38 if compact else 40
        body.Padding = f["Padding"](0, 0, 0, 6 if compact else 8)
        saved_box.Height = max(64, min(96, int(max(1, body.ClientSize.Height) * 0.42)))
        session.Height = max(64, min(96, saved_box.Height))
        for surface in (hero, saved_box, recent_box, session, activity):
            surface.Padding = f["Padding"](7 if compact else 10)
    panel.Resize += resize_start
    panel.Controls.Add(body)
    panel.Controls.Add(quick)
    panel.Controls.Add(hero)
    panel.Controls.Add(footer)
    def dispose_start(*_):
        timer = state.get("timer")
        if timer is not None:
            try:
                timer.Stop()
                timer.Dispose()
            except Exception:
                pass
        _START_STATES.pop(id(panel), None)
    panel.Disposed += dispose_start
    fill()
    resize_start()
    refresh_start(panel)
    animate_start(panel)
    return panel


def refresh_start(panel):
    """Refresh store-backed dashboard rows and activity without rebuilding controls."""
    state = _START_STATES.get(id(panel))
    if state and state.get("fill"):
        state["fill"]()
    return panel


def animate_start(panel):
    """Reveal dashboard surfaces in a short staggered, finite entrance."""
    state = _START_STATES.get(id(panel))
    if not state or state.get("animated"):
        return panel
    state["animated"] = True
    cards = list(state.get("cards", []))
    if not _motion_enabled():
        for control in cards:
            reveal(control)
        return panel
    try:
        previous = state.get("timer")
        if previous is not None:
            previous.Stop()
            previous.Dispose()
        from System.Windows.Forms import Timer
        timer = Timer()
        timer.Interval = 72
        index = {"value": 0}
        def tick(*_):
            if index["value"] >= len(cards):
                timer.Stop()
                timer.Dispose()
                return
            reveal(cards[index["value"]])
            index["value"] += 1
        timer.Tick += tick
        state["timer"] = timer
        timer.Start()
    except Exception:
        for control in cards:
            reveal(control)
    return panel


def show_find(owner, core):
    """Show a modeless WebView2 find bar using the native Find API."""
    f = _forms()
    form = f["Form"]()
    _style_form(form, f)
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
    _style_form(form, f)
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
    _style_form(form, f)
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
