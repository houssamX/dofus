import ctypes
import faulthandler
import os
import shutil
import queue
import threading
import sys
import traceback
from pathlib import Path
from tkinter import messagebox, ttk

try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    pass

import tkinter as tk
from PIL import Image, ImageTk

from dashboard import GREEN as LAUNCHER_GREEN, build_dashboard
import updates
import window_placement

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

STATE_PATH = ROOT / "ui_state.json"
INSTALL_EXE = Path(sys.argv[0]).resolve() if "__compiled__" in globals() else None
APP_VERSION = (ROOT / "VERSION").read_text(encoding="ascii").strip()

BLACK = "#101216"
PANEL = "#171A20"
SOFT = "#20242B"
BORDER = "#383D46"
TEXT = "#F2F0EA"
MUTED = "#A5ABB4"
RED = "#D6B36A"
ON_RED = "#19170F"


class Hub:
    def __init__(self):
        self.root = tk.Tk()
        self.root.withdraw()
        self.root.title(f"Dofuloy {APP_VERSION}")
        self.root.minsize(1100, 680)
        self.root.configure(bg=BLACK)
        ttk.Style(self.root).theme_use("clam")
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        self.chasse = None
        self._loading_chasse = False
        self.auto_end_round = None
        self._loading_auto_end_round = False
        self.auto_end_round_guest = None
        self._loading_auto_end_round_guest = False
        self.auto_end_round_local = None
        self._loading_auto_end_round_local = False
        self.claim_all_zaaps = None
        self._loading_claim_all_zaaps = False
        self.skip_enutrosor = None
        self._loading_skip_enutrosor = False
        self.skip_enutrosor_guest = None
        self._loading_skip_enutrosor_guest = False
        self._restoring = True
        self._save_job = None
        self._checking_updates = False
        self._downloading_update = False
        with Image.open(ROOT / "assets" / "dofuloy.png") as logo:
            logo = logo.crop(logo.getbbox())
            logo.thumbnail((75, 75), Image.Resampling.LANCZOS)
            self.brand_logo = ImageTk.PhotoImage(logo, master=self.root)
            logo.thumbnail((34, 34), Image.Resampling.LANCZOS)
            self.sidebar_logo = ImageTk.PhotoImage(logo, master=self.root)
        self.root.iconbitmap(str(ROOT / "assets" / "dofuloy.ico"))
        self._build()
        self.root.geometry("1280x760")
        self.root.deiconify()
        self.root.update_idletasks()
        self._style_native_titlebar()
        window_placement.restore(self.root, STATE_PATH)
        self.show_dashboard()
        self.root.after(50, self._finish_restore)
        self.root.bind("<Configure>", self._on_move, add="+")
        if "__compiled__" in globals():
            self.root.after(700, self.check_for_updates)

    def _configure_update_buttons(self, **options):
        for button in self.update_buttons:
            button.configure(**options)

    def _run_update_task(self, action, finished):
        results = queue.Queue()

        def work():
            try:
                results.put((action(), None))
            except updates.UpdateError as error:
                results.put((None, str(error)))

        def poll():
            try:
                result, error = results.get_nowait()
            except queue.Empty:
                self.root.after(100, poll)
                return
            finished(result, error)

        threading.Thread(target=work, daemon=True).start()
        self.root.after(100, poll)

    def check_for_updates(self, manual=False):
        if self._checking_updates or self._downloading_update:
            return
        self._checking_updates = True
        self._configure_update_buttons(text="Checking for updates…", state="disabled")

        def checked(release, error):
            self._checking_updates = False
            if release:
                self._show_update_button(release)
                return
            self._configure_update_buttons(text="Check for updates", state="normal")
            if manual:
                messagebox.showinfo("Dofuloy updates", error or "No newer release is available.",
                                    parent=self.root)

        self._run_update_task(lambda: updates.latest_update(APP_VERSION), checked)

    def _show_update_button(self, release):
        self._configure_update_buttons(text=f"Update {release.tag}", state="normal",
                                       command=lambda: self.download_update(release))

    def download_update(self, release):
        if self._downloading_update:
            return
        self._downloading_update = True
        self._configure_update_buttons(text=f"Downloading {release.tag}…", state="disabled")

        def downloaded(stage, error):
            self._downloading_update = False
            if error:
                self._show_update_button(release)
                messagebox.showerror("Dofuloy update", error, parent=self.root)
                return
            try:
                updates.start_installer(stage, INSTALL_EXE, release, APP_VERSION)
            except updates.UpdateError as launch_error:
                try:
                    updates.clean_stage(INSTALL_EXE.parent, stage.name)
                except (OSError, updates.UpdateError):
                    pass
                self._show_update_button(release)
                messagebox.showerror("Dofuloy update", str(launch_error), parent=self.root)
                return
            self.close()

        self._run_update_task(lambda: updates.prepare_update(INSTALL_EXE.parent, release), downloaded)

    def _style_native_titlebar(self):
        """Blend the Windows title bar into the app while keeping system controls."""
        try:
            hwnd = ctypes.c_void_p(window_placement.native_window_handle(self.root))
            dwm = ctypes.windll.dwmapi.DwmSetWindowAttribute
            dwm.argtypes = [
                ctypes.c_void_p, ctypes.c_uint, ctypes.c_void_p, ctypes.c_uint
            ]
            dwm.restype = ctypes.c_long

            def set_attribute(attribute, value):
                native_value = ctypes.c_int(value)
                return dwm(hwnd, attribute, ctypes.byref(native_value),
                           ctypes.sizeof(native_value)) == 0

            # Dark caption mode is exposed under attribute 20 on current Windows
            # releases and 19 on older builds.
            if not set_attribute(20, 1):
                set_attribute(19, 1)

            def colorref(hex_color):
                red, green, blue = (
                    int(hex_color[index:index + 2], 16) for index in (1, 3, 5)
                )
                return (blue << 16) | (green << 8) | red

            set_attribute(35, colorref(BLACK))  # DWMWA_CAPTION_COLOR
            set_attribute(34, colorref(BLACK))  # DWMWA_BORDER_COLOR
            set_attribute(36, colorref(TEXT))   # DWMWA_TEXT_COLOR
        except Exception:
            pass

    def _finish_restore(self):
        window_placement.restore(self.root, STATE_PATH)
        self._restoring = False

    def _on_move(self, event):
        if event.widget is not self.root or self._restoring:
            return
        if self._save_job is not None:
            self.root.after_cancel(self._save_job)
        self._save_job = self.root.after(400, self._save_window)

    def _save_window(self):
        self._save_job = None
        if self._restoring:
            return
        try:
            window_placement.save(self.root, STATE_PATH)
        except OSError:
            pass

    def _ensure_chasse(self):
        if self.chasse is not None or self._loading_chasse:
            return
        self._loading_chasse = True
        try:
            from chasse.app import App

            self.chasse = App(root=self.root, host=self.chasse_host, embedded=True)
        except Exception as error:
            message = tk.Label(
                self.chasse_host,
                text=f"Chasse failed to load:\n{error}",
                bg=BLACK,
                fg=RED,
                font=("Segoe UI", 12),
                justify="left",
                wraplength=700,
                anchor="nw",
            )
            message.place(x=24, y=24)
            traceback.print_exc()
        finally:
            self._loading_chasse = False

    def _ensure_auto_end_round(self):
        if self.auto_end_round is not None or self._loading_auto_end_round:
            return
        self._loading_auto_end_round = True
        try:
            from auto_end_round.controller import ControllerApp

            self.auto_end_round = ControllerApp(
                root=self.root, host=self.auto_end_round_controller_content, embedded=True
            )
        except Exception as error:
            message = tk.Label(
                self.auto_end_round_controller_content,
                text=f"Auto End Round failed to load:\n{error}",
                bg=BLACK,
                fg=RED,
                font=("Segoe UI", 12),
                justify="left",
                wraplength=700,
                anchor="nw",
            )
            message.place(x=24, y=24)
            traceback.print_exc()
        finally:
            self._loading_auto_end_round = False

    def _ensure_auto_end_round_guest(self):
        if self.auto_end_round_guest is not None or self._loading_auto_end_round_guest:
            return
        self._loading_auto_end_round_guest = True
        try:
            from auto_end_round.agent import AgentApp

            self.auto_end_round_guest = AgentApp(
                root=self.root, host=self.auto_end_round_guest_content, embedded=True
            )
        except Exception as error:
            tk.Label(self.auto_end_round_guest_content,
                     text=f"Auto End Round Guest failed to load:\n{error}",
                     bg=BLACK, fg=RED, font=("Segoe UI", 12),
                     justify="left", wraplength=700, anchor="nw").place(x=24, y=24)
            traceback.print_exc()
        finally:
            self._loading_auto_end_round_guest = False

    def _ensure_auto_end_round_local(self):
        if self.auto_end_round_local is not None or self._loading_auto_end_round_local:
            return
        self._loading_auto_end_round_local = True
        try:
            from auto_end_round.agent import AgentApp

            self.auto_end_round_local = AgentApp(
                root=self.root, host=self.auto_end_round_local_content,
                embedded=True, local_mode=True
            )
        except Exception as error:
            tk.Label(self.auto_end_round_local_content,
                     text=f"Auto End Round Local failed to load:\n{error}",
                     bg=BLACK, fg=RED, font=("Segoe UI", 12),
                     justify="left", wraplength=700, anchor="nw").place(x=24, y=24)
            traceback.print_exc()
        finally:
            self._loading_auto_end_round_local = False

    def _ensure_claim_all_zaaps(self):
        if self.claim_all_zaaps is not None or self._loading_claim_all_zaaps:
            return
        self._loading_claim_all_zaaps = True
        try:
            from claim_all_zaaps.app import ClaimAllZaapsApp

            self.claim_all_zaaps = ClaimAllZaapsApp(
                root=self.root, host=self.claim_all_zaaps_host
            )
        except Exception as error:
            tk.Label(self.claim_all_zaaps_host,
                     text=f"Claim All Zaaps failed to load:\n{error}",
                     bg=BLACK, fg=RED, font=("Segoe UI", 12),
                     justify="left", wraplength=700, anchor="nw").place(x=24, y=24)
            traceback.print_exc()
        finally:
            self._loading_claim_all_zaaps = False

    def _ensure_skip_enutrosor(self):
        if self.skip_enutrosor is not None or self._loading_skip_enutrosor:
            return
        self._loading_skip_enutrosor = True
        try:
            from skip_enutrosor.controller import ControllerApp

            self.skip_enutrosor = ControllerApp(
                root=self.root, host=self.skip_enutrosor_controller_content, embedded=True
            )
        except Exception as error:
            tk.Label(self.skip_enutrosor_controller_content,
                     text=f"Skip Enutrosor Host failed to load:\n{error}",
                     bg=BLACK, fg=RED, font=("Segoe UI", 12),
                     justify="left", wraplength=700, anchor="nw").place(x=24, y=24)
            traceback.print_exc()
        finally:
            self._loading_skip_enutrosor = False

    def _ensure_skip_enutrosor_guest(self):
        if self.skip_enutrosor_guest is not None or self._loading_skip_enutrosor_guest:
            return
        self._loading_skip_enutrosor_guest = True
        try:
            from skip_enutrosor.guest import GuestApp

            self.skip_enutrosor_guest = GuestApp(
                root=self.root, host=self.skip_enutrosor_guest_content, embedded=True
            )
        except Exception as error:
            tk.Label(self.skip_enutrosor_guest_content,
                     text=f"Skip Enutrosor Guest failed to load:\n{error}",
                     bg=BLACK, fg=RED, font=("Segoe UI", 12),
                     justify="left", wraplength=700, anchor="nw").place(x=24, y=24)
            traceback.print_exc()
        finally:
            self._loading_skip_enutrosor_guest = False

    def _build(self):
        self.sidebar = tk.Frame(self.root, bg=PANEL, width=220, highlightthickness=1, highlightbackground=BORDER)
        self.sidebar.pack_propagate(False)

        brand = tk.Frame(self.sidebar, bg=PANEL)
        brand.pack(fill="x", padx=16, pady=(22, 8))
        tk.Label(brand, image=self.sidebar_logo, bg=PANEL, bd=0).pack(side="left", padx=(0, 9))
        tk.Label(brand, text="Dofuloy", bg=PANEL, fg=TEXT,
                 font=("Segoe UI", 20, "bold"), anchor="w").pack(side="left")
        tk.Frame(self.sidebar, bg=BORDER, height=1).pack(fill="x", padx=16, pady=(14, 15))

        self.nav_buttons = {}
        self.nav_accents = {}
        self._nav_button("dashboard", "‹  All tools", self.show_dashboard)
        self._nav_button("chasse", "Chasse", self.show_chasse)
        self._nav_button("auto_end_round", "Auto End Round", self.show_auto_end_round)
        self._nav_button("claim_all_zaaps", "Claim All Zaaps", self.show_claim_all_zaaps)
        self._nav_button("skip_enutrosor", "Skip Enutrosor", self.show_skip_enutrosor)

        self.update_buttons = []

        tk.Label(
            self.sidebar,
            text="© houssamX",
            bg=PANEL,
            fg=MUTED,
            font=("Segoe UI", 9),
            justify="left",
            anchor="w",
        ).pack(side="bottom", fill="x", padx=16, pady=20)

        self.content = tk.Frame(self.root, bg=BLACK)
        self.content.pack(side="right", fill="both", expand=True)
        self.content.grid_rowconfigure(0, weight=1)
        self.content.grid_columnconfigure(0, weight=1)

        self.chasse_host = tk.Frame(self.content, bg=BLACK)
        self.auto_end_round_host = tk.Frame(self.content, bg=BLACK)
        self.claim_all_zaaps_host = tk.Frame(self.content, bg=BLACK)
        self.skip_enutrosor_host = tk.Frame(self.content, bg=BLACK)
        self.chasse_host.grid(row=0, column=0, sticky="nsew")
        self.auto_end_round_host.grid(row=0, column=0, sticky="nsew")
        self.claim_all_zaaps_host.grid(row=0, column=0, sticky="nsew")
        self.skip_enutrosor_host.grid(row=0, column=0, sticky="nsew")
        self._tool_heading(self.auto_end_round_host, "Auto End Round", "↻")
        role_bar = tk.Frame(self.auto_end_round_host, bg=BLACK)
        role_bar.pack(fill="x", padx=26, pady=(12, 0))
        self.local_mode_button = tk.Button(
            role_bar, text="LOCAL", command=lambda: self.show_auto_end_round_mode("local"),
            bg=LAUNCHER_GREEN, fg="#141B12", activebackground="#D0EB98", relief="flat", bd=0,
            font=("Segoe UI", 10, "bold"), padx=22, pady=8, cursor="hand2")
        self.local_mode_button.pack(side="left")
        tk.Frame(role_bar, bg=BORDER, width=1, height=30).pack(
            side="left", padx=18, pady=2)
        self.host_mode_button = tk.Button(
            role_bar, text="HOST", command=lambda: self.show_auto_end_round_mode("host"),
            bg=SOFT, fg=TEXT, activebackground="#303943", relief="flat", bd=0,
            font=("Segoe UI", 10, "bold"), padx=22, pady=8, cursor="hand2")
        self.host_mode_button.pack(side="left", padx=(0, 8))
        self.guest_mode_button = tk.Button(
            role_bar, text="GUEST", command=lambda: self.show_auto_end_round_mode("guest"),
            bg=SOFT, fg=TEXT, activebackground="#303943", relief="flat", bd=0,
            font=("Segoe UI", 10, "bold"), padx=22, pady=8, cursor="hand2")
        self.guest_mode_button.pack(side="left")
        mode_content = tk.Frame(self.auto_end_round_host, bg=BLACK)
        mode_content.pack(fill="both", expand=True)
        self.auto_end_round_controller_content = tk.Frame(mode_content, bg=BLACK)
        self.auto_end_round_guest_content = tk.Frame(mode_content, bg=BLACK)
        self.auto_end_round_local_content = tk.Frame(mode_content, bg=BLACK)
        self.auto_end_round_controller_content.place(relx=0, rely=0, relwidth=1, relheight=1)
        self.auto_end_round_guest_content.place(relx=0, rely=0, relwidth=1, relheight=1)
        self.auto_end_round_local_content.place(relx=0, rely=0, relwidth=1, relheight=1)
        self._tool_heading(self.skip_enutrosor_host, "Skip Enutrosor", "⇄")
        skip_role_bar = tk.Frame(self.skip_enutrosor_host, bg=BLACK)
        skip_role_bar.pack(fill="x", padx=26, pady=(12, 0))
        self.skip_host_mode_button = tk.Button(
            skip_role_bar, text="HOST",
            command=lambda: self.show_skip_enutrosor_mode("host"),
            bg=LAUNCHER_GREEN, fg="#141B12", activebackground="#D0EB98", relief="flat", bd=0,
            font=("Segoe UI", 10, "bold"), padx=22, pady=8, cursor="hand2")
        self.skip_host_mode_button.pack(side="left", padx=(0, 8))
        self.skip_guest_mode_button = tk.Button(
            skip_role_bar, text="GUEST",
            command=lambda: self.show_skip_enutrosor_mode("guest"),
            bg=SOFT, fg=TEXT, activebackground="#303943", relief="flat", bd=0,
            font=("Segoe UI", 10, "bold"), padx=22, pady=8, cursor="hand2")
        self.skip_guest_mode_button.pack(side="left")
        skip_mode_content = tk.Frame(self.skip_enutrosor_host, bg=BLACK)
        skip_mode_content.pack(fill="both", expand=True)
        self.skip_enutrosor_controller_content = tk.Frame(skip_mode_content, bg=BLACK)
        self.skip_enutrosor_guest_content = tk.Frame(skip_mode_content, bg=BLACK)
        self.skip_enutrosor_controller_content.place(relx=0, rely=0, relwidth=1, relheight=1)
        self.skip_enutrosor_guest_content.place(relx=0, rely=0, relwidth=1, relheight=1)

        self.dashboard = build_dashboard(self.content, self.brand_logo, (
            ("Chasse", "Treasure hunts and Phorreur clues", "✦", self.show_chasse),
            ("Claim All Zaaps", "Follow and track a Zaap route", "◎", self.show_claim_all_zaaps),
            ("Auto End Round", "Watch the end-turn button on this PC", "↻", self.show_auto_end_round),
            ("End Round Host", "Control end-turn guests over LAN", "⌘", lambda: self.show_auto_end_round("host")),
            ("Skip Enutrosor Host", "Start the dungeon cycle on LAN guests", "▸", self.show_skip_enutrosor),
            ("Skip Enutrosor Guest", "Run the dungeon cycle on this PC", "⇄", lambda: self.show_skip_enutrosor("guest")),
        ))
        if "__compiled__" in globals():
            for parent in (self.sidebar, self.dashboard):
                button = tk.Button(
                    parent, text="Check for updates", command=lambda: self.check_for_updates(manual=True),
                    bg=SOFT, fg=TEXT, activebackground=BORDER, activeforeground=TEXT,
                    relief="flat", cursor="hand2", padx=10, pady=6,
                )
                self.update_buttons.append(button)
                if parent is self.sidebar:
                    button.pack(fill="x", padx=16, pady=(8, 0))
                else:
                    button.place(relx=1, x=-24, y=18, anchor="ne")

    @staticmethod
    def _tool_heading(parent, title, symbol):
        header = tk.Frame(parent, bg=BLACK)
        header.pack(fill="x", padx=24, pady=(18, 12))
        tk.Label(header, text=symbol, width=3, height=1, bg=SOFT, fg=LAUNCHER_GREEN,
                 font=("Segoe UI Symbol", 21), bd=0, padx=2, pady=4).pack(side="left")
        tk.Label(header, text=title, bg=BLACK, fg=TEXT,
                 font=("Segoe UI", 23, "bold")).pack(side="left", padx=13)
        tk.Frame(parent, bg=BORDER, height=1).pack(fill="x", padx=24)

    def _nav_button(self, key, text, command):
        row = tk.Frame(self.sidebar, bg=PANEL)
        row.pack(fill="x", padx=12, pady=3)
        accent = tk.Frame(row, width=3, bg=PANEL)
        accent.pack(side="left", fill="y")
        btn = tk.Button(
            row, text=text, command=command, bg=PANEL, fg=TEXT,
            activebackground=SOFT, activeforeground=LAUNCHER_GREEN,
            relief="flat", bd=0, highlightthickness=1,
            highlightbackground=PANEL, highlightcolor=LAUNCHER_GREEN,
            font=("Segoe UI", 11, "bold"), anchor="w", padx=13,
            cursor="hand2",
        )
        btn.pack(side="left", fill="x", expand=True, ipady=9)
        self.nav_buttons[key] = btn
        self.nav_accents[key] = accent
        btn.bind("<Enter>", lambda _event: btn.configure(bg=SOFT))
        btn.bind("<Leave>", lambda _event: self._style_nav_item(key))

    def _style_nav_item(self, key):
        active = self.page == key
        self.nav_buttons[key].configure(bg=SOFT if active else PANEL,
                                        fg=LAUNCHER_GREEN if active else TEXT)
        self.nav_accents[key].configure(bg=LAUNCHER_GREEN if active else PANEL)

    def _highlight(self, key):
        self.page = key
        for name in self.nav_buttons:
            self._style_nav_item(name)

    def show_dashboard(self):
        self._stop_claim_all_zaaps()
        if self.chasse is not None:
            self.chasse.halt()
            self.chasse.unbind_keys()
        self.page = "dashboard"
        self.sidebar.pack_forget()
        self.dashboard.lift()

    def _show_tool_sidebar(self):
        if not self.sidebar.winfo_manager():
            self.sidebar.pack(side="left", fill="y", before=self.content)

    def show_chasse(self):
        self._show_tool_sidebar()
        self._stop_claim_all_zaaps()
        self._highlight("chasse")
        self.chasse_host.lift()
        self.root.update_idletasks()
        self._ensure_chasse()
        if self.chasse is None:
            return
        relayout = getattr(self.chasse, "relayout", None)
        if relayout:
            relayout()
        self.chasse.bind_keys()
        self.chasse.start_loop()

    def show_auto_end_round(self, mode="local"):
        self._show_tool_sidebar()
        self._stop_claim_all_zaaps()
        self._highlight("auto_end_round")
        self.auto_end_round_host.lift()
        self.root.update_idletasks()
        self.show_auto_end_round_mode(mode)

    def show_claim_all_zaaps(self):
        self._show_tool_sidebar()
        if self.chasse is not None:
            self.chasse.shutdown()
        self._highlight("claim_all_zaaps")
        self.claim_all_zaaps_host.lift()
        self.root.update_idletasks()
        self._ensure_claim_all_zaaps()
        if self.claim_all_zaaps is not None:
            self.claim_all_zaaps.activate()

    def show_skip_enutrosor(self, mode="host"):
        self._show_tool_sidebar()
        self._stop_claim_all_zaaps()
        if self.chasse is not None:
            self.chasse.halt()
            self.chasse.unbind_keys()
        self._highlight("skip_enutrosor")
        self.skip_enutrosor_host.lift()
        self.root.update_idletasks()
        self.show_skip_enutrosor_mode(mode)

    def show_skip_enutrosor_mode(self, mode):
        self.skip_host_mode_button.configure(
            bg=LAUNCHER_GREEN if mode == "host" else SOFT,
            fg="#141B12" if mode == "host" else TEXT)
        self.skip_guest_mode_button.configure(
            bg=LAUNCHER_GREEN if mode == "guest" else SOFT,
            fg="#141B12" if mode == "guest" else TEXT)
        if mode == "guest":
            self.skip_enutrosor_guest_content.lift()
            self._ensure_skip_enutrosor_guest()
        else:
            self.skip_enutrosor_controller_content.lift()
            self._ensure_skip_enutrosor()

    def _stop_claim_all_zaaps(self):
        if self.claim_all_zaaps is not None:
            self.claim_all_zaaps.stop_if_running()

    def show_auto_end_round_guest(self):
        self.show_auto_end_round_mode("guest")

    def show_auto_end_round_mode(self, mode):
        buttons = {"host": self.host_mode_button, "guest": self.guest_mode_button,
                   "local": self.local_mode_button}
        for name, button in buttons.items():
            button.configure(bg=LAUNCHER_GREEN if name == mode else SOFT,
                             fg="#141B12" if name == mode else TEXT)
        if mode == "guest":
            self.auto_end_round_guest_content.lift()
            self._ensure_auto_end_round_guest()
        elif mode == "local":
            self.auto_end_round_local_content.lift()
            self._ensure_auto_end_round_local()
        else:
            self.auto_end_round_controller_content.lift()
            self._ensure_auto_end_round()

    def close(self):
        if self._downloading_update:
            messagebox.showinfo("Dofuloy update", "Wait for the update download to finish.",
                                parent=self.root)
            return
        self._save_window()
        self._restoring = True
        if self.chasse is not None:
            self.chasse.shutdown()
        if self.auto_end_round is not None:
            self.auto_end_round.shutdown()
        if self.auto_end_round_guest is not None:
            self.auto_end_round_guest.close()
        if self.auto_end_round_local is not None:
            self.auto_end_round_local.close()
        if self.claim_all_zaaps is not None:
            self.claim_all_zaaps.close()
        if self.skip_enutrosor is not None:
            self.skip_enutrosor.shutdown()
        if self.skip_enutrosor_guest is not None:
            self.skip_enutrosor_guest.close()
        try:
            import keyboard

            keyboard.unhook_all_hotkeys()
        except Exception:
            pass
        self.root.destroy()

    def run(self):
        self.root.mainloop()


def _configure_portable_storage(executable):
    data = Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "Dofuloy"
    for name in ("chasse", "claim_all_zaaps"):
        (data / name).mkdir(parents=True, exist_ok=True)
    for name in ("ui_state.json", "chasse/calibration.json",
                 "claim_all_zaaps/chat_calibration.json", "claim_all_zaaps/progress.json"):
        target = data / name
        previous = executable.parent / name
        if not target.exists() and previous.is_file():
            shutil.copy2(previous, target)
    os.environ["DOFULOY_DATA_DIR"] = str(data)
    return data / "ui_state.json"


def _verify_compiled_build(crash_log):
    required = (
        "VERSION", "assets/dofuloy.png", "assets/dofuloy.ico",
        "chasse/assets/flag.png", "auto_end_round/assets/fin_de_tour_reference.png",
        "claim_all_zaaps/routes.json",
        "skip_enutrosor/Dofus_templates/inside_context.png",
    )
    try:
        for name in required:
            if not (ROOT / name).is_file():
                raise FileNotFoundError(name)
        from auto_end_round.agent import AgentApp
        from chasse.app import App
        from skip_enutrosor.guest import GuestApp
        from skip_enutrosor.cycle import load_templates

        load_templates()
        root = tk.Tk()
        try:
            root.withdraw()
            root.geometry("1100x680")
            errors = []
            root.report_callback_exception = lambda *error: errors.append(error)
            panel = tk.Frame(root)
            panel.pack(fill="both", expand=True)
            chasse = App(root=root, host=panel, embedded=True)
            root.deiconify()
            root.update()
            if errors:
                raise errors[0][1]
            if not chasse.capture_button.winfo_viewable():
                raise RuntimeError("Chasse did not render its capture controls.")
            end_round = AgentApp(root=root, host=tk.Frame(root), local_mode=True)
            try:
                skip = GuestApp(root, tk.Frame(root), local_only=True)
                try:
                    if not end_round.monitor_menu["values"] or not skip.turn_toggle.winfo_exists():
                        raise RuntimeError("Auto End Round or Skip controls are missing.")
                finally:
                    skip.close()
            finally:
                end_round.close()
        finally:
            root.destroy()
    except (Exception, SystemExit):
        traceback.print_exc(file=crash_log)
        return 1
    return 0


def _clean_previous_update(name):
    try:
        updates.clean_stage(INSTALL_EXE.parent, name)
    except (OSError, updates.UpdateError):
        pass


if __name__ == "__main__":
    args = sys.argv[1:]
    if INSTALL_EXE is not None:
        if len(args) == 6 and args[0] == "--apply-update":
            try:
                updates.run_installer(INSTALL_EXE, int(args[1]), args[2], int(args[3]),
                                      args[4], args[5], APP_VERSION)
            except (ValueError, OSError, updates.UpdateError) as error:
                ctypes.windll.user32.MessageBoxW(None, str(error), "Dofuloy update", 0x10)
                sys.exit(1)
            sys.exit(0)
        STATE_PATH = _configure_portable_storage(INSTALL_EXE)
        crash_log = (STATE_PATH.parent / "crash.log").open("a", encoding="utf-8", buffering=1)
        faulthandler.enable(crash_log)
        if args == ["--verify-build"]:
            sys.exit(_verify_compiled_build(crash_log))
    hub = Hub()
    if INSTALL_EXE is not None and len(args) == 2 and args[0] == "--clean-update":
        hub.root.after(2500, lambda: _clean_previous_update(args[1]))
    hub.run()
