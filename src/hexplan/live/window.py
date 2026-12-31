"""hexplan's main window: status, Start/Stop, activity, my games and settings (Tk thread only).

Like aramhex's main window: it opens when hexplan starts, and closing it only hides it (hexplan keeps running in
the tray). Quit is a button here and in the tray menu. App owns the state; this window shows it and calls back.
"""

from __future__ import annotations

import sys
import threading
import webbrowser

from .. import __version__, paths
from ..settings import LANGUAGES

HELP_URL = "https://github.com/yuesu0202/hexplan#readme"
HELP_URL_ZH = "https://github.com/yuesu0202/hexplan/blob/main/README.zh-CN.md"
AM_URL = "https://arammeta.com/?ref=hexplan"
LANG_LABEL = {"en_us": "English", "zh_my": "简体中文", "zh_tw": "繁體中文"}
LANG_AUTO = "Auto / 自动"
DOT = {"green": "#16a34a", "grey": "#9ca3af", "amber": "#d97706", "red": "#dc2626"}
ACTIVITY_MAX = 400                                      # lines kept in the Activity tab


class MainWindow:
    def __init__(self, app, reuse=None):
        """reuse: an existing window to redraw in place (a language change), so it keeps its position and its
        place in front of other windows."""
        import tkinter as tk
        from tkinter import ttk

        from .app import tr

        self.app, self.tk, self.ttk = app, tk, ttk
        self.tr = lambda key, **kw: tr(key, app.lg, **kw)
        lg_en = app.lg == "en"
        self.font = ("Segoe UI", 10) if lg_en else ("Microsoft YaHei UI", 10)
        self.bold = (self.font[0], 10, "bold")
        self.small = (self.font[0], 9)

        if reuse is not None:
            for child in reuse.winfo_children():
                child.destroy()
        win = self.win = reuse if reuse is not None else tk.Toplevel(app.ov.root)
        win.title(f"hexplan {__version__}")
        win.minsize(480, 520)
        win.protocol("WM_DELETE_WINDOW", self.close)
        app._set_icon(win)
        outer = ttk.Frame(win, padding=(16, 12, 16, 12))
        outer.pack(fill="both", expand=True)

        # header: logo, name, help
        head = ttk.Frame(outer)
        head.pack(fill="x")
        try:
            from PIL import ImageTk

            from .icon import image

            self._logo = ImageTk.PhotoImage(image(40))
            ttk.Label(head, image=self._logo).pack(side="left", padx=(0, 10))
        except Exception:
            pass
        names = ttk.Frame(head)
        names.pack(side="left", fill="x", expand=True)
        ttk.Label(names, text=f"hexplan  {__version__}", font=(self.font[0], 15, "bold")).pack(anchor="w")
        ttk.Label(names, text=self.tr("tagline"), font=self.small, foreground="#6b7280").pack(anchor="w")
        ttk.Button(head, text=self.tr("help"),
                   command=lambda: webbrowser.open(HELP_URL if lg_en else HELP_URL_ZH)).pack(side="right")
        self.lang_box = self._language_box(head)
        self.lang_box.pack(side="right", padx=(0, 8))
        ttk.Label(head, text="🌐", font=self.font).pack(side="right", padx=(0, 2))

        # status card: dot + status, detail, Start/Stop
        card = tk.Frame(outer, bg="#f3f4f6", padx=14, pady=12, highlightthickness=1, highlightbackground="#e5e7eb")
        card.pack(fill="x", pady=(12, 10))
        row = tk.Frame(card, bg="#f3f4f6")
        row.pack(fill="x")
        self.dot = tk.Canvas(row, width=14, height=14, bg="#f3f4f6", highlightthickness=0)
        self.dot_id = self.dot.create_oval(2, 2, 13, 13, fill=DOT["amber"], outline="")
        self.dot.pack(side="left", padx=(0, 8))
        self.status = tk.Label(row, text="", font=(self.font[0], 12, "bold"), bg="#f3f4f6", anchor="w")
        self.status.pack(side="left", fill="x", expand=True)
        self.toggle = ttk.Button(row, text=self.tr("stop"), command=self.app.toggle, width=16)
        self.toggle.pack(side="right")
        self.detail = tk.Label(card, text="", font=self.small, fg="#4b5563", bg="#f3f4f6", anchor="w",
                               justify="left", wraplength=440)
        self.detail.pack(fill="x", pady=(6, 0))
        self.data = tk.Label(card, text="", font=self.small, fg="#6b7280", bg="#f3f4f6", anchor="w")
        self.data.pack(fill="x")

        # tabs
        self.tabs = ttk.Notebook(outer)
        self.tabs.pack(fill="both", expand=True)
        self.activity = self._text_tab(self.tr("activity"), height=12)
        self.activity.insert("end", self.tr("no_activity") + "\n")
        self._activity_empty = True
        self.report, report_frame = self._text_tab(self.tr("games_tab"), height=12, with_frame=True)
        ttk.Button(report_frame, text=self.tr("refresh_report"), command=self.load_report).grid(
            row=2, column=0, sticky="w", pady=(6, 0))
        self.tabs.add(self._settings_tab(), text=self.tr("settings_tab"))

        # footer: close hint, Quit
        foot = ttk.Frame(outer)
        foot.pack(fill="x", pady=(10, 0))
        ttk.Label(foot, text=self.tr("close_hint"), font=self.small, foreground="#6b7280", wraplength=320,
                  justify="left").pack(side="left")
        ttk.Button(foot, text=self.tr("quit_app"), command=self.app.quit).pack(side="right")

        for when, text in app.activity:
            self.add_activity(when, text)
        self.load_report()
        self.update_status()

    # --- pieces ---
    def _language_box(self, parent):
        """Language for the window, tray menu and panels. Labels are each language's own name (and "Auto / 自动"),
        so the box can be found whatever language the window is in. Changing it rebuilds the window."""
        names = [LANG_AUTO] + [LANG_LABEL[x] for x in LANGUAGES[1:]]
        var = self.tk.StringVar(value=names[LANGUAGES.index(self.app.settings.language)])
        box = self.ttk.Combobox(parent, values=names, textvariable=var, state="readonly", width=12, font=self.font)
        box.bind("<<ComboboxSelected>>", lambda e: self.app.ov.post(
            "call", lambda: self.app.set_language(LANGUAGES[names.index(var.get())])))
        return box

    def _text_tab(self, title: str, height: int, with_frame: bool = False):
        tk, ttk = self.tk, self.ttk
        frame = ttk.Frame(self.tabs, padding=8)
        text = tk.Text(frame, height=height, width=60, font=("Consolas", 9), wrap="none", relief="flat",
                       bg="#ffffff", padx=6, pady=4)
        down = ttk.Scrollbar(frame, orient="vertical", command=text.yview)
        across = ttk.Scrollbar(frame, orient="horizontal", command=text.xview)
        text.configure(yscrollcommand=down.set, xscrollcommand=across.set, state="normal")
        text.grid(row=0, column=0, sticky="nsew")
        down.grid(row=0, column=1, sticky="ns")
        across.grid(row=1, column=0, sticky="ew")
        frame.rowconfigure(0, weight=1)
        frame.columnconfigure(0, weight=1)
        text.bind("<Key>", lambda e: None if (e.state & 4 and e.keysym.lower() in ("c", "a")) else "break")
        self.tabs.add(frame, text=title)
        return (text, frame) if with_frame else text

    def _settings_tab(self):
        tk, ttk, app, s = self.tk, self.ttk, self.app, self.app.settings
        frame = ttk.Frame(self.tabs, padding=12)
        saved = ttk.Label(frame, text="", foreground="#16a34a", font=self.font)
        hide_saved = [None]

        def changed():
            app.save()
            saved.configure(text=self.tr("saved"))
            if hide_saved[0] is not None:               # a newer change restarts the timer
                frame.after_cancel(hide_saved[0])
            hide_saved[0] = frame.after(1500, lambda: saved.winfo_exists() and saved.configure(text=""))

        ttk.Label(frame, text=self.tr("language"), font=self.font).grid(row=0, column=0, sticky="w", pady=4)
        self._language_box(frame).grid(row=0, column=1, sticky="w", pady=4)
        row = 1

        def check(key: str, attr: str):
            nonlocal row
            var = tk.BooleanVar(value=getattr(s, attr))

            def on():
                setattr(s, attr, var.get())
                changed()

            ttk.Checkbutton(frame, text=self.tr(key), variable=var, command=on).grid(
                row=row, column=0, columnspan=2, sticky="w", pady=3)
            row += 1

        check("numbers", "show_numbers")
        check("item_panel", "item_panel")
        check("frames", "save_frames")
        check("check_updates", "check_updates")
        if paths.frozen() and sys.platform == "win32":
            from .app import autostart_enabled, set_autostart

            auto = tk.BooleanVar(value=autostart_enabled())

            def on_auto():
                try:
                    set_autostart(auto.get())
                    saved.configure(text=self.tr("saved"))
                except OSError as e:
                    saved.configure(text=str(e))

            ttk.Checkbutton(frame, text=self.tr("autostart"), variable=auto, command=on_auto).grid(
                row=row, column=0, columnspan=2, sticky="w", pady=3)
            row += 1
        ttk.Label(frame, text=self.tr("opacity"), font=self.font).grid(row=row, column=0, sticky="w", pady=4)
        op = tk.DoubleVar(value=s.opacity)

        def on_op(_v=None):
            s.opacity = round(op.get(), 2)
            changed()

        ttk.Scale(frame, from_=0.5, to=1.0, variable=op, command=on_op, length=200).grid(row=row, column=1, sticky="w")
        row += 1
        ttk.Separator(frame).grid(row=row, column=0, columnspan=2, sticky="ew", pady=10)
        row += 1
        info = ttk.Label(frame, text="", font=self.font)
        buttons = ttk.Frame(frame)
        buttons.grid(row=row, column=0, columnspan=2, sticky="w", pady=4)
        row += 1

        def refresh_now():
            info.configure(text=self.tr("refreshing"))

            def work():
                from ..pipeline import refresh

                try:
                    refresh(app.data_root, out=app.data_root / "FINDINGS.md", tencent=True,
                            log=app.echo)
                    msg = self.tr("refreshed")
                except Exception as e:
                    msg = f"{e.__class__.__name__}: {e}"
                app.ov.post("call", lambda: info.winfo_exists() and info.configure(text=msg))

            threading.Thread(target=work, daemon=True).start()

        def check_now():
            def done(rel):
                if info.winfo_exists():
                    info.configure(text=self.tr("update_tip", v=rel["version"]) if rel else self.tr("up_to_date"))

            threading.Thread(target=app._check_updates, args=(True, done), daemon=True).start()

        ttk.Button(buttons, text=self.tr("refresh"), command=refresh_now).pack(side="left", padx=(0, 8))
        ttk.Button(buttons, text=self.tr("check_now"), command=check_now).pack(side="left", padx=(0, 8))
        ttk.Button(buttons, text=self.tr("folder"), command=app.open_folder).pack(side="left")
        info.grid(row=row, column=0, columnspan=2, sticky="w")
        row += 1
        link = ttk.Label(frame, text=self.tr("credits"), foreground="#2563eb", cursor="hand2", font=self.font)
        link.grid(row=row, column=0, columnspan=2, sticky="w", pady=(8, 0))
        link.bind("<Button-1>", lambda e: webbrowser.open(AM_URL))
        row += 1
        ttk.Label(frame, text=self.tr("disclaimer"), wraplength=430, foreground="#6b7280", font=self.small).grid(
            row=row, column=0, columnspan=2, sticky="w", pady=(6, 0))
        row += 1
        saved.grid(row=row, column=0, columnspan=2, sticky="w", pady=(6, 0))
        return frame

    # --- updates from App (Tk thread) ---
    def update_status(self) -> None:
        app = self.app
        text, colour, detail = app.status_view()
        self.status.configure(text=text)
        self.dot.itemconfigure(self.dot_id, fill=DOT[colour])
        self.detail.configure(text=detail)
        self.toggle.configure(text=self.tr("stop") if app.enabled else self.tr("start"))
        patch = app.loop.rec.patch if app.loop is not None else ""
        self.data.configure(text=self.tr("data", p=patch) if patch else "")

    def add_activity(self, when: str, text: str) -> None:
        t = self.activity
        if self._activity_empty:
            t.delete("1.0", "end")
            self._activity_empty = False
        t.insert("end", f"{when}  {text}\n")
        lines = int(t.index("end-1c").split(".")[0])
        if lines > ACTIVITY_MAX:
            t.delete("1.0", f"{lines - ACTIVITY_MAX}.0")
        t.see("end")

    def load_report(self) -> None:
        from .report import report

        try:
            body = report(self.app.data_root / "live" / "log.jsonl", self.app.data_root)
        except Exception as e:
            body = f"{e.__class__.__name__}: {e}"
        self.report.delete("1.0", "end")
        self.report.insert("1.0", body)

    # --- showing and hiding ---
    def show(self, tab: int | None = None) -> None:
        self.win.deiconify()
        if self.win.state() == "iconic":
            self.win.state("normal")
        if tab is not None:
            self.tabs.select(tab)
        self.win.lift()
        self.win.focus_force()

    def close(self) -> None:
        """The window's X: hide to the tray, and say where hexplan went (once)."""
        self.win.withdraw()
        self.app.hidden_to_tray()

    def place(self) -> tuple[str, int, bool]:
        """(geometry, selected tab, visible): to rebuild the window where it was."""
        return self.win.geometry(), self.tabs.index(self.tabs.select()), self.visible()

    def visible(self) -> bool:
        return self.win.winfo_exists() and self.win.state() not in ("withdrawn", "iconic")
