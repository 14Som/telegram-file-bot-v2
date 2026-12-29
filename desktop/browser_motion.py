"""Reusable, native WinForms motion and surface styling for the browser UI.

All framework imports are intentionally deferred until a styling function is
called so this module remains importable in non-Windows tooling and tests.
Animations are short, UI-thread timers; idle controls never retain a running
timer.
"""
from __future__ import annotations

from typing import Any


_BUTTONS: dict[int, dict[str, Any]] = {}
_SURFACES: dict[int, dict[str, Any]] = {}
_TIMERS: dict[int, Any] = {}
_MOTION_OVERRIDE: bool | None = None

_PALETTE = {
    "ink": (12, 19, 34),
    "navy": (18, 30, 52),
    "card": (25, 40, 67),
    "address": (31, 48, 79),
    "white": (245, 248, 255),
    "muted": (168, 184, 211),
    "blue": (46, 101, 220),
    "lilac": (117, 71, 199),
    "blue_dim": (38, 83, 153),
}


def _forms():
    import clr
    clr.AddReference("System.Drawing")
    clr.AddReference("System.Windows.Forms")
    from System.Drawing import Color, Font, Point, SystemBrushes, SystemColors
    from System.Drawing.Drawing2D import LinearGradientBrush, LinearGradientMode
    from System.Windows.Forms import (
        BorderStyle, FlatStyle, SystemInformation, Timer
    )
    return locals()


def _color(f, name_or_rgb):
    rgb = _PALETTE.get(name_or_rgb, name_or_rgb)
    return f["Color"].FromArgb(*rgb)


def _lerp(a, b, amount):
    amount = max(0.0, min(1.0, amount))
    return tuple(int(x + (y - x) * amount) for x, y in zip(a, b))


def _animations_enabled():
    """Return the Windows client-area animation preference, with safe fallback."""
    if _MOTION_OVERRIDE is not None:
        return _MOTION_OVERRIDE
    try:
        import ctypes
        value = ctypes.c_int()
        # SPI_GETCLIENTAREAANIMATION, documented user preference.
        if ctypes.windll.user32.SystemParametersInfoW(0x1042, 0, ctypes.byref(value), 0):
            return bool(value.value)
    except Exception:
        pass
    return True


def set_motion_enabled(value: bool | None):
    """Override motion for this application; None follows the Windows setting."""
    global _MOTION_OVERRIDE
    _MOTION_OVERRIDE = None if value is None else bool(value)
    if value is False:
        for timer in list(_TIMERS.values()):
            try:
                timer.Stop()
                timer.Dispose()
            except Exception:
                pass
        _TIMERS.clear()
        forms = _forms()
        for state in _SURFACES.values():
            owner = state.get("owner")
            if owner is not None and not getattr(owner, "IsDisposed", False):
                state["highlight"] = 1.0
                try:
                    owner.Invalidate()
                except Exception:
                    pass
        for state in _BUTTONS.values():
            owner = state.get("owner")
            if owner is not None and not getattr(owner, "IsDisposed", False):
                if state.get("system"):
                    color = forms["SystemColors"].Highlight if state["selected"] else forms["SystemColors"].Control
                else:
                    color = _color(forms, "blue" if state["selected"] or state["activity"] else state["base"])
                owner.BackColor = color
                owner.FlatAppearance.MouseOverBackColor = color
                owner.FlatAppearance.MouseDownBackColor = color


def _custom_enabled(f):
    return not bool(f["SystemInformation"].HighContrast)


def _cancel(owner):
    key = id(owner)
    timer = _TIMERS.pop(key, None)
    if timer is not None:
        try:
            timer.Stop()
            timer.Dispose()
        except Exception:
            pass


def _animate(owner, callback, duration=180, steps=8):
    _cancel(owner)
    if not _animations_enabled():
        callback(1.0)
        return None
    f = _forms()
    timer = f["Timer"]()
    timer.Interval = max(15, int(duration / steps))
    state = {"step": 0}

    def tick(*_):
        if getattr(owner, "IsDisposed", False) or getattr(owner, "Disposing", False):
            _cancel(owner)
            return
        state["step"] += 1
        try:
            callback(min(1.0, state["step"] / float(steps)))
        except Exception:
            _cancel(owner)
            return
        if state["step"] >= steps:
            timer.Stop()
            timer.Dispose()
            _TIMERS.pop(id(owner), None)
            if owner is not None:
                try:
                    owner.Invalidate()
                except Exception:
                    pass

    timer.Tick += tick
    _TIMERS[id(owner)] = timer
    timer.Start()
    return timer


def style_surface(panel, variant="card"):
    """Apply a dark gradient surface to a Panel and return the same panel."""
    f = _forms()
    colors = {
        "chrome": ("ink", "navy"),
        "start": ("navy", "ink"),
        "card": ("card", "address"),
        "address": ("address", "card"),
    }
    start, end = colors.get(variant, colors["card"])
    state = _SURFACES.setdefault(id(panel), {"variant": variant, "owner": panel})
    state["variant"] = variant
    state["start"] = start
    state["end"] = end
    state["highlight"] = 1.0
    state["system"] = not _custom_enabled(f)
    state["owner"] = panel
    panel.BackColor = f["SystemColors"].Control if state["system"] else _color(f, start)
    panel.ForeColor = f["SystemColors"].ControlText if state["system"] else _color(f, "white")
    panel.Tag = panel.Tag if panel.Tag is not None else "browser-motion-surface"

    if not state.get("painted"):
        def paint(_, event):
            clip = event.ClipRectangle
            client = panel.ClientRectangle
            if (
                clip.Width <= 0 or clip.Height <= 0
                or client.Width <= 0 or client.Height <= 0
            ):
                return
            if state["system"]:
                event.Graphics.FillRectangle(
                    f["SystemBrushes"].Control, clip
                )
                return
            amount = 0.86 + 0.14 * state.get("highlight", 1.0)
            first = _lerp((255, 255, 255), _PALETTE[state["start"]], amount)
            second = _lerp((255, 255, 255), _PALETTE[state["end"]], amount)
            brush = f["LinearGradientBrush"](
                client, _color(f, first), _color(f, second),
                f["LinearGradientMode"].Vertical
            )
            try:
                event.Graphics.FillRectangle(brush, clip)
            finally:
                brush.Dispose()

        panel.Paint += paint
        state["painted"] = True
        state["paint"] = paint
        def disposed(*_):
            _cancel(panel)
            _SURFACES.pop(id(panel), None)
        panel.Disposed += disposed
    return panel


def _button_colors(variant):
    if variant == "primary":
        return "blue", "lilac", "white"
    if variant == "tab":
        return "blue_dim", "blue", "white"
    return "card", "address", "white"


def _button_transition(button, state, f, target):
    if state.get("system"):
        return
    current = button.BackColor
    start = (current.R, current.G, current.B)
    finish = _PALETTE.get(target, _PALETTE["card"])

    def frame(amount):
        color = _color(f, _lerp(start, finish, amount))
        button.BackColor = color
        button.FlatAppearance.MouseOverBackColor = color
        button.FlatAppearance.MouseDownBackColor = color

    _animate(button, frame, 150, 6)


def style_button(button, variant="secondary"):
    """Style a native Button with animated hover/press feedback."""
    f = _forms()
    normal, hover, text = _button_colors(variant)
    system = not _custom_enabled(f)
    button.FlatStyle = f["FlatStyle"].Flat
    button.FlatAppearance.BorderSize = 0
    button.FlatAppearance.MouseOverBackColor = (
        f["SystemColors"].Highlight if system else _color(f, hover)
    )
    button.FlatAppearance.MouseDownBackColor = (
        f["SystemColors"].Highlight if system else _color(f, "lilac")
    )
    button.ForeColor = f["SystemColors"].ControlText if system else _color(f, text)
    button.Font = f["Font"]("Segoe UI Semibold", 9.0)
    button.UseVisualStyleBackColor = False
    state = _BUTTONS.setdefault(id(button), {
        "variant": variant, "base": normal, "hover": False, "selected": False,
        "activity": False, "wired": False,
    })
    state["variant"] = variant
    state["base"] = normal
    state["hover_color"] = hover
    state["owner"] = button
    state["system"] = system
    button.BackColor = (
        f["SystemColors"].Control if system else
        _color(f, "blue" if state["selected"] or state["activity"] else normal)
    )
    if state["wired"]:
        return button

    def transition(target):
        _button_transition(button, state, f, target)

    def enter(*_):
        state["hover"] = True
        if not state["selected"]:
            transition(hover)

    def leave(*_):
        state["hover"] = False
        if not state["selected"] and not state["activity"]:
            transition(normal)

    def down(*_):
        if not state["system"]:
            button.BackColor = _color(f, "lilac")
            button.FlatAppearance.MouseDownBackColor = button.BackColor

    def up(*_):
        if state["selected"] or state["activity"]:
            transition("blue")
        elif state["hover"]:
            transition(hover)

    button.MouseEnter += enter
    button.MouseLeave += leave
    button.MouseDown += down
    button.MouseUp += up
    state["wired"] = True
    state["initialized"] = True
    def disposed(*_):
        _cancel(button)
        _BUTTONS.pop(id(button), None)
    button.Disposed += disposed
    return button


def set_button_state(button, selected=False, activity=False):
    """Set selected/activity state; activity gets one finite accent pulse."""
    f = _forms()
    state = _BUTTONS.setdefault(id(button), {
        "variant": "secondary", "base": "card", "hover": False,
        "selected": False, "activity": False, "wired": False, "initialized": False,
    })
    was_active = state["activity"]
    was_selected = state["selected"]
    state["selected"] = bool(selected)
    state["activity"] = bool(activity)
    system = state.get("system", not _custom_enabled(f))
    changed = was_selected != state["selected"] or was_active != state["activity"]
    target = (
        "blue" if selected or activity
        else (state.get("hover_color", "address") if state["hover"] else state["base"])
    )
    if not state.get("initialized"):
        if system:
            button.BackColor = f["SystemColors"].Highlight if selected else f["SystemColors"].Control
        else:
            button.BackColor = _color(f, target)
        state["initialized"] = True
    elif changed and not system:
        _button_transition(button, state, f, target)
    elif changed and system:
        button.BackColor = f["SystemColors"].Highlight if selected else f["SystemColors"].Control
    if activity and not was_active and not system:
        # A single short pulse is enough to communicate an active download;
        # callers can invoke this again when progress changes.
        def pulse(amount):
            color = _color(f, _lerp(_PALETTE["blue"], _PALETTE["lilac"],
                                    amount if amount <= .5 else 1.0 - amount))
            button.BackColor = color
            button.FlatAppearance.MouseOverBackColor = color
            button.FlatAppearance.MouseDownBackColor = color
        _animate(button, pulse, 220, 10)
    return button


def reveal(panel):
    """Reveal a panel with a short highlight animation, or statically if disabled."""
    f = _forms()
    panel.Visible = True
    state = _SURFACES.get(id(panel))
    if state and state.get("system"):
        return panel
    if state and state.get("painted"):
        state["highlight"] = 0.0
    target = panel.BackColor
    target_rgb = (target.R, target.G, target.B)

    def finish(amount):
        if state and state.get("painted"):
            state["highlight"] = amount
        else:
            panel.BackColor = _color(f, _lerp((28, 45, 76), target_rgb, amount))
        panel.Invalidate()

    _animate(panel, finish, 180, 8)
    return panel


def panel_open(panel):
    """Alias for reveal, suitable for panel-open event handlers."""
    return reveal(panel)


def style_list(listbox):
    """Apply the common borderless dark list treatment to a native ListBox."""
    f = _forms()
    listbox.BackColor = _color(f, "card")
    listbox.ForeColor = _color(f, "white")
    listbox.BorderStyle = getattr(f["BorderStyle"], "None")
    listbox.Font = f["Font"]("Segoe UI", 9.0)
    return listbox
