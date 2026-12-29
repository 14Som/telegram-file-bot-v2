"""Manual website window, isolated from Explorer's local app and vault.

No site automation, media extraction, injected JS, or Telegram session.
The browser uses its own WebView2 profile. Website addresses stay in the browser.
"""
from __future__ import annotations

import os
from pathlib import Path
import re
import subprocess
import sys
import time
import uuid
from urllib.parse import urlsplit

MANAGED_DOWNLOAD_LIMIT = 20 * 1024 * 1024 * 1024
class BrowserTabManager:
    """UI-independent tab lifecycle seam used by the native window and tests."""
    def __init__(self):
        self.tabs = []
        self.active = None
        self.closed = []

    def new(self, url='about:blank', title='New tab'):
        tab = {'id': uuid.uuid4().hex, 'url': url, 'title': title, 'loading': False}
        self.tabs.append(tab)
        self.active = tab['id']
        return tab

    def current(self):
        return next((tab for tab in self.tabs if tab['id'] == self.active), None)

    def close(self, tab_id=None):
        tab_id = tab_id or self.active
        tab = next((item for item in self.tabs if item['id'] == tab_id), None)
        if tab is None:
            return None
        was_active = tab['id'] == self.active
        self.tabs.remove(tab)
        self.closed.append(tab)
        if was_active:
            self.active = self.tabs[-1]['id'] if self.tabs else None
        return tab

    def reopen(self):
        if not self.closed:
            return None
        return self.closed.pop()

    def select(self, tab_id):
        if any(item['id'] == tab_id for item in self.tabs):
            self.active = tab_id
            return self.current()
        return None


def public_web_url(value: str) -> bool:
    """Accept ordinary public HTTP(S) hostnames, not local files or IP literals."""
    try:
        if not value or len(value) > 8192 or any(ord(c) < 33 for c in value) or '\\' in value:
            return False
        p = urlsplit(value)
        host = (p.hostname or '').rstrip('.').lower()
        if p.scheme not in ('http', 'https') or p.username is not None or p.password is not None:
            return False
        if p.port not in (None, 80 if p.scheme == 'http' else 443):
            return False
        if host.endswith(('.localhost', '.local', '.internal', '.home.arpa', '.lan')):
            return False
        labels = host.encode('idna').decode('ascii').split('.')
        return (len(labels) >= 2 and bool(re.fullmatch(r'[a-z][a-z0-9-]*', labels[-1]))
                and all(re.fullmatch(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?', label) for label in labels))
    except (ValueError, UnicodeError):
        return False


def address_url(text: str) -> str:
    value = text.strip()
    if '://' not in value:
        value = 'https://' + value
    if not public_web_url(value):
        raise ValueError('Enter a public HTTP or HTTPS website address.')
    return value
def search_url(query: str, provider='duckduckgo') -> str:
    """Build a search only after the user explicitly chooses Search."""
    from urllib.parse import quote_plus
    providers = {'duckduckgo': 'https://duckduckgo.com/?q=', 'bing': 'https://www.bing.com/search?q='}
    base = providers.get(str(provider).lower())
    if not base or not str(query).strip():
        raise ValueError('Choose a supported search provider and enter text.')
    return base + quote_plus(str(query).strip())


def paste_and_go(text: str) -> str:
    return address_url(text)

def launch(*, inbox=None, owner=None, vault=None):
    """Start the app's separate manual browser process without passing website URLs."""
    if os.name != 'nt':
        raise OSError('The embedded website browser requires Windows.')
    env = os.environ.copy()
    if getattr(sys, 'frozen', False):
        # Independent process; it must not depend on the parent's temporary bundle.
        env['PYINSTALLER_RESET_ENVIRONMENT'] = '1'
        args = [sys.executable, '--manual-browser']
        cwd = str(Path(sys.executable).resolve().parent)
    else:
        args = [sys.executable, '-m', 'desktop.manual_browser']
        cwd = str(Path(__file__).resolve().parent.parent)
    if inbox is not None and owner is not None and vault is not None:
        args += ['--managed-inbox', str(inbox), '--managed-owner', str(owner), '--managed-vault', str(vault)]
    return subprocess.Popen(args, cwd=cwd, env=env, creationflags=subprocess.CREATE_NO_WINDOW)


def load_webview():
    # Reuse the same installed WebView2 SDK binaries packaged for Explorer.
    import clr
    from webview.util import interop_dll_path
    import platform

    # Recent pywebview SDKs put the loader in the managed assembly's runtimes
    # directory, not a top-level x64/x86 directory. Find the architecture path
    # relative to the actual Core DLL (which the utility accepts as a file).
    core_dll = Path(interop_dll_path('Microsoft.Web.WebView2.Core.dll'))
    arch = 'arm64' if platform.machine().lower() in ('arm64', 'aarch64') else ('x64' if sys.maxsize > 2**32 else 'x86')
    for directory in (core_dll.parent / 'runtimes' / ('win-' + arch) / 'native', core_dll.parent / arch, core_dll.parent):
        if (directory / 'WebView2Loader.dll').is_file():
            os.environ['PATH'] = str(directory) + os.pathsep + os.environ.get('PATH', '')
            break
    for name in ('System.Windows.Forms', 'System.Drawing'):
        clr.AddReference(name)
    for name in ('Microsoft.Web.WebView2.Core.dll', 'Microsoft.Web.WebView2.WinForms.dll'):
        clr.AddReference(str(interop_dll_path(name)))


def browser_window(managed_inbox=None, managed_scope=None):
    load_webview()
    from System import Action
    from System.Drawing import Size, Color, Font, Point, Rectangle, Region
    from System.Windows.Forms import (Application, DockStyle, Form, Keys, MessageBox,
                                      MessageBoxButtons, DialogResult, Panel, TextBox,
                                       Button, FlowLayoutPanel, ComboBox, AutoCompleteMode,
                                       AutoCompleteSource, AutoCompleteStringCollection,
                                       Clipboard, ContextMenuStrip, ToolStripMenuItem, ToolStripSeparator, ToolTip,
                                       FlatStyle, Label, BorderStyle, Padding)
    from System.Drawing.Drawing2D import GraphicsPath
    from Microsoft.Web.WebView2.Core import (CoreWebView2WebResourceContext,
                                             CoreWebView2WebResourceRequestSourceKinds,
                                             CoreWebView2DownloadState, CoreWebView2EnvironmentOptions, CoreWebView2Environment)
    from Microsoft.Web.WebView2.WinForms import WebView2, CoreWebView2CreationProperties
    from desktop import appconfig
    from desktop.browser_store import BrowserStore
    from desktop import browser_panels, browser_extensions
    from desktop.browser_motion import style_button, set_button_state, style_surface, reveal, set_motion_enabled

    form = Form()
    form.KeyPreview = True
    form.Text = 'Website Browser | Telegram File Explorer'
    form.Size = Size(1250, 850)
    form.MinimumSize = Size(720, 480)
    form.BackColor = Color.FromArgb(9, 14, 28)
    form.ForeColor = Color.FromArgb(239, 244, 255)
    form.Font = Font("Segoe UI", 9.0)

    def round_control(control, radius=8):
        def reshape(*_):
            width, height = max(2, int(control.Width)), max(2, int(control.Height))
            diameter = min(radius * 2, width, height)
            path = GraphicsPath()
            path.AddArc(Rectangle(0, 0, diameter, diameter), 180, 90)
            path.AddArc(Rectangle(width - diameter, 0, diameter, diameter), 270, 90)
            path.AddArc(Rectangle(width - diameter, height - diameter, diameter, diameter), 0, 90)
            path.AddArc(Rectangle(0, height - diameter, diameter, diameter), 90, 90)
            path.CloseFigure()
            previous = control.Region
            control.Region = Region(path)
            path.Dispose()
            if previous is not None:
                previous.Dispose()
        control.Resize += reshape
        reshape()
        return control

    toolbar = Panel()
    toolbar.Dock = DockStyle.Top
    toolbar.Height = 140
    toolbar.TabIndex = 0
    toolbar.BackColor = Color.FromArgb(15, 24, 45)
    tools = FlowLayoutPanel()
    tools.Dock = DockStyle.Top
    tools.Height = 52
    tools.TabIndex = 2
    tools.AutoScroll = False
    tools.WrapContents = False
    tools.Padding = Padding(6, 4, 6, 4)
    navigation_bar = Panel()
    navigation_bar.Dock = DockStyle.Top
    navigation_bar.Height = 36
    navigation_bar.TabIndex = 1
    navigation_bar.BackColor = Color.FromArgb(20, 31, 56)
    navigation_buttons = FlowLayoutPanel()
    navigation_buttons.Dock = DockStyle.Left
    navigation_buttons.Width = 252
    navigation_buttons.Height = 36
    navigation_buttons.TabIndex = 0
    navigation_buttons.WrapContents = False
    navigation_buttons.Padding = Padding(6, 3, 0, 0)
    tab_strip = FlowLayoutPanel()
    tab_strip.Dock = DockStyle.Top
    tab_strip.Height = 48
    tab_strip.TabIndex = 0
    tab_strip.WrapContents = False
    tab_strip.AutoScroll = True
    tab_strip.BackColor = Color.FromArgb(15, 24, 45)
    tab_tip = ToolTip()
    tab_manager = BrowserTabManager()
    first_tab = None
    tab_views = {}
    tab_buttons = {}
    tool_buttons = []
    address = TextBox()
    address.AccessibleName = 'Website address'
    address.TabIndex = 1
    address.Dock = DockStyle.Fill
    address.BackColor = Color.FromArgb(29, 42, 70)
    address.ForeColor = Color.FromArgb(239, 244, 255)
    address.BorderStyle = BorderStyle.FixedSingle
    round_control(address, 10)
    address.AutoCompleteMode = AutoCompleteMode.SuggestAppend
    address.AutoCompleteSource = AutoCompleteSource.CustomSource
    address_suggestions = AutoCompleteStringCollection()
    address.AutoCompleteCustomSource = address_suggestions
    go = Button()
    go.Text = 'Go'
    go.TabIndex = 3
    go.Dock = DockStyle.Right
    go.Width = 70
    go.FlatStyle = FlatStyle.Flat
    go.FlatAppearance.BorderSize = 0
    go.BackColor = Color.FromArgb(73, 103, 255)
    go.ForeColor = Color.FromArgb(245, 248, 255)
    round_control(go, 8)
    style_button(go, "primary")
    search_provider = ComboBox()
    search_provider.Width = 105
    search_provider.AccessibleName = 'Web search provider'
    search_provider.TabIndex = 2
    search_provider.Items.Add('Search off')
    search_provider.Items.Add('DuckDuckGo')
    search_provider.Items.Add('Bing')
    search_provider.BackColor = Color.FromArgb(29, 42, 70)
    search_provider.ForeColor = Color.FromArgb(239, 244, 255)

    view_panel = Panel()
    view_panel.TabIndex = 1
    view_panel.Dock = DockStyle.Fill
    browser = WebView2()
    browser.Dock = DockStyle.Fill
    view_panel.Controls.Add(browser)
    start_panel = [None]
    previous_session = []
    tab_downloads = {}
    view_controls = [browser]
    active_view = [browser]
    first_tab = tab_manager.new()
    tab_views[first_tab["id"]] = browser
    first_tab_id = first_tab["id"]
    props = CoreWebView2CreationProperties()
    options = CoreWebView2EnvironmentOptions()
    options.AreBrowserExtensionsEnabled = True
    props.EnvironmentOptions = options
    profile = appconfig.HOME / 'website-browser-profile'
    profile.mkdir(parents=True, exist_ok=True)
    props.UserDataFolder = str(profile)
    store = BrowserStore(profile)
    set_motion_enabled(bool(store.setting('browser_animations', True)))
    previous_session.extend(
        record['url'] for record in store.setting('session_tabs', [])
        if isinstance(record, dict) and public_web_url(str(record.get('url', '')))
    )
    managed_inbox_obj = None
    if managed_inbox is not None:
        from desktop.autoimport import ManagedInbox
        managed_inbox_obj = ManagedInbox(managed_inbox, managed_scope)
    download_operations = {}
    manually_paused = set()
    search_provider.SelectedIndex = {'duckduckgo': 1, 'bing': 2}.get(store.setting('search_provider', ''), 0)
    environment = CoreWebView2Environment.CreateAsync(None, str(profile), options).Result
    browser.CreationProperties = props
    go.Enabled = False

    def refresh_suggestions(*_):
        address_suggestions.Clear()
        for item in store.suggestions(address.Text):
            address_suggestions.Add(str(item.get('url', '')))

    address.TextChanged += refresh_suggestions
    search_provider.SelectedIndexChanged += lambda *_: store.set_setting('search_provider',
        {1: 'duckduckgo', 2: 'bing'}.get(search_provider.SelectedIndex, ''))

    def navigate():
        try:
            active_view[0].CoreWebView2.Navigate(address_url(address.Text))
        except (ValueError, AttributeError):
            MessageBox.Show(form, 'Enter a valid public website address.', 'Website Browser')

    def add_button(label, action):
        button = Button()
        button.Text = label
        button.Width = 74
        button.Height = 28
        button.Margin = Padding(3, 3, 3, 3)
        button.FlatStyle = FlatStyle.Flat
        button.FlatAppearance.BorderSize = 0
        button.FlatAppearance.MouseOverBackColor = Color.FromArgb(48, 65, 112)
        button.BackColor = Color.FromArgb(25, 39, 68)
        button.ForeColor = Color.FromArgb(239, 244, 255)
        round_control(button, 7)
        style_button(button, "secondary")
        button.Enabled = False
        tool_buttons.append(button)
        button.Click += lambda *_: action()
        tools.Controls.Add(button)
        return button

    back = add_button('Back', lambda: active_view[0].CoreWebView2.GoBack() if active_view[0].CoreWebView2.CanGoBack else None)
    forward = add_button('Forward', lambda: active_view[0].CoreWebView2.GoForward() if active_view[0].CoreWebView2.CanGoForward else None)
    reload = add_button('Reload', lambda: reload_or_stop())
    def current_url():
        value = str(active_view[0].Source or '')
        return value if public_web_url(value) else ''

    def bookmark_current():
        url = current_url()
        if url:
            current = tab_manager.current() or {}
            store.save_bookmark(url, current.get('title') or url)
            show_bookmarks()

    def show_bookmarks():
        current = tab_manager.current() or {}
        return browser_panels.show_bookmarks(form, store, lambda url: new_tab(url),
                                             address_url, current_url(), current.get('title', ''))

    def show_history():
        return browser_panels.show_history(form, store, lambda url: new_tab(url))

    def download_rows():
        if managed_inbox_obj is None:
            downloads.Text = 'Downloads'
            return []
        rows = managed_inbox_obj.activity()
        for row in rows:
            operation = download_operations.get(row.get('id'))
            if operation is not None:
                row['received'] = operation.BytesReceived
                row['total'] = operation.TotalBytesToReceive
                state = 'paused' if row.get('id') in manually_paused else str(operation.State).split('.')[-1].lower()
                row['state'] = state
                active = state in {'inprogress', 'downloading', 'paused'}
                row['can_cancel'] = active and hasattr(operation, 'Cancel')
                row['can_pause'] = state == 'inprogress' and hasattr(operation, 'Pause')
                row['can_resume'] = state in {'paused', 'interrupted'} and bool(operation.CanResume)
        active_count = sum(1 for row in rows if str(row.get('state', '')).lower() in {'downloading', 'inprogress', 'paused'})
        downloads.Text = f'Downloads ({active_count})' if active_count else 'Downloads'
        return rows

    def download_action(download_id, command):
        operation = download_operations.get(download_id)
        if operation is None:
            return
        state = str(operation.State).split('.')[-1].lower()
        if command == 'pause' and state == 'inprogress':
            manually_paused.add(download_id)
            operation.Pause()
        elif command == 'resume' and operation.CanResume:
            manually_paused.discard(download_id)
            operation.Resume()
        elif command == 'cancel' and state in {'inprogress', 'interrupted'}:
            manually_paused.discard(download_id)
            operation.Cancel()
        refresh_download_count()

    def search_current():
        try:
            provider = store.setting('search_provider', '')
            if not provider:
                raise ValueError('Select a search provider before using Search.')
            active_view[0].CoreWebView2.Navigate(search_url(address.Text, provider))
        except ValueError as exc:
            MessageBox.Show(form, str(exc), 'Search')

    def show_downloads():
        return browser_panels.show_downloads(form, download_rows, download_action)

    def show_extensions():
        return browser_extensions.show_extensions(form, active_view[0].CoreWebView2.Profile, profile)
    star = add_button('★', bookmark_current)
    bookmarks = add_button('Bookmarks', show_bookmarks)
    bookmarks.Width = 99
    history = add_button('History', show_history)
    def start_find():
        core = active_view[0].CoreWebView2
        if core is not None:
            browser_panels.show_find(form, core)

    downloads = add_button('Downloads', show_downloads)
    popup_indicator = add_button('Popups (0)', lambda: None)

    def refresh_download_count():
        count = sum(
            str(operation.State) == 'InProgress' or key in manually_paused
            for key, operation in download_operations.items()
        )
        downloads.Text = f'Downloads ({count})' if count else 'Downloads'
        set_button_state(downloads, activity=bool(count))

    downloads.Width = 105
    popup_indicator.Width = 90
    star.AccessibleName = 'Save or edit a bookmark'
    tab_tip.SetToolTip(star, 'Save or edit a bookmark (Ctrl+D)')
    tab_tip.SetToolTip(downloads, 'Website downloads (Ctrl+J)')
    def key_down(_, e):
        if e.KeyCode == Keys.Enter and go.Enabled:
            e.SuppressKeyPress = True
            navigate()

    def browser_shortcuts(_, event):
        if event.Control and event.KeyCode == Keys.L:
            address.Focus(); address.SelectAll(); event.SuppressKeyPress = True
        elif event.Control and event.Shift and event.KeyCode == Keys.T:
            reopen_tab(); event.SuppressKeyPress = True
        elif event.Control and event.KeyCode == Keys.T:
            new_tab(); event.SuppressKeyPress = True
        elif event.Control and event.KeyCode == Keys.W:
            close_tab(); event.SuppressKeyPress = True
        elif event.Control and event.KeyCode == Keys.J:
            show_downloads(); event.SuppressKeyPress = True
        elif event.Control and event.KeyCode == Keys.F:
            start_find(); event.SuppressKeyPress = True
        elif event.Control and event.KeyCode == Keys.R:
            reload_or_stop(); event.SuppressKeyPress = True
        elif event.KeyCode == Keys.F5:
            reload_or_stop(); event.SuppressKeyPress = True
        elif event.Control and event.KeyCode == Keys.D:
            bookmark_current(); event.SuppressKeyPress = True
        elif event.Control and event.KeyCode == Keys.H:
            show_history(); event.SuppressKeyPress = True

    form.KeyDown += browser_shortcuts
    address.KeyDown += key_down
    address_menu = ContextMenuStrip()
    paste_go = ToolStripMenuItem('Paste and Go')

    def paste_address(*_):
        if Clipboard.ContainsText():
            address.Text = Clipboard.GetText()
            navigate()

    paste_go.Click += paste_address
    address_menu.Items.Add(paste_go)
    copy_address = ToolStripMenuItem('Copy current address')
    def copy_current(*_):
        url = current_url()
        if url:
            Clipboard.SetText(url)
    copy_address.Click += copy_current
    address_menu.Items.Add(copy_address)
    address.ContextMenuStrip = address_menu
    go.Click += lambda *_: navigate()
    plus = Button()
    plus.Text = '+ New tab'
    plus.AccessibleName = 'New tab'
    plus.Width = 80
    plus.Height = 28
    plus.FlatStyle = FlatStyle.Flat
    plus.FlatAppearance.BorderSize = 0
    plus.BackColor = Color.FromArgb(73, 103, 255)
    plus.ForeColor = Color.FromArgb(245, 248, 255)
    round_control(plus, 8)
    plus.Click += lambda *_: new_tab()
    tab_strip.Controls.Add(plus)

    def render_tabs():
        current_ids = {tab['id'] for tab in tab_manager.tabs}
        for tab_id in list(tab_buttons):
            if tab_id not in current_ids:
                tab_buttons.pop(tab_id).Dispose()
        for tab in tab_manager.tabs:
            tab_id = tab['id']
            button = tab_buttons.get(tab_id)
            if button is None:
                button = Button()
                button.Width = 142
                button.Height = 30
                button.FlatStyle = FlatStyle.Flat
                button.FlatAppearance.BorderSize = 0
                button.FlatAppearance.MouseOverBackColor = Color.FromArgb(48, 65, 112)
                button.BackColor = Color.FromArgb(20, 31, 56)
                button.ForeColor = Color.FromArgb(239, 244, 255)
                round_control(button, 8)
                style_button(button, "tab")
                button.Click += lambda _, __, key=tab_id: select_tab(key)
                tab_buttons[tab_id] = button
                tab_strip.Controls.Add(button)
            prefix = '* ' if tab['loading'] else '• ' if tab_id == tab_manager.active else ''
            button.Text = prefix + (tab['title'] or 'New tab')[:25]
            button.ForeColor = Color.FromArgb(245, 248, 255) if tab_id == tab_manager.active else Color.FromArgb(239, 244, 255)
            set_button_state(button, selected=tab_id == tab_manager.active, activity=bool(tab['loading']))
            tab_tip.SetToolTip(button, tab['title'] or 'New tab')

    def select_tab(tab_id):
        tab = tab_manager.select(tab_id)
        view = tab_views.get(tab_id)
        if tab is None or view is None:
            return
        for item in view_controls:
            item.Visible = item.Equals(view)
        active_view[0] = view
        core = view.CoreWebView2
        address.Text = tab['url'] if public_web_url(tab['url']) else ''
        go.Enabled = core is not None
        back.Enabled = core is not None and core.CanGoBack
        forward.Enabled = core is not None and core.CanGoForward
        reload.Enabled = core is not None and public_web_url(tab['url'])
        reload.Text = 'Stop' if tab['loading'] else 'Reload'
        update_start_page()
        render_tabs()

    def new_tab(url=None):
        initial_url = url if url and public_web_url(url) else 'about:blank'
        tab = tab_manager.new(initial_url)
        view = WebView2()
        view.Dock = DockStyle.Fill
        view.CreationProperties = props
        view_panel.Controls.Add(view)
        view_controls.append(view)
        tab_views[tab['id']] = view
        select_tab(tab['id'])

        def ready(sender, event):
            if not event.IsSuccess:
                if tab['id'] in tab_views:
                    tab['title'] = 'Browser unavailable'
                    render_tabs()
                return
            configure_view(sender.CoreWebView2, view, tab['id'])
            if initial_url != 'about:blank':
                sender.CoreWebView2.Navigate(initial_url)
            if tab_manager.active == tab['id']:
                go.Enabled = True

        view.CoreWebView2InitializationCompleted += ready
        view.EnsureCoreWebView2Async(environment)

    def open_address(url):
        try:
            if tab_manager.current() and tab_manager.current().get('url') == 'about:blank':
                active_view[0].CoreWebView2.Navigate(address_url(url))
            else:
                new_tab(address_url(url))
        except ValueError:
            return

    def show_start_page():
        if start_panel[0] is None:
            start_panel[0] = browser_panels.build_start_page(
                store, open_address, restore_session,
                lambda: (address.Focus(), address.SelectAll()),
            )
            start_panel[0].Dock = DockStyle.Fill
            view_panel.Controls.Add(start_panel[0])
        active_view[0].Visible = False
        start_panel[0].BringToFront()
        if bool(store.setting('browser_animations', True)):
            reveal(start_panel[0])
        else:
            start_panel[0].Visible = True

    def update_start_page():
        tab = tab_manager.current()
        if tab and tab.get('url') == 'about:blank':
            address.Text = ''
            show_start_page()
        else:
            active_view[0].Visible = True
            if start_panel[0] is not None:
                start_panel[0].Visible = False

    def restore_session():
        if not previous_session:
            return
        urls = list(previous_session)
        previous_session.clear()
        current = tab_manager.current()
        blank = current and current['url'] == 'about:blank'
        for url in urls:
            new_tab(url)
        if blank:
            close_tab(current['id'])

    def reload_or_stop():
        core = active_view[0].CoreWebView2
        if core is None:
            return
        if tab_manager.current() and tab_manager.current()['loading']:
            core.Stop()
        else:
            core.Reload()

    def release_view(tab_id):
        if tab_downloads.get(tab_id):
            return
        view = tab_views.pop(tab_id, None)
        if view is not None:
            view_controls.remove(view)
            view.Dispose()

    def close_tab(tab_id=None):
        tab_id = tab_id or tab_manager.active
        if len(tab_manager.tabs) == 1:
            form.Close()
            return
        closed = tab_manager.close(tab_id)
        if closed is None:
            return
        select_tab(tab_manager.active)
        release_view(tab_id)

    def reopen_tab():
        tab = tab_manager.reopen()
        if tab:
            new_tab(tab['url'])

    more_menu = ContextMenuStrip()
    animations_item = ToolStripMenuItem('Browser animations')
    animations_item.CheckOnClick = True
    animations_item.Checked = bool(store.setting('browser_animations', True))
    def toggle_animations(*_):
        enabled = bool(animations_item.Checked)
        store.set_setting('browser_animations', enabled)
        set_motion_enabled(enabled)
    animations_item.Click += toggle_animations
    more_menu.Items.Add(animations_item)
    more_menu.Items.Add(ToolStripSeparator())
    def more_item(label, action):
        item = ToolStripMenuItem(label)
        item.Click += lambda *_: action()
        more_menu.Items.Add(item)
        return item
    more_item('Search', search_current)
    more_menu.Items.Add(ToolStripSeparator())
    more_item('Find in page', start_find)
    more_item('Zoom out', lambda: setattr(active_view[0], 'ZoomFactor', max(.5, active_view[0].ZoomFactor - .1)))
    more_item('Reset zoom to 100%', lambda: setattr(active_view[0], 'ZoomFactor', 1.0))
    more_item('Zoom in', lambda: setattr(active_view[0], 'ZoomFactor', min(3.0, active_view[0].ZoomFactor + .1)))
    more_menu.Items.Add(ToolStripSeparator())
    more_item('Extensions', show_extensions)
    more_item('Close tab', lambda: close_tab())
    more_item('Reopen closed tab', reopen_tab)
    more_button = add_button('More', lambda: more_menu.Show(more_button, 0, more_button.Height))
    more_button.Width = 58
    more_button.AccessibleName = 'More browser actions'
    tools.Controls.Clear()
    for control in (star, bookmarks, history, downloads, popup_indicator, more_button):
        tools.Controls.Add(control)
    for control in (back, forward, reload):
        navigation_buttons.Controls.Add(control)
    search_provider.Dock = DockStyle.Right
    navigation_bar.Controls.Add(address)
    navigation_bar.Controls.Add(search_provider)
    navigation_bar.Controls.Add(go)
    navigation_bar.Controls.Add(navigation_buttons)
    style_surface(toolbar, "chrome")
    style_surface(navigation_bar, "chrome")
    style_surface(tab_strip, "chrome")
    toolbar.Controls.Add(tools)
    toolbar.Controls.Add(navigation_bar)
    toolbar.Controls.Add(tab_strip)
    render_tabs()
    def save_session_snapshot(*_):
        snapshot = [dict(tab) for tab in tab_manager.tabs if public_web_url(str(tab.get('url', '')))]
        if snapshot:
            store.set_setting('session_tabs', snapshot)
    form.FormClosed += save_session_snapshot

    def confirm_active_downloads(_, event):
        if not tab_downloads:
            return
        event.Cancel = MessageBox.Show(
            form, 'A website download is still active. Close the browser and interrupt it?',
            'Downloads', MessageBoxButtons.YesNo,
        ) != DialogResult.Yes
    form.FormClosing += confirm_active_downloads
    form.Controls.Add(view_panel)
    form.Controls.Add(toolbar)

    popup_pending = []

    def refresh_popup_indicator():
        popup_indicator.Text = f'Popups ({len(popup_pending)})'

    def open_popup_menu(*_):
        menu = ContextMenuStrip()
        for source, uri in list(popup_pending):
            once = ToolStripMenuItem('Allow once: ' + uri[:70])
            once.Click += lambda *_args, pair=(source, uri): (popup_pending.remove(pair) if pair in popup_pending else None, refresh_popup_indicator(), new_tab(pair[1]), render_tabs())
            menu.Items.Add(once)
            always = ToolStripMenuItem('Always allow ' + source)
            always.Click += lambda *_args, pair=(source, uri): (store.allow_popup(pair[0]), [popup_pending.remove(item) for item in list(popup_pending) if item[0] == pair[0]], refresh_popup_indicator())
            menu.Items.Add(always)
        current_host = (urlsplit(current_url()).hostname or '').lower()
        if current_host and store.popup_allowed(current_host):
            revoke_current = ToolStripMenuItem('Revoke permission for ' + current_host)
            revoke_current.Click += lambda *_: (store.revoke_popup(current_host), refresh_popup_indicator())
            menu.Items.Add(revoke_current)
        if not menu.Items.Count:
            menu.Items.Add('No blocked popups')
        menu.Show(popup_indicator, 0, popup_indicator.Height)

    popup_indicator.Click += open_popup_menu

    def configure_view(core, view, tab_id):
        """Install the complete security/navigation/download contract on one view."""
        core.Settings.IsWebMessageEnabled = False
        core.Settings.AreHostObjectsAllowed = False
        core.Settings.AreDevToolsEnabled = False
        core.Settings.AreDefaultContextMenusEnabled = True

        def guard_navigation(_, args):
            if str(args.Uri) != 'about:blank' and not public_web_url(str(args.Uri)):
                args.Cancel = True

        def navigation(sender, args):
            guard_navigation(sender, args)
            if args.Cancel:
                return
            tab = next((item for item in tab_manager.tabs if item['id'] == tab_id), None)
            if tab is not None:
                tab['loading'] = True
                render_tabs()
            if active_view[0] is view:
                view.Visible = True
                if start_panel[0] is not None:
                    start_panel[0].Visible = False
                reload.Enabled = True
                reload.Text = 'Stop'

        def resource(_, args):
            if not public_web_url(str(args.Request.Uri)):
                args.Response = core.Environment.CreateWebResourceResponse(
                    None, 403, 'Blocked', 'Content-Type: text/plain')

        def external_scheme(_, args):
            args.Cancel = True

        def open_new_window(_, args):
            uri = str(args.Uri)
            args.Handled = True
            if not public_web_url(uri):
                return
            host = (urlsplit(str(core.Source)).hostname or '').lower()
            if args.IsUserInitiated or store.popup_allowed(host):
                form.BeginInvoke(Action(lambda: new_tab(uri)))
                return
            source = (urlsplit(str(core.Source)).hostname or '').lower()
            popup_pending.append((source, uri))
            del popup_pending[:-50]
            refresh_popup_indicator()

        def changed(*_):
            tab = next((item for item in tab_manager.tabs if item['id'] == tab_id), None)
            if tab is not None:
                tab['url'] = str(core.Source)
                tab['title'] = str(core.DocumentTitle or tab['url'])
                render_tabs()
            if tab is not None:
                tab['loading'] = False
            if active_view[0] is view:
                address.Text = str(core.Source) if public_web_url(str(core.Source)) else ''
                back.Enabled = core.CanGoBack
                forward.Enabled = core.CanGoForward
                reload.Text = 'Reload'
                update_start_page()

        core.NavigationStarting += navigation
        core.FrameNavigationStarting += guard_navigation
        core.WebResourceRequested += resource
        core.AddWebResourceRequestedFilter('*', CoreWebView2WebResourceContext.All,
                                           CoreWebView2WebResourceRequestSourceKinds.All)
        core.NewWindowRequested += open_new_window
        core.LaunchingExternalUriScheme += external_scheme
        from Microsoft.Web.WebView2.Core import CoreWebView2PermissionState
        def deny_permission(_, args):
            args.State = CoreWebView2PermissionState.Deny
            args.SavesInProfile = False
        core.PermissionRequested += deny_permission
        core.SourceChanged += changed
        core.HistoryChanged += changed
        def navigation_completed(_, event):
            tab = next((item for item in tab_manager.tabs if item['id'] == tab_id), None)
            if tab is not None:
                tab['loading'] = False
                render_tabs()
            if active_view[0] is view:
                reload.Text = 'Reload'
            if event.IsSuccess and public_web_url(str(core.Source)):
                store.record_visit(str(core.Source), str(core.DocumentTitle or core.Source))
        core.NavigationCompleted += navigation_completed

        if managed_inbox_obj is not None:
            from desktop.autoimport import safe_name, VIDEO_EXTENSIONS
            core.Profile.DefaultDownloadFolderPath = str(managed_inbox_obj.directory)

            def download_starting(_, args):
                operation = args.DownloadOperation
                raw = Path(str(args.ResultFilePath))
                if raw.suffix.lower() not in VIDEO_EXTENSIONS:
                    args.Cancel = True
                    return
                total = int(operation.TotalBytesToReceive or 0)
                if total > MANAGED_DOWNLOAD_LIMIT:
                    args.Cancel = True
                    return
                def approve():
                    def complete():
                        deferral.Complete()
                    try:
                        allowed = MessageBox.Show(
                            form, 'Allow this website download into Auto Downloader?',
                            'Approve download', MessageBoxButtons.YesNo) == DialogResult.Yes
                        if not allowed:
                            args.Cancel = True
                            complete()
                            return
                        name = safe_name(raw.stem, raw.suffix)
                        target = managed_inbox_obj.directory / (uuid.uuid4().hex + '-' + name)
                        args.ResultFilePath = str(target)
                        args.Handled = True
                        args.Cancel = False
                        started = time.monotonic()
                        record = managed_inbox_obj.record_download(
                            target, state='downloading', received=0, total=total, name=name)
                        download_id = record['id']
                        download_operations[download_id] = operation
                        tab_downloads.setdefault(tab_id, set()).add(download_id)
                        refresh_download_count()

                        def progress(*_):
                            received = int(operation.BytesReceived or 0)
                            elapsed = max(.001, time.monotonic() - started)
                            speed = received / elapsed
                            eta = ((total - received) / speed) if speed and total > received else 0
                            if received > MANAGED_DOWNLOAD_LIMIT:
                                operation.Cancel()
                                managed_inbox_obj.record_download(
                                    target, state='failed', received=received, total=total,
                                    name=name, speed=speed, eta=eta)
                            else:
                                managed_inbox_obj.record_download(
                                    target, state='downloading', received=received, total=total,
                                    name=name, speed=speed, eta=eta)
                        def completed(*_):
                            if operation.State == CoreWebView2DownloadState.Completed:
                                try:
                                    managed_inbox_obj.register(target, name=name, size=operation.BytesReceived)
                                except Exception:
                                    managed_inbox_obj.record_download(target, state='needs_review', name=name)
                            elif operation.State == CoreWebView2DownloadState.Interrupted:
                                if download_id in manually_paused:
                                    managed_inbox_obj.record_download(target, state='paused', name=name)
                                    refresh_download_count()
                                    return
                                reason = str(operation.InterruptReason).upper()
                                state = 'cancelled' if 'CANCEL' in reason else 'failed'
                                managed_inbox_obj.record_download(target, state=state, name=name)
                                if operation.CanResume:
                                    refresh_download_count()
                                    return
                            else:
                                refresh_download_count()
                                return
                            download_operations.pop(download_id, None)
                            tab_downloads[tab_id].discard(download_id)
                            if not tab_downloads[tab_id]:
                                del tab_downloads[tab_id]
                                if all(tab['id'] != tab_id for tab in tab_manager.tabs):
                                    form.BeginInvoke(Action(lambda: release_view(tab_id)))
                            refresh_download_count()
                        operation.BytesReceivedChanged += progress
                        operation.StateChanged += completed
                        complete()
                    except Exception:
                        args.Cancel = True
                        complete()
                deferral = args.GetDeferral()
                form.BeginInvoke(Action(approve))
            core.DownloadStarting += download_starting

    def initialized(sender, e):
        if not e.IsSuccess:
            MessageBox.Show(form, 'WebView2 could not initialize. Check that the Microsoft WebView2 runtime is installed.', 'Website Browser')
            form.Close()
            return
        try:
            configure_view(sender.CoreWebView2, browser, first_tab_id)
            if store.setting('restore_tabs', False) and previous_session:
                restore_session()
            else:
                show_start_page()
            for button in tool_buttons:
                button.Enabled = True
            go.Enabled = active_view[0].CoreWebView2 is not None
        except Exception:
            MessageBox.Show(form, 'Browser security setup failed. Update WebView2 and try again.', 'Website Browser')
            form.Close()

    browser.CoreWebView2InitializationCompleted += initialized
    form.Shown += lambda *_: browser.EnsureCoreWebView2Async(environment)
    Application.Run(form)


def main():
    try:
        load_webview()
        managed_inbox = None
        managed_scope = None
        if '--managed-inbox' in sys.argv:
            managed_inbox = sys.argv[sys.argv.index('--managed-inbox') + 1]
            managed_scope = (int(sys.argv[sys.argv.index('--managed-owner') + 1]),
                             int(sys.argv[sys.argv.index('--managed-vault') + 1]))
        from System.Threading import ApartmentState, Thread, ThreadStart
        thread = Thread(ThreadStart(lambda: browser_window(managed_inbox, managed_scope)))
        thread.SetApartmentState(ApartmentState.STA)
        thread.Start()
        thread.Join()
    except Exception:
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, 'The website browser could not start. Check WebView2.', 'Website Browser', 0x10)


if __name__ == '__main__':
    main()
