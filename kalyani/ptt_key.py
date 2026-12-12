"""True hold-to-talk: watch keyboards directly via evdev.

Requires read access to /dev/input/event* — add the user to the `input`
group (`sudo usermod -aG input $USER`) and relogin. on_press fires when the
modifier+key combo goes down, on_release when it comes back up. One daemon
thread per keyboard device. If evdev/permissions are missing this raises and
the daemon falls back to the SIGUSR1 keybind (toggle) — that still works.
"""
from __future__ import annotations

import threading


def start_keyboard_watcher(keys: tuple[str, ...] = ("KEY_LEFTMETA", "KEY_V"),
                           on_press=None, on_release=None) -> None:
    import evdev
    from evdev import InputDevice, ecodes

    codes = [getattr(ecodes, k) for k in keys]
    trigger, modifiers = codes[-1], set(codes[:-1])
    started = 0
    for path in evdev.list_devices():
        try:
            dev = InputDevice(path)
            caps = set(dev.capabilities().get(ecodes.EV_KEY, []))
            if trigger not in caps or not modifiers.issubset(caps):
                continue
        except Exception:
            continue
        started += 1
        threading.Thread(target=_watch, args=(dev, trigger, modifiers, on_press, on_release),
                         daemon=True).start()
    if not started:
        raise RuntimeError(
            "no keyboard with the PTT combo found — is the user in the `input` group? "
            "(sudo usermod -aG input $USER, then relogin)"
        )


def _watch(dev, trigger: int, modifiers: set[int], on_press, on_release) -> None:
    from evdev import ecodes
    mods_down: set[int] = set()
    try:
        for event in dev.read_loop():
            if event.type != ecodes.EV_KEY:
                continue
            if event.code in modifiers:
                if event.value in (1, 2):
                    mods_down.add(event.code)
                else:
                    mods_down.discard(event.code)
            elif event.code == trigger and mods_down:
                if event.value == 1 and on_press:
                    on_press()
                elif event.value == 0 and on_release:
                    on_release()
    except Exception:
        pass  # device unplugged etc. — the thread just ends
