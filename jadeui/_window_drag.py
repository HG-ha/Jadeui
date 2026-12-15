"""Pointer-based window dragging for opt-in custom title bars."""

import json


def handle_drag(window_id: int, message: str) -> int:
    """Apply a screen-space offset relative to the start of this window's drag."""
    from .window import Window

    window = Window.get_window_by_id(window_id)
    if window is None or not window._options.get("drag_regions"):
        return 0
    try:
        start, dx, dy = json.loads(message)
    except (TypeError, ValueError):
        return 0
    if type(start) is not bool or type(dx) is not int or type(dy) is not int:
        return 0

    if start:
        window._drag_origin = None
        if not window.is_fullscreen and not window.is_maximized:
            window._drag_origin = window.get_bounds()
    origin = window._drag_origin
    if not origin:
        return 0
    x, y = origin["x"] + dx, origin["y"] + dy
    if not (-(2**31) <= x < 2**31 and -(2**31) <= y < 2**31):
        return 0
    window.set_position(x, y)
    return 1


# Keep the preload with the Python module so single-file apps need no extra asset.
# Delegation also covers title bars rendered by Vue after the document loads.
DRAG_PRELOAD = """
;(() => {
    if (window.top !== window) return;
    const excluded = '[data-no-drag],button,a,input,textarea,select,[contenteditable],[role="button"]';
    let drag = null;
    let lastMove = Promise.resolve();

    // Keep one IPC request in flight and coalesce moves to the latest position.
    function queueMove(state, dx, dy) {
        state.dx = dx;
        state.dy = dy;
        if (state.queued) return;
        state.queued = true;
        lastMove = lastMove.then(() => {
            state.queued = false;
            const payload = JSON.stringify([state.start, state.dx, state.dy]);
            state.start = false;
            const channel = '__jadeui_drag_window__';
            if (window.jade?.isAvailable?.()) return window.jade.invoke(channel, payload);
            return window.__JADEVIEW_INTERNALS__.request(channel, payload);
        }).catch(error => console.error('Window drag failed', error));
    }

    document.addEventListener('pointerdown', event => {
        if (drag || !event.isPrimary || event.button !== 0 || event.defaultPrevented) return;
        const handle = event.target.closest('[data-drag-handle]');
        if (!handle || event.target.closest(excluded)) return;
        handle.setPointerCapture(event.pointerId);
        event.preventDefault();
        drag = {
            id: event.pointerId, x: event.screenX, y: event.screenY,
            scale: window.devicePixelRatio, start: true,
        };
    });
    document.addEventListener('pointermove', event => {
        if (!drag || event.pointerId !== drag.id || !(event.buttons & 1)) return;
        const dx = Math.round((event.screenX - drag.x) * drag.scale);
        const dy = Math.round((event.screenY - drag.y) * drag.scale);
        if (drag.start && !dx && !dy) return;
        queueMove(drag, dx, dy);
    });
    function finish(event) {
        if (drag && event.pointerId === drag.id) drag = null;
    }
    for (const name of ['pointerup', 'pointercancel', 'lostpointercapture']) {
        document.addEventListener(name, finish, true);
    }
})();
"""
