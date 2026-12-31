"""hexplan as a desktop app: a main window, a tray icon, Start/Stop, the first data download and update checks.

`hexplan app` from source, or the packaged hexplan.exe. Like aramhex, the main window opens on start; closing it
hides it, and hexplan keeps running in the tray until Quit. Stop pauses the helper (no screen reading, no panels)
without quitting. Opening hexplan.exe again brings the window back instead of starting a second copy. Messages
go to data/live/app.log and to the window's Activity tab.

Threads: tkinter (overlay and main window) runs on the main thread; the tray icon (pystray) runs in its own; the
live loop, downloads and the "show window" signal run in worker threads and talk to Tk only through
Overlay.post().
"""

from __future__ import annotations

import ctypes
import os
import sys
import threading
import webbrowser
from collections import deque
from datetime import datetime
from pathlib import Path

from .. import __version__, paths
from ..settings import Settings
from . import i18n

EN, HANS, HANT = i18n.EN, i18n.HANS, i18n.HANT
APP_ID = "hexplan"
# HEXPLAN_INSTANCE gives a test copy its own names, so it never talks to the copy the player is using.
_INSTANCE = os.environ.get("HEXPLAN_INSTANCE", "")
MUTEX = "Local\\hexplan-app-single-instance" + _INSTANCE
SHOW_EVENT = "Local\\hexplan-app-show-window" + _INSTANCE   # a second start sets it: the running copy shows it
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
MINIMIZED = "--minimized"                       # start in the tray only (Start with Windows uses it)
RETRY_S = 60                                    # a failed first download is retried this often

T = {
    # status (the window's status line and the tray menu's first line)
    "starting": {EN: "Starting…", HANS: "正在启动…", HANT: "正在啟動…"},
    "downloading": {EN: "Downloading statistics (a few minutes)…", HANS: "正在下载统计数据（需要几分钟）…",
                    HANT: "正在下載統計資料（需要幾分鐘）…"},
    "download_failed": {EN: "Couldn't download statistics. Trying again in a minute; check the connection.",
                        HANS: "统计数据下载失败，一分钟后重试。请检查网络。",
                        HANT: "統計資料下載失敗，一分鐘後重試。請檢查網路。"},
    "waiting": {EN: "Running · waiting for a game", HANS: "运行中 · 等待对局", HANT: "執行中 · 等待對局"},
    "in_game": {EN: "Running · in game: {champ}", HANS: "运行中 · 对局中：{champ}", HANT: "執行中 · 對局中：{champ}"},
    "stopped": {EN: "Stopped", HANS: "已停止", HANT: "已停止"},
    "error": {EN: "Error: see app.log", HANS: "出错：见 app.log", HANT: "出錯：見 app.log"},
    "running_hint": {EN: "Shows a panel beside the augment cards, and an item panel while you can buy. Use "
                         "borderless or windowed mode.",
                     HANS: "海克斯三选一时在卡片旁显示面板，可购买装备时显示出装面板。游戏请用无边框或窗口模式。",
                     HANT: "海克斯三選一時在卡片旁顯示面板，可購買裝備時顯示出裝面板。遊戲請用無邊框或視窗模式。"},
    "stopped_hint": {EN: "Not reading the screen and not showing panels. Press Start to turn the helper back on.",
                     HANS: "不读取屏幕，也不显示面板。点「启动助手」重新打开。",
                     HANT: "不讀取螢幕，也不顯示面板。點「啟動助手」重新開啟。"},
    "download_hint": {EN: "The first start downloads the statistics. You can close this window meanwhile.",
                      HANS: "第一次启动要下载统计数据，这时可以先关闭窗口。", HANT: "第一次啟動要下載統計資料，這時可以先關閉視窗。"},
    "ready_tip": {EN: "hexplan is running. It shows a panel beside the augment cards and while you can buy.",
                  HANS: "hexplan 已启动。海克斯三选一和可购买装备时会显示建议面板。",
                  HANT: "hexplan 已啟動。海克斯三選一和可購買裝備時會顯示建議面板。"},
    # window
    "tagline": {EN: "ARAM: Mayhem augment and item helper", HANS: "海克斯大乱斗 海克斯与出装助手",
                HANT: "海克斯大亂鬥 海克斯與出裝助手"},
    "help": {EN: "Help", HANS: "帮助", HANT: "說明"},
    "stop": {EN: "Stop helper", HANS: "停止助手", HANT: "停止助手"},
    "start": {EN: "Start helper", HANS: "启动助手", HANT: "啟動助手"},
    "activity": {EN: "Activity", HANS: "动态", HANT: "動態"},
    "no_activity": {EN: "Nothing yet. Messages appear here when a game starts.", HANS: "暂无。对局开始后这里会显示消息。",
                    HANT: "暫無。對局開始後這裡會顯示訊息。"},
    "games_tab": {EN: "My games", HANS: "我的对局", HANT: "我的對局"},
    "refresh_report": {EN: "Refresh", HANS: "刷新", HANT: "重新整理"},
    "settings_tab": {EN: "Settings", HANS: "设置", HANT: "設定"},
    "close_hint": {EN: "Closing this window keeps hexplan running in the tray (^ next to the clock).",
                   HANS: "关闭窗口后 hexplan 仍在托盘运行（时钟旁的 ^）。", HANT: "關閉視窗後 hexplan 仍在系統匣執行（時鐘旁的 ^）。"},
    "quit_app": {EN: "Quit hexplan", HANS: "退出 hexplan", HANT: "結束 hexplan"},
    "tray_tip": {EN: "hexplan is still running in the tray. Click the icon to open it; Quit stops it.",
                 HANS: "hexplan 仍在托盘运行。点图标打开窗口；要完全停止请点「退出」。",
                 HANT: "hexplan 仍在系統匣執行。點圖示開啟視窗；要完全停止請點「結束」。"},
    # tray menu
    "open": {EN: "Open hexplan", HANS: "打开 hexplan", HANT: "開啟 hexplan"},
    "new_version": {EN: "Download version {v}", HANS: "下载新版本 {v}", HANT: "下載新版本 {v}"},
    "update_tip": {EN: "hexplan {v} is available.", HANS: "hexplan 有新版本 {v}。", HANT: "hexplan 有新版本 {v}。"},
    "quit": {EN: "Quit", HANS: "退出", HANT: "結束"},
    "folder": {EN: "Open data folder", HANS: "打开数据文件夹", HANT: "開啟資料夾"},
    "already": {EN: "hexplan is already running (see the tray icon).", HANS: "hexplan 已在运行（见任务栏右下角图标）。",
                HANT: "hexplan 已在執行（見工作列右下角圖示）。"},
    # settings tab
    "language": {EN: "Language (window and panels)", HANS: "语言（窗口和面板）", HANT: "語言（視窗和面板）"},
    "numbers": {EN: "Show win-rate numbers instead of tiers", HANS: "显示胜率数字（而不是评级）",
                HANT: "顯示勝率數字（而非評級）"},
    "card_labels": {EN: "Tier labels on the augment cards", HANS: "在海克斯卡片上显示评级",
                    HANT: "在海克斯卡片上顯示評級"},
    "item_panel": {EN: "Item panel while you can buy (dead or at the start)", HANS: "可购买时显示出装面板（阵亡或开局）",
                   HANT: "可購買時顯示出裝面板（陣亡或開局）"},
    "opacity": {EN: "Panel opacity", HANS: "面板不透明度", HANT: "面板不透明度"},
    "frames": {EN: "Save card screenshots for troubleshooting (stay on this computer)",
               HANS: "保存卡片截图用于排查问题（只保存在本机）", HANT: "儲存卡片截圖以排查問題（只存在本機）"},
    "autostart": {EN: "Start with Windows (in the tray)", HANS: "开机自动启动（在托盘）", HANT: "開機自動啟動（在系統匣）"},
    "check_updates": {EN: "Check for new versions", HANS: "检查新版本", HANT: "檢查新版本"},
    "check_now": {EN: "Check now", HANS: "立即检查", HANT: "立即檢查"},
    "check_failed": {EN: "Could not check for updates.", HANS: "无法检查更新。", HANT: "無法檢查更新。"},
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
}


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


def _kernel32():
    from ctypes import wintypes

    k = ctypes.WinDLL("kernel32", use_last_error=True)        # own instance: argtypes don't leak to others
    k.CreateMutexW.restype = wintypes.HANDLE
    k.CreateEventW.restype = wintypes.HANDLE
    k.OpenEventW.restype = wintypes.HANDLE
    k.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    k.SetEvent.argtypes = [wintypes.HANDLE]
    k.CloseHandle.argtypes = [wintypes.HANDLE]
    return k


def single_instance():
    """A named mutex; None if another copy already holds it."""
    if sys.platform != "win32":
        return True
    k = _kernel32()
    handle = k.CreateMutexW(None, False, MUTEX)
    if ctypes.get_last_error() == 183:                        # ERROR_ALREADY_EXISTS
        return None
    return handle


def signal_running_copy() -> bool:
    """Ask the copy that is already running to show its window. False if it can't be reached."""
    if sys.platform != "win32":
        return False
    k = _kernel32()
    h = k.OpenEventW(0x0002, False, SHOW_EVENT)          # EVENT_MODIFY_STATE
    if not h:
        return False
    ok = bool(k.SetEvent(h))
    k.CloseHandle(h)
    return ok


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
    """Only for the packaged app: from source there is no single program to start. Starts in the tray."""
    import winreg

    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
        if on:
            winreg.SetValueEx(k, APP_ID, 0, winreg.REG_SZ, f'"{sys.executable}" {MINIMIZED}')
        else:
            try:
                winreg.DeleteValue(k, APP_ID)
            except OSError:
                pass


def has_statistics(data_root: Path) -> bool:
    """Enough to play with: the game data and one processed arammeta patch (even without the analysis)."""
    from ..show import latest_dir
    from ..static import load_static

    processed = latest_dir(data_root / "processed" / "arammeta")
    return processed is not None and load_static(data_root / "static") is not None


class App:
    def __init__(self, data_root: Path, settings_path: Path, minimized: bool = False):
        from .overlay import Overlay

        self.data_root, self.settings_path = data_root, settings_path
        self.settings = Settings.load(settings_path)
        self.lg = ui_lang(self.settings)
        self.ov = Overlay()
        self.ov.set_alpha(self.settings.opacity)
        self.stop = threading.Event()
        self.enabled = True                    # Start/Stop: False pauses the helper without quitting
        self.state, self.champ = "starting", ""
        self.status = tr("starting", self.lg)
        self.activity: deque = deque(maxlen=400)
        self.loop = None
        self.mouse = None
        self.tray = None
        self.window = None
        self.minimized = minimized
        self.release: dict | None = None
        self._told_tray = False
        self._icon_img = None
        self.log_path = data_root / "live" / "app.log"

    # --- messages and status ---
    def echo(self, text: str) -> None:
        now = datetime.now()
        try:
            self.log_path.parent.mkdir(parents=True, exist_ok=True)
            with self.log_path.open("a", encoding="utf-8") as f:
                f.write(f"{now.isoformat(timespec='seconds')} {text}\n")
        except OSError:
            pass
        shown = tr("error", self.lg) if text.startswith("Traceback") else text
        item = (now.strftime("%H:%M:%S"), shown)
        self.activity.append(item)
        if self.window is not None:
            self.ov.post("call", lambda: self.window.add_activity(*item))
        if text.startswith("Game found:"):              # "Game found: <champion> (KIWI), client language ..."
            self.champ = text[len("Game found:"):].split(" (")[0].strip()
            self.set_state("in_game")
        elif text.startswith("Game over"):
            self.set_state("waiting")
            if self.window is not None:
                self.ov.post("call", self.window.load_report)

    def set_state(self, state: str) -> None:
        self.state = state
        self.status = self.status_view()[0]
        if self.tray is not None:
            try:
                self.tray.update_menu()
            except Exception:
                pass
        if self.window is not None:
            self.ov.post("call", self.window.update_status)

    def status_view(self) -> tuple[str, str, str]:
        """(status line, dot colour, detail) for the window and the tray."""
        lg = self.lg
        if self.state in ("waiting", "in_game") and not self.enabled:
            return tr("stopped", lg), "grey", tr("stopped_hint", lg)
        if self.state == "in_game":
            return tr("in_game", lg, champ=self.champ), "green", tr("running_hint", lg)
        if self.state == "waiting":
            return tr("waiting", lg), "green", tr("running_hint", lg)
        if self.state == "downloading":
            return tr("downloading", lg), "amber", tr("download_hint", lg)
        if self.state in ("download_failed", "error"):
            return tr(self.state, lg), "red", ""
        return tr("starting", lg), "amber", ""

    def notify(self, text: str) -> None:
        if self.tray is not None:
            try:
                self.tray.notify(text, "hexplan")
            except Exception:
                pass

    # --- Start / Stop ---
    def set_enabled(self, on: bool) -> None:
        self.enabled = on
        if not on:
            self.ov.post("hide")
            if self.mouse is not None:
                self.mouse.active.clear()
        self.echo("Helper started." if on else "Helper stopped: no screen reading, no panels.")
        self.set_state(self.state)

    def toggle(self) -> None:
        self.set_enabled(not self.enabled)

    # --- workers ---
    def _ensure_data(self) -> bool:
        from ..pipeline import retry_in_background
        from .runner import update_reason

        reason = update_reason(self.data_root)
        if not reason:
            retry_in_background(self.data_root, log=self.echo)
            return True
        retry = getattr(self, "_download_failed", False)
        self.set_state("downloading")
        if not retry:                                       # one notification, not one per retry
            self.notify(tr("downloading", self.lg))
        self.echo(f"Refreshing statistics: {reason}")
        try:
            from ..pipeline import refresh

            refresh(self.data_root, out=self.data_root / "FINDINGS.md", tencent=True, log=self.echo)
            return True
        except Exception as e:
            self.echo(f"Refresh failed: {e.__class__.__name__}: {e}")
            if not has_statistics(self.data_root):           # nothing usable arrived
                self.set_state("download_failed")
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
            self.set_state("waiting")
            if self.window is None or not self.window_visible():
                self.notify(tr("ready_tip", self.lg))
            run_loop(self.loop, self.stop, paused=lambda: not self.enabled)
        except Exception:
            import traceback

            self.echo(traceback.format_exc())
            self.set_state("error")

    def _watch_show_signal(self) -> None:
        """A second start of hexplan.exe sets SHOW_EVENT: show the window."""
        if sys.platform != "win32":
            return
        k = _kernel32()
        h = k.CreateEventW(None, False, False, SHOW_EVENT)
        if not h:
            return
        while not self.stop.is_set():
            if k.WaitForSingleObject(h, 500) == 0:           # WAIT_OBJECT_0
                self.ov.post("call", self.show_window)
        k.CloseHandle(h)

    def _check_updates(self, manual: bool = False, done=None) -> None:
        from .. import update

        try:
            rel, text = update.check(), "up_to_date"
        except Exception as e:
            rel, text = None, "check_failed"
            if manual:                       # the check at start stays quiet
                self.echo(f"Update check failed: {e.__class__.__name__}: {e}")
        if rel:
            text = "update_tip"
            self.release = rel
            self.set_state(self.state)
            self.notify(tr("update_tip", self.lg, v=rel["version"]))
        if done:
            self.ov.post("call", lambda: done(tr(text, self.lg, **({"v": rel["version"]} if rel else {}))))

    # --- settings ---
    def apply(self) -> None:
        s = self.settings
        if self.loop is not None:
            self.loop.show_numbers = s.show_numbers
            self.loop.save_frames = s.save_frames
            self.loop.item_panel = s.item_panel
            self.loop.card_labels = s.card_labels
            before = self.loop.rec.locale
            self.loop.rec.set_forced_locale(None if s.language == "auto" else s.language)
            if self.loop.rec.locale != before:
                self.loop.relocalize()                 # redraw a panel that is up in the new language
        self.ov.post("call", lambda: self.ov.set_alpha(s.opacity))
        if self.window is not None:
            self.ov.post("call", self.window.update_status)

    def save(self) -> None:
        self.settings.save(self.settings_path)
        self.apply()

    def set_language(self, code: str) -> None:
        """Tk thread. Window, tray menu and panels switch now. Auto: the window follows Windows' language, the
        panels follow the game client."""
        if code == self.settings.language:
            return
        self.settings.language = code
        self.save()
        self.lg = ui_lang(self.settings)
        self.status = self.status_view()[0]
        if self.tray is not None:
            try:
                self.tray.update_menu()
            except Exception:
                pass
        if self.window is not None and self.window.win.winfo_exists():
            from .window import MainWindow

            _, tab, _ = self.window.place()
            self.window = MainWindow(self, reuse=self.window.win)     # same window, redrawn in place
            self.window.tabs.select(tab)

    # --- window (Tk thread) ---
    def _set_icon(self, win) -> None:
        try:
            from PIL import ImageTk

            from .icon import image

            if self._icon_img is None:
                self._icon_img = ImageTk.PhotoImage(image(64))
            win.iconphoto(False, self._icon_img)
        except Exception:
            pass

    def show_window(self, tab: int | None = None) -> None:
        if self.window is None or not self.window.win.winfo_exists():
            from .window import MainWindow

            self.window = MainWindow(self)
        self.window.show(tab)

    def window_visible(self) -> bool:
        try:
            return self.window is not None and self.window.visible()
        except Exception:
            return False

    def hidden_to_tray(self) -> None:
        if not self._told_tray:
            self._told_tray = True
            self.notify(tr("tray_tip", self.lg))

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

        item = pystray.MenuItem
        menu = pystray.Menu(                       # texts are functions: they follow a language change
            item(lambda i: self.status, None, enabled=False),
            pystray.Menu.SEPARATOR,
            item(lambda i: tr("open", self.lg), lambda: self.ov.post("call", self.show_window), default=True),
            item(lambda i: tr("stop" if self.enabled else "start", self.lg), lambda: self.toggle()),
            item(lambda i: tr("folder", self.lg), lambda: self.open_folder()),
            item(lambda i: tr("new_version", self.lg, v=self.release["version"]) if self.release else "",
                 lambda: webbrowser.open(self.release["url"]) if self.release else None,
                 visible=lambda i: self.release is not None),
            pystray.Menu.SEPARATOR,
            item(lambda i: tr("quit", self.lg), lambda: self.quit()),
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
        if not self.minimized or self.tray is None:          # without a tray, the window is the only way in
            self.show_window()
        threading.Thread(target=self._watch_show_signal, name="hexplan-show", daemon=True).start()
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


def main(data_root: Path | None = None, minimized: bool | None = None) -> int:
    from .capture import dpi_aware

    if minimized is None:
        minimized = MINIMIZED in sys.argv[1:]
    settings_path = paths.settings_file()
    lock = single_instance()
    if lock is None:
        if not signal_running_copy():                        # the running copy shows its window
            message_box(tr("already", ui_lang(Settings.load(settings_path))))
        return 0
    dpi_aware()
    return App(data_root or paths.data_dir(), settings_path, minimized=minimized).run()
