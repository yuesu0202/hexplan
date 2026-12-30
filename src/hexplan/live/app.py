"""hexplan as a desktop app: a tray icon, a settings window, the first data download and update checks.

`hexplan app` from source, or the packaged hexplan.exe. There is no console window: messages go to
data/live/app.log, and the tray menu shows the status. Only one copy runs at a time.

Threads: tkinter (the overlay and the settings / report windows) runs on the main thread; the tray icon
(pystray) runs in its own; the live loop and the downloads run in worker threads and talk to Tk only through
Overlay.post().
"""

from __future__ import annotations

import ctypes
import os
import sys
import threading
import webbrowser
from datetime import datetime
from pathlib import Path

from .. import __version__, paths
from ..settings import LANGUAGES, Settings
from . import i18n

EN, HANS, HANT = i18n.EN, i18n.HANS, i18n.HANT
APP_ID = "hexplan"
MUTEX = "Local\\hexplan-app-single-instance"
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
AM_URL = "https://arammeta.com/?ref=hexplan"
AMH_URL = "https://arammayhem.com/"
RETRY_S = 60                                    # a failed first download is retried this often

T = {
    "starting": {EN: "Starting…", HANS: "正在启动…", HANT: "正在啟動…"},
    "downloading": {EN: "Downloading statistics (a few minutes)…", HANS: "正在下载统计数据（需要几分钟）…",
                    HANT: "正在下載統計資料（需要幾分鐘）…"},
    "download_failed": {EN: "Couldn't download statistics. Trying again in a minute; check the connection.",
                        HANS: "统计数据下载失败，一分钟后重试。请检查网络。",
                        HANT: "統計資料下載失敗，一分鐘後重試。請檢查網路。"},
    "waiting": {EN: "Waiting for a game", HANS: "等待对局", HANT: "等待對局"},
    "in_game": {EN: "In game: {champ}", HANS: "对局中：{champ}", HANT: "對局中：{champ}"},
    "ready_tip": {EN: "hexplan is running. It shows a panel beside the augment cards and while you can buy.",
                  HANS: "hexplan 已启动。海克斯三选一和可购买装备时会显示建议面板。",
                  HANT: "hexplan 已啟動。海克斯三選一和可購買裝備時會顯示建議面板。"},
    "error": {EN: "Error: see app.log", HANS: "出错：见 app.log", HANT: "出錯：見 app.log"},
    "settings": {EN: "Settings…", HANS: "设置…", HANT: "設定…"},
    "report": {EN: "My games…", HANS: "我的对局…", HANT: "我的對局…"},
    "folder": {EN: "Open data folder", HANS: "打开数据文件夹", HANT: "開啟資料夾"},
    "new_version": {EN: "Download version {v}", HANS: "下载新版本 {v}", HANT: "下載新版本 {v}"},
    "update_tip": {EN: "hexplan {v} is available.", HANS: "hexplan 有新版本 {v}。", HANT: "hexplan 有新版本 {v}。"},
    "quit": {EN: "Quit", HANS: "退出", HANT: "結束"},
    "already": {EN: "hexplan is already running (see the tray icon).", HANS: "hexplan 已在运行（见任务栏右下角图标）。",
                HANT: "hexplan 已在執行（見工作列右下角圖示）。"},
    # settings window
    "title": {EN: "hexplan settings", HANS: "hexplan 设置", HANT: "hexplan 設定"},
    "language": {EN: "Panel language", HANS: "面板语言", HANT: "面板語言"},
    "lang_auto": {EN: "Same as the game client", HANS: "跟随游戏客户端", HANT: "跟隨遊戲用戶端"},
    "numbers": {EN: "Show win-rate numbers instead of tiers", HANS: "显示胜率数字（而不是评级）",
                HANT: "顯示勝率數字（而非評級）"},
    "item_panel": {EN: "Item panel while you can buy (dead or at the start)", HANS: "可购买时显示出装面板（阵亡或开局）",
                   HANT: "可購買時顯示出裝面板（陣亡或開局）"},
    "opacity": {EN: "Panel opacity", HANS: "面板不透明度", HANT: "面板不透明度"},
    "frames": {EN: "Save card screenshots for troubleshooting (stay on this computer)",
               HANS: "保存卡片截图用于排查问题（只保存在本机）", HANT: "儲存卡片截圖以排查問題（只存在本機）"},
    "autostart": {EN: "Start with Windows", HANS: "开机自动启动", HANT: "開機自動啟動"},
    "check_updates": {EN: "Check for new versions", HANS: "检查新版本", HANT: "檢查新版本"},
    "check_now": {EN: "Check now", HANS: "立即检查", HANT: "立即檢查"},
    "up_to_date": {EN: "You have the latest version.", HANS: "已是最新版本。", HANT: "已是最新版本。"},
    "refresh": {EN: "Update statistics", HANS: "更新统计数据", HANT: "更新統計資料"},
    "refreshing": {EN: "Updating…", HANS: "更新中…", HANT: "更新中…"},
    "refreshed": {EN: "Statistics updated (restart to load them).", HANS: "已更新（重新打开后生效）。",
                  HANT: "已更新（重新開啟後生效）。"},
    "saved": {EN: "Saved", HANS: "已保存", HANT: "已儲存"},
    "data": {EN: "Statistics: patch {p}", HANS: "统计数据：版本 {p}", HANT: "統計資料：版本 {p}"},
    "credits": {EN: "Data: AramMeta · arammayhem.com · Tencent (skill orders)",
                HANS: "数据：AramMeta · arammayhem.com · 腾讯（加点）", HANT: "資料：AramMeta · arammayhem.com · 騰訊（加點）"},
    "disclaimer": {EN: "Unofficial tool, not affiliated with Riot Games or Tencent. Reads only screen pixels and "
                       "Riot's local game data: no memory reading, no injection, no simulated input.",
                   HANS: "非官方工具，与 Riot Games、腾讯无关。只读取屏幕画面和 Riot 提供的本地对局数据：不读内存、不注入、不模拟按键。",
                   HANT: "非官方工具，與 Riot Games、騰訊無關。只讀取螢幕畫面和 Riot 提供的本機對局資料：不讀記憶體、不注入、不模擬按鍵。"},
    "report_title": {EN: "My games (logged on this computer)", HANS: "我的对局（本机记录）", HANT: "我的對局（本機記錄）"},
}
LANG_LABEL = {"en_us": "English", "zh_my": "简体中文", "zh_tw": "繁體中文"}


def ui_lang(settings: Settings) -> str:
    """The app's own language: the panel language setting, else Windows' display language."""
    if settings.language != "auto":
        return i18n.lang(settings.language)
    try:
        lid = ctypes.windll.kernel32.GetUserDefaultUILanguage()
    except Exception:
        return EN
    if lid & 0x3FF == 0x04:                     # Chinese
        return HANT if lid in (0x0404, 0x0C04, 0x1404) else HANS
    return EN


def tr(key: str, lg: str, **kw) -> str:
    e = T[key]
    return e.get(lg, e[EN]).format(**kw)


def single_instance():
    """A named mutex; None if another copy already holds it."""
    if sys.platform != "win32":
        return True
    k = ctypes.windll.kernel32
    handle = k.CreateMutexW(None, False, MUTEX)
    if k.GetLastError() == 183:                 # ERROR_ALREADY_EXISTS
        return None
    return handle


def message_box(text: str, title: str = "hexplan") -> None:
    if sys.platform == "win32":
        ctypes.windll.user32.MessageBoxW(0, text, title, 0x40)


def autostart_enabled() -> bool:
    if sys.platform != "win32":
        return False
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            winreg.QueryValueEx(k, APP_ID)
            return True
    except OSError:
        return False


def set_autostart(on: bool) -> None:
    """Only for the packaged app: from source there is no single program to start."""
    import winreg

    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
        if on:
            winreg.SetValueEx(k, APP_ID, 0, winreg.REG_SZ, f'"{sys.executable}"')
        else:
            try:
                winreg.DeleteValue(k, APP_ID)
            except OSError:
                pass


def has_statistics(data_root: Path) -> bool:
    """Enough to play with: the game data and one processed arammeta patch (even without the analysis)."""
    from ..show import latest_dir

    processed = latest_dir(data_root / "processed" / "arammeta")
    return processed is not None and (data_root / "static" / "static.json").is_file()


class App:
    def __init__(self, data_root: Path, settings_path: Path):
        from .overlay import Overlay

        self.data_root, self.settings_path = data_root, settings_path
        self.settings = Settings.load(settings_path)
        self.lg = ui_lang(self.settings)
        self.ov = Overlay()
        self.ov.set_alpha(self.settings.opacity)
        self.stop = threading.Event()
        self.status = tr("starting", self.lg)
        self.loop = None
        self.mouse = None
        self.tray = None
        self.release: dict | None = None
        self._settings_win = None
        self._report_win = None
        self.log_path = data_root / "live" / "app.log"

    # --- messages ---
    def echo(self, text: str) -> None:
        try:
            self.log_path.parent.mkdir(parents=True, exist_ok=True)
            with self.log_path.open("a", encoding="utf-8") as f:
                f.write(f"{datetime.now().isoformat(timespec='seconds')} {text}\n")
        except OSError:
            pass
        if text.startswith("Game found:"):              # "Game found: <champion> (KIWI), client language ..."
            champ = text[len("Game found:"):].split(" (")[0].strip()
            self.set_status(tr("in_game", self.lg, champ=champ))
        elif text.startswith("Game over"):
            self.set_status(tr("waiting", self.lg))

    def set_status(self, text: str) -> None:
        self.status = text
        if self.tray is not None:
            try:
                self.tray.update_menu()
            except Exception:
                pass

    def notify(self, text: str) -> None:
        if self.tray is not None:
            try:
                self.tray.notify(text, "hexplan")
            except Exception:
                pass

    # --- workers ---
    def _ensure_data(self) -> bool:
        from .runner import update_reason

        reason = update_reason(self.data_root)
        if not reason:
            return True
        retry = getattr(self, "_download_failed", False)
        self.set_status(tr("downloading", self.lg))
        if not retry:                                       # one notification, not one per retry
            self.notify(tr("downloading", self.lg))
        self.echo(f"Refreshing statistics: {reason}")
        try:
            from ..pipeline import refresh

            refresh(self.data_root, out=self.data_root / "FINDINGS.md", tencent=True)
            return True
        except Exception as e:
            self.echo(f"Refresh failed: {e.__class__.__name__}: {e}")
            if not has_statistics(self.data_root):           # nothing usable arrived
                self.set_status(tr("download_failed", self.lg))
                if not retry:
                    self.notify(tr("download_failed", self.lg))
                self._download_failed = True
                return False
            return True                       # play with what is here (from before, or the part that arrived)

    def _live(self) -> None:
        from .mouse import MouseWatcher
        from .runner import build_loop, run_loop

        try:
            while not self._ensure_data():                  # no statistics at all yet: keep trying
                if self.stop.wait(RETRY_S):
                    return
            self.mouse = MouseWatcher()
            self.loop = build_loop(self.data_root, self.ov.post, self.echo, mouse=self.mouse,
                                   save_frames=self.settings.save_frames, show_numbers=self.settings.show_numbers)
            self.apply()
            self.set_status(tr("waiting", self.lg))
            self.notify(tr("ready_tip", self.lg))
            run_loop(self.loop, self.stop)
        except Exception:
            import traceback

            self.echo(traceback.format_exc())
            self.set_status(tr("error", self.lg))

    def _check_updates(self, manual: bool = False, done=None) -> None:
        from .. import update

        rel = update.check()
        if rel:
            self.release = rel
            self.set_status(self.status)
            self.notify(tr("update_tip", self.lg, v=rel["version"]))
        if done:
            self.ov.post("call", lambda: done(rel))

    # --- settings ---
    def apply(self) -> None:
        s = self.settings
        if self.loop is not None:
            self.loop.show_numbers = s.show_numbers
            self.loop.save_frames = s.save_frames
            self.loop.item_panel = s.item_panel
            self.loop.rec.forced_locale = None if s.language == "auto" else s.language
            if self.loop.rec.forced_locale:
                self.loop.rec.locale = self.loop.rec.forced_locale
        self.ov.post("call", lambda: self.ov.set_alpha(s.opacity))

    def save(self) -> None:
        self.settings.save(self.settings_path)
        self.apply()

    def open_settings(self) -> None:
        """Tk thread."""
        import tkinter as tk
        from tkinter import ttk

        if self._settings_win is not None and self._settings_win.winfo_exists():
            self._settings_win.deiconify()
            self._settings_win.lift()
            return
        lg = self.lg
        win = tk.Toplevel(self.ov.root)
        self._settings_win = win
        win.title(tr("title", lg))
        win.resizable(False, False)
        self._set_icon(win)
        font = ("Microsoft YaHei UI", 10) if lg != EN else ("Segoe UI", 10)
        frame = ttk.Frame(win, padding=16)
        frame.pack(fill="both", expand=True)
        saved = ttk.Label(frame, text="", foreground="#16a34a", font=font)
        s = self.settings
        hide_saved = [None]

        def changed():
            self.save()
            saved.configure(text=tr("saved", lg))
            if hide_saved[0] is not None:               # a newer change restarts the timer
                win.after_cancel(hide_saved[0])
            hide_saved[0] = win.after(1500, lambda: saved.winfo_exists() and saved.configure(text=""))

        ttk.Label(frame, text=tr("language", lg), font=font).grid(row=0, column=0, sticky="w", pady=4)
        names = [tr("lang_auto", lg)] + [LANG_LABEL[x] for x in LANGUAGES[1:]]
        lang_var = tk.StringVar(value=names[LANGUAGES.index(s.language)])
        box = ttk.Combobox(frame, values=names, textvariable=lang_var, state="readonly", width=24, font=font)
        box.grid(row=0, column=1, sticky="w", pady=4)

        def on_lang(_e=None):
            s.language = LANGUAGES[names.index(lang_var.get())]
            changed()

        box.bind("<<ComboboxSelected>>", on_lang)
        row = 1

        def check(key: str, attr: str):
            nonlocal row
            var = tk.BooleanVar(value=getattr(s, attr))

            def on():
                setattr(s, attr, var.get())
                changed()

            ttk.Checkbutton(frame, text=tr(key, lg), variable=var, command=on).grid(row=row, column=0, columnspan=2,
                                                                                     sticky="w", pady=3)
            row += 1

        check("numbers", "show_numbers")
        check("item_panel", "item_panel")
        check("frames", "save_frames")
        check("check_updates", "check_updates")
        if paths.frozen() and sys.platform == "win32":
            auto = tk.BooleanVar(value=autostart_enabled())

            def on_auto():
                try:
                    set_autostart(auto.get())
                    saved.configure(text=tr("saved", lg))
                except OSError as e:
                    saved.configure(text=str(e))

            ttk.Checkbutton(frame, text=tr("autostart", lg), variable=auto, command=on_auto).grid(
                row=row, column=0, columnspan=2, sticky="w", pady=3)
            row += 1
        ttk.Label(frame, text=tr("opacity", lg), font=font).grid(row=row, column=0, sticky="w", pady=4)
        op = tk.DoubleVar(value=s.opacity)

        def on_op(_v=None):
            s.opacity = round(op.get(), 2)
            changed()

        ttk.Scale(frame, from_=0.5, to=1.0, variable=op, command=on_op, length=200).grid(row=row, column=1, sticky="w")
        row += 1
        ttk.Separator(frame).grid(row=row, column=0, columnspan=2, sticky="ew", pady=10)
        row += 1
        patch = self.loop.rec.patch if self.loop is not None else "?"
        ttk.Label(frame, text=f"hexplan {__version__} · " + tr("data", lg, p=patch), font=font).grid(
            row=row, column=0, columnspan=2, sticky="w")
        row += 1
        info = ttk.Label(frame, text="", font=font)
        buttons = ttk.Frame(frame)
        buttons.grid(row=row, column=0, columnspan=2, sticky="w", pady=6)
        row += 1

        def refresh_now():
            info.configure(text=tr("refreshing", lg))

            def work():
                from ..pipeline import refresh

                try:
                    refresh(self.data_root, out=self.data_root / "FINDINGS.md", tencent=True)
                    msg = tr("refreshed", lg)
                except Exception as e:
                    msg = f"{e.__class__.__name__}: {e}"
                self.ov.post("call", lambda: info.winfo_exists() and info.configure(text=msg))

            threading.Thread(target=work, daemon=True).start()

        def check_now():
            def done(rel):
                if info.winfo_exists():
                    info.configure(text=tr("update_tip", lg, v=rel["version"]) if rel else tr("up_to_date", lg))

            threading.Thread(target=self._check_updates, args=(True, done), daemon=True).start()

        ttk.Button(buttons, text=tr("refresh", lg), command=refresh_now).pack(side="left", padx=(0, 8))
        ttk.Button(buttons, text=tr("check_now", lg), command=check_now).pack(side="left", padx=(0, 8))
        ttk.Button(buttons, text=tr("folder", lg), command=self.open_folder).pack(side="left")
        info.grid(row=row, column=0, columnspan=2, sticky="w")
        row += 1
        link = ttk.Label(frame, text=tr("credits", lg), foreground="#2563eb", cursor="hand2", font=font)
        link.grid(row=row, column=0, columnspan=2, sticky="w", pady=(8, 0))
        link.bind("<Button-1>", lambda e: webbrowser.open(AM_URL))
        row += 1
        ttk.Label(frame, text=tr("disclaimer", lg), wraplength=420, foreground="#6b7280",
                  font=(font[0], 9)).grid(row=row, column=0, columnspan=2, sticky="w", pady=(6, 0))
        row += 1
        saved.grid(row=row, column=0, columnspan=2, sticky="w", pady=(6, 0))
        win.protocol("WM_DELETE_WINDOW", win.destroy)
        win.lift()
        win.focus_force()

    def _set_icon(self, win) -> None:
        try:
            from PIL import ImageTk

            from .icon import image

            if getattr(self, "_icon_img", None) is None:
                self._icon_img = ImageTk.PhotoImage(image(64))
            win.iconphoto(False, self._icon_img)
        except Exception:
            pass

    def open_report(self) -> None:
        """Tk thread."""
        import tkinter as tk

        from .report import report

        if self._report_win is not None and self._report_win.winfo_exists():
            self._report_win.destroy()
        win = tk.Toplevel(self.ov.root)
        self._report_win = win
        win.title(tr("report_title", self.lg))
        self._set_icon(win)
        text = tk.Text(win, width=110, height=24, font=("Consolas", 10), wrap="none")
        down = tk.Scrollbar(win, orient="vertical", command=text.yview)
        across = tk.Scrollbar(win, orient="horizontal", command=text.xview)
        text.configure(yscrollcommand=down.set, xscrollcommand=across.set)
        text.grid(row=0, column=0, sticky="nsew")
        down.grid(row=0, column=1, sticky="ns")
        across.grid(row=1, column=0, sticky="ew")
        win.rowconfigure(0, weight=1)
        win.columnconfigure(0, weight=1)
        try:
            body = report(self.data_root / "live" / "log.jsonl", self.data_root)
        except Exception as e:
            body = f"{e.__class__.__name__}: {e}"
        text.insert("1.0", body)
        text.configure(state="disabled")
        win.lift()
        win.focus_force()

    def open_folder(self) -> None:
        self.data_root.mkdir(parents=True, exist_ok=True)
        try:
            os.startfile(str(self.data_root.resolve()))      # noqa: S606 (Windows only, our own folder)
        except Exception:
            pass

    # --- tray ---
    def _tray(self):
        import pystray

        from .icon import image

        lg = self.lg
        item = pystray.MenuItem
        menu = pystray.Menu(
            item(lambda i: self.status, None, enabled=False),
            pystray.Menu.SEPARATOR,
            item(tr("settings", lg), lambda: self.ov.post("call", self.open_settings), default=True),
            item(tr("report", lg), lambda: self.ov.post("call", self.open_report)),
            item(tr("folder", lg), lambda: self.open_folder()),
            item(lambda i: tr("new_version", lg, v=self.release["version"]) if self.release else "",
                 lambda: webbrowser.open(self.release["url"]) if self.release else None,
                 visible=lambda i: self.release is not None),
            pystray.Menu.SEPARATOR,
            item(tr("quit", lg), lambda: self.quit()),
        )
        return pystray.Icon(APP_ID, image(64), f"hexplan {__version__}", menu)

    def quit(self) -> None:
        self.stop.set()
        if self.tray is not None:
            try:
                self.tray.stop()
            except Exception:
                pass
        self.ov.stop()

    def run(self) -> int:
        try:
            self.tray = self._tray()
            self.tray.run_detached()
        except Exception:
            import traceback

            self.echo("Tray icon unavailable:\n" + traceback.format_exc())
            self.tray = None
        threading.Thread(target=self._live, name="hexplan-live", daemon=True).start()
        if self.settings.check_updates:
            threading.Thread(target=self._check_updates, name="hexplan-update", daemon=True).start()
        try:
            self.ov.run(should_stop=self.stop.is_set)
        except KeyboardInterrupt:
            pass
        finally:
            self.stop.set()
            if self.mouse is not None:
                self.mouse.stop()
            if self.tray is not None:
                try:
                    self.tray.stop()
                except Exception:
                    pass
        return 0


def main(data_root: Path | None = None) -> int:
    from .capture import dpi_aware

    settings_path = paths.settings_file()
    lock = single_instance()
    if lock is None:
        message_box(tr("already", ui_lang(Settings.load(settings_path))))
        return 1
    dpi_aware()
    return App(data_root or paths.data_dir(), settings_path).run()
