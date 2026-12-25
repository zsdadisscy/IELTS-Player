"""雅思听力播放器：全局热键 + 免抢焦点悬浮小窗 + 文件夹导入 + 倍速播放。"""
from __future__ import annotations

import os
import sys
import threading
from pathlib import Path

from PySide6.QtCore import (
    QObject,
    QPoint,
    QRect,
    QSettings,
    QSize,
    Qt,
    QThread,
    QTimer,
    QUrl,
    Signal,
)
from PySide6.QtGui import (
    QAction,
    QColor,
    QDragEnterEvent,
    QDropEvent,
    QFont,
    QIcon,
    QKeySequence,
    QPainter,
    QPixmap,
)
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPushButton,
    QSlider,
    QStyle,
    QStyleOptionSlider,
    QSystemTrayIcon,
    QTableWidget,
    QTableWidgetItem,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)
from PySide6.QtGui import QKeySequence as QKeySeq
from PySide6.QtWidgets import QKeySequenceEdit

import ctypes
from ctypes import wintypes

AUDIO_EXTS = {".mp3", ".wav", ".flac", ".m4a", ".aac", ".ogg", ".wma", ".opus", ".aiff", ".aif"}
APP_TITLE = "雅思听力播放器"

LOOP_MODES = [
    ("repeat_one", "单曲循环"),
    ("sequence", "顺序播放"),
    ("loop_all", "列表循环"),
]
SPEEDS = [0.5, 0.6, 0.75, 0.8, 0.9, 1.0, 1.1, 1.2, 1.25, 1.4, 1.5, 1.6, 1.8, 2.0, 2.5, 3.0]

DEFAULT_HOTKEYS = {
    "toggle": "F9",
    "replay": "F8",
    "back10": "F4",
    "forward10": "F5",
    "loop10": "F10",
    "prev": "F7",
    "next": "F6",
    "speed_down": "Ctrl+Alt+-",
    "speed_up": "Ctrl+Alt+=",
    "vol_down": "F3",
    "vol_up": "F11",
    "mini_toggle": "Ctrl+Alt+M",
}
HOTKEY_LABELS = {
    "toggle": "播放 / 暂停",
    "replay": "重播当前音频（从头开始）",
    "back10": "快退 10 秒（反复10s模式下平移区间）",
    "forward10": "快进 10 秒（反复10s模式下平移区间）",
    "loop10": "反复刚才 10 秒（再按一次退出）",
    "prev": "上一曲",
    "next": "下一曲",
    "speed_down": "降低倍速（每次 0.1x）",
    "speed_up": "提高倍速（每次 0.1x）",
    "vol_down": "减小音量",
    "vol_up": "增大音量",
    "mini_toggle": "显示 / 隐藏悬浮小窗",
}
HOTKEY_IDS = {action: i + 1 for i, action in enumerate(DEFAULT_HOTKEYS)}
ID_TO_ACTION = {v: k for k, v in HOTKEY_IDS.items()}


def natural_key(s: str):
    import re

    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", s)]


def app_base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def default_audio_dir() -> Path:
    return app_base_dir() / "雅思王听力音频"


def fmt_time(ms: int) -> str:
    if ms < 0:
        ms = 0
    s = int(ms // 1000)
    return f"{s // 60:02d}:{s % 60:02d}"


# ---------------- Win32 全局热键 ----------------
MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008
MOD_NOREPEAT = 0x4000
WM_HOTKEY = 0x0312
WM_QUIT = 0x0012
WM_APP_REBIND = 0x0400 + 100
WM_APP_QUIT = 0x0400 + 101

VK_SPECIAL = {
    Qt.Key.Key_Space: 0x20,
    Qt.Key.Key_Tab: 0x09,
    Qt.Key.Key_Return: 0x0D,
    Qt.Key.Key_Enter: 0x0D,
    Qt.Key.Key_Escape: 0x1B,
    Qt.Key.Key_Backspace: 0x08,
    Qt.Key.Key_Delete: 0x2E,
    Qt.Key.Key_Insert: 0x2D,
    Qt.Key.Key_Home: 0x24,
    Qt.Key.Key_End: 0x23,
    Qt.Key.Key_PageUp: 0x21,
    Qt.Key.Key_PageDown: 0x22,
    Qt.Key.Key_Up: 0x26,
    Qt.Key.Key_Down: 0x28,
    Qt.Key.Key_Left: 0x25,
    Qt.Key.Key_Right: 0x27,
    Qt.Key.Key_Minus: 0xBD,
    Qt.Key.Key_Equal: 0xBB,
    Qt.Key.Key_Comma: 0xBC,
    Qt.Key.Key_Period: 0xBE,
    Qt.Key.Key_Slash: 0xBF,
    Qt.Key.Key_Backslash: 0xDC,
    Qt.Key.Key_Semicolon: 0xBA,
    Qt.Key.Key_Apostrophe: 0xDE,
    Qt.Key.Key_BracketLeft: 0xDB,
    Qt.Key.Key_BracketRight: 0xDD,
    Qt.Key.Key_QuoteLeft: 0xC0,
}


def parse_hotkey(text: str):
    seq = QKeySequence.fromString(text, QKeySequence.SequenceFormat.NativeText)
    if seq.count() != 1:
        seq = QKeySequence.fromString(text, QKeySequence.SequenceFormat.PortableText)
    if seq.isEmpty() or seq.count() != 1:
        return None, "无法识别按键组合"
    combo = seq[0]
    key = combo.key()
    mods = combo.keyboardModifiers()
    mod_flag = MOD_NOREPEAT
    if mods & Qt.KeyboardModifier.ControlModifier:
        mod_flag |= MOD_CONTROL
    if mods & Qt.KeyboardModifier.AltModifier:
        mod_flag |= MOD_ALT
    if mods & Qt.KeyboardModifier.ShiftModifier:
        mod_flag |= MOD_SHIFT
    if mods & Qt.KeyboardModifier.MetaModifier:
        mod_flag |= MOD_WIN

    is_function = Qt.Key.Key_F1 <= key <= Qt.Key.Key_F24
    if key == Qt.Key.Key_unknown:
        return None, "按键无效"
    # 非 F 键一律要求 Ctrl/Alt/Win 修饰键，防止裸键（字母、数字、回车、退格、Tab、符号等）吞掉打字按键
    if not is_function and not (mod_flag & (MOD_CONTROL | MOD_WIN | MOD_ALT)):
        return None, "除 F1–F24 外的热键必须搭配 Ctrl/Alt/Win（如 Ctrl+Alt+X），避免占用打字按键"
    vk_preview = 0x70 + (key - Qt.Key.Key_F1) if is_function else (0x09 if key == Qt.Key.Key_Tab else -1)
    alt_only = bool(mods & Qt.KeyboardModifier.AltModifier) and not (mods & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.MetaModifier))
    if alt_only and (key == Qt.Key.Key_F4 or (key == Qt.Key.Key_Tab and vk_preview == 0x09)):
        return None, "该组合是系统窗口操作热键（Alt+F4 / Alt+Tab），不建议占用"
    if (mods & Qt.KeyboardModifier.AltModifier) and not (mods & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.MetaModifier)) and not is_function:
        return None, "单独 Alt+字母容易触发 Excel 菜单，建议用 Ctrl+Alt 或 F 键"

    if is_function:
        vk = 0x70 + (key - Qt.Key.Key_F1)
    elif Qt.Key.Key_A <= key <= Qt.Key.Key_Z or Qt.Key.Key_0 <= key <= Qt.Key.Key_9:
        vk = int(key)
    elif key in VK_SPECIAL:
        vk = VK_SPECIAL[key]
    else:
        vk = int(key) if 0 < key < 256 else None
    if vk is None:
        return None, "该按键不支持注册为全局热键"
    return (mod_flag, vk), None


class POINT(ctypes.Structure):
    _fields_ = [("x", wintypes.LONG), ("y", wintypes.LONG)]


class MSG(ctypes.Structure):
    _fields_ = [
        ("hwnd", wintypes.HWND),
        ("message", wintypes.UINT),
        ("wParam", wintypes.WPARAM),
        ("lParam", wintypes.LPARAM),
        ("time", wintypes.DWORD),
        ("pt", POINT),
    ]


class GlobalHotkeyThread(QThread):
    activated = Signal(str)
    registrationResult = Signal(list, list)  # ok_actions, failed_actions

    def __init__(self, parent=None):
        super().__init__(parent)
        self._lock = threading.Lock()
        self._hotkeys = dict(DEFAULT_HOTKEYS)
        self.thread_id = None
        self.u32 = ctypes.windll.user32
        self.u32.GetMessageW.argtypes = [ctypes.POINTER(MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
        self.u32.GetMessageW.restype = ctypes.c_int
        self.u32.PeekMessageW.argtypes = [ctypes.POINTER(MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT, wintypes.UINT]
        self.u32.PostThreadMessageW.argtypes = [wintypes.DWORD, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        self.u32.RegisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]
        self.u32.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]

    def set_hotkeys(self, mapping: dict):
        with self._lock:
            self._hotkeys = dict(mapping)
        if self.thread_id and self.isRunning():
            self.u32.PostThreadMessageW(int(self.thread_id), WM_APP_REBIND, 0, 0)

    def _apply(self):
        for hid in HOTKEY_IDS.values():
            self.u32.UnregisterHotKey(None, hid)
        with self._lock:
            snapshot = dict(self._hotkeys)
        ok, failed = [], []
        for action, text in snapshot.items():
            if not text:
                continue
            parsed, err = parse_hotkey(text)
            if not parsed:
                failed.append(action)
                continue
            mod, vk = parsed
            hid = HOTKEY_IDS[action]
            if self.u32.RegisterHotKey(None, hid, mod, vk):
                ok.append(action)
            else:
                failed.append(action)
        self.registrationResult.emit(ok, failed)

    def run(self):
        msg = MSG()
        # 先调用 PeekMessage 创建本线程消息队列，再注册热键
        self.u32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 0)
        self.thread_id = ctypes.windll.kernel32.GetCurrentThreadId()
        self._apply()
        while True:
            ret = self.u32.GetMessageW(ctypes.byref(msg), None, 0, 0)
            if ret <= 0:
                break
            m = int(msg.message)
            if m == WM_HOTKEY:
                action = ID_TO_ACTION.get(int(msg.wParam))
                if action:
                    self.activated.emit(action)
            elif m == WM_APP_REBIND:
                self._apply()
            elif m in (WM_APP_QUIT, WM_QUIT):
                break
        for hid in HOTKEY_IDS.values():
            self.u32.UnregisterHotKey(None, hid)

    def stop(self):
        if self.thread_id and self.isRunning():
            self.u32.PostThreadMessageW(int(self.thread_id), WM_APP_QUIT, 0, 0)
        self.wait(3000)


# ---------------- 播放核心 ----------------
class PlayerController(QObject):
    tracksChanged = Signal()
    currentChanged = Signal(int)
    playStateChanged = Signal(object)
    speedChanged = Signal(float)
    volumeChanged = Signal(int)
    loopModeChanged = Signal(str)
    segmentLoopChanged = Signal()
    notice = Signal(str)

    def __init__(self):
        super().__init__()
        self.player = QMediaPlayer(self)
        self.audio = QAudioOutput(self)
        self.player.setAudioOutput(self.audio)
        self.tracks: list[Path] = []
        self.index = -1
        self.rate = 1.0
        self.loop_mode = "sequence"
        self.seg_active = False
        self.seg_start = 0
        self.seg_end = 0
        self.audio.setVolume(0.85)
        self.player.playbackStateChanged.connect(self.playStateChanged.emit)
        self.player.mediaStatusChanged.connect(self._on_media_status)
        self.player.errorOccurred.connect(self._on_error)
        self.player.positionChanged.connect(self._on_pos_check_segment)

    def _on_error(self, error, msg):
        if error != QMediaPlayer.Error.NoError:
            self.notice.emit(f"播放出错：{msg}")

    def set_tracks(self, paths: list[Path], autoplay: bool = False, select_index: int = 0):
        self.tracks = list(paths)
        self.index = -1
        self.tracksChanged.emit()
        if self.tracks:
            idx = max(0, min(select_index, len(self.tracks) - 1))
            self._load(idx, autoplay)
        else:
            self.player.stop()
            self.player.setSource(QUrl())
            self.currentChanged.emit(-1)

    def _load(self, idx: int, play: bool):
        if not (0 <= idx < len(self.tracks)):
            return
        self.stop_segment_loop()
        self.index = idx
        self.player.stop()
        self.player.setSource(QUrl.fromLocalFile(str(self.tracks[idx])))
        self.player.setPlaybackRate(self.rate)
        self.currentChanged.emit(idx)
        if play:
            self.player.play()

    def play_path(self, path: Path):
        try:
            idx = self.tracks.index(path)
        except ValueError:
            return
        self._load(idx, True)

    def toggle(self):
        if not self.tracks:
            self.notice.emit("请先导入文件夹或选择音频")
            return
        if self.player.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
            self.player.pause()
        else:
            if self.index < 0:
                self._load(0, True)
            else:
                self.player.setPlaybackRate(self.rate)
                self.player.play()

    def replay(self):
        if 0 <= self.index < len(self.tracks):
            self.stop_segment_loop()
            self.player.stop()
            self.player.setPosition(0)
            self.player.play()

    def stop_segment_loop(self):
        if self.seg_active:
            self.seg_active = False
            self.segmentLoopChanged.emit()

    def toggle_segment_loop(self, seconds: int = 10):
        if self.seg_active:
            self.stop_segment_loop()
            return
        dur = int(self.player.duration())
        if dur <= 0:
            self.notice.emit("音频尚未加载完成，请稍后再按“反复10秒”")
            return
        span = int(seconds * 1000)
        pos = int(self.player.position())
        end = min(dur, max(pos, span))
        start = max(0, end - span)
        if end - start < 1500:
            start, end = 0, min(dur, span)
        self.seg_start, self.seg_end, self.seg_active = start, end, True
        self.segmentLoopChanged.emit()
        self.player.setPlaybackRate(self.rate)
        self.player.setPosition(start)
        self.player.play()

    def _on_pos_check_segment(self, pos: int):
        if self.seg_active and self.seg_end - self.seg_start > 500 and pos >= self.seg_end:
            self.player.setPosition(self.seg_start)

    def next_track(self, auto: bool = False):
        if not self.tracks:
            return
        n = len(self.tracks)
        if auto:
            if self.loop_mode == "repeat_one":
                self.player.stop()
                self.player.setPosition(0)
                self.player.play()
                return
            if self.loop_mode == "loop_all":
                self._load((self.index + 1) % n, True)
            else:
                if self.index + 1 < n:
                    self._load(self.index + 1, True)
                else:
                    self.player.stop()
                    self.player.setPosition(0)
                    self.playStateChanged.emit(self.player.playbackState())
        else:
            self._load((self.index + 1) % n if self.index >= 0 else 0, True)

    def prev_track(self):
        if not self.tracks:
            return
        # 播放超过 3 秒时，上一曲回到本曲开头（听写场景更顺手）
        if self.player.position() > 3000:
            self.stop_segment_loop()
            self.player.setPosition(0)
            return
        n = len(self.tracks)
        self._load((self.index - 1) % n if self.index >= 0 else 0, True)

    def _on_media_status(self, status):
        if status == QMediaPlayer.MediaStatus.EndOfMedia:
            if self.seg_active:
                self.player.setPlaybackRate(self.rate)
                self.player.setPosition(self.seg_start)
                self.player.play()
                return
            self.next_track(auto=True)

    def set_speed(self, rate: float):
        self.rate = max(0.25, min(4.0, round(float(rate), 3)))
        self.player.setPlaybackRate(self.rate)
        self.speedChanged.emit(self.rate)

    def adjust_speed(self, delta: float):
        self.set_speed(round(self.rate + delta, 2))

    def set_volume(self, pct: int):
        self.audio.setVolume(max(0, min(100, pct)) / 100.0)
        self.volumeChanged.emit(pct)

    def set_loop_mode(self, mode: str):
        self.loop_mode = mode
        self.loopModeChanged.emit(mode)

    def cycle_loop_mode(self):
        modes = [m[0] for m in LOOP_MODES]
        self.set_loop_mode(modes[(modes.index(self.loop_mode) + 1) % len(modes)])

    def loop_label(self) -> str:
        return dict(LOOP_MODES).get(self.loop_mode, "顺序播放")

    def seek(self, pos_ms: int):
        dur = int(self.player.duration())
        target = max(0, int(pos_ms))
        if dur > 0:
            target = min(dur, target)
        if self.seg_active and dur > 0 and (target < self.seg_start or target >= self.seg_end):
            self.stop_segment_loop()
        self.player.setPosition(target)

    def seek_relative(self, delta_ms: int):
        dur = int(self.player.duration())
        if dur <= 0:
            return
        if self.seg_active:
            length = self.seg_end - self.seg_start
            start = max(0, min(dur - length, self.seg_start + int(delta_ms)))
            self.seg_start, self.seg_end = start, start + length
            self.segmentLoopChanged.emit()
            self.player.setPosition(start)
            if self.player.playbackState() != QMediaPlayer.PlaybackState.PlayingState:
                self.player.play()
            return
        target = max(0, min(dur, int(self.player.position()) + int(delta_ms)))
        self.player.setPosition(target)

    def adjust_volume(self, delta: int):
        cur = int(round(self.audio.volume() * 100))
        self.set_volume(max(0, min(100, cur + delta)))


# ---------------- 免抢焦点悬浮小窗 ----------------
def make_window_nonactivating(widget: QWidget):
    hwnd = int(widget.winId())
    u32 = ctypes.windll.user32
    u32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
    u32.GetWindowLongW.restype = ctypes.c_long
    u32.SetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_long]
    u32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.UINT]
    GWL_EXSTYLE = -20
    WS_EX_NOACTIVATE = 0x08000000
    WS_EX_TOOLWINDOW = 0x00000080
    style = u32.GetWindowLongW(hwnd, GWL_EXSTYLE)
    u32.SetWindowLongW(hwnd, GWL_EXSTYLE, style | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW)
    # SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE
    u32.SetWindowPos(hwnd, wintypes.HWND(-1), 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010)


class SeekSlider(QSlider):
    """支持点击任意位置跳转、拖动定位、滚轮 ±5 秒的进度条。"""

    seekRequested = Signal(int)

    def __init__(self, orientation=Qt.Orientation.Horizontal, parent=None):
        super().__init__(orientation, parent)
        self._click_dragging = False

    def _value_at(self, x: int) -> int:
        opt = QStyleOptionSlider()
        self.initStyleOption(opt)
        rect = self.style().subControlRect(QStyle.ComplexControl.CC_Slider, opt, QStyle.SubControl.SC_SliderHandle, self)
        span = max(1, self.width() - rect.width())
        pos = max(0, min(span, x - rect.width() // 2))
        return QStyle.sliderValueFromPosition(self.minimum(), self.maximum(), pos, span)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.maximum() > self.minimum():
            self._click_dragging = True
            val = self._value_at(int(event.position().x()))
            self.setSliderDown(True)
            self.setValue(val)
            self.seekRequested.emit(val)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self._click_dragging:
            self.setValue(self._value_at(int(event.position().x())))
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if self._click_dragging and event.button() == Qt.MouseButton.LeftButton:
            self._click_dragging = False
            self.setSliderDown(False)
            val = self._value_at(int(event.position().x()))
            self.setValue(val)
            self.seekRequested.emit(val)
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def wheelEvent(self, event):
        delta = 5000 if event.angleDelta().y() > 0 else -5000
        val = max(self.minimum(), min(self.maximum(), self.value() + delta))
        self.setValue(val)
        self.seekRequested.emit(val)
        event.accept()


class MiniBar(QWidget):
    closedByUser = Signal()

    def __init__(self, controller: PlayerController):
        flags = (
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        super().__init__(None, flags)
        self.controller = controller
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self._drag_pos = None
        self._moved_in_drag = False

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        card = QFrame()
        card.setObjectName("miniCard")
        card.setStyleSheet(
            """
            #miniCard { background: #1f2937; border: 1px solid #374151; border-radius: 12px; }
            QLabel { color: #e5e7eb; font-family: 'Microsoft YaHei UI'; }
            QPushButton { background: #374151; color: #f9fafb; border: none; border-radius: 6px;
                          padding: 5px 9px; font-family: 'Microsoft YaHei UI'; font-size: 12px; }
            QPushButton:hover { background: #4b5563; }
            QPushButton#playBtn { background: #2563eb; font-weight: bold; min-width: 60px; font-size: 13px; }
            QPushButton#playBtn:hover { background: #1d4ed8; }
            QPushButton#loop10Active { background: #d97706; color: white; font-weight: bold; }
            QSlider::groove:horizontal { height: 6px; background: #4b5563; border-radius: 3px; }
            QSlider::sub-page:horizontal { background: #3b82f6; border-radius: 3px; }
            QSlider::handle:horizontal { width: 12px; height: 12px; margin: -4px 0; background: #93c5fd; border: 1px solid #2563eb; border-radius: 6px; }
            """
        )
        root.addWidget(card)
        lay = QVBoxLayout(card)
        lay.setContentsMargins(12, 8, 12, 10)
        lay.setSpacing(7)

        top = QHBoxLayout()
        top.setSpacing(8)
        self.title = QLabel("未播放")
        self.title.setFont(QFont("Microsoft YaHei UI", 10, QFont.Weight.Medium))
        top.addWidget(self.title, 1)
        self.seg_badge = QLabel("")
        self.seg_badge.setStyleSheet("color: #fbbf24; font-size: 11px; font-weight: bold;")
        self.seg_badge.hide()
        top.addWidget(self.seg_badge)
        self.hint = QLabel("可拖动进度 · 点此不打断打字")
        self.hint.setStyleSheet("color: #9ca3af; font-size: 11px;")
        top.addWidget(self.hint)
        close_btn = QPushButton("隐藏")
        close_btn.setToolTip("隐藏悬浮小窗（可用全局热键重新打开）")
        close_btn.clicked.connect(self._hide_self)
        top.addWidget(close_btn)
        lay.addLayout(top)

        bottom = QHBoxLayout()
        bottom.setSpacing(5)
        self.prev_btn = QPushButton("上一曲")
        self.replay_btn = QPushButton("重播")
        self.play_btn = QPushButton("播放")
        self.play_btn.setObjectName("playBtn")
        self.next_btn = QPushButton("下一曲")
        self.back10_btn = QPushButton("-10秒")
        self.forward10_btn = QPushButton("+10秒")
        self.loop10_btn = QPushButton("反复10秒")
        self.loop_btn = QPushButton("顺序播放")
        self.speed_btn = QPushButton("1.00x")
        for b in (self.prev_btn, self.play_btn, self.replay_btn, self.back10_btn, self.forward10_btn, self.loop10_btn, self.next_btn, self.loop_btn, self.speed_btn):
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
        close_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.back10_btn.setToolTip("快退 10 秒；反复10s开启时把循环区间向前平移 10 秒")
        self.forward10_btn.setToolTip("快进 10 秒；反复10s开启时把循环区间向后平移 10 秒")
        self.loop10_btn.setToolTip("循环播放刚才的 10 秒并从头播放该段；再按一次退出反复")
        bottom.addWidget(self.prev_btn)
        bottom.addWidget(self.play_btn)
        bottom.addWidget(self.replay_btn)
        bottom.addWidget(self.back10_btn)
        bottom.addWidget(self.forward10_btn)
        bottom.addWidget(self.loop10_btn)
        bottom.addWidget(self.next_btn)
        bottom.addWidget(self.loop_btn)
        bottom.addWidget(self.speed_btn)
        lay.addLayout(bottom)

        prog_row = QHBoxLayout()
        prog_row.setSpacing(8)
        self.progress = SeekSlider(Qt.Orientation.Horizontal)
        self.progress.setMinimumHeight(24)
        self.progress.setRange(0, 0)
        self.progress.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.progress.setCursor(Qt.CursorShape.PointingHandCursor)
        self.progress.setToolTip("点击跳转，拖动定位，滚轮微调 ±5 秒")
        self.progress.seekRequested.connect(controller.seek)
        self.progress.valueChanged.connect(self._on_slider_preview)
        prog_row.addWidget(self.progress, 1)
        self.time_lbl = QLabel("00:00 / 00:00")
        self.time_lbl.setStyleSheet("font-size: 11px; color: #d1d5db;")
        prog_row.addWidget(self.time_lbl)
        lay.addLayout(prog_row)

        self.prev_btn.clicked.connect(controller.prev_track)
        self.play_btn.clicked.connect(controller.toggle)
        self.replay_btn.clicked.connect(controller.replay)
        self.back10_btn.clicked.connect(lambda: controller.seek_relative(-10000))
        self.forward10_btn.clicked.connect(lambda: controller.seek_relative(10000))
        self.loop10_btn.clicked.connect(lambda: controller.toggle_segment_loop(10))
        self.next_btn.clicked.connect(controller.next_track)
        self.loop_btn.clicked.connect(controller.cycle_loop_mode)
        self.speed_btn.setToolTip("点击切换倍速；右键可选择任意倍速")
        self.speed_btn.clicked.connect(self.cycle_speed)
        self.speed_btn.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.speed_btn.customContextMenuRequested.connect(lambda _: self._show_speed_menu())

        controller.currentChanged.connect(self._on_current)
        controller.playStateChanged.connect(self._on_state)
        controller.speedChanged.connect(self._on_speed)
        controller.loopModeChanged.connect(lambda _: self.loop_btn.setText(controller.loop_label()))
        controller.segmentLoopChanged.connect(self._on_segment_loop)
        controller.player.positionChanged.connect(self._on_pos)
        controller.player.durationChanged.connect(self._on_dur)
        self.loop_btn.setText(controller.loop_label())

        self.resize(860, 126)
        self._sync_all()
        self._on_segment_loop()

    def cycle_speed(self):
        speeds = [s for s in SPEEDS if s >= self.controller.rate - 1e-6 and abs(s - self.controller.rate) > 1e-6]
        nxt = speeds[0] if speeds else SPEEDS[0]
        self.controller.set_speed(nxt)

    def _show_speed_menu(self):
        fg = ctypes.windll.user32.GetForegroundWindow()
        m = QMenu(self)
        m.setWindowFlag(Qt.WindowType.WindowDoesNotAcceptFocus, False)
        for sp in SPEEDS:
            act = QAction(f"{sp:g}x" + ("（标准）" if sp == 1.0 else ""), self)
            act.setCheckable(True)
            act.setChecked(abs(self.controller.rate - sp) < 1e-6)
            act.triggered.connect(lambda checked=False, s=sp: self.controller.set_speed(s))
            m.addAction(act)
        m.exec(self.speed_btn.mapToGlobal(QPoint(0, -m.sizeHint().height() - 4)))
        # 菜单关闭后把前台焦点还给 Excel 等原窗口
        if fg:
            ctypes.windll.user32.SetForegroundWindow(fg)

    def _hide_self(self):
        self.hide()
        self.closedByUser.emit()

    def showEvent(self, event):
        super().showEvent(event)
        make_window_nonactivating(self)

    def _sync_all(self):
        idx = self.controller.index
        if 0 <= idx < len(self.controller.tracks):
            self.title.setText(self.controller.tracks[idx].stem)
            self.title.setToolTip(str(self.controller.tracks[idx]))
        else:
            self.title.setText("就绪 — 按 F9 播放/暂停")
        self._on_state(self.controller.player.playbackState())
        self._on_speed(self.controller.rate)

    def _on_current(self, idx: int):
        if 0 <= idx < len(self.controller.tracks):
            self.title.setText(self.controller.tracks[idx].stem)
            self.title.setToolTip(str(self.controller.tracks[idx]))
        else:
            self.title.setText("未播放")

    def _on_state(self, state):
        playing = state == QMediaPlayer.PlaybackState.PlayingState
        self.play_btn.setText("暂停" if playing else "播放")

    def _on_speed(self, rate: float):
        self.speed_btn.setText(f"{rate:.2f}x")

    def _on_pos(self, pos: int):
        if not self.progress.isSliderDown():
            self.progress.blockSignals(True)
            self.progress.setValue(pos)
            self.progress.blockSignals(False)
            self.time_lbl.setText(f"{fmt_time(pos)} / {fmt_time(self.controller.player.duration())}")

    def _on_slider_preview(self, val: int):
        if self.progress.isSliderDown():
            self.time_lbl.setText(f"{fmt_time(val)} / {fmt_time(self.controller.player.duration())}")

    def _on_segment_loop(self):
        active = self.controller.seg_active
        self.loop10_btn.setObjectName("loop10Active" if active else "")
        self.loop10_btn.style().unpolish(self.loop10_btn)
        self.loop10_btn.style().polish(self.loop10_btn)
        self.loop10_btn.setText("反复中(点击停)" if active else "反复10秒")
        if active:
            self.seg_badge.setText(f"循环区间 {fmt_time(self.controller.seg_start)}–{fmt_time(self.controller.seg_end)}")
            self.seg_badge.show()
        else:
            self.seg_badge.hide()

    def _on_dur(self, dur: int):
        self.progress.setRange(0, max(0, dur))

    def mousePressEvent(self, event):
        # 底部进度条区域（含上下留白）不触发整窗拖动，避免想拖进度却把小窗拖走
        if event.button() == Qt.MouseButton.LeftButton and event.position().y() < self.height() - 44:
            self._drag_pos = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self._drag_pos is not None and (event.buttons() & Qt.MouseButton.LeftButton):
            target = event.globalPosition().toPoint() - self._drag_pos
            scr = QApplication.screenAt(event.globalPosition().toPoint()) or QApplication.primaryScreen()
            g = scr.availableGeometry()
            x = max(g.left(), min(g.right() - self.width() + 1, target.x()))
            y = max(g.top(), min(g.bottom() - self.height() + 1, target.y()))
            self.move(x, y)
            self._moved_in_drag = True
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if self._moved_in_drag:
            QSettings("YasiTools", "ListeningPlayer").setValue("mini_pos", self.pos())
        self._drag_pos = None
        self._moved_in_drag = False
        super().mouseReleaseEvent(event)


# ---------------- 热键设置对话框 ----------------
class HotkeyDialog(QDialog):
    def __init__(self, current: dict, parent=None):
        super().__init__(parent)
        self.setWindowTitle("自定义全局热键（在 Excel 中可用）")
        self.resize(640, 640)
        lay = QVBoxLayout(self)
        tip = QLabel(
            "共 12 项功能均可改键：点击右侧输入框后，直接按下你想用的按键组合即可。\n"
            "默认：F9 播放/暂停、F8 重播、F4 快退10秒、F5 快进10秒、F10 反复刚才10秒、F7/F6 上/下一曲。\n"
            "按键会被播放器接管，不会在 Excel 单元格输入字符。除 F1–F24 外都必须搭配 Ctrl/Alt/Win（防误打字）。\n"
            "不同功能不能设成同一个按键组合；留空可关闭某项热键。保存后若提示被占用请换其它组合。"
        )
        tip.setWordWrap(True)
        tip.setStyleSheet("color:#374151;")
        lay.addWidget(tip)

        self.edits = {}
        tbl = QTableWidget(len(HOTKEY_LABELS), 2)
        tbl.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        tbl.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        tbl.verticalHeader().setVisible(False)
        tbl.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        for row, (key, label) in enumerate(HOTKEY_LABELS.items()):
            tbl.setItem(row, 0, QTableWidgetItem(label))
            edit = QKeySequenceEdit(QKeySequence.fromString(current.get(key, "")))
            edit.setClearButtonEnabled(True)
            tbl.setCellWidget(row, 1, edit)
            self.edits[key] = edit
        lay.addWidget(tbl)

        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        reset_btn = btns.addButton("恢复默认", QDialogButtonBox.ButtonRole.ResetRole)
        reset_btn.clicked.connect(self._reset_defaults)
        btns.accepted.connect(self._validate_and_accept)
        btns.rejected.connect(self.reject)
        lay.addWidget(btns)

    def _reset_defaults(self):
        for k, edit in self.edits.items():
            edit.setKeySequence(QKeySequence.fromString(DEFAULT_HOTKEYS[k]))

    def values(self) -> dict:
        out = {}
        for k, edit in self.edits.items():
            seq = edit.keySequence()
            out[k] = seq.toString(QKeySequence.SequenceFormat.NativeText) if not seq.isEmpty() else ""
        return out

    def _validate_and_accept(self):
        vals = self.values()
        seen = {}
        for action, text in vals.items():
            if not text:
                continue
            parsed, err = parse_hotkey(text)
            if err:
                QMessageBox.warning(self, "热键设置无效", f"{HOTKEY_LABELS[action]}：{text}\n{err}")
                return
            norm = (parsed[0], parsed[1])
            if norm in seen:
                QMessageBox.warning(self, "热键重复", f"“{text}”同时分配给了：\n- {HOTKEY_LABELS[seen[norm]]}\n- {HOTKEY_LABELS[action]}\n请改成不同组合。")
                return
            seen[norm] = action
        self.accept()


# ---------------- 主窗口 ----------------
class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.settings = QSettings("YasiTools", "ListeningPlayer")
        self.controller = PlayerController()
        self.hotkeys = self._load_hotkeys()
        self._quitting = False
        self._tray_tip_shown = False
        self.item_for_path: dict[Path, QTreeWidgetItem] = {}

        self.setWindowTitle(APP_TITLE)
        self.resize(1060, 720)
        self.setAcceptDrops(True)
        self.setWindowIcon(self._make_icon())
        self._build_ui()
        self._build_tray()

        self.mini = MiniBar(self.controller)
        self.mini.closedByUser.connect(self._on_mini_closed)

        self.hk_thread = GlobalHotkeyThread(self)
        self.hk_thread.activated.connect(self._on_hotkey)
        self.hk_thread.registrationResult.connect(self._on_hk_result)
        self.hk_thread.set_hotkeys(self.hotkeys)
        self.hk_thread.start()

        saved_speed = float(self.settings.value("speed", 1.0))
        self.controller.set_speed(saved_speed)
        self.speed_spin.setValue(saved_speed)
        self.controller.set_volume(int(self.settings.value("volume", 85)))
        self.volume_slider.setValue(int(self.settings.value("volume", 85)))
        saved_loop = str(self.settings.value("loop_mode", "repeat_one"))
        if saved_loop not in [m[0] for m in LOOP_MODES]:
            saved_loop = "repeat_one"
        self.controller.set_loop_mode(saved_loop)
        self.loop_combo.blockSignals(True)
        self.loop_combo.setCurrentIndex(max(0, [m[0] for m in LOOP_MODES].index(saved_loop)))
        self.loop_combo.blockSignals(False)

        self.controller.tracksChanged.connect(self._rebuild_tree)
        self.controller.currentChanged.connect(self._on_current_changed)
        self.controller.playStateChanged.connect(self._on_play_state)
        self.controller.speedChanged.connect(self._on_speed_changed)
        self.controller.loopModeChanged.connect(self._on_loop_mode_changed)
        self.controller.notice.connect(lambda s: self.statusBar().showMessage(s, 6000))

        # 首次启动自动导入已下载的音频库
        last_dir = str(self.settings.value("last_dir", ""))
        default_dir = default_audio_dir()
        target = Path(last_dir) if last_dir and Path(last_dir).exists() else default_dir
        if target.exists():
            self.import_folder(target, replace=True, autoplay=False, restore_last=True)
        self.mini.show()
        self._place_mini_default()
        QTimer.singleShot(500, self._sync_speed_buttons)

    def _make_icon(self) -> QIcon:
        pm = QPixmap(64, 64)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setBrush(QColor("#2563eb"))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawRoundedRect(QRect(2, 2, 60, 60), 14, 14)
        p.setBrush(QColor("white"))
        p.drawPolygon([QPoint(25, 17), QPoint(47, 32), QPoint(25, 47)])
        p.end()
        return QIcon(pm)

    def _build_ui(self):
        central = QWidget()
        self.setCentralWidget(central)
        lay = QVBoxLayout(central)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(10)

        banner = QFrame()
        banner.setStyleSheet("QFrame{background:#eff6ff;border:1px solid #bfdbfe;border-radius:8px;} QLabel{border:none;background:transparent;}")
        bl = QHBoxLayout(banner)
        info = QLabel("在 Excel 打字时：按 F9 暂停/继续，F8 重播本曲。悬浮小窗已置顶，鼠标点它也不会打断单元格输入。")
        info.setStyleSheet("color:#1e40af;font-weight:bold;")
        bl.addWidget(info, 1)
        mini_btn = QPushButton("显示 / 隐藏悬浮小窗")
        mini_btn.clicked.connect(self.toggle_mini)
        bl.addWidget(mini_btn)
        hk_btn = QPushButton("修改全局热键…")
        hk_btn.clicked.connect(self.open_hotkey_dialog)
        bl.addWidget(hk_btn)
        lay.addWidget(banner)

        toolbar = QHBoxLayout()
        btn_import = QPushButton("导入文件夹")
        btn_import.setStyleSheet("background:#2563eb;color:white;padding:7px 14px;border-radius:5px;font-weight:bold;")
        btn_import.clicked.connect(lambda: self.choose_folder(replace=True))
        btn_append = QPushButton("追加文件夹")
        btn_append.clicked.connect(lambda: self.choose_folder(replace=False))
        btn_explore = QPushButton("打开音频文件夹")
        btn_explore.clicked.connect(self.open_audio_folder)
        btn_clear = QPushButton("清空列表")
        btn_clear.clicked.connect(lambda: self.controller.set_tracks([]))
        toolbar.addWidget(btn_import)
        toolbar.addWidget(btn_append)
        toolbar.addWidget(btn_explore)
        toolbar.addWidget(btn_clear)
        toolbar.addSpacing(16)
        toolbar.addWidget(QLabel("筛选:"))
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("输入章节或标题关键字（如：横向 3）")
        self.search_edit.setClearButtonEnabled(True)
        self.search_edit.textChanged.connect(self._apply_filter)
        toolbar.addWidget(self.search_edit, 1)
        lay.addLayout(toolbar)

        self.tree = QTreeWidget()
        self.tree.setColumnCount(2)
        self.tree.setHeaderLabels(["音频标题 / 分组", "所在文件夹"])
        self.tree.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.tree.header().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.tree.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.tree.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.tree.setAlternatingRowColors(True)
        self.tree.setUniformRowHeights(True)
        self.tree.itemDoubleClicked.connect(self._on_item_double_clicked)
        self.tree.itemSelectionChanged.connect(self._on_tree_selection)
        lay.addWidget(self.tree, 1)

        self.now_label = QLabel("就绪")
        self.now_label.setFont(QFont("Microsoft YaHei UI", 10, QFont.Weight.Medium))
        self.now_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        lay.addWidget(self.now_label)

        seek_row = QHBoxLayout()
        self.cur_time_lbl = QLabel("00:00")
        self.dur_time_lbl = QLabel("00:00")
        self.seek_slider = SeekSlider(Qt.Orientation.Horizontal)
        self.seek_slider.setRange(0, 0)
        self.seek_slider.seekRequested.connect(self.controller.seek)
        self.seek_slider.valueChanged.connect(lambda v: self.cur_time_lbl.setText(fmt_time(v)) if self.seek_slider.isSliderDown() else None)
        seek_row.addWidget(self.cur_time_lbl)
        seek_row.addWidget(self.seek_slider, 1)
        seek_row.addWidget(self.dur_time_lbl)
        lay.addLayout(seek_row)

        ctrl = QHBoxLayout()
        self.btn_prev = QPushButton("上一曲")
        self.btn_play = QPushButton("播放")
        self.btn_replay = QPushButton("重播本曲")
        self.btn_next = QPushButton("下一曲")
        self.btn_back10 = QPushButton("快退10秒")
        self.btn_forward10 = QPushButton("快进10秒")
        self.btn_loop10 = QPushButton("反复10秒")
        self.btn_loop10.setCheckable(True)
        self.btn_loop10.setStyleSheet("QPushButton:checked{background:#d97706;color:white;font-weight:bold;}")
        for b in (self.btn_prev, self.btn_play, self.btn_replay, self.btn_next, self.btn_back10, self.btn_forward10, self.btn_loop10):
            b.setMinimumHeight(34)
            b.setStyleSheet(b.styleSheet() + "padding:0 10px;")
        self.btn_prev.clicked.connect(self.controller.prev_track)
        self.btn_play.clicked.connect(self.controller.toggle)
        self.btn_replay.clicked.connect(self.controller.replay)
        self.btn_next.clicked.connect(self.controller.next_track)
        self.btn_back10.clicked.connect(lambda: self.controller.seek_relative(-10000))
        self.btn_forward10.clicked.connect(lambda: self.controller.seek_relative(10000))
        self.btn_loop10.clicked.connect(lambda: self.controller.toggle_segment_loop(10))
        self.controller.segmentLoopChanged.connect(self._on_segment_loop_main)
        for b in (self.btn_prev, self.btn_play, self.btn_replay, self.btn_back10, self.btn_forward10, self.btn_loop10, self.btn_next):
            ctrl.addWidget(b)

        ctrl.addSpacing(16)
        ctrl.addWidget(QLabel("循环:"))
        self.loop_combo = QComboBox()
        for key, name in LOOP_MODES:
            self.loop_combo.addItem(name, key)
        self.loop_combo.currentIndexChanged.connect(lambda i: self.controller.set_loop_mode(self.loop_combo.itemData(i)))
        ctrl.addWidget(self.loop_combo)
        ctrl.addStretch(1)
        lay.addLayout(ctrl)

        ctrl2 = QHBoxLayout()
        ctrl2.addWidget(QLabel("倍速:"))
        self.speed_spin = QDoubleSpinBox()
        self.speed_spin.setRange(0.25, 4.0)
        self.speed_spin.setSingleStep(0.05)
        self.speed_spin.setDecimals(2)
        self.speed_spin.setSuffix("x")
        self.speed_spin.valueChanged.connect(self.controller.set_speed)
        ctrl2.addWidget(self.speed_spin)
        for sp in (0.75, 1.0, 1.25, 1.5, 2.0):
            b = QPushButton(f"{sp:g}x")
            b.setCheckable(True)
            b.clicked.connect(lambda checked=False, s=sp: self.controller.set_speed(s))
            b.setProperty("preset_speed", sp)
            ctrl2.addWidget(b)
            if not hasattr(self, "_speed_buttons"):
                self._speed_buttons = []
            self._speed_buttons.append(b)
        ctrl2.addSpacing(20)
        ctrl2.addWidget(QLabel("音量"))
        self.volume_slider = QSlider(Qt.Orientation.Horizontal)
        self.volume_slider.setFixedWidth(120)
        self.volume_slider.setRange(0, 100)
        self.volume_slider.valueChanged.connect(self.controller.set_volume)
        ctrl2.addWidget(self.volume_slider)
        self.controller.volumeChanged.connect(self._sync_volume_slider)
        ctrl2.addStretch(1)
        lay.addLayout(ctrl2)
        self._refresh_shortcut_labels()

        self.hk_status = QLabel("全局热键加载中…")
        self.hk_status.setStyleSheet("color:#4b5563;font-size:12px;")
        lay.addWidget(self.hk_status)
        self.statusBar().showMessage("就绪。支持将文件夹直接拖入列表。", 8000)

        p = self.controller.player
        p.positionChanged.connect(self._on_position)
        p.durationChanged.connect(lambda d: self.seek_slider.setRange(0, max(0, d)))

    def _build_tray(self):
        self.tray = QSystemTrayIcon(self.windowIcon(), self)
        menu = QMenu()
        act_play = QAction("播放 / 暂停 (F9)", self)
        act_play.triggered.connect(self.controller.toggle)
        act_replay = QAction("重播本曲 (F8)", self)
        act_replay.triggered.connect(self.controller.replay)
        act_mini = QAction("显示 / 隐藏悬浮小窗", self)
        act_mini.triggered.connect(self.toggle_mini)
        act_show = QAction("打开主界面", self)
        act_show.triggered.connect(self.show_main)
        act_quit = QAction("退出播放器", self)
        act_quit.triggered.connect(self.quit_app)
        menu.addAction(act_play)
        menu.addAction(act_replay)
        menu.addSeparator()
        menu.addAction(act_mini)
        menu.addAction(act_show)
        menu.addSeparator()
        menu.addAction(act_quit)
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(lambda r: self.show_main() if r == QSystemTrayIcon.ActivationReason.DoubleClick else None)
        self.tray.setToolTip(APP_TITLE)
        self.tray.show()

    def _load_hotkeys(self) -> dict:
        out = dict(DEFAULT_HOTKEYS)
        for k in out:
            v = self.settings.value(f"hotkey/{k}", None)
            if v is not None:
                out[k] = str(v)
        return out

    def _on_hotkey(self, action: str):
        if action == "toggle":
            self.controller.toggle()
        elif action == "replay":
            self.controller.replay()
        elif action == "prev":
            self.controller.prev_track()
        elif action == "next":
            self.controller.next_track()
        elif action == "back10":
            self.controller.seek_relative(-10000)
        elif action == "forward10":
            self.controller.seek_relative(10000)
        elif action == "loop10":
            self.controller.toggle_segment_loop(10)
        elif action == "speed_down":
            self.controller.adjust_speed(-0.1)
            self.statusBar().showMessage(f"当前倍速：{self.controller.rate:g}x", 3000)
        elif action == "speed_up":
            self.controller.adjust_speed(0.1)
            self.statusBar().showMessage(f"当前倍速：{self.controller.rate:g}x", 3000)
        elif action == "vol_up":
            self.controller.adjust_volume(5)
            self.statusBar().showMessage(f"当前音量：{int(round(self.controller.audio.volume()*100))}%", 2500)
        elif action == "vol_down":
            self.controller.adjust_volume(-5)
            self.statusBar().showMessage(f"当前音量：{int(round(self.controller.audio.volume()*100))}%", 2500)
        elif action == "mini_toggle":
            self.toggle_mini()

    def _sync_volume_slider(self, pct: int):
        if self.volume_slider.value() != pct:
            self.volume_slider.blockSignals(True)
            self.volume_slider.setValue(pct)
            self.volume_slider.blockSignals(False)

    def _refresh_shortcut_labels(self):
        hk = self.hotkeys
        self.btn_prev.setText(f"上一曲 ({hk.get('prev','')})")
        self.btn_replay.setText(f"重播 ({hk.get('replay','')})")
        self.btn_next.setText(f"下一曲 ({hk.get('next','')})")
        self.btn_back10.setText(f"快退10s ({hk.get('back10','')})")
        self.btn_forward10.setText(f"快进10s ({hk.get('forward10','')})")
        self.btn_loop10.setText(f"反复10s ({hk.get('loop10','')})")
        self._on_play_state(self.controller.player.playbackState())

    def _on_segment_loop_main(self):
        self.btn_loop10.setChecked(self.controller.seg_active)

    def _on_hk_result(self, ok: list, failed: list):
        active_count = sum(1 for v in self.hotkeys.values() if v)
        if not failed:
            self.hk_status.setText(f"全局热键已生效（{len(ok)}/{active_count}）：在 Excel/WPS 中直接按即可，点上方“修改全局热键…”可改键。")
            self.hk_status.setStyleSheet("color:#047857;font-size:12px;")
        else:
            bad = "、".join(HOTKEY_LABELS[k] for k in failed)
            self.hk_status.setText(f"以下热键未生效（可能被其他软件占用）：{bad}。请点击“修改全局热键”更换。")
            self.hk_status.setStyleSheet("color:#b91c1c;font-size:12px;")

    def open_hotkey_dialog(self):
        dlg = HotkeyDialog(self.hotkeys, self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            vals = dlg.values()
            self.hotkeys.update(vals)
            for k, v in vals.items():
                self.settings.setValue(f"hotkey/{k}", v)
            self.hk_thread.set_hotkeys(self.hotkeys)
            self._refresh_shortcut_labels()

    def toggle_mini(self):
        if self.mini.isVisible():
            self.mini.hide()
        else:
            self.mini.show()

    def _on_mini_closed(self):
        self.statusBar().showMessage(f"悬浮小窗已隐藏，按 {self.hotkeys.get('mini_toggle', 'Ctrl+Alt+M')} 重新打开。", 6000)

    def _place_mini_default(self):
        saved = self.settings.value("mini_pos", None)
        if isinstance(saved, QPoint):
            for scr in QApplication.screens():
                g = scr.availableGeometry()
                if g.contains(saved) and g.contains(saved + QPoint(self.mini.width() - 20, self.mini.height() - 20)):
                    self.mini.move(saved)
                    return
        scr = QApplication.primaryScreen().availableGeometry()
        self.mini.move(scr.right() - self.mini.width() - 28, scr.bottom() - self.mini.height() - 40)

    def show_main(self):
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def quit_app(self):
        self._quitting = True
        self.hk_thread.stop()
        self.tray.hide()
        self.mini.close()
        self.close()
        QApplication.instance().quit()

    def closeEvent(self, event):
        self.close_settings()
        if self._quitting:
            event.accept()
            return
        # 主窗口关闭即收起到托盘，不中断播放，也不误退出
        event.ignore()
        self.hide()
        if not self._tray_tip_shown:
            self._tray_tip_shown = True
            try:
                self.tray.showMessage(
                    "播放器仍在后台运行",
                    "音频继续播放；按 F9 暂停/继续，双击托盘图标打开主界面。",
                    QSystemTrayIcon.MessageIcon.Information,
                    4000,
                )
            except Exception:
                pass

    # 拖拽导入文件夹/文件
    def dragEnterEvent(self, event: QDragEnterEvent):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event: QDropEvent):
        paths = [Path(u.toLocalFile()) for u in event.mimeData().urls() if u.isLocalFile()]
        folders = [p for p in paths if p.is_dir()]
        files = [p for p in paths if p.is_file() and p.suffix.lower() in AUDIO_EXTS]
        append = bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
        if folders:
            for i, f in enumerate(folders):
                self.import_folder(f, replace=(not append and i == 0), autoplay=False)
        elif files:
            existing = [] if not append else list(self.controller.tracks)
            self._set_merged(existing, files)
        event.acceptProposedAction()

    def choose_folder(self, replace: bool = True):
        start = str(default_audio_dir() if default_audio_dir().exists() else Path.home())
        folder = QFileDialog.getExistingDirectory(self, "选择音频文件夹", start)
        if folder:
            self.import_folder(Path(folder), replace=replace)

    def open_audio_folder(self):
        d = default_audio_dir()
        if d.exists():
            os.startfile(str(d))

    def import_folder(self, folder: Path, replace: bool = True, autoplay: bool = False, restore_last: bool = False):
        files = [p for p in folder.rglob("*") if p.is_file() and p.suffix.lower() in AUDIO_EXTS]
        files.sort(key=lambda p: natural_key(str(p.relative_to(folder))))
        if replace:
            self.controller.set_tracks(files, autoplay=autoplay)
            self.search_edit.clear()
            self.statusBar().showMessage(f"已导入 {len(files)} 个音频：{folder}", 8000)
            self.settings.setValue("last_dir", str(folder))
        else:
            self._set_merged(list(self.controller.tracks), files)
        if restore_last and self.tracks_paths():
            last_file = str(self.settings.value("last_track", ""))
            paths = self.tracks_paths()
            if last_file and Path(last_file) in paths:
                idx = paths.index(Path(last_file))
                self.controller._load(idx, False)

    def tracks_paths(self) -> list[Path]:
        return list(self.controller.tracks)

    def _set_merged(self, existing: list[Path], new_files: list[Path]):
        seen = {str(p.resolve()).lower() for p in existing}
        merged = list(existing)
        for p in new_files:
            k = str(p.resolve()).lower()
            if k not in seen:
                seen.add(k)
                merged.append(p)
        # 合并后保持按目录自然顺序，便于连续听
        merged.sort(key=lambda p: natural_key(str(p)))
        self.controller.set_tracks(merged, autoplay=False)

    def _rebuild_tree(self):
        self.tree.clear()
        self.item_for_path.clear()
        tracks = self.controller.tracks
        if not tracks:
            self.now_label.setText("列表为空 — 点击“导入文件夹”或把文件夹拖进来")
            return
        try:
            common = Path(os.path.commonpath([str(p.parent) for p in tracks]))
        except ValueError:
            common = tracks[0].parent
        group_items: dict[str, QTreeWidgetItem] = {}
        for p in tracks:
            try:
                rel_parent = str(p.parent.relative_to(common))
            except ValueError:
                rel_parent = str(p.parent)
            parts = [] if rel_parent == "." else rel_parent.split(os.sep)
            parent_widget = self.tree
            prefix = ""
            for part in parts:
                prefix = f"{prefix}/{part}" if prefix else part
                if prefix not in group_items:
                    item = QTreeWidgetItem(parent_widget)
                    item.setText(0, part)
                    item.setData(0, Qt.ItemDataRole.UserRole + 1, "group")
                    f = item.font(0)
                    f.setBold(True)
                    item.setFont(0, f)
                    group_items[prefix] = item
                parent_widget = group_items[prefix]
            leaf = QTreeWidgetItem(parent_widget)
            leaf.setText(0, p.stem)
            leaf.setText(1, rel_parent if rel_parent != "." else "")
            leaf.setData(0, Qt.ItemDataRole.UserRole, str(p))
            self.item_for_path[p] = leaf
        self.tree.expandToDepth(0)
        self._apply_filter(self.search_edit.text())

    def _apply_filter(self, text: str):
        terms = text.lower().split()
        def match_item(item: QTreeWidgetItem) -> bool:
            hay = (item.text(0) + " " + item.text(1)).lower()
            return all(t in hay for t in terms)

        def walk(item: QTreeWidgetItem):
            children = [item.child(i) for i in range(item.childCount())]
            for c in children:
                walk(c)
            is_group = item.data(0, Qt.ItemDataRole.UserRole + 1) == "group"
            if is_group:
                any_visible = any(not item.child(i).isHidden() for i in range(item.childCount()))
                item.setHidden(bool(terms) and not (any_visible or match_item(item)))
            else:
                item.setHidden(bool(terms) and not match_item(item))

        for i in range(self.tree.topLevelItemCount()):
            walk(self.tree.topLevelItem(i))

    def _on_item_double_clicked(self, item: QTreeWidgetItem, col: int):
        path_str = item.data(0, Qt.ItemDataRole.UserRole)
        if path_str:
            self.controller.play_path(Path(path_str))

    def _on_tree_selection(self):
        items = self.tree.selectedItems()
        if not items:
            return
        path_str = items[0].data(0, Qt.ItemDataRole.UserRole)
        if path_str:
            try:
                self._selected_index = self.controller.tracks.index(Path(path_str))
            except ValueError:
                self._selected_index = -1

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Return or event.key() == Qt.Key.Key_Enter:
            idx = getattr(self, "_selected_index", -1)
            if 0 <= idx < len(self.controller.tracks):
                self.controller._load(idx, True)
                return
        if event.key() == Qt.Key.Key_Delete and self.tree.hasFocus():
            idxs = []
            for it in self.tree.selectedItems():
                ps = it.data(0, Qt.ItemDataRole.UserRole)
                if ps and Path(ps) in self.controller.tracks:
                    idxs.append(self.controller.tracks.index(Path(ps)))
            if idxs:
                new_list = [p for i, p in enumerate(self.controller.tracks) if i not in set(idxs)]
                self.controller.set_tracks(new_list)
                return
        super().keyPressEvent(event)

    def _on_current_changed(self, idx: int):
        p = self.controller.tracks[idx] if 0 <= idx < len(self.controller.tracks) else None
        if p:
            self.now_label.setText(f"正在播放：{p.stem}\n位置：{p.parent}")
            self.settings.setValue("last_track", str(p))
            item = self.item_for_path.get(p)
            if item:
                self.tree.blockSignals(True)
                self.tree.clearSelection()
                item.setSelected(True)
                self.tree.blockSignals(False)
                self.tree.scrollToItem(item, QAbstractItemView.ScrollHint.PositionAtCenter)
        else:
            self.now_label.setText("未选择音频")
        self._highlight_current_row()

    def _highlight_current_row(self):
        p = self.controller.tracks[self.controller.index] if 0 <= self.controller.index < len(self.controller.tracks) else None

        def walk(it: QTreeWidgetItem):
            ps = it.data(0, Qt.ItemDataRole.UserRole)
            f = it.font(0)
            f.setBold(bool(p and ps == str(p)))
            it.setFont(0, f)
            it.setBackground(0, QColor("#dbeafe") if (p and ps == str(p)) else QColor(0, 0, 0, 0))
            for i in range(it.childCount()):
                walk(it.child(i))

        for i in range(self.tree.topLevelItemCount()):
            walk(self.tree.topLevelItem(i))

    def _on_play_state(self, state):
        playing = state == QMediaPlayer.PlaybackState.PlayingState
        hk = self.hotkeys.get("toggle", "F9")
        self.btn_play.setText(f"暂停 ({hk})" if playing else f"播放 ({hk})")
        self._highlight_current_row()

    def _on_speed_changed(self, rate: float):
        if abs(self.speed_spin.value() - rate) > 1e-6:
            self.speed_spin.blockSignals(True)
            self.speed_spin.setValue(rate)
            self.speed_spin.blockSignals(False)
        for b in getattr(self, "_speed_buttons", []):
            b.setChecked(abs(float(b.property("preset_speed")) - rate) < 1e-6)

    def _sync_speed_buttons(self):
        self._on_speed_changed(self.controller.rate)

    def _on_loop_mode_changed(self, mode: str):
        idx = [m[0] for m in LOOP_MODES].index(mode)
        self.loop_combo.blockSignals(True)
        self.loop_combo.setCurrentIndex(idx)
        self.loop_combo.blockSignals(False)

    def _on_position(self, pos: int):
        if not self.seek_slider.isSliderDown():
            self.seek_slider.blockSignals(True)
            self.seek_slider.setValue(pos)
            self.seek_slider.blockSignals(False)
        self.cur_time_lbl.setText(fmt_time(pos))
        self.dur_time_lbl.setText(fmt_time(self.controller.player.duration()))

    def close_settings(self):
        self.settings.setValue("speed", self.controller.rate)
        self.settings.setValue("volume", int(round(self.controller.audio.volume() * 100)))
        self.settings.setValue("loop_mode", self.controller.loop_mode)
        self.settings.sync()

    def cleanup(self):
        self.close_settings()
        self.hk_thread.stop()


def main():
    from PySide6.QtNetwork import QLocalServer, QLocalSocket

    QApplication.setOrganizationName("YasiTools")
    QApplication.setApplicationName("ListeningPlayer")
    app = QApplication(sys.argv)

    # 单实例保护：重复双击只唤出已在运行的播放器，避免多个实例互相抢热键
    server_name = "YasiListeningPlayerSingleInstance"
    probe = QLocalSocket()
    probe.connectToServer(server_name)
    if probe.waitForConnected(300):
        probe.write(b"SHOW")
        probe.flush()
        probe.waitForBytesWritten(300)
        sys.exit(0)
    probe.abort()
    QLocalServer.removeServer(server_name)
    server = QLocalServer(app)
    server.listen(server_name)

    app.setQuitOnLastWindowClosed(False)
    font = QFont("Microsoft YaHei UI", 9)
    app.setFont(font)
    w = MainWindow()

    def on_second_instance():
        while server.hasPendingConnections():
            c = server.nextPendingConnection()
            c.waitForReadyRead(100)
            c.readAll()
            c.disconnectFromServer()
            c.deleteLater()
        w.show_main()
        w.mini.show()

    server.newConnection.connect(on_second_instance)
    app.aboutToQuit.connect(w.cleanup)
    w.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
