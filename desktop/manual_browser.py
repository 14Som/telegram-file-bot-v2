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
import uuid
from urllib.parse import urlsplit

MANAGED_DOWNLOAD_LIMIT = 20 * 1024 * 1024 * 1024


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
    from System.Drawing import Size
    from System.Windows.Forms import (Application, DockStyle, Form, Keys, MessageBox,
                                      MessageBoxButtons, DialogResult, Panel, TextBox,
                                      Button, FlowLayoutPanel)
    from Microsoft.Web.WebView2.Core import (CoreWebView2WebResourceContext,
                                             CoreWebView2WebResourceRequestSourceKinds,
                                             CoreWebView2DownloadState)
    from Microsoft.Web.WebView2.WinForms import WebView2, CoreWebView2CreationProperties
    from desktop import appconfig

    form = Form()
    form.Text = 'Website Browser | Telegram File Explorer'
    form.Size = Size(1250, 850)
    form.MinimumSize = Size(720, 480)
    toolbar = Panel()
    toolbar.Dock = DockStyle.Top
    toolbar.Height = 40
    tools = FlowLayoutPanel()
    tools.Dock = DockStyle.Left
    tools.Width = 245
    address = TextBox()
    address.Dock = DockStyle.Fill
    go = Button()
    go.Text = 'Go'
    go.Dock = DockStyle.Right
    go.Width = 70

    browser = WebView2()
    browser.Dock = DockStyle.Fill
    props = CoreWebView2CreationProperties()
    profile = appconfig.HOME / 'website-browser-profile'
    profile.mkdir(parents=True, exist_ok=True)
    props.UserDataFolder = str(profile)
    browser.CreationProperties = props
    go.Enabled = False

    def navigate():
        try:
            browser.CoreWebView2.Navigate(address_url(address.Text))
        except (ValueError, AttributeError):
            MessageBox.Show(form, 'Enter a valid public website address.', 'Website Browser')

    def add_button(label, action):
        button = Button()
        button.Text = label
        button.Width = 74
        button.Enabled = False
        button.Click += lambda *_: action()
        tools.Controls.Add(button)
        return button

    back = add_button('Back', lambda: browser.CoreWebView2.GoBack() if browser.CoreWebView2.CanGoBack else None)
    forward = add_button('Forward', lambda: browser.CoreWebView2.GoForward() if browser.CoreWebView2.CanGoForward else None)
    reload = add_button('Reload', lambda: browser.CoreWebView2.Reload())

    def key_down(_, e):
        if e.KeyCode == Keys.Enter and go.Enabled:
            e.SuppressKeyPress = True
            navigate()

    address.KeyDown += key_down
    go.Click += lambda *_: navigate()
    toolbar.Controls.Add(address)
    toolbar.Controls.Add(go)
    toolbar.Controls.Add(tools)
    form.Controls.Add(browser)
    form.Controls.Add(toolbar)

    def initialized(sender, e):
        if not e.IsSuccess:
            MessageBox.Show(form, 'WebView2 could not initialize. Check that the Microsoft WebView2 runtime is installed.', 'Website Browser')
            form.Close()
            return
        core = sender.CoreWebView2
        try:
            # No privileged script bridge or host objects are exposed.
            core.Settings.IsWebMessageEnabled = False
            core.Settings.AreHostObjectsAllowed = False
            core.Settings.AreDevToolsEnabled = False
            core.Settings.AreDefaultContextMenusEnabled = True

            def navigation(_, args):
                if not public_web_url(str(args.Uri)):
                    args.Cancel = True

            def resource(_, args):
                if not public_web_url(str(args.Request.Uri)):
                    args.Response = core.Environment.CreateWebResourceResponse(None, 403, 'Blocked', 'Content-Type: text/plain')

            def popup(_, args):
                # Block unrequested popups. User-clicked web links stay in the browser.
                args.Handled = True
                uri = str(args.Uri)
                if args.IsUserInitiated and public_web_url(uri):
                    form.BeginInvoke(Action(lambda: core.Navigate(uri)))

            def changed(*_):
                address.Text = str(core.Source)
                back.Enabled = core.CanGoBack
                forward.Enabled = core.CanGoForward

            core.NavigationStarting += navigation
            core.FrameNavigationStarting += navigation
            core.WebResourceRequested += resource
            core.AddWebResourceRequestedFilter('*', CoreWebView2WebResourceContext.All,
                                               CoreWebView2WebResourceRequestSourceKinds.All)
            core.NewWindowRequested += popup
            def external_scheme(_, args):
                args.Cancel = True
            core.LaunchingExternalUriScheme += external_scheme
            core.SourceChanged += changed
            core.HistoryChanged += changed
            if managed_inbox is not None:
                from desktop.autoimport import ManagedInbox, safe_name, VIDEO_EXTENSIONS
                inbox = ManagedInbox(managed_inbox, managed_scope)
                core.Profile.DefaultDownloadFolderPath = str(inbox.directory)
                form.FormClosed += lambda *_: inbox.abandon_in_progress()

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
                    # Complete the WebView callback only after the modal
                    # approval runs on the WinForms message loop.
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
                            target = inbox.directory / (uuid.uuid4().hex + '-' + name)
                            args.ResultFilePath = str(target)
                            args.Handled = True
                            args.Cancel = False
                            inbox.record_download(target, state='downloading',
                                                  received=0, total=total, name=name)

                            def progress(*_):
                                received = int(operation.BytesReceived or 0)
                                if received > MANAGED_DOWNLOAD_LIMIT:
                                    operation.Cancel()
                                    inbox.record_download(target, state='failed',
                                                          received=received, total=total, name=name)
                                else:
                                    inbox.record_download(target, state='downloading',
                                                          received=received, total=total, name=name)
                            def completed(*_):
                                state = operation.State
                                if state == CoreWebView2DownloadState.Completed:
                                    try:
                                        inbox.register(target, name=name, size=operation.BytesReceived)
                                    except Exception:
                                        inbox.record_download(target, state='needs_review', name=name)
                                elif state == CoreWebView2DownloadState.Interrupted:
                                    reason = str(operation.InterruptReason).upper()
                                    outcome = 'cancelled' if any(word in reason for word in
                                        ('USER_CANCELED', 'USER_CANCELLED', 'CANCEL')) else 'failed'
                                    inbox.record_download(target, state=outcome, name=name)
                            operation.BytesReceivedChanged += progress
                            operation.StateChanged += completed
                            complete()
                        except Exception:
                            args.Cancel = True
                            complete()
                    deferral = args.GetDeferral()
                    form.BeginInvoke(Action(approve))
                core.DownloadStarting += download_starting
            else:
                # Preserve the old behavior for non-managed callers.
                folder = appconfig.downloads_dir()
                if folder.resolve() != appconfig.HOME.resolve() and appconfig.HOME.resolve() not in folder.resolve().parents:
                    core.Profile.DefaultDownloadFolderPath = str(folder)
            reload.Enabled = go.Enabled = True
        except Exception:
            # Never navigate an external page if isolation could not be installed.
            MessageBox.Show(form, 'Browser security setup failed. Update WebView2 and try again.', 'Website Browser')
            form.Close()

    browser.CoreWebView2InitializationCompleted += initialized
    form.Shown += lambda *_: browser.EnsureCoreWebView2Async(None)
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
