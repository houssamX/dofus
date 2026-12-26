"""Guest panel that runs the image-based dungeon cycle locally."""
import ipaddress
from contextlib import nullcontext
import os
import queue
import secrets
import threading
import time
import tkinter as tk
from tkinter import ttk
from urllib.request import Request, ProxyHandler, build_opener

import win32gui
import win32process

from auto_end_round import agent
from . import cycle, ui
from .protocol import HTTP_PORT, open_envelope, sign_envelope


def poll(address, token, device, ready, status):
    nonce = secrets.token_hex(16)
    body = sign_envelope(token, {
        "device": device, "nonce": nonce, "timestamp": int(time.time()),
        "name": os.environ.get("COMPUTERNAME", "Dofus PC"), "ready": ready, "status": status,
    })
    request = Request(f"http://{address}:{HTTP_PORT}/cycle", data=body,
                      headers={"Content-Type": "application/json"})
    with build_opener(ProxyHandler({})).open(request, timeout=1.5) as response:
        data = open_envelope(token, response.read(4097))
    if data.get("nonce") != nonce or type(data.get("command")) is not int:
        raise ValueError("Invalid Host reply")
    return data["command"]


class GuestApp:
    def __init__(self, root, host, embedded=True, *, local_only=False):
        self.root = root
        self.local_only = local_only
        self.events = queue.Queue()
        self.stop = threading.Event()
        self.auto_turn = tk.BooleanVar(master=root, value=False)
        self.turn_enabled = threading.Event()
        self.turn_status = tk.StringVar(master=root)
        self.connection = None
        self.last_command = None
        self.pending_poll = False
        self.window = None
        self.worker = None
        self.arm_timer = None
        self.run_status = "Start locally, then switch to Dofus within 5 seconds." if local_only else "Connect to the Host."
        self.status = tk.StringVar(master=root, value=self.run_status)
        self.address = tk.StringVar(master=root)
        self.token = tk.StringVar(master=root)
        self.templates = None

        panel = host if local_only else ui.card(ui.page(host), "Guest connection")
        if not local_only:
            for row, (label, variable, secret) in enumerate([
                ("Host IP", self.address, ""), ("Pairing token", self.token, "*"),
            ]):
                ui.label(panel, text=label).grid(row=row, column=0, sticky="w", padx=(0, 12), pady=4)
                ttk.Entry(panel, textvariable=variable, width=45, show=secret,
                          style="Skip.TEntry", font=("Segoe UI", 10)).grid(
                    row=row, column=1, sticky="w", pady=4,
                )
        buttons = tk.Frame(panel, bg=ui.PANEL)
        buttons.grid(row=2, column=0, columnspan=2, sticky="w", pady=(6, 8))
        if not local_only:
            self.connect_button = ttk.Button(buttons, text="Connect", command=self._connect,
                                             style="Start.Skip.TButton")
            self.connect_button.pack(side="left", padx=(0, 8))
            ttk.Button(buttons, text="Disconnect", command=self._disconnect,
                       style="Skip.TButton").pack(side="left", padx=(0, 8))
        button_text = "Start on this PC (5 s)" if local_only else "Arm game window (5 s)"
        self.arm_button = ttk.Button(buttons, text=button_text, command=self._arm,
                                     style="Start.Skip.TButton")
        self.arm_button.pack(side="left", padx=(0, 8))
        ttk.Button(buttons, text="Stop / disarm", command=self._disarm,
                   style="Stop.Skip.TButton").pack(side="left")
        ui.label(panel, textvariable=self.status, wraplength=620).grid(
            row=3, column=0, columnspan=2, sticky="w",
        )
        turns = tk.Frame(panel, bg=ui.PANEL)
        turns.grid(row=4, column=0, columnspan=2, sticky="w", pady=(6, 0))
        self.turn_toggle = tk.Checkbutton(
            turns, text="Auto End Round", variable=self.auto_turn, command=self._toggle_turn,
            bg=ui.PANEL, fg=ui.GREEN, activebackground=ui.PANEL, activeforeground=ui.GREEN,
            selectcolor=ui.BACKGROUND, highlightthickness=0, font=("Segoe UI", 10, "bold"))
        self.turn_toggle.pack(side="left")
        ui.label(turns, textvariable=self.turn_status, wraplength=440).pack(side="left", padx=10)
        self.poll_at = 0
        self.timer = self.root.after(100, self._tick)

    def _toggle_turn(self):
        if self.auto_turn.get():
            self.turn_enabled.set()
            self.turn_status.set("Uses the Skip game window. Refocuses Dofus for F1.")
        else:
            self.turn_enabled.clear()
            self.turn_status.set("")

    def _set_status(self, status):
        self.run_status = status
        self.status.set(status)

    def _connect(self):
        try:
            address = str(ipaddress.IPv4Address(self.address.get().strip()))
            token = self.token.get().strip()
            if len(token) < 32:
                raise ValueError("Enter the full pairing token shown on the Host.")
            templates = cycle.load_templates()
        except (ValueError, OSError, SystemExit) as error:
            self._set_status(str(error))
            return
        self.connection = (address, token, secrets.token_hex(16))
        self.templates = templates
        self.last_command = None
        self._set_status("Connecting to Host…")
        self.connect_button.state(["disabled"])

    def _disconnect(self):
        self._disarm()
        self.connection = None
        self.last_command = None
        self.pending_poll = False
        self.connect_button.state(["!disabled"])
        if not self.worker:
            self._set_status("Disconnected.")

    def _arm(self):
        if self.worker or self.arm_timer is not None or (not self.local_only and self.last_command is None):
            return
        if self.local_only and self.templates is None:
            try:
                self.templates = cycle.load_templates()
            except (ValueError, OSError, SystemExit) as error:
                self._set_status(str(error))
                return
        self.window = None
        self._set_status("Switch to the Dofus window within 5 seconds to select it.")
        self.arm_timer = self.root.after(5000, self._select_window)

    def _select_window(self):
        self.arm_timer = None
        hwnd = win32gui.GetForegroundWindow()
        if not hwnd or win32process.GetWindowThreadProcessId(hwnd)[1] == os.getpid():
            self._set_status("No game window selected. Arm again and switch to the game.")
            return
        if self.local_only:
            self._start_cycle(hwnd)
        else:
            self.window = hwnd
            self._set_status("Ready. Waiting for Host to start the cycle.")

    def _start_cycle(self, hwnd):
        self.window = None
        self.stop.clear()
        self._set_status("Starting cycle…")
        self.worker = threading.Thread(
            target=self._run, args=(hwnd, self.templates), daemon=True,
        )
        self.worker.start()

    def _disarm(self):
        self.stop.set()
        self.window = None
        if self.arm_timer is not None:
            self.root.after_cancel(self.arm_timer)
            self.arm_timer = None
        self._set_status("Stopping…" if self.worker else "Disarmed. Arm the game window to run again.")

    def _run(self, hwnd, templates):
        watcher = None
        last_status = None

        def on_frame(window, box, rgb, *, background=False):
            nonlocal watcher, last_status
            if not self.turn_enabled.is_set():
                last_status = None
                return False
            try:
                if watcher is None:
                    watcher = agent.window_watcher(window)

                def can_act():
                    cycle.check()
                    return self.turn_enabled.is_set() and window == hwnd and agent.is_game(window)

                _, status, pressed, refocused = watcher.process(
                    window, box, rgb, nullcontext(), can_act, background=background)
                acted = pressed or refocused
            except InterruptedError:
                raise
            except Exception as error:
                acted, status = False, f"End-turn check failed: {error}"
            if status != last_status:
                self.events.put(("turn", status))
                last_status = status
            return acted

        try:
            cycle.run(hwnd, templates, self.stop, lambda message: self.events.put(("step", message)),
                      on_frame=on_frame, turn_enabled=self.turn_enabled)
            self.events.put(("done", "Cycle finished."))
        except InterruptedError:
            self.events.put(("done", "Stopped. Arm the game window to run again."))
        except Exception as error:
            self.events.put(("done", f"Stopped: {error}"))

    def _poll(self, config, ready, status):
        try:
            command = poll(*config, ready, status)
        except (OSError, ValueError, TypeError, AttributeError) as error:
            self.events.put(("network_error", (config, str(error))))
        else:
            self.events.put(("command", (config, command)))

    def _handle_event(self, event, value):
        if event in ("network_error", "command"):
            config, value = value
            if config != self.connection:
                return
        if event == "step":
            if not self.stop.is_set():
                self._set_status(value)
        elif event == "turn":
            if self.turn_enabled.is_set() and not self.stop.is_set():
                self.turn_status.set(value)
        elif event == "done":
            self.turn_status.set("Enabled for the next cycle." if self.turn_enabled.is_set() else "")
            self.worker = None
            self._set_status(value)
        elif event == "network_error":
            self.pending_poll = False
            if self.last_command is None:
                self.connection = None
                self.connect_button.state(["!disabled"])
            if not self.worker:
                self.status.set(f"Host unavailable: {value}")
        elif event == "command":
            self.pending_poll = False
            if self.last_command is None:
                self._set_status("Connected. Arm the game window first.")
            elif value > self.last_command and self.window and not self.worker:
                self._start_cycle(self.window)
            else:
                self.status.set(self.run_status)
            self.last_command = value

    def _tick(self):
        while True:
            try:
                event, value = self.events.get_nowait()
            except queue.Empty:
                break
            self._handle_event(event, value)
        if self.window and (cycle.u.GetAsyncKeyState(0x7B) & 0x8000):
            self._disarm()
        ready = bool(self.window and not self.worker and win32gui.IsWindow(self.window))
        now = time.monotonic()
        if self.connection and not self.pending_poll and now >= self.poll_at:
            self.poll_at = now + 0.5
            self.pending_poll = True
            threading.Thread(target=self._poll, args=(self.connection, ready, self.run_status),
                             daemon=True).start()
        can_arm = (self.local_only or self.last_command is not None) and not self.worker and self.arm_timer is None
        self.arm_button.state(["!disabled"] if can_arm else ["disabled"])
        self.timer = self.root.after(100, self._tick)

    def close(self):
        self.root.after_cancel(self.timer)
        self._disarm()


if __name__ == "__main__":
    root = tk.Tk()
    root.title("Skip Enutrosor Guest")
    app = GuestApp(root, root)
    def close():
        app.close()
        root.destroy()
    root.protocol("WM_DELETE_WINDOW", close)
    root.mainloop()
