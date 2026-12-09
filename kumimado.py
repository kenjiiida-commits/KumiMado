#!/usr/bin/env python3
"""くみ窓（KumiMado）― パソコンの中身を日本語で見るソフト

第5段階：管理者権限での詳細表示・レポートの書き出し
作者：飯田顕治　ライセンス：MIT
"""

import sys
import threading

from collections import deque

import csv
import json
import os
import shutil
import subprocess
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QObject, QPoint, QPointF, QProcess, QRectF, QSettings, QStandardPaths, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QActionGroup, QBrush, QColor, QDesktopServices, QFont, QGuiApplication, QIcon, QPalette, QPainter, QImage, QPainterPath, QPen, QPixmap, QRegion
from PySide6.QtWidgets import (
    QApplication, QDialog, QFileDialog, QListWidget, QListWidgetItem, QScrollArea, QStackedWidget, QInputDialog, QMenu, QMessageBox, QSpinBox, QSystemTrayIcon, QCheckBox, QComboBox, QGridLayout, QGroupBox, QHBoxLayout, QHeaderView,
    QAbstractItemView, QLabel, QLineEdit, QProgressBar, QPushButton, QTableWidget,
    QTableWidgetItem, QTabWidget, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget,
)

import admin
import battery
import card
import checkup
import devices
import display
import history
import parts
import support
import report
import sysinfo

APP_NAME = "くみ窓"
APP_VERSION = "0.10.0"
LABEL_WIDTH = 160

# ------------------------------------------------------------
# 配色（明るい／暗い）
# ------------------------------------------------------------

LIGHT = {
    "border": "#9fb3c8", "title": "#1f4e79", "field_bg": "#f4f8fc", "field_border": "#c8d6e5",
    "text": "#102a43", "note": "#52606d", "grid": "#d9e2ec", "muted": "#9aa5b1",
    "accent": "#4a90d9", "line": "#2f80ed", "red": "#d64545", "orange": "#c27c0e",
    "green": "#2e7d32", "highlight_bg": "#fff4d6",
}
DARK = {
    "border": "#4a5a6a", "title": "#8cc4ff", "field_bg": "#1e2730", "field_border": "#3a4652",
    "text": "#e4ecf4", "note": "#9aa8b6", "grid": "#34404c", "muted": "#6b7785",
    "accent": "#4a90d9", "line": "#5aa2ff", "red": "#ff6b6b", "orange": "#f0a640",
    "green": "#5cc46a", "highlight_bg": "#4a3d1a",
}
C = dict(LIGHT)  # 今使っている配色（起動時に決める）


def make_style():
    return f"""
QGroupBox {{
    font-weight: bold;
    border: 1px solid {C['border']};
    border-radius: 6px;
    margin-top: 10px;
    padding-top: 6px;
}}
QGroupBox::title {{
    subcontrol-origin: margin;
    left: 10px;
    padding: 0 4px;
    color: {C['title']};
}}
QLineEdit[readOnly="true"] {{
    background: {C['field_bg']};
    border: 1px solid {C['field_border']};
    border-radius: 3px;
    padding: 2px 4px;
    color: {C['text']};
}}
QProgressBar {{
    border: 1px solid {C['border']};
    border-radius: 3px;
    text-align: center;
    height: 18px;
}}
QProgressBar::chunk {{ background: {C['accent']}; }}
"""


STYLE = make_style()


def system_prefers_dark():
    """Ubuntu（GNOME）が暗い配色かどうか"""
    try:
        hints = QApplication.styleHints()
        if hasattr(hints, "colorScheme") and hints.colorScheme() == Qt.ColorScheme.Dark:
            return True
    except Exception:
        pass
    if shutil.which("gsettings"):
        try:
            out = subprocess.run(["gsettings", "get", "org.gnome.desktop.interface", "color-scheme"],
                                 capture_output=True, text=True, timeout=3).stdout
            return "dark" in out
        except (OSError, subprocess.SubprocessError):
            pass
    return False


def apply_theme(app, mode):
    """mode：auto（Ubuntuに合わせる）／light／dark"""
    dark = system_prefers_dark() if mode == "auto" else mode == "dark"
    C.clear()
    C.update(DARK if dark else LIGHT)
    if dark:
        pal = QPalette()
        base, window, text = QColor("#161b21"), QColor("#1f262e"), QColor(C["text"])
        for role, color in ((QPalette.Window, window), (QPalette.WindowText, text),
                            (QPalette.Base, base), (QPalette.AlternateBase, window),
                            (QPalette.Text, text), (QPalette.Button, QColor("#28313b")),
                            (QPalette.ButtonText, text), (QPalette.ToolTipBase, window),
                            (QPalette.ToolTipText, text), (QPalette.PlaceholderText, QColor(C["muted"])),
                            (QPalette.Highlight, QColor("#2f6fb0")),
                            (QPalette.HighlightedText, QColor("#ffffff")),
                            (QPalette.Link, QColor(C["line"]))):
            pal.setColor(role, color)
        pal.setColor(QPalette.Disabled, QPalette.Text, QColor(C["muted"]))
        pal.setColor(QPalette.Disabled, QPalette.ButtonText, QColor(C["muted"]))
        app.setPalette(pal)
    else:
        app.setPalette(app.style().standardPalette())
    app.setStyleSheet(make_style())
    return dark


class InfoGroup(QGroupBox):
    """「項目名：値」を縦に並べる枠。値は選択してコピーできる。"""

    def __init__(self, title, rows):
        super().__init__(title)
        self.fields = {}
        grid = QGridLayout(self)
        grid.setColumnStretch(1, 1)
        grid.setVerticalSpacing(4)
        for row, (key, label) in enumerate(rows):
            name = QLabel(label)
            name.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            name.setMinimumWidth(LABEL_WIDTH)  # 枠をまたいで項目名の幅をそろえる
            value = QLineEdit()
            value.setReadOnly(True)
            grid.addWidget(name, row, 0)
            grid.addWidget(value, row, 1)
            self.fields[key] = value

    def set(self, key, text):
        field = self.fields[key]
        field.setText(str(text))
        field.setCursorPosition(0)  # 長い文字は先頭から見えるように


def bar_label(text):
    label = QLabel(text)
    label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
    label.setMinimumWidth(LABEL_WIDTH)
    return label


def usage_bar():
    bar = QProgressBar()
    bar.setRange(0, 100)
    bar.setFormat("%p %")
    return bar


# ------------------------------------------------------------
# くみ窓オリジナルのCPUマーク（メーカーのロゴは使わない）
# ------------------------------------------------------------

import re as _re

# シリーズの格ごとの色（メーカーの色ではなく、くみ窓が決めた色）
_TIER_COLORS = {
    "3": ("#2a9d8f", "#d8f3ef"),
    "5": ("#3a6ea5", "#dceaf7"),
    "7": ("#7b4fb5", "#ece3f8"),
    "9": ("#c8892b", "#fbeedb"),
}


def cpu_tier(name):
    """CPU名からシリーズの格（3/5/7/9）を取り出す。分からなければ None。"""
    for pattern in (r"\bRyzen\s+(?:AI\s+)?(\d)\b", r"\bCore\s*(?:\(TM\)\s*)?i(\d)\b",
                    r"\bCore\s*(?:\(TM\)\s*)?Ultra\s+(\d)\b", r"\bCore\s+(\d)\b"):
        m = _re.search(pattern, name, _re.IGNORECASE)
        if m and m.group(1) in _TIER_COLORS:
            return m.group(1)
    return None


class CpuBadge(QWidget):
    """CPUチップの絵に、格とコア数を書いたマーク"""

    def __init__(self, name, cores, threads):
        super().__init__()
        self.setFixedSize(132, 132)
        self.tier = cpu_tier(name)
        self.cores = cores
        self.threads = threads
        self.x3d = "X3D" in name.upper()
        self.setToolTip("くみ窓オリジナルのマークです（数字はシリーズの格：3・5・7・9）")

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        dark, light = _TIER_COLORS.get(self.tier, ("#52606d", "#e4e7eb"))
        dark, light = QColor(dark), QColor(light)

        # 足（ピン）
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#9aa5b1"))
        for i in range(5):
            o = 28 + i * 17
            for rect in ((o, 4, 8, 14), (o, 114, 8, 14), (4, o, 14, 8), (114, o, 14, 8)):
                p.drawRoundedRect(QRectF(*rect), 2, 2)

        # 本体
        body = QRectF(16, 16, 100, 100)
        p.setBrush(dark)
        p.drawRoundedRect(body, 12, 12)
        p.setBrush(light)
        inner = body.adjusted(8, 8, -8, -8)
        p.drawRoundedRect(inner, 8, 8)

        # 格の数字
        p.setPen(dark)
        big = QFont(self.font())
        big.setPointSize(30 if self.tier else 18)
        big.setBold(True)
        p.setFont(big)
        p.drawText(QRectF(inner.left(), inner.top() + 2, inner.width(), 48),
                   Qt.AlignCenter, self.tier or "CPU")

        # コア数・スレッド数
        small = QFont(self.font())
        small.setPointSize(9)
        small.setBold(True)
        p.setFont(small)
        p.drawText(QRectF(inner.left(), inner.top() + 50, inner.width(), 18),
                   Qt.AlignCenter, f"{self.cores}コア")
        p.drawText(QRectF(inner.left(), inner.top() + 66, inner.width(), 18),
                   Qt.AlignCenter, f"{self.threads}スレッド")

        # 3D V-Cache 付きなら、右上に小さな札
        if self.x3d:
            tag = QRectF(78, 10, 46, 20)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor("#d64545"))
            p.drawRoundedRect(tag, 6, 6)
            p.setPen(QColor("white"))
            tiny = QFont(self.font())
            tiny.setPointSize(8)
            tiny.setBold(True)
            p.setFont(tiny)
            p.drawText(tag, Qt.AlignCenter, "X3D")


# ------------------------------------------------------------
# CPU タブ
# ------------------------------------------------------------

class CpuTab(QWidget):
    def __init__(self):
        super().__init__()
        layout = QVBoxLayout(self)

        self.proc = InfoGroup("プロセッサー", [
            ("name", "名前"), ("vendor", "メーカー"), ("arch", "アーキテクチャ"),
            ("fms", "識別番号"), ("microcode", "マイクロコード"),
            ("cores", "コア数"), ("threads", "スレッド数"),
        ])
        top = QHBoxLayout()
        top.addWidget(self.proc, 1)
        static = sysinfo.cpu_static()
        num = lambda text: _re.sub(r"\D", "", text) or "?"
        self.badge = CpuBadge(static["name"], num(static["cores"]), num(static["threads"]))
        top.addWidget(self.badge, 0, Qt.AlignTop)
        layout.addLayout(top)

        self.clock = InfoGroup("クロック（1秒ごとに更新）", [
            ("avg", "今の速さ（平均）"), ("top", "今の速さ（最速コア）"),
            ("max", "最大"), ("min", "最小"), ("driver", "制御ドライバ"),
        ])
        usage_row = QHBoxLayout()
        usage_row.addWidget(bar_label("CPU使用率"))
        self.usage = usage_bar()
        usage_row.addWidget(self.usage, 1)
        self.clock.layout().addLayout(usage_row, len(self.clock.fields), 0, 1, 2)
        layout.addWidget(self.clock)

        self.cache = InfoGroup("キャッシュ", [
            ("L1データ", "L1データ"), ("L1命令", "L1命令"), ("L2", "L2"), ("L3", "L3"),
        ])
        layout.addWidget(self.cache)

        inst_group = QGroupBox("対応している命令")
        inst_layout = QVBoxLayout(inst_group)
        self.instructions = QLabel()
        self.instructions.setWordWrap(True)
        self.instructions.setTextInteractionFlags(Qt.TextSelectableByMouse)
        inst_layout.addWidget(self.instructions)
        layout.addWidget(inst_group)
        layout.addStretch(1)

        self._last_stat = sysinfo.cpu_usage_sample()
        self.load_static()
        self.refresh()

    def load_static(self):
        info = sysinfo.cpu_static()
        for key in self.proc.fields:
            self.proc.set(key, info[key])
        self.clock.set("max", info["max_clock"])
        self.clock.set("min", info["min_clock"])
        self.clock.set("driver", info["driver"])
        for key in self.cache.fields:
            self.cache.set(key, info["caches"].get(key, "なし"))
        self.instructions.setText("、".join(info["instructions"]) or sysinfo.UNKNOWN)

    def refresh(self):
        clocks = sysinfo.cpu_clocks()
        if clocks:
            avg, top = clocks
            self.clock.set("avg", f"{avg:.0f} MHz")
            self.clock.set("top", f"{top:.0f} MHz")
        else:
            self.clock.set("avg", sysinfo.UNKNOWN)
            self.clock.set("top", sysinfo.UNKNOWN)

        total, idle = sysinfo.cpu_usage_sample()
        last_total, last_idle = self._last_stat
        self._last_stat = (total, idle)
        diff = total - last_total
        if diff > 0:
            self.usage.setValue(round(100 * (1 - (idle - last_idle) / diff)))


# ------------------------------------------------------------
# マザーボード タブ
# ------------------------------------------------------------

class BoardTab(QWidget):
    def __init__(self):
        super().__init__()
        layout = QVBoxLayout(self)
        info = sysinfo.board_info()

        groups = [
            ("マザーボード", [("board_vendor", "メーカー"), ("board_name", "型番"),
                             ("board_version", "バージョン")]),
            ("BIOS（UEFI）", [("bios_vendor", "メーカー"), ("bios_version", "バージョン"),
                              ("bios_date", "日付")]),
            ("パソコン本体", [("sys_vendor", "メーカー"), ("product_name", "製品名"),
                             ("chassis", "ケースの形")]),
            ("OS", [("os", "OS"), ("kernel", "カーネル")]),
        ]
        for title, rows in groups:
            group = InfoGroup(title, rows)
            for key, _ in rows:
                group.set(key, info[key])
            layout.addWidget(group)

        note = QLabel("※ 自作PCでは「パソコン本体」が（未設定）になるのが普通です。")
        note.setWordWrap(True)
        note.setStyleSheet(f"color: {C['note']};")
        layout.addWidget(note)

        # BIOS更新の案内（メーカーのページを開くだけ。くみ窓が勝手に更新することはない）
        vendor, model = info["board_vendor"], info["board_name"]
        if info["product_name"] and "未設定" not in info["product_name"] and "To Be Filled" not in info["product_name"]:
            if not model or "未設定" in model:
                vendor, model = info["sys_vendor"], info["product_name"]
        _site, maker = support.vendor_site(vendor)
        unknown = not vendor or not model or "取得できません" in vendor + model
        bios_row = QHBoxLayout()
        bios_button = QPushButton(f"{maker}のBIOSのページを探す")
        bios_button.setToolTip("ブラウザで、このマザーボード（パソコン）のBIOSのページを探します")
        bios_button.clicked.connect(lambda: self.open_bios_page(vendor, model))
        bios_row.addWidget(bios_button)
        bios_row.addStretch(1)
        if not unknown:
            layout.addLayout(bios_row)
        layout.addStretch(1)

    def open_bios_page(self, vendor, model):
        answer = QMessageBox.question(
            self, "BIOSの更新について",
            support.BIOS_CAUTION + "\n\nブラウザでBIOSのページを探しますか？")
        if answer == QMessageBox.Yes:
            QDesktopServices.openUrl(QUrl(support.bios_support_url(vendor, model)))


# ------------------------------------------------------------
# 管理者権限で詳細を読む係（パスワードは1回だけ）
# ------------------------------------------------------------

class AdminReader(QObject):
    """pkexec で kumimado_helper.py を動かし、結果を全部のタブに配る"""
    finished = Signal(object, str)   # (結果の辞書 または None, エラーの説明)

    def __init__(self):
        super().__init__()
        self.result = None
        self.process = None

    def start(self):
        if self.process is not None:
            return  # もう読んでいる最中
        command = admin.helper_command()
        if command is None:
            self.finished.emit(None, "pkexec が見つからないため、管理者権限で読めません。")
            return
        self.process = QProcess(self)
        self.process.finished.connect(self._done)
        self.process.start(command[0], command[1:])

    def _done(self, code, _status):
        out = bytes(self.process.readAllStandardOutput()).decode("utf-8", "replace")
        self.process = None
        if code in (126, 127) and not out:
            self.finished.emit(None, "パスワードの入力が取り消されました。")
            return
        try:
            self.result = json.loads(out)
        except ValueError:
            self.finished.emit(None, f"詳細を読めませんでした（終了コード {code}）。")
            return
        self.finished.emit(self.result, "")


def admin_button(text):
    button = QPushButton(text)
    button.setToolTip("パスワードを入れると、管理者権限で詳しい情報を読みます（読むだけで、何も変更しません）。")
    return button


# ------------------------------------------------------------
# メモリ タブ
# ------------------------------------------------------------

class MemoryTab(QWidget):
    def __init__(self):
        super().__init__()
        layout = QVBoxLayout(self)

        self.mem = InfoGroup("メモリ（1秒ごとに更新）", [
            ("total", "合計"), ("used", "使用中"), ("available", "まだ使える量"),
            ("cached", "キャッシュ"),
        ])
        row = QHBoxLayout()
        row.addWidget(bar_label("使用率"))
        self.mem_bar = usage_bar()
        row.addWidget(self.mem_bar, 1)
        self.mem.layout().addLayout(row, len(self.mem.fields), 0, 1, 2)
        layout.addWidget(self.mem)

        self.swap = InfoGroup("スワップ（メモリが足りないときに使うSSD上の領域）", [
            ("swap_total", "合計"), ("swap_used", "使用中"),
        ])
        layout.addWidget(self.swap)

        inner = QTabWidget()

        # メモリを多く使っているソフト
        top_page = QWidget()
        top_layout = QVBoxLayout(top_page)
        self.top_tree = QTreeWidget()
        self.top_tree.setHeaderLabels(["順位", "ソフト", "メモリ", "GPU用（共有）", "合計"])
        self.top_tree.setRootIsDecorated(False)
        self.top_tree.header().setSectionResizeMode(QHeaderView.ResizeToContents)
        self.top_tree.header().setSectionResizeMode(1, QHeaderView.Stretch)
        self.top_tree.header().setStretchLastSection(False)
        self.top_tree.setMinimumHeight(150)
        top_layout.addWidget(self.top_tree)
        top_layout.addWidget(note_label(
            "※ 2秒ごとに更新。同じ名前のソフトはまとめて数えます。「GPU用（共有）」は、"
            "内蔵GPUで動かすLLMなどがメインメモリから借りている分です。合計は目安です。"))
        inner.addTab(top_page, "メモリを使っているソフト")

        slots = QWidget()
        slots_layout = QVBoxLayout(slots)
        row = QHBoxLayout()
        self.slot_msg = note_label("メモリの規格（DDR5など）・速度・メーカーは、管理者権限がないと読めません。")
        row.addWidget(self.slot_msg, 1)
        self.slot_button = admin_button("詳細を読む（パスワード）")
        row.addWidget(self.slot_button)
        slots_layout.addLayout(row)
        self.slot_tree = QTreeWidget()
        self.slot_tree.setHeaderLabels(["スロット", "容量", "規格", "定格の速度", "今の速度",
                                        "メーカー", "型番"])
        self.slot_tree.setRootIsDecorated(False)
        self.slot_tree.header().setSectionResizeMode(QHeaderView.ResizeToContents)
        self.slot_tree.setMinimumHeight(120)
        self.slot_tree.hide()
        slots_layout.addWidget(self.slot_tree)
        inner.addTab(slots, "スロット（挿さっているメモリ）")
        self.inner = inner
        layout.addWidget(inner, 1)
        self._tick = 0

        explain = QLabel("※ 表示される合計は、内蔵GPUやシステムが先に確保した分を除いた量なので、"
                         "挿したメモリより少し少なく見えます。")
        explain.setWordWrap(True)
        explain.setStyleSheet(f"color: {C['note']};")
        layout.addWidget(explain)
        layout.addStretch(1)
        self.refresh()

    def show_admin(self, result, error):
        if result is None:
            self.slot_msg.setText(error)
            return
        mem = result.get("memory", {})
        if mem.get("error"):
            self.slot_msg.setText(mem["error"])
            return
        slots = mem.get("slots", [])
        if not slots:
            self.slot_msg.setText("メモリのスロット情報が見つかりませんでした（仮想マシンなどでは読めません）。")
            return
        used = [x for x in slots if x["installed"]]
        self.slot_tree.clear()
        for x in slots:
            name = x["locator"] + (f"（{x['bank']}）" if x["bank"] else "")
            if x["installed"]:
                QTreeWidgetItem(self.slot_tree, [name, x["size"], x["type"], x["speed"],
                                                 x["configured"], x["manufacturer"], x["part"]])
            else:
                QTreeWidgetItem(self.slot_tree, [name, "空き", "", "", "", "", ""])
        self.slot_tree.show()
        self.inner.setCurrentIndex(1)
        text = f"スロット {len(slots)} 本のうち {len(used)} 本に挿さっています。"
        if mem.get("max_capacity"):
            text += f"このマザーボードは最大 {mem['max_capacity']} まで載せられます。"
        slow = [x for x in used if x["speed"] and x["configured"] and x["speed"] != x["configured"]]
        if slow:
            text += ("「今の速度」が「定格の速度」より遅いメモリがあります。"
                     "CPUが公式に対応している速度に合わせて下げられていることが多く、故障ではありません。"
                     "BIOSでEXPO（XMP）を有効にすると速くなることがありますが、"
                     "メーカー保証の対象外になる設定（オーバークロック）です。")
        self.slot_msg.setText(text)
        self.slot_button.setText("読み直す")

    def refresh_top(self):
        gb = lambda kb: f"{kb / 1024 / 1024:.1f} GB" if kb >= 1024 * 1024 else f"{kb / 1024:.0f} MB"
        self.top_tree.clear()
        for rank, g in enumerate(sysinfo.top_memory(5), start=1):
            name = g["name"] + (f"（{g['procs']}個）" if g["procs"] > 1 else "")
            item = QTreeWidgetItem(self.top_tree, [str(rank), name, gb(g["ram_kb"]),
                                                   gb(g["gpu_kb"]) if g["gpu_kb"] else "―",
                                                   gb(g["total_kb"])])
            for col in (0, 2, 3, 4):
                item.setTextAlignment(col, Qt.AlignRight | Qt.AlignVCenter)

    def refresh(self):
        self._tick += 1
        if self._tick % 2 == 1:
            self.refresh_top()
        m = sysinfo.memory_info()
        gb = sysinfo.format_gb
        self.mem.set("total", gb(m["total"]))
        self.mem.set("used", gb(m["used"]))
        self.mem.set("available", gb(m["available"]))
        self.mem.set("cached", gb(m["cached"]))
        if m["total"]:
            self.mem_bar.setValue(round(100 * m["used"] / m["total"]))
        if m["swap_total"]:
            self.swap.set("swap_total", gb(m["swap_total"]))
            self.swap.set("swap_used", gb(m["swap_used"]))
        else:
            self.swap.set("swap_total", "なし")
            self.swap.set("swap_used", "なし")


def note_label(text=""):
    label = QLabel(text)
    label.setWordWrap(True)
    label.setStyleSheet(f"color: {C['note']}; font-weight: normal;")
    return label


def selector_row(title, combo):
    row = QHBoxLayout()
    row.addWidget(bar_label(title))
    row.addWidget(combo, 1)
    return row


# ------------------------------------------------------------
# GPU タブ
# ------------------------------------------------------------

class GpuTab(QWidget):
    def __init__(self):
        super().__init__()
        layout = QVBoxLayout(self)
        self.gpus = sysinfo.gpu_list()

        self.combo = QComboBox()
        for gpu in self.gpus:
            self.combo.addItem(f"{gpu['name']}  ―  {gpu['kind']}")
        layout.addLayout(selector_row("GPUを選ぶ", self.combo))

        self.info = InfoGroup("GPU", [
            ("name", "名前"), ("vendor", "GPUメーカー"), ("board", "基板メーカー"),
            ("kind", "種類"), ("driver", "ドライバ"), ("main", "起動画面を出すGPU"),
            ("address", "PCIの場所"), ("ids", "デバイスID"),
        ])
        layout.addWidget(self.info)

        self.live = InfoGroup("状態（1秒ごとに更新）", [
            ("pcie", "PCIe接続"), ("clock", "今のクロック"), ("temp", "温度"),
            ("vram", "ビデオメモリ"), ("vram_used", "ビデオメモリ使用中"),
        ])
        row = QHBoxLayout()
        row.addWidget(bar_label("GPU使用率"))
        self.busy = usage_bar()
        row.addWidget(self.busy, 1)
        self.live.layout().addLayout(row, len(self.live.fields), 0, 1, 2)
        layout.addWidget(self.live)

        self.note = note_label()
        layout.addWidget(self.note)
        layout.addWidget(note_label(
            "※ 何もしていないときは、省電力のためにPCIeの速さやクロックが下がります。"
            "（最大 …）の表示と違っていても故障ではありません。"))
        layout.addStretch(1)

        if not self.gpus:
            self.combo.addItem("GPUが見つかりません")
            self.combo.setEnabled(False)
        self.combo.currentIndexChanged.connect(self.show_gpu)
        self.show_gpu(0)

    def current(self):
        index = self.combo.currentIndex()
        return self.gpus[index] if 0 <= index < len(self.gpus) else None

    def show_gpu(self, _index):
        gpu = self.current()
        if not gpu:
            return
        for key in self.info.fields:
            self.info.set(key, gpu[key])
        self.refresh()

    def refresh(self):
        gpu = self.current()
        if not gpu:
            return
        live = sysinfo.gpu_live(gpu)
        for key in self.live.fields:
            self.live.set(key, live[key])
        if live["busy"] is None:
            self.busy.setValue(0)
            self.busy.setFormat("（取得できません）")
        else:
            self.busy.setFormat("%p %")
            self.busy.setValue(live["busy"])
        self.note.setText(live["note"])
        self.note.setVisible(bool(live["note"]))


# ------------------------------------------------------------
# ストレージ タブ
# ------------------------------------------------------------

class StorageTab(QWidget):
    def __init__(self):
        super().__init__()
        layout = QVBoxLayout(self)
        self.drives = sysinfo.storage_list()

        self.combo = QComboBox()
        for drive in self.drives:
            self.combo.addItem(f"{drive['model']}  ―  {drive['size']}（{drive['kind']}）")
        layout.addLayout(selector_row("ドライブを選ぶ", self.combo))

        self.info = InfoGroup("ドライブ", [
            ("model", "型番"), ("kind", "種類"), ("size", "容量"), ("link", "接続"),
            ("firmware", "ファームウェア"), ("temp", "温度（1秒ごとに更新）"),
            ("name", "Linuxでの名前"), ("removable", "取り外せる機器"),
        ])
        layout.addWidget(self.info)

        inner = QTabWidget()
        self.parts = QTreeWidget()
        self.parts.setHeaderLabels(["名前", "形式", "容量", "使用量", "使われ方"])
        self.parts.setRootIsDecorated(False)
        self.parts.header().setSectionResizeMode(QHeaderView.ResizeToContents)
        self.parts.setMinimumHeight(120)
        inner.addTab(self.parts, "パーティション（区画）")

        health_page = QWidget()
        health_layout = QVBoxLayout(health_page)
        row = QHBoxLayout()
        self.health_msg = note_label("健康状態（寿命）は管理者権限がないと読めません。")
        row.addWidget(self.health_msg, 1)
        self.health_button = admin_button("健康状態を読む（パスワード）")
        row.addWidget(self.health_button)
        health_layout.addLayout(row)
        self.health = InfoGroup("健康状態", [
            ("status", "判定"), ("life", "残り寿命の目安"), ("written", "これまでに書き込んだ量"),
            ("hours", "電源が入っていた時間"), ("cycles", "電源を入れた回数"),
            ("unsafe", "突然電源が切れた回数"), ("errors", "エラー"),
        ])
        self.health.hide()
        health_layout.addWidget(self.health)
        health_layout.addStretch(1)
        inner.addTab(health_page, "健康状態")
        self.inner = inner
        layout.addWidget(inner, 1)
        self.admin_result = None

        layout.addWidget(note_label(
            "※ 容量は箱に書いてある数字と同じ「1TB＝1000GB」で表示しています。"))

        if not self.drives:
            self.combo.addItem("ドライブが見つかりません")
            self.combo.setEnabled(False)
        self.combo.currentIndexChanged.connect(self.show_drive)
        self.show_drive(0)

    def current(self):
        index = self.combo.currentIndex()
        return self.drives[index] if 0 <= index < len(self.drives) else None

    def show_drive(self, _index):
        drive = self.current()
        if not drive:
            return
        for key in self.info.fields:
            self.info.set(key, drive[key])
        self.parts.clear()
        for part in drive["parts"]:
            fstype = part["fstype"] or "―"
            if part["label"]:
                fstype += f"（{part['label']}）"
            QTreeWidgetItem(self.parts, [part["name"], fstype, part["size"],
                                         part["usage"] or "―", part["mount"] or "使われていない"])
        if not drive["parts"]:
            QTreeWidgetItem(self.parts, ["（パーティションなし）", "", "", "", ""])
        self.show_health()

    def show_admin(self, result, error):
        if result is None:
            self.health_msg.setText(error)
            return
        self.admin_result = result
        self.health_button.setText("読み直す")
        self.show_health()
        self.inner.setCurrentIndex(1)

    def show_health(self):
        if self.admin_result is None:
            return
        drive = self.current()
        storage = self.admin_result.get("storage", {})
        if storage.get("error"):
            self.health_msg.setText(storage["error"])
            self.health.hide()
            return
        data = storage.get("drives", {}).get(drive["name"]) if drive else None
        health = admin.drive_health(data)
        if not health:
            self.health_msg.setText("このドライブの健康状態は読めませんでした（USB接続の機器などは読めないことがあります）。")
            self.health.hide()
            return
        self.health_msg.setText("SSD/HDD自身が記録している情報です。")
        for key in self.health.fields:
            self.health.set(key, health.get(key, "（取得できません）"))
        color = (C["green"] if health["status"] == "良好"
                 else C["red"] if health["status"].startswith("危険") else C["orange"])
        self.health.fields["status"].setStyleSheet(f"color: {color}; font-weight: bold;")
        self.health.show()

    def refresh(self):
        # 温度だけ読み直す（NVMe）
        drive = self.current()
        if drive and drive["kind"] == "NVMe SSD":
            extra = sysinfo._nvme_extra(drive["name"])
            self.info.set("temp", extra.get("temp", sysinfo.UNKNOWN))


# ------------------------------------------------------------
# センサー タブ
# ------------------------------------------------------------

HISTORY_SECONDS = 180  # グラフに残す秒数（3分）


class HistoryGraph(QWidget):
    """選んだセンサーの直近3分を折れ線グラフで描く"""

    def __init__(self):
        super().__init__()
        self.setMinimumHeight(170)
        self.values = []
        self.title = "センサーを選ぶと、ここにグラフが出ます"
        self.kind = "temp"

    def set_data(self, title, kind, values):
        self.title, self.kind, self.values = title, kind, list(values)
        self.update()

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        rect = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        p.fillRect(rect, QColor(C["field_bg"]))
        p.setPen(QPen(QColor(C["border"])))
        p.drawRoundedRect(rect, 6, 6)

        p.setPen(QColor(C["title"]))
        title_font = QFont(self.font())
        title_font.setBold(True)
        p.setFont(title_font)
        p.drawText(QRectF(10, 6, rect.width() - 20, 20), Qt.AlignLeft, self.title)
        p.setFont(self.font())

        plot = QRectF(58, 32, rect.width() - 72, rect.height() - 56)
        values = self.values
        if len(values) < 2:
            return

        low, high = min(values), max(values)
        pad = max((high - low) * 0.15, 2 if self.kind == "temp" else 50 if self.kind == "fan" else 1)
        low, high = low - pad, high + pad
        if self.kind != "temp":
            low = max(low, 0)

        # 目盛り（横線4本）
        p.setPen(QPen(QColor(C["grid"]), 1))
        for i in range(5):
            y = plot.top() + plot.height() * i / 4
            p.drawLine(QPointF(plot.left(), y), QPointF(plot.right(), y))
            value = high - (high - low) * i / 4
            p.setPen(QColor(C["note"]))
            p.drawText(QRectF(0, y - 9, plot.left() - 6, 18), Qt.AlignRight | Qt.AlignVCenter,
                       sysinfo.format_sensor(self.kind, value).replace(".0 ", " "))
            p.setPen(QPen(QColor(C["grid"]), 1))

        p.setPen(QColor(C["note"]))
        p.drawText(QRectF(plot.left(), plot.bottom() + 4, plot.width(), 18), Qt.AlignLeft, "3分前")
        p.drawText(QRectF(plot.left(), plot.bottom() + 4, plot.width(), 18), Qt.AlignRight, "今")

        # 折れ線
        step = plot.width() / (HISTORY_SECONDS - 1)
        start_x = plot.right() - step * (len(values) - 1)
        path = QPainterPath()
        for i, v in enumerate(values):
            point = QPointF(start_x + step * i,
                            plot.bottom() - (v - low) / (high - low) * plot.height())
            if i == 0:
                path.moveTo(point)
            else:
                path.lineTo(point)
        color = QColor(C["red"]) if self.kind == "temp" and values[-1] >= 80 else QColor(C["line"])
        p.setPen(QPen(color, 2))
        p.drawPath(path)
        p.setBrush(QBrush(color))
        p.drawEllipse(path.currentPosition(), 3, 3)


class SensorTab(QWidget):
    NOTIFY_KINDS = [("cpu", "CPU", 85), ("gpu", "GPU", 85), ("ssd", "SSD", 70)]
    LOG_INTERVALS = [2, 5, 10, 30, 60]

    def __init__(self):
        super().__init__()
        layout = QVBoxLayout(self)
        self.settings = QSettings("kumimado", "kumimado")
        self.names = self._load_json("sensors/names", {})     # 名札 → 自分で付けた名前
        self.hidden = set(self._load_json("sensors/hidden", []))
        self.history = {}   # センサーID → deque（直近の値）
        self.lowest = {}
        self.highest = {}
        self.items = {}     # センサーID → 表の行
        self.groups = {}    # 機器名 → 表の親の行
        self.latest = []
        self.selected_id = None
        self.last_notified = {}   # 名札 → 最後に通知した時刻
        self.log_file = None
        self.log_columns = []
        self.log_tick = 0
        self.log_cpu = sysinfo.cpu_usage_sample()

        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["センサー", "今", "最低", "最高"])
        self.tree.header().setStretchLastSection(False)
        self.tree.header().setSectionResizeMode(0, QHeaderView.Stretch)
        for col in (1, 2, 3):
            self.tree.header().setSectionResizeMode(col, QHeaderView.ResizeToContents)
        self.tree.setMinimumHeight(200)
        self.tree.setToolTip("右クリック（またはダブルクリック）で、名前を変えたり隠したりできます")
        self.tree.itemSelectionChanged.connect(self.on_select)
        self.tree.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self.show_menu)
        self.tree.itemDoubleClicked.connect(lambda item, _col: self.rename(item))
        layout.addWidget(self.tree, 1)

        checks = QHBoxLayout()
        self.show_zero = QCheckBox("止まっている（0 rpm の）ファンも表示")
        self.show_zero.toggled.connect(self.rebuild)
        checks.addWidget(self.show_zero)
        self.show_detail = QCheckBox("細かい項目・隠した項目も表示")
        self.show_detail.setToolTip("AUXTINなど何もつながっていない端子の値や、自分で隠した項目も表示します")
        self.show_detail.toggled.connect(self.rebuild)
        checks.addWidget(self.show_detail)
        checks.addStretch(1)
        layout.addLayout(checks)

        self.alert_label = QLabel()
        self.alert_label.setWordWrap(True)
        self.alert_label.setStyleSheet(f"color: {C['red']}; font-weight: bold;")
        self.alert_label.hide()
        layout.addWidget(self.alert_label)

        self.fan_note = note_label(
            "※ ファンの回転数が出ていません。マザーボードのセンサー用ドライバが読み込まれていない"
            "可能性があります。端末で  sudo modprobe nct6775  を実行してから、くみ窓を起動し直すと"
            "出ることがあります（ASUS・MSI・ASRockなど多くのマザーボードで使われています）。")
        layout.addWidget(self.fan_note)
        self.fan_note.hide()

        # 下の段：グラフ・通知・記録
        self.bottom = QTabWidget()
        self.graph = HistoryGraph()
        self.bottom.addTab(self.graph, "グラフ")
        self.bottom.addTab(self._build_notify_page(), "温度の通知")
        self.bottom.addTab(self._build_log_page(), "記録")
        layout.addWidget(self.bottom)

        self.sample()
        self.rebuild()

    # ---------- 設定の読み書き ----------

    def _load_json(self, key, default):
        try:
            return json.loads(self.settings.value(key, "") or "null") or default
        except (ValueError, TypeError):
            return default

    def _save_names(self):
        self.settings.setValue("sensors/names", json.dumps(self.names, ensure_ascii=False))
        self.settings.setValue("sensors/hidden", json.dumps(sorted(self.hidden), ensure_ascii=False))

    # ---------- 通知のページ ----------

    def _build_notify_page(self):
        page = QWidget()
        grid = QGridLayout(page)
        self.notify_on = QCheckBox("温度が高くなったら、画面の右上に通知する")
        self.notify_on.setChecked(self.settings.value("notify/enabled", "true") == "true")
        self.notify_on.toggled.connect(
            lambda on: self.settings.setValue("notify/enabled", "true" if on else "false"))
        grid.addWidget(self.notify_on, 0, 0, 1, 4)
        self.limits = {}
        for col, (kind, label, default) in enumerate(self.NOTIFY_KINDS):
            box = QSpinBox()
            box.setRange(40, 110)
            box.setSuffix(" ℃")
            box.setValue(int(self.settings.value(f"notify/{kind}", default)))
            box.valueChanged.connect(lambda v, k=kind: self.settings.setValue(f"notify/{k}", v))
            self.limits[kind] = box
            row = QHBoxLayout()
            row.addWidget(QLabel(f"{label}："))
            row.addWidget(box)
            row.addStretch(1)
            grid.addLayout(row, 1, col)
        test = QPushButton("通知を試す")
        test.clicked.connect(lambda: self.notify("くみ窓の通知テスト", "通知はこのように表示されます。"))
        grid.addWidget(test, 1, 3)
        grid.addWidget(note_label(
            "※ 決めた温度を超えると知らせます（同じ場所は5分に1回まで）。"
            "くみ窓を開いている間だけ働きます（最小化していても大丈夫です）。"), 2, 0, 1, 4)
        grid.setRowStretch(3, 1)
        return page

    def notify_kind(self, s):
        """このセンサーがCPU・GPU・SSDのどれか"""
        if s["kind"] != "temp" or s.get("detail"):
            return None
        group, label = s["group"], s.get("orig_label", s["label"])
        if group.startswith("CPU") or label.startswith("CPU温度"):
            return "cpu"
        if group.startswith("GPU"):
            return "gpu"
        if group.startswith(("NVMe", "SATA")):
            return "ssd"
        return None

    def notify(self, title, body):
        """画面右上の通知（notify-send）。使えないときは、くみ窓の中に赤字で出す"""
        sent = shutil.which("notify-send") and QProcess.startDetached(
            "notify-send", ["-a", APP_NAME, "-i", "kumimado", "-u", "critical", title, body])
        self.alert_label.setText(f"⚠ {datetime.now():%H:%M} {title}　{body}")
        self.alert_label.setVisible(not sent or "テスト" not in title)

    def check_notify(self):
        if not self.notify_on.isChecked():
            return
        now = datetime.now().timestamp()
        for s in self.latest:
            kind = self.notify_kind(s)
            if not kind or s["key"] in self.hidden:
                continue
            limit = self.limits[kind].value()
            if s["value"] >= limit and now - self.last_notified.get(s["key"], 0) >= 300:
                self.last_notified[s["key"]] = now
                self.notify(f"温度が高くなっています：{s['value']:.0f} ℃",
                            f"{s['group']} ― {s['label']} が {limit} ℃ を超えました。")

    # ---------- 記録のページ ----------

    def _build_log_page(self):
        page = QWidget()
        grid = QGridLayout(page)
        grid.addWidget(QLabel("記録する間隔："), 0, 0)
        self.log_interval = QComboBox()
        for sec in self.LOG_INTERVALS:
            self.log_interval.addItem(f"{sec} 秒ごと", sec)
        saved = int(self.settings.value("log/interval", 5))
        self.log_interval.setCurrentIndex(max(self.LOG_INTERVALS.index(saved)
                                              if saved in self.LOG_INTERVALS else 1, 0))
        self.log_interval.currentIndexChanged.connect(
            lambda _i: self.settings.setValue("log/interval", self.log_interval.currentData()))
        grid.addWidget(self.log_interval, 0, 1)
        self.log_button = QPushButton("記録を始める")
        self.log_button.clicked.connect(self.toggle_log)
        grid.addWidget(self.log_button, 0, 2)
        open_button = QPushButton("記録フォルダを開く")
        open_button.clicked.connect(self.open_log_folder)
        grid.addWidget(open_button, 0, 3)
        self.log_status = note_label("CPU使用率・メモリ・温度・ファンを、表（CSV）に記録します。")
        grid.addWidget(self.log_status, 1, 0, 1, 4)
        grid.addWidget(note_label(
            f"※ 保存先：{self.log_dir()}。LibreOffice Calc で開くと、グラフにして見返せます。"
            "くみ窓を閉じると記録も止まります。"), 2, 0, 1, 4)
        grid.setRowStretch(3, 1)
        grid.setColumnStretch(4, 1)
        return page

    @staticmethod
    def log_dir():
        return Path.home() / "くみ窓の記録"

    def open_log_folder(self):
        self.log_dir().mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.log_dir())))

    def toggle_log(self):
        if self.log_file:
            self.stop_log()
            return
        self.log_dir().mkdir(parents=True, exist_ok=True)
        path = self.log_dir() / f"kumimado_{datetime.now():%Y%m%d_%H%M%S}.csv"
        # 記録する列は始めたときに決める（ファンが止まっても列はそのまま）
        self.log_columns = [s for s in self.visible_sensors()
                            if not s.get("detail") and s["key"] not in self.hidden]
        try:
            self.log_file = open(path, "w", encoding="utf-8-sig", newline="")
        except OSError as exc:
            QMessageBox.warning(self, APP_NAME, f"記録ファイルを作れませんでした。\n{exc}")
            return
        self.log_writer = csv.writer(self.log_file)
        self.log_writer.writerow(["日時", "CPU使用率(%)", "メモリ使用(GB)"] +
                                 [f"{s['group']} {s['label']}({s['unit']})" for s in self.log_columns])
        self.log_path = path
        self.log_count = 0
        self.log_tick = 0
        self.log_cpu = sysinfo.cpu_usage_sample()
        self.log_button.setText("記録を止める")
        self.log_interval.setEnabled(False)
        self.log_status.setText(f"記録中：{path.name}")
        self.write_log()

    def stop_log(self):
        if self.log_file:
            self.log_file.close()
        self.log_file = None
        self.log_button.setText("記録を始める")
        self.log_interval.setEnabled(True)
        self.log_status.setText(f"記録を止めました（{self.log_count} 行）：{self.log_path.name}")

    def write_log(self):
        total, idle = sysinfo.cpu_usage_sample()
        last_total, last_idle = self.log_cpu
        self.log_cpu = (total, idle)
        diff = total - last_total
        cpu = round(100 * (1 - (idle - last_idle) / diff)) if diff > 0 else ""
        mem = sysinfo.memory_info()
        values = {s["key"]: s["value"] for s in self.latest}
        row = [f"{datetime.now():%Y-%m-%d %H:%M:%S}", cpu, f"{mem['used'] / 1024 / 1024:.2f}"]
        for s in self.log_columns:
            v = values.get(s["key"])
            row.append("" if v is None else (f"{v:.0f}" if s["kind"] == "fan" else f"{v:.1f}"))
        try:
            self.log_writer.writerow(row)
            self.log_file.flush()
        except OSError:
            self.stop_log()
            return
        self.log_count += 1
        self.log_status.setText(f"記録中：{self.log_path.name}（{self.log_count} 行）")

    def close_log(self):
        if self.log_file:
            self.stop_log()

    # ---------- 名前を変える・隠す ----------

    def sensor_of(self, item):
        sid = item.data(0, Qt.UserRole) if item else None
        return next((s for s in self.latest if s["id"] == sid), None)

    def show_menu(self, pos):
        item = self.tree.itemAt(pos)
        s = self.sensor_of(item)
        if not s:
            return
        menu = QMenu(self)
        menu.addAction("名前を変える…", lambda: self.rename(item))
        if s["key"] in self.names:
            menu.addAction(f"元の名前（{s['orig_label']}）に戻す", lambda: self.reset_name(s))
        if s["key"] in self.hidden:
            menu.addAction("隠すのをやめる", lambda: self.set_hidden(s, False))
        else:
            menu.addAction("この項目を隠す", lambda: self.set_hidden(s, True))
        menu.exec(self.tree.viewport().mapToGlobal(pos))

    def rename(self, item):
        s = self.sensor_of(item)
        if not s:
            return
        text, ok = QInputDialog.getText(
            self, APP_NAME, f"新しい名前（元の名前：{s['orig_label']}）\n例：CPUファン、ケース前ファン",
            text=s["label"])
        if ok and text.strip():
            self.names[s["key"]] = text.strip()
            self._save_names()
            self.sample(record=False)
            self.rebuild()

    def reset_name(self, s):
        self.names.pop(s["key"], None)
        self._save_names()
        self.sample(record=False)
        self.rebuild()

    def set_hidden(self, s, hide):
        (self.hidden.add if hide else self.hidden.discard)(s["key"])
        self._save_names()
        self.rebuild()

    # ---------- 毎秒の処理 ----------

    def sample(self, record=True):
        """毎秒、表示していなくても値を読む（最低・最高・グラフ・通知・記録のため）"""
        self.latest = sysinfo.sensors()
        for s in self.latest:
            s["orig_label"] = s["label"]
            if s["key"] in self.names:
                s["label"] = self.names[s["key"]]
        if not record:
            return
        for s in self.latest:
            sid, v = s["id"], s["value"]
            self.history.setdefault(sid, deque(maxlen=HISTORY_SECONDS)).append(v)
            self.lowest[sid] = min(self.lowest.get(sid, v), v)
            self.highest[sid] = max(self.highest.get(sid, v), v)
        self.check_notify()
        if self.log_file:
            self.log_tick += 1
            if self.log_tick >= self.log_interval.currentData():
                self.log_tick = 0
                self.write_log()

    def visible_sensors(self):
        show_all = self.show_detail.isChecked()
        return [s for s in self.latest
                if (self.show_zero.isChecked() or not (s["kind"] == "fan" and s["value"] == 0))
                and (show_all or not (s.get("detail") or s["key"] in self.hidden))]

    def rebuild(self):
        """表を作り直す"""
        self.tree.clear()
        self.items.clear()
        self.groups.clear()
        sensors = self.visible_sensors()
        for s in sensors:
            parent = self.groups.get(s["group"])
            if parent is None:
                parent = QTreeWidgetItem(self.tree, [s["group"], "", "", ""])
                font = parent.font(0)
                font.setBold(True)
                parent.setFont(0, font)
                parent.setFlags(parent.flags() & ~Qt.ItemIsSelectable)
                self.groups[s["group"]] = parent
            label = s["label"] + ("（隠し中）" if s["key"] in self.hidden else "")
            item = QTreeWidgetItem(parent, [label, "", "", ""])
            item.setData(0, Qt.UserRole, s["id"])
            if s["key"] in self.names:
                item.setToolTip(0, f"元の名前：{s['orig_label']}")
            if s["key"] in self.hidden or s.get("detail"):
                item.setForeground(0, QColor(C["muted"]))
            for col in (1, 2, 3):
                item.setTextAlignment(col, Qt.AlignRight | Qt.AlignVCenter)
            self.items[s["id"]] = item
        self.tree.expandAll()

        if not sensors:
            QTreeWidgetItem(self.tree, ["センサーが見つかりません", "", "", ""])

        has_fan = any(s["kind"] == "fan" for s in self.latest)
        self.fan_note.setVisible(bool(self.latest) and not has_fan)

        # 前に選んでいたセンサー、なければCPU温度を選ぶ
        target = self.selected_id if self.selected_id in self.items else None
        if target is None:
            for s in sensors:
                if s["kind"] == "temp" and s["group"].startswith("CPU"):
                    target = s["id"]
                    break
        if target is None and sensors:
            target = sensors[0]["id"]
        if target:
            self.tree.setCurrentItem(self.items[target])
        self.update_values()

    def on_select(self):
        item = self.tree.currentItem()
        sid = item.data(0, Qt.UserRole) if item else None
        if sid:
            self.selected_id = sid
            self.update_graph()

    def update_values(self):
        for s in self.visible_sensors():
            item = self.items.get(s["id"])
            if item is None:
                continue
            kind, sid = s["kind"], s["id"]
            item.setText(1, sysinfo.format_sensor(kind, s["value"]))
            item.setText(2, sysinfo.format_sensor(kind, self.lowest.get(sid, s["value"])))
            item.setText(3, sysinfo.format_sensor(kind, self.highest.get(sid, s["value"])))
            trusted = kind == "temp" and not s.get("detail")
            hot = trusted and s["value"] >= 80
            warm = trusted and s["value"] >= 70
            item.setForeground(1, QColor(C["red"]) if hot else QColor(C["orange"]) if warm
                               else QColor(C["text"]))
        self.update_graph()

    def update_graph(self):
        sid = self.selected_id
        sensor = next((s for s in self.latest if s["id"] == sid), None)
        if sensor:
            self.graph.set_data(f"{sensor['group']} ― {sensor['label']}（直近3分）",
                                sensor["kind"], self.history.get(sid, []))

    def refresh(self):
        # ファンが回り始めた／止まったときや、名前が変わったときは表を作り直す
        if set(s["id"] for s in self.visible_sensors()) != set(self.items):
            self.rebuild()
        else:
            self.update_values()


# ------------------------------------------------------------
# パーツ情報 タブ
# ------------------------------------------------------------

class SortItem(QTableWidgetItem):
    """数字の大きさで並べ替えできる表のマス"""

    def __init__(self, text, key):
        super().__init__(text)
        self.key = key

    def __lt__(self, other):
        return self.key < getattr(other, "key", 0)


class _Notifier(QObject):
    done = Signal(bool, str)


class PartsTab(QWidget):
    COLUMNS = ["名前", "ソケット", "コア", "スレッド", "最大クロック", "L3",
               "TDP", "内蔵GPU", "発売"]

    def __init__(self):
        super().__init__()
        layout = QVBoxLayout(self)

        # 今のPCの情報
        cpu_model = sysinfo._cpuinfo_first_block().get("model name", "")
        board = sysinfo.board_info()
        self.data = parts.load_cpus()
        self.current = parts.find_current(self.data["cpus"], cpu_model)
        socket, chipset = parts.board_socket(board["board_name"])
        if self.current:
            socket = self.current["socket"]
        self.my_socket = socket

        mine = QLabel()
        mine.setWordWrap(True)
        if socket:
            board_text = board["board_name"] if board["board_name"] not in (
                sysinfo.NOT_SET, sysinfo.UNKNOWN) else "マザーボード"
            mine.setText(f"あなたのPC：<b>{socket}</b> ソケット（{board_text}"
                         + (f"・{chipset}チップセット" if chipset else "") + "）")
        else:
            mine.setText("あなたのPCのソケットは判定できませんでした。")
        layout.addWidget(mine)

        # 絞り込み
        filters = QHBoxLayout()
        self.socket_combo = QComboBox()
        if socket:
            self.socket_combo.addItem(f"今のマザーボードに挿せるもの（{socket}）", socket)
        self.socket_combo.addItem("すべてのソケット", "")
        for sk in sorted({c["socket"] for c in self.data["cpus"]}):
            self.socket_combo.addItem(sk, sk)
        filters.addWidget(self.socket_combo)
        self.maker_combo = QComboBox()
        for text, value in (("AMDとIntel", ""), ("AMDだけ", "AMD"), ("Intelだけ", "Intel")):
            self.maker_combo.addItem(text, value)
        filters.addWidget(self.maker_combo)
        self.search = QLineEdit()
        self.search.setPlaceholderText("名前で探す（例：9800X3D）")
        filters.addWidget(self.search, 1)
        layout.addLayout(filters)

        # 一覧表
        self.table = QTableWidget(0, len(self.COLUMNS))
        self.table.setHorizontalHeaderLabels(self.COLUMNS)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(26)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.setSortingEnabled(True)
        self.table.setMinimumHeight(220)
        layout.addWidget(self.table, 1)
        layout.addWidget(note_label("※ 見出しをクリックすると、その項目の順に並べ替えます"
                                    "（もう一度クリックで逆順）。★が今使っているCPUです。"))

        # 選んだCPUの詳細
        detail = QGroupBox("選んだCPU")
        detail_layout = QVBoxLayout(detail)
        self.detail_text = QLabel("一覧からCPUを選んでください。")
        self.detail_text.setWordWrap(True)
        self.detail_text.setTextFormat(Qt.RichText)
        self.detail_text.setStyleSheet("font-weight: normal;")
        detail_layout.addWidget(self.detail_text)
        buttons = QHBoxLayout()
        self.link_buttons = []
        for text in ("価格.comで価格を見る", "Amazonで探す", "ベンチマークを見る（PassMark）"):
            b = QPushButton(text)
            b.setEnabled(False)
            b.clicked.connect(self.open_link)
            buttons.addWidget(b)
            self.link_buttons.append(b)
        detail_layout.addLayout(buttons)
        layout.addWidget(detail)

        # データ更新
        bottom = QHBoxLayout()
        self.data_label = note_label()
        bottom.addWidget(self.data_label, 1)
        self.update_button = QPushButton("データ更新")
        self.update_button.clicked.connect(self.start_update)
        bottom.addWidget(self.update_button)
        layout.addLayout(bottom)

        self.notifier = _Notifier()
        self.notifier.done.connect(self.finish_update)

        self.socket_combo.currentIndexChanged.connect(self.fill)
        self.maker_combo.currentIndexChanged.connect(self.fill)
        self.search.textChanged.connect(self.fill)
        self.table.itemSelectionChanged.connect(self.show_detail)
        self.fill()
        self.table.sortItems(8, Qt.DescendingOrder)  # 最初は発売の新しい順
        self.select_current()

    def is_current(self, cpu):
        return bool(cpu and self.current and cpu["name"] == self.current["name"])

    def select_current(self):
        """最初は今使っているCPUを選んでおく"""
        for row in range(self.table.rowCount()):
            if self.is_current(self.table.item(row, 0).data(Qt.UserRole)):
                self.table.selectRow(row)
                self.table.scrollToItem(self.table.item(row, 0))
                break

    def fill(self):
        socket = self.socket_combo.currentData()
        maker = self.maker_combo.currentData()
        word = self.search.text().strip().lower()
        cpus = [c for c in self.data["cpus"]
                if (not socket or c["socket"] == socket)
                and (not maker or c["maker"] == maker)
                and (not word or word in c["name"].lower())]

        sort_col = self.table.horizontalHeader().sortIndicatorSection()
        sort_order = self.table.horizontalHeader().sortIndicatorOrder()
        self.table.setSortingEnabled(False)
        self.table.setRowCount(len(cpus))
        bold = QFont(self.font())
        bold.setBold(True)
        for row, c in enumerate(cpus):
            is_me = self.is_current(c)
            name = ("★ " if is_me else "") + parts.full_name(c)
            cells = [
                SortItem(name, c["name"]),
                SortItem(c["socket"], c["socket"]),
                SortItem(str(c["cores"]), c["cores"]),
                SortItem(str(c["threads"]), c["threads"]),
                SortItem(f"{c['boost_ghz']:.1f} GHz", c["boost_ghz"]),
                SortItem(f"{c['l3_mb']} MB", c["l3_mb"]),
                SortItem(f"{c['tdp_w']} W", c["tdp_w"]),
                SortItem("あり" if c["igpu"] else "なし", c["igpu"]),
                SortItem(c["released"].replace("-", "年") + "月", c["released"]),
            ]
            cells[7].setToolTip(c["igpu"] or "内蔵GPUなし")
            for col, item in enumerate(cells):
                item.setData(Qt.UserRole, c)
                if col in (2, 3, 4, 5, 6):
                    item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                if is_me:
                    item.setFont(bold)
                    item.setBackground(QColor(C["highlight_bg"]))
                self.table.setItem(row, col, item)
        self.table.setSortingEnabled(True)
        self.table.sortItems(sort_col, sort_order)
        # ソケットで絞り込んでいるときは、ソケットの列を隠して横幅を節約する
        self.table.setColumnHidden(1, bool(socket))
        self.data_label.setText(f"データ：{self.data.get('updated')}時点・{len(self.data['cpus'])}件"
                                f"（表示中 {len(cpus)}件）")

    def selected_cpu(self):
        items = self.table.selectedItems()
        return items[0].data(Qt.UserRole) if items else None

    def show_detail(self):
        c = self.selected_cpu()
        if not c:
            return
        lines = [f"<b>{parts.full_name(c)}</b>　{c['cores']}コア／{c['threads']}スレッド、"
                 f"{c['base_ghz']:.1f}〜{c['boost_ghz']:.1f} GHz、L3 {c['l3_mb']} MB、"
                 f"TDP {c['tdp_w']} W、メモリ {c['memory']}、内蔵GPU：{c['igpu'] or 'なし'}"]
        if c.get("note"):
            lines.append(f"特徴：{c['note']}")
        if self.is_current(c):
            lines.append(f"<span style='color:{C['title']}'>★ 今このPCで使っているCPUです。</span>")
        elif self.my_socket and c["socket"] == self.my_socket:
            lines.append(f"<span style='color:{C['green']}'>✔ 今のマザーボード（{self.my_socket}）に挿せます。"
                         "ただし、新しいCPUはBIOSの更新が必要なことがあるので、"
                         "マザーボードメーカーの対応CPU一覧も確認してください。</span>")
        elif self.my_socket:
            lines.append(f"<span style='color:{C['red']}'>✖ ソケットが違う（{c['socket']}）ので、"
                         f"今のマザーボード（{self.my_socket}）には挿せません。</span>")
        if not c["igpu"]:
            lines.append("※ 内蔵GPUがないので、グラフィックボードが必要です。")
        self.detail_text.setText("<br>".join(lines))
        for button, (text, url) in zip(self.link_buttons, parts.links(c)):
            button.setText(text)
            button.setProperty("url", url)
            button.setEnabled(True)

    def open_link(self):
        url = self.sender().property("url")
        if url:
            QDesktopServices.openUrl(QUrl(url))

    def start_update(self):
        self.update_button.setEnabled(False)
        self.update_button.setText("取得中…")
        threading.Thread(target=lambda: self.notifier.done.emit(*parts.download_update()),
                         daemon=True).start()

    def finish_update(self, ok, message):
        self.update_button.setEnabled(True)
        self.update_button.setText("データ更新")
        if ok:
            self.data = parts.load_cpus()
            cpu_model = sysinfo._cpuinfo_first_block().get("model name", "")
            self.current = parts.find_current(self.data["cpus"], cpu_model)
            self.fill()
        self.data_label.setText(message)


# ------------------------------------------------------------
# 接続機器 タブ（USB・PCIe）
# ------------------------------------------------------------

class DevicesTab(QWidget):
    def __init__(self):
        super().__init__()
        layout = QVBoxLayout(self)
        self.inner = QTabWidget()

        # USB
        usb_page = QWidget()
        usb_layout = QVBoxLayout(usb_page)
        self.usb_tree = QTreeWidget()
        self.usb_tree.setHeaderLabels(["機器", "種類", "つながっている速さ", "メーカー", "ID"])
        self.usb_tree.header().setSectionResizeMode(QHeaderView.ResizeToContents)
        self.usb_tree.header().setStretchLastSection(True)
        usb_layout.addWidget(self.usb_tree, 1)
        self.usb_note = note_label()
        usb_layout.addWidget(self.usb_note)
        usb_layout.addWidget(note_label(
            "※ 機器を挿したり抜いたりすると、数秒で表に反映されます。"
            "同じコントローラーが「USB 2.0側」と「USB 3.x側」の2つに分かれて出るのは普通です。"))
        self.inner.addTab(usb_page, "USB")

        # PCIe
        pci_page = QWidget()
        pci_layout = QVBoxLayout(pci_page)
        self.pci_tree = QTreeWidget()
        self.pci_tree.setHeaderLabels(["種類", "名前", "メーカー", "PCIe接続", "ドライバ", "場所"])
        self.pci_tree.setRootIsDecorated(False)
        self.pci_tree.header().setSectionResizeMode(QHeaderView.ResizeToContents)
        self.pci_tree.header().setStretchLastSection(True)
        pci_layout.addWidget(self.pci_tree, 1)
        row = QHBoxLayout()
        self.show_minor = QCheckBox("内部のブリッジなど、ふだん見なくていい機器も表示")
        self.show_minor.toggled.connect(self.fill_pci)
        row.addWidget(self.show_minor)
        row.addStretch(1)
        reload_button = QPushButton("読み直す")
        reload_button.clicked.connect(self.load_pci)
        row.addWidget(reload_button)
        pci_layout.addLayout(row)
        pci_layout.addWidget(note_label(
            "※ PCIe接続は「今の速さ（最大の速さ）」です。何もしていないときは、"
            "省電力のために今の速さが下がることがあります。"))
        self.inner.addTab(pci_page, "PCIe（拡張カード・内蔵の機器）")

        layout.addWidget(self.inner)
        self._usb_signature = None
        self._tick = 0
        self.pci = []
        self.load_pci()
        self.refresh()

    # ---------- USB ----------

    def refresh(self):
        self._tick += 1
        if self._tick % 3 != 1:
            return  # 3秒ごとに調べる
        usb = devices.usb_devices()
        signature = [(u["name"], u["ids"], u["speed"]) for u in usb]
        if signature == self._usb_signature:
            return
        self._usb_signature = signature
        self.fill_usb(usb)

    def fill_usb(self, usb):
        self.usb_tree.clear()
        items = {}
        slow = []
        for u in usb:
            if u["root"]:
                side = "USB 2.0側" if u["speed"] in ("480", "12", "1.5") else "USB 3.x側"
                text = [f"{u['product']}　{side}", "コントローラー", u["speed_text"], "", ""]
                item = QTreeWidgetItem(self.usb_tree, text)
                font = item.font(0)
                font.setBold(True)
                item.setFont(0, font)
            else:
                parent = items.get(u["parent"])
                text = [u["product"], u["kind"], u["speed_text"], u["maker"], u["ids"]]
                item = QTreeWidgetItem(parent, text) if parent else QTreeWidgetItem(self.usb_tree, text)
                if devices.slow_connection(u):
                    item.setForeground(2, QColor(C["orange"]))
                    item.setToolTip(2, "速いポートに、遅い規格でつながっています")
                    slow.append(u["product"])
            items[u["name"]] = item
        self.usb_tree.expandAll()
        if not usb:
            QTreeWidgetItem(self.usb_tree, ["USB機器が見つかりません", "", "", "", ""])
        if slow:
            self.usb_note.setText(
                "⚠ " + "、".join(slow) + " は、速いUSBポートにつながっているのに、遅い規格（USB 2.0以下）で"
                "動いています。ケーブルや機器がUSB 3に対応しているか、奥まで挿さっているかを確かめてみてください。")
            self.usb_note.setStyleSheet(f"color: {C['orange']}; font-weight: normal;")
        else:
            self.usb_note.setText("")

    # ---------- PCIe ----------

    def load_pci(self):
        self.pci = devices.pci_devices()
        self.fill_pci()

    def fill_pci(self):
        self.pci_tree.clear()
        for d in self.pci:
            if d["minor"] and not self.show_minor.isChecked():
                continue
            item = QTreeWidgetItem(self.pci_tree, [d["kind"], d["name"], d["maker"], d["link"],
                                                   d["driver"], d["address"]])
            if d["minor"]:
                for col in range(6):
                    item.setForeground(col, QColor(C["muted"]))

# ------------------------------------------------------------
# ベンチマーク タブ
# ------------------------------------------------------------

BENCH_FILE = Path.home() / ".local" / "share" / "kumimado" / "bench.json"
BENCH_SECONDS = 10


class BenchTab(QWidget):
    def __init__(self, get_cpu_temp):
        super().__init__()
        self.get_cpu_temp = get_cpu_temp  # 今のCPU温度を返す関数（センサータブから）
        self.history = self._load()
        self.queue = []       # これから測るスレッド数の列
        self.process = None
        self.current = {}     # 今回の結果
        self.remaining = 0
        layout = QVBoxLayout(self)

        run_box = QGroupBox("測る")
        run_layout = QGridLayout(run_box)
        run_layout.addWidget(QLabel("メモ："), 0, 0)
        self.memo = QLineEdit()
        self.memo.setPlaceholderText("例：BIOS更新前、CPUクーラー交換後 など（なくてもかまいません）")
        run_layout.addWidget(self.memo, 0, 1, 1, 3)
        threads = os.cpu_count() or 1
        self.buttons = []
        for col, (text, plan) in enumerate((
                (f"1コアで測る（{BENCH_SECONDS}秒）", [1]),
                (f"全コアで測る（{BENCH_SECONDS}秒）", [threads]),
                (f"両方測る（{BENCH_SECONDS * 2}秒）", [1, threads]))):
            b = QPushButton(text)
            b.clicked.connect(lambda _c=False, p=plan: self.start(p))
            run_layout.addWidget(b, 1, col + 1)
            self.buttons.append(b)
        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.progress.setFormat("待機中")
        run_layout.addWidget(self.progress, 2, 0, 1, 4)
        run_layout.setColumnStretch(1, 1)
        run_layout.setColumnStretch(2, 1)
        run_layout.setColumnStretch(3, 1)
        layout.addWidget(run_box)

        self.result = InfoGroup("今回の結果", [
            ("single", "1コアのスコア"), ("multi", "全コアのスコア"),
            ("ratio", "全コア ÷ 1コア"), ("temp", "測っている間の最高温度"), ("compare", "前回とくらべて"),
        ])
        for key in self.result.fields:
            self.result.set(key, "―")
        layout.addWidget(self.result)

        hist_box = QGroupBox("これまでの記録")
        hist_layout = QVBoxLayout(hist_box)
        self.table = QTreeWidget()
        self.table.setHeaderLabels(["日時", "1コア", "全コア", "最高温度", "BIOS", "メモ"])
        self.table.setRootIsDecorated(False)
        self.table.header().setSectionResizeMode(QHeaderView.ResizeToContents)
        self.table.header().setStretchLastSection(True)
        self.table.setMinimumHeight(140)
        hist_layout.addWidget(self.table)
        row = QHBoxLayout()
        row.addWidget(note_label(
            "※ スコアは、くみ窓どうしで比べるための数字です（1秒間にできた計算の量）。"
            "CPU-Zなどほかのソフトのスコアとは比べられません。"
            "測るときは、ほかのソフトをできるだけ閉じてください。"), 1)
        delete = QPushButton("選んだ記録を消す")
        delete.clicked.connect(self.delete_selected)
        row.addWidget(delete, 0, Qt.AlignTop)
        hist_layout.addLayout(row)
        layout.addWidget(hist_box, 1)

        self.tick = QTimer(self)
        self.tick.timeout.connect(self.on_tick)
        self.fill_table()

    # ---------- 記録の読み書き ----------

    def _load(self):
        try:
            data = json.loads(BENCH_FILE.read_text(encoding="utf-8"))
            return data if isinstance(data, list) else []
        except (OSError, ValueError):
            return []

    def _save(self):
        try:
            BENCH_FILE.parent.mkdir(parents=True, exist_ok=True)
            BENCH_FILE.write_text(json.dumps(self.history, ensure_ascii=False, indent=1),
                                  encoding="utf-8")
        except OSError:
            pass

    def fill_table(self):
        self.table.clear()
        for rec in reversed(self.history):
            item = QTreeWidgetItem(self.table, [
                rec.get("date", "")[:16], str(rec.get("single", "―")), str(rec.get("multi", "―")),
                f"{rec['temp']:.0f} ℃" if rec.get("temp") is not None else "―",
                rec.get("bios", ""), rec.get("memo", "")])
            for col in (1, 2, 3):
                item.setTextAlignment(col, Qt.AlignRight | Qt.AlignVCenter)
            item.setData(0, Qt.UserRole, rec.get("date"))  # 秒まで入れて、記録を見分ける

    def delete_selected(self):
        item = self.table.currentItem()
        if not item:
            return
        date = item.data(0, Qt.UserRole)
        self.history = [r for r in self.history if r.get("date") != date]
        self._save()
        self.fill_table()

    # ---------- 測る ----------

    def start(self, plan):
        if self.process is not None:
            return
        self.queue = list(plan)
        self.current = {"temp": None}
        for b in self.buttons:
            b.setEnabled(False)
        for key in self.result.fields:
            self.result.set(key, "測っています…" if key in ("single", "multi") else "―")
        self.run_next()

    def run_next(self):
        if not self.queue:
            self.finish()
            return
        threads = self.queue.pop(0)
        self.running_threads = threads
        script = Path(__file__).resolve().parent / "bench.py"
        self.process = QProcess(self)
        self.process.finished.connect(self.on_finished)
        self.process.start(sys.executable, ["-I", str(script), "--threads", str(threads),
                                            "--seconds", str(BENCH_SECONDS)])
        self.remaining = BENCH_SECONDS + 1
        self.started = datetime.now().timestamp()
        self.tick.start(200)

    def on_tick(self):
        elapsed = datetime.now().timestamp() - self.started
        pct = min(100, int(elapsed / (BENCH_SECONDS + 1) * 100))
        label = "1コア" if self.running_threads == 1 else f"全コア（{self.running_threads}スレッド）"
        self.progress.setValue(pct)
        self.progress.setFormat(f"{label}で測っています… {pct}%")
        temp = self.get_cpu_temp()
        if temp is not None:
            self.current["temp"] = max(temp, self.current["temp"] or temp)

    def on_finished(self, code, _status):
        self.tick.stop()
        out = bytes(self.process.readAllStandardOutput()).decode("utf-8", "replace")
        self.process = None
        try:
            data = json.loads(out.strip().splitlines()[-1])
        except (ValueError, IndexError):
            self.progress.setFormat(f"測れませんでした（終了コード {code}）")
            self.queue = []
            self.finish(failed=True)
            return
        key = "single" if data["threads"] == 1 else "multi"
        self.current[key] = data["score"]
        self.result.set(key, f"{data['score']:,}")
        self.run_next()

    def finish(self, failed=False):
        for b in self.buttons:
            b.setEnabled(True)
        if failed or not (self.current.get("single") or self.current.get("multi")):
            return
        self.progress.setValue(100)
        self.progress.setFormat("測り終わりました")
        cur = self.current
        if cur.get("single") and cur.get("multi"):
            self.result.set("ratio", f"{cur['multi'] / cur['single']:.1f} 倍")
        if cur.get("temp") is not None:
            self.result.set("temp", f"{cur['temp']:.0f} ℃")
        # 前回（同じ種類を測った直近の記録）とくらべる
        parts = []
        for key, label in (("single", "1コア"), ("multi", "全コア")):
            if not cur.get(key):
                continue
            prev = next((r[key] for r in reversed(self.history) if r.get(key)), None)
            if prev:
                diff = (cur[key] - prev) / prev * 100
                parts.append(f"{label} {diff:+.1f}%")
        self.result.set("compare", "、".join(parts) if parts else "（初めての記録です）")
        board = sysinfo.board_info()
        self.history.append({
            "date": f"{datetime.now():%Y-%m-%d %H:%M:%S}",
            "single": cur.get("single"), "multi": cur.get("multi"), "temp": cur.get("temp"),
            "bios": board.get("bios_version", ""), "cpu": sysinfo.cpu_static()["name"],
            "memo": self.memo.text().strip(),
        })
        self._save()
        self.fill_table()

    def stop(self):
        if self.process is not None:
            self.queue = []
            self.process.kill()
            self.process.waitForFinished(2000)

# ------------------------------------------------------------
# メイン画面
# ------------------------------------------------------------

# ------------------------------------------------------------
# 左側の縦一列のタブ（項目が多くても全部見えるように）
# ------------------------------------------------------------

class SideTabs(QWidget):
    """QTabWidget と同じ使い方ができる、左に項目が並ぶタブ"""
    currentChanged = Signal(int)

    def __init__(self):
        super().__init__()
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.list = QListWidget()
        self.list.setFixedWidth(150)
        self.list.setSpacing(1)
        self.list.setStyleSheet(
            f"QListWidget {{ border: 1px solid {C['border']}; border-radius: 6px; padding: 4px; }}"
            f"QListWidget::item {{ padding: 7px 8px; border-radius: 4px; }}"
            f"QListWidget::item:selected {{ background: {C['accent']}; color: white; }}")
        self.stack = QStackedWidget()
        layout.addWidget(self.list)
        layout.addWidget(self.stack, 1)
        self.list.currentRowChanged.connect(self._changed)

    def _changed(self, row):
        if row >= 0:
            self.stack.setCurrentIndex(row)
            self.currentChanged.emit(row)

    def addTab(self, widget, text):
        self.stack.addWidget(widget)
        self.list.addItem(QListWidgetItem(text))
        if self.list.currentRow() < 0:
            self.list.setCurrentRow(0)

    def count(self):
        return self.stack.count()

    def widget(self, index):
        return self.stack.widget(index)

    def currentWidget(self):
        return self.stack.currentWidget()

    def currentIndex(self):
        return self.list.currentRow()

    def setCurrentIndex(self, index):
        self.list.setCurrentRow(index)

    def setCurrentWidget(self, widget):
        self.setCurrentIndex(self.stack.indexOf(widget))


# ------------------------------------------------------------
# 健康診断 タブ
# ------------------------------------------------------------

_LEVEL_STYLE = {
    "ok": ("green", "●"), "hint": ("line", "◆"), "warn": ("orange", "▲"),
    "bad": ("red", "■"), "unknown": ("muted", "－"),
}


class CheckupTab(QWidget):
    def __init__(self, get_context, ask_admin):
        super().__init__()
        self.get_context = get_context    # (センサー, 最高値, 管理者の結果, 画面) を返す関数
        layout = QVBoxLayout(self)

        top = QHBoxLayout()
        self.summary = QLabel("「診断する」を押すと、パソコンの状態をまとめて調べます。")
        self.summary.setWordWrap(True)
        self.summary.setTextFormat(Qt.RichText)
        top.addWidget(self.summary, 1)
        run_button = QPushButton("診断する")
        run_button.clicked.connect(self.run)
        top.addWidget(run_button)
        self.admin_button = QPushButton("パスワードを入れて詳しく診断")
        self.admin_button.setToolTip("SSDの寿命やメモリの挿し方まで調べます（読むだけで、何も変更しません）")
        self.admin_button.clicked.connect(ask_admin)
        top.addWidget(self.admin_button)
        self.consult_button = QPushButton("たずね窓に相談する")
        self.consult_button.setToolTip("診断の結果を、たずね窓のAIに見せて、直し方を聞きます")
        self.consult_button.setEnabled(False)
        self.consult_button.clicked.connect(self.consult)
        top.addWidget(self.consult_button)
        layout.addLayout(top)
        self.sections = []

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.body = QWidget()
        self.body_layout = QVBoxLayout(self.body)
        self.body_layout.addStretch(1)
        self.scroll.setWidget(self.body)
        layout.addWidget(self.scroll, 1)
        layout.addWidget(note_label(
            "※ 温度の「最高」は、くみ窓を起動してから今までの値です。重い作業のあとに診断すると、より正確になります。"))
        self.done_once = False

    def refresh(self):
        # 初めて開いたときに、自動で1回診断する（センサーの値が少したまってから）
        if not self.done_once:
            self.run()

    def run(self):
        sensors, highest, admin_result, monitors = self.get_context()
        sections = checkup.run_all(sensors, highest, admin_result, monitors)
        self.sections = sections
        self.admin_result = admin_result
        self.consult_button.setEnabled(True)
        # 結果を書く場所を作り直す（前の結果は、setWidget で自動的に消える）
        self.body = QWidget()
        self.body_layout = QVBoxLayout(self.body)
        self.body_layout.addStretch(1)
        self.scroll.setWidget(self.body)
        for title, items in sections:
            group = QGroupBox(title)
            g_layout = QVBoxLayout(group)
            g_layout.setSpacing(6)
            for it in items:
                g_layout.addWidget(self._row(it))
            self.body_layout.insertWidget(self.body_layout.count() - 1, group)
        counts = checkup.summary(sections)
        parts = []
        for level in ("bad", "warn", "hint", "ok", "unknown"):
            if counts[level]:
                key, mark = _LEVEL_STYLE[level]
                parts.append(f"<span style='color:{C[key]}'>{mark} {checkup.LEVEL_TEXT[level]} {counts[level]}</span>")
        verdict = ("<b>すぐに見てほしいところがあります。</b>" if counts["bad"] else
                   "<b>気をつけたほうがいいところがあります。</b>" if counts["warn"] else
                   "<b>大きな問題は見つかりませんでした。</b>")
        self.summary.setText(f"{verdict}　" + "　".join(parts) +
                             f"<br><span style='color:{C['note']}'>{datetime.now():%Y年%m月%d日 %H:%M} に診断</span>")
        self.done_once = True

    def _row(self, it):
        key, mark = _LEVEL_STYLE[it["level"]]
        row = QWidget()
        h = QHBoxLayout(row)
        h.setContentsMargins(0, 0, 0, 0)
        badge = QLabel(f"{mark} {checkup.LEVEL_TEXT[it['level']]}")
        badge.setFixedWidth(78)
        badge.setAlignment(Qt.AlignTop | Qt.AlignLeft)
        badge.setStyleSheet(f"color: {C[key]}; font-weight: bold;")
        h.addWidget(badge)
        text = QLabel()
        text.setWordWrap(True)
        text.setTextFormat(Qt.RichText)
        text.setTextInteractionFlags(Qt.TextSelectableByMouse)
        html = f"<b>{it['title']}</b>：{it['result']}"
        if it["advice"]:
            html += f"<br><span style='color:{C['note']}'>→ {it['advice']}</span>"
        text.setText(html)
        text.setStyleSheet("font-weight: normal;")
        h.addWidget(text, 1)
        if it.get("link"):
            label, url = it["link"]
            b = QPushButton(label)
            b.clicked.connect(lambda _=False, u=url: self.open_link(u))
            h.addWidget(b, 0, Qt.AlignTop)
        return row

    def open_link(self, url):
        if "BIOS" in url or "bios" in url.lower():
            answer = QMessageBox.question(self, "BIOSの更新について",
                                          support.BIOS_CAUTION + "\n\nブラウザでBIOSのページを探しますか？")
            if answer != QMessageBox.Yes:
                return
        QDesktopServices.openUrl(QUrl(url))

    def consult(self):
        """診断の結果を文章にして、たずね窓に渡す"""
        rows = card.collect(self.admin_result)
        summary_lines, last = [], ""
        for label, value in rows:
            last = label or last
            summary_lines.append(f"{last}：{value}")
        text = support.consult_text(self.sections, checkup.LEVEL_TEXT, summary_lines)
        path = support.write_consult(text)
        QGuiApplication.clipboard().setText(text)
        command = support.tazunemado_command()
        if not command:
            QMessageBox.information(
                self, APP_NAME,
                "たずね窓が見つかりませんでした。\n\n"
                "診断の結果はコピーしてあるので、ほかのAIに貼り付けて相談することもできます。\n"
                "たずね窓は https://github.com/kenjiiida-commits/TazuneMado から入れられます。")
            return
        QProcess.startDetached(command, ["--consult", str(path)])
        QMessageBox.information(
            self, APP_NAME,
            "たずね窓を開きました。\n\n"
            "診断の結果はコピーしてあります。たずね窓の入力欄に入っていなければ、"
            "Ctrl+V で貼り付けて送ってください。")


# ------------------------------------------------------------
# バッテリー タブ（ノートPCのときだけ出る）
# ------------------------------------------------------------

class BatteryTab(QWidget):
    def __init__(self):
        super().__init__()
        layout = QVBoxLayout(self)
        self.groups = []
        for b in battery.batteries():
            group = InfoGroup(f"バッテリー（{b['name']}）", [
                ("percent", "今の残り"), ("status", "状態"), ("time", "時間の目安"),
                ("health", "新品の時と比べた容量"), ("capacity", "満充電の容量"),
                ("cycles", "充電回数"), ("maker", "メーカー"), ("model", "型番"), ("tech", "種類"),
            ])
            bar = usage_bar()
            layout.addWidget(group)
            layout.addWidget(bar)
            self.groups.append((b["name"], group, bar))
        layout.addWidget(note_label(
            "※ 「新品の時と比べた容量」が80%を下回ると、持ちが悪くなったと感じやすくなります。"
            "いつも電源につないで使うなら、満充電を80%くらいで止める設定（メーカーによってあります）にすると長持ちします。"))
        layout.addStretch(1)
        self.count = 0
        self.update_values()

    def refresh(self):
        self.count += 1
        if self.count % 5 == 0:  # 5秒ごとで十分
            self.update_values()

    def update_values(self):
        data = {b["name"]: b for b in battery.batteries()}
        for name, group, bar in self.groups:
            b = data.get(name)
            if not b:
                continue
            group.set("percent", f"{b['percent']} %" if b["percent"] is not None else "不明")
            bar.setValue(b["percent"] or 0)
            group.set("status", b["status"])
            group.set("time", battery.time_text(b))
            group.set("health", battery.health_text(b["health"]))
            if b["full"] and b["design"]:
                group.set("capacity", f"{b['full']:.1f} {b['unit']}（新品の時 {b['design']:.1f} {b['unit']}）")
            else:
                group.set("capacity", "不明")
            group.set("cycles", f"{b['cycles']} 回" if b["cycles"] else "不明")
            group.set("maker", b["maker"] or "不明")
            group.set("model", b["model"] or "不明")
            group.set("tech", b["tech"] or "不明")


# ------------------------------------------------------------
# 画面（モニター） タブ
# ------------------------------------------------------------

class DisplayTab(QWidget):
    def __init__(self):
        super().__init__()
        layout = QVBoxLayout(self)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        layout.addWidget(self.scroll, 1)
        row = QHBoxLayout()
        row.addWidget(note_label("※ 「最大のリフレッシュレート」と「本来の解像度」は、モニター自身が教えてくれる情報（EDID）です。"), 1)
        reload_button = QPushButton("読み直す")
        reload_button.clicked.connect(self.load)
        row.addWidget(reload_button, 0, Qt.AlignTop)
        layout.addLayout(row)
        app = QApplication.instance()
        app.screenAdded.connect(lambda _s: self.load())
        app.screenRemoved.connect(lambda _s: self.load())
        self.monitors = []
        self.load()

    def load(self):
        self.monitors = display.monitors(QApplication.screens())
        primary = QApplication.primaryScreen()
        body = QWidget()
        v = QVBoxLayout(body)
        for screen, m in zip(QApplication.screens(), self.monitors):
            title = f"画面：{m['name']}" + ("（メイン）" if screen is primary else "")
            group = InfoGroup(title, [
                ("maker", "メーカー"), ("connector", "つないでいる端子"), ("gpu", "つないでいるGPU"),
                ("resolution", "今の解像度"), ("hz", "今のリフレッシュレート"),
                ("max_hz", "最大のリフレッシュレート"), ("native", "本来の解像度"),
                ("scale", "拡大率"), ("size", "大きさ"), ("year", "作られた年"),
            ])
            group.set("maker", m["maker"])
            group.set("connector", m["connector"])
            group.set("gpu", m["gpu"])
            group.set("resolution", m["resolution"])
            group.set("hz", f"{m['hz']:.0f} Hz" if m["hz"] else "不明")
            group.set("max_hz", f"{m['max_hz']} Hz" if m["max_hz"] else "不明")
            group.set("native", f"{m['native'][0]} × {m['native'][1]}" if m["native"] else "不明")
            group.set("scale", f"{m['scale'] * 100:.0f} %")
            group.set("size", m["size"])
            group.set("year", m["year"])
            v.addWidget(group)
            for note in display.advice(m):
                warn = QLabel("◆ " + note)
                warn.setWordWrap(True)
                warn.setStyleSheet(f"color: {C['orange']};")
                v.addWidget(warn)
        if not self.monitors:
            v.addWidget(note_label("画面の情報が読めませんでした。"))
        v.addStretch(1)
        self.scroll.setWidget(body)


# ------------------------------------------------------------
# パーツ交換の記録 タブ
# ------------------------------------------------------------

class HistoryTab(QWidget):
    def __init__(self):
        super().__init__()
        layout = QVBoxLayout(self)
        layout.addWidget(note_label(
            "くみ窓を起動するたびに、パソコンの構成（CPU・マザーボード・BIOS・メモリ・GPU・ストレージ・OS）を記録して、"
            "前回と違っていたら、ここに残します。"))
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["日時", "変わったこと"])
        self.tree.header().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        layout.addWidget(self.tree, 1)
        now_box = QGroupBox("今の構成")
        now_layout = QVBoxLayout(now_box)
        self.now = QLabel()
        self.now.setWordWrap(True)
        self.now.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.now.setStyleSheet("font-weight: normal;")
        now_layout.addWidget(self.now)
        layout.addWidget(now_box)
        self.fill()

    def fill(self):
        self.tree.clear()
        records = history.load()
        for rec in reversed(records):
            changes = rec.get("changes") or []
            top = QTreeWidgetItem(self.tree, [rec.get("date", ""),
                                              changes[0] if len(changes) == 1 else f"{len(changes)}か所が変わりました"])
            if len(changes) > 1:
                for c in changes:
                    QTreeWidgetItem(top, ["", c])
        self.tree.expandAll()
        if records:
            snap = records[-1]["snapshot"]
            lines = []
            for key, value in snap.items():
                text = "、".join(value) if isinstance(value, list) else value
                lines.append(f"<b>{key}</b>：{text}")
            self.now.setText("<br>".join(lines))
        else:
            self.now.setText("まだ記録がありません。")


# ------------------------------------------------------------
# スペックカード（画像）
# ------------------------------------------------------------

class SpecCardDialog(QDialog):
    def __init__(self, parent, admin_result, bench_latest):
        super().__init__(parent)
        self.setWindowTitle("スペックカード ― パソコンの構成を1枚の画像に")
        self.resize(860, 640)
        self.admin_result = admin_result
        self.bench_latest = bench_latest
        layout = QVBoxLayout(self)

        form = QHBoxLayout()
        form.addWidget(QLabel("タイトル："))
        self.title = QLineEdit(QSettings("kumimado", "kumimado").value("card/title", "わたしのパソコン"))
        self.title.textChanged.connect(self.update_preview)
        form.addWidget(self.title, 1)
        self.with_bench = QCheckBox("ベンチマークの結果も入れる")
        self.with_bench.setEnabled(bool(bench_latest))
        self.with_bench.setChecked(bool(bench_latest))
        self.with_bench.toggled.connect(self.update_preview)
        form.addWidget(self.with_bench)
        layout.addLayout(form)

        self.preview = QLabel()
        self.preview.setAlignment(Qt.AlignCenter)
        self.preview.setMinimumHeight(450)
        layout.addWidget(self.preview, 1)
        hint = "※ 大きさは 1600×900（16:9）です。YouTubeの動画やSNSにそのまま使えます。"
        if not admin_result:
            hint += "先に「詳細を読む」でパスワードを入れておくと、メモリの規格と枚数も入ります。"
        layout.addWidget(note_label(hint))

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        save = QPushButton("画像を保存する")
        save.clicked.connect(self.save)
        buttons.addWidget(save)
        close = QPushButton("閉じる")
        close.clicked.connect(self.reject)
        buttons.addWidget(close)
        layout.addLayout(buttons)
        self.image = None
        self.update_preview()

    def badge_image(self):
        static = sysinfo.cpu_static()
        num = lambda text: _re.sub(r"\D", "", text) or "?"
        badge = CpuBadge(static["name"], num(static["cores"]), num(static["threads"]))
        img = QImage(badge.size(), QImage.Format_ARGB32)
        img.fill(Qt.transparent)  # 背景は透明にして、カードの色になじませる
        painter = QPainter(img)
        badge.render(painter, QPoint(), QRegion(), QWidget.RenderFlag.DrawChildren)
        painter.end()
        return img

    def update_preview(self):
        bench = self.bench_latest if self.with_bench.isChecked() else None
        rows = card.collect(self.admin_result, bench)
        self.image = card.render(self.title.text().strip() or "わたしのパソコン", rows,
                                 self.badge_image(), f"Ver.{APP_VERSION}")
        pix = QPixmap.fromImage(self.image).scaled(820, 461, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        self.preview.setPixmap(pix)

    def save(self):
        QSettings("kumimado", "kumimado").setValue("card/title", self.title.text().strip())
        pictures = QStandardPaths.writableLocation(QStandardPaths.PicturesLocation) or str(Path.home())
        default = Path(pictures) / f"くみ窓スペックカード_{datetime.now():%Y%m%d}.png"
        path, _ = QFileDialog.getSaveFileName(self, "スペックカードの保存先", str(default), "PNG画像 (*.png)")
        if not path:
            return
        if not path.lower().endswith(".png"):
            path += ".png"
        if self.image.save(path, "PNG"):
            QMessageBox.information(self, APP_NAME, f"保存しました。\n{path}")
        else:
            QMessageBox.warning(self, APP_NAME, "保存できませんでした。")


# ------------------------------------------------------------
# 画面上部のバーのアイコン（常駐）
# ------------------------------------------------------------

AUTOSTART_FILE = Path.home() / ".config" / "autostart" / "kumimado.desktop"


def temp_icon(temp):
    """CPU温度の数字を書いたアイコン"""
    pix = QPixmap(64, 64)
    pix.fill(Qt.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.Antialiasing)
    if temp is None:
        color = QColor("#52606d")
    elif temp >= 80:
        color = QColor("#d64545")
    elif temp >= 70:
        color = QColor("#c27c0e")
    else:
        color = QColor("#3a6ea5")
    p.setPen(Qt.NoPen)
    p.setBrush(color)
    p.drawRoundedRect(QRectF(2, 2, 60, 60), 14, 14)
    p.setPen(QColor("white"))
    font = QFont()
    font.setBold(True)
    font.setPixelSize(36 if temp is not None and temp < 100 else 26)
    p.setFont(font)
    p.drawText(QRectF(0, 0, 64, 64), Qt.AlignCenter, "--" if temp is None else f"{temp:.0f}")
    p.end()
    return QIcon(pix)


class MainWindow(QWidget):
    def __init__(self, start_hidden=False):
        super().__init__()
        self.settings = QSettings("kumimado", "kumimado")
        self.quitting = False
        self.setWindowTitle(f"{APP_NAME} ― パソコンの中身を見る窓")
        self.resize(980, 820)
        layout = QVBoxLayout(self)

        self.tabs = SideTabs()
        self.reader = AdminReader()
        self.checkup_tab = CheckupTab(self.checkup_context, self.read_admin)
        self.tabs.addTab(self.checkup_tab, "健康診断")
        self.cpu_tab = CpuTab()
        self.board_tab = BoardTab()
        self.memory_tab = MemoryTab()
        self.tabs.addTab(self.cpu_tab, "CPU")
        self.tabs.addTab(self.board_tab, "マザーボード")
        self.tabs.addTab(self.memory_tab, "メモリ")
        self.gpu_tab = GpuTab()
        self.storage_tab = StorageTab()
        self.tabs.addTab(self.gpu_tab, "GPU")
        self.tabs.addTab(self.storage_tab, "ストレージ")
        self.display_tab = DisplayTab()
        self.tabs.addTab(self.display_tab, "画面")
        if battery.batteries():
            self.battery_tab = BatteryTab()
            self.tabs.addTab(self.battery_tab, "バッテリー")
        self.devices_tab = DevicesTab()
        self.tabs.addTab(self.devices_tab, "接続機器")
        self.sensor_tab = SensorTab()
        self.tabs.addTab(self.sensor_tab, "センサー")
        self.bench_tab = BenchTab(self.cpu_temp)
        self.tabs.addTab(self.bench_tab, "ベンチマーク")
        # パーツ交換の記録（起動するたびに構成を記録して、変わっていたら知らせる）
        self.hw_changes, _first = history.record()
        self.history_tab = HistoryTab()
        self.tabs.addTab(self.history_tab, "パーツ交換の記録")
        self.parts_tab = PartsTab()
        self.tabs.addTab(self.parts_tab, "パーツ情報")
        layout.addWidget(self.tabs)

        # 管理者権限での読み取り（メモリ・ストレージ・健康診断で共通・パスワードは1回）
        self.memory_tab.slot_button.clicked.connect(self.read_admin)
        self.storage_tab.health_button.clicked.connect(self.read_admin)
        self.reader.finished.connect(self.admin_done)

        bottom = QHBoxLayout()
        version = QLabel(f"{APP_NAME}  Ver.{APP_VERSION}")
        version.setStyleSheet(f"color: {C['note']};")
        bottom.addWidget(version)
        bottom.addStretch(1)
        settings_button = QPushButton("設定")
        settings_button.setMenu(self.build_settings_menu())
        bottom.addWidget(settings_button)
        card_button = QPushButton("スペックカード")
        card_button.setToolTip("パソコンの構成を1枚の画像にして保存します（YouTubeやSNS用）")
        card_button.clicked.connect(self.open_card)
        bottom.addWidget(card_button)
        export_button = QPushButton("レポートを書き出す")
        export_button.setToolTip("全部のタブの情報をテキストファイルに保存します")
        export_button.clicked.connect(self.export_report)
        bottom.addWidget(export_button)
        close_button = QPushButton("閉じる")
        close_button.clicked.connect(self.close)
        bottom.addWidget(close_button)
        layout.addLayout(bottom)

        # 窓の大きさ・位置・最後に開いていたタブを元に戻す
        geometry = self.settings.value("window/geometry")
        if geometry:
            self.restoreGeometry(geometry)
        tab = int(self.settings.value("window/tab", 0))
        if 0 <= tab < self.tabs.count():
            self.tabs.setCurrentIndex(tab)
        self.tabs.currentChanged.connect(self.on_tab_changed)

        # バーのアイコン
        self.tray = None
        if QSystemTrayIcon.isSystemTrayAvailable():
            self.tray = QSystemTrayIcon(temp_icon(None), self)
            menu = QMenu()
            menu.addAction("くみ窓を開く", self.show_window)
            menu.addSeparator()
            menu.addAction("くみ窓を終了する", self.quit_app)
            self.tray.setContextMenu(menu)
            self.tray.activated.connect(self.on_tray_activated)
            self.tray.setVisible(self.tray_enabled())
        self._cpu_stat = sysinfo.cpu_usage_sample()
        self._cpu_usage = 0

        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(1000)
        self.start_hidden = start_hidden and self.tray is not None and self.tray.isVisible()

    def checkup_context(self):
        st = self.sensor_tab
        return st.latest, st.highest, self.reader.result, self.display_tab.monitors

    def open_card(self):
        bench = self.bench_tab.history[-1] if self.bench_tab.history else None
        SpecCardDialog(self, self.reader.result, bench).exec()

    def tell_hw_changes(self):
        """前回起動したときと構成が変わっていたら知らせる"""
        if not self.hw_changes:
            return
        text = "前回からパソコンの構成が変わりました。\n\n" + "\n".join("・" + c for c in self.hw_changes)
        if self.tray and self.tray.isVisible() and not self.isVisible():
            self.tray.showMessage(APP_NAME, text, QSystemTrayIcon.Information, 10000)
        else:
            QMessageBox.information(self, APP_NAME, text + "\n\n「パーツ交換の記録」に残しました。")

    def on_tab_changed(self, index):
        self.settings.setValue("window/tab", index)
        current = self.tabs.widget(index)
        if hasattr(current, "refresh"):
            current.refresh()  # 切り替えたらすぐ最新にする

    # ---------- 設定 ----------

    def build_settings_menu(self):
        menu = QMenu(self)
        theme_menu = menu.addMenu("配色")
        group = QActionGroup(self)
        current = self.settings.value("view/theme", "auto")
        for value, text in (("auto", "Ubuntuの設定に合わせる"), ("light", "明るい"), ("dark", "暗い")):
            act = theme_menu.addAction(text)
            act.setCheckable(True)
            act.setChecked(value == current)
            act.triggered.connect(lambda _c=False, v=value: self.set_theme(v))
            group.addAction(act)
        menu.addSeparator()
        self.tray_action = menu.addAction("閉じても画面上部のバーに残る（常駐）")
        self.tray_action.setCheckable(True)
        self.tray_action.setChecked(self.tray_enabled())
        self.tray_action.toggled.connect(self.set_tray_enabled)
        self.autostart_action = menu.addAction("ログインしたら、バーに常駐して起動する")
        self.autostart_action.setCheckable(True)
        self.autostart_action.setChecked(AUTOSTART_FILE.exists())
        self.autostart_action.toggled.connect(self.set_autostart)
        if not QSystemTrayIcon.isSystemTrayAvailable():
            for act in (self.tray_action, self.autostart_action):
                act.setEnabled(False)
                act.setText(act.text() + "（このデスクトップでは使えません）")
        return menu

    def set_theme(self, value):
        self.settings.setValue("view/theme", value)
        QMessageBox.information(self, APP_NAME, "配色は、次にくみ窓を起動したときから変わります。")

    def tray_enabled(self):
        return self.settings.value("tray/enabled", "true") == "true"

    def set_tray_enabled(self, on):
        self.settings.setValue("tray/enabled", "true" if on else "false")
        if self.tray:
            self.tray.setVisible(on)

    def set_autostart(self, on):
        try:
            if on:
                AUTOSTART_FILE.parent.mkdir(parents=True, exist_ok=True)
                AUTOSTART_FILE.write_text(
                    "[Desktop Entry]\nType=Application\nName=くみ窓\n"
                    "Comment=CPU温度をバーに表示します\nExec=kumimado --tray\nIcon=kumimado\n"
                    "Terminal=false\nX-GNOME-Autostart-enabled=true\n", encoding="utf-8")
                if not self.tray_action.isChecked():
                    self.tray_action.setChecked(True)
            elif AUTOSTART_FILE.exists():
                AUTOSTART_FILE.unlink()
        except OSError as exc:
            QMessageBox.warning(self, APP_NAME, f"設定できませんでした。\n{exc}")

    # ---------- バーのアイコン ----------

    def cpu_temp(self):
        """センサーの中から、CPUの温度を1つ選んで返す"""
        temps = [s for s in self.sensor_tab.latest if s["kind"] == "temp" and not s.get("detail")]
        for test in (lambda s: s["group"].startswith("CPU") and "Tctl" in s.get("orig_label", ""),
                     lambda s: s["group"].startswith("CPU") and s.get("orig_label", "").startswith("CPU"),
                     lambda s: s["group"].startswith("CPU"),
                     lambda s: s.get("orig_label", "").startswith("CPU温度")):
            for s in temps:
                if test(s):
                    return s["value"]
        return None

    def update_tray(self):
        total, idle = sysinfo.cpu_usage_sample()
        last_total, last_idle = self._cpu_stat
        self._cpu_stat = (total, idle)
        if total > last_total:
            self._cpu_usage = round(100 * (1 - (idle - last_idle) / (total - last_total)))
        if not (self.tray and self.tray.isVisible()):
            return
        temp = self.cpu_temp()
        self.tray.setIcon(temp_icon(temp))
        mem = sysinfo.memory_info()
        lines = [APP_NAME,
                 f"CPU {temp:.0f} ℃　使用率 {self._cpu_usage}%" if temp is not None
                 else f"CPU使用率 {self._cpu_usage}%",
                 f"メモリ {mem['used'] / 1024 / 1024:.1f} / {mem['total'] / 1024 / 1024:.1f} GB"]
        self.tray.setToolTip("\n".join(lines))

    def on_tray_activated(self, reason):
        if reason in (QSystemTrayIcon.Trigger, QSystemTrayIcon.DoubleClick):
            if self.isVisible() and not self.isMinimized():
                self.hide()
            else:
                self.show_window()

    def show_window(self):
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def quit_app(self):
        self.quitting = True
        self.close()
        QApplication.quit()

    def save_window_state(self):
        self.settings.setValue("window/geometry", self.saveGeometry())
        self.settings.setValue("window/tab", self.tabs.currentIndex())

    def closeEvent(self, event):
        self.save_window_state()
        if not self.quitting and self.tray and self.tray.isVisible():
            # バーに残る：窓だけ隠して、温度の見張りと記録は続ける
            event.ignore()
            self.hide()
            if self.settings.value("tray/told", "false") != "true":
                self.settings.setValue("tray/told", "true")
                self.tray.showMessage(APP_NAME, "くみ窓は画面上部のバーに残っています。"
                                      "終わるときは、バーのアイコンから「くみ窓を終了する」を選んでください。",
                                      QSystemTrayIcon.Information, 8000)
            return
        self.sensor_tab.close_log()  # 記録中ならファイルをきちんと閉じる
        self.bench_tab.stop()
        if self.tray:
            self.tray.hide()
        super().closeEvent(event)
        QApplication.quit()

    def read_admin(self):
        for b in (self.memory_tab.slot_button, self.storage_tab.health_button):
            b.setEnabled(False)
            b.setText("読んでいます…")
        self.reader.start()

    def admin_done(self, result, error):
        self.memory_tab.slot_button.setEnabled(True)
        self.storage_tab.health_button.setEnabled(True)
        self.memory_tab.slot_button.setText("詳細を読む（パスワード）")
        self.storage_tab.health_button.setText("健康状態を読む（パスワード）")
        self.memory_tab.show_admin(result, error)
        self.storage_tab.show_admin(result, error)
        if result:
            changes, _first = history.record(result)  # メモリの内訳も記録に残す
            self.history_tab.fill()
            if self.checkup_tab.done_once or self.tabs.currentWidget() is self.checkup_tab:
                self.checkup_tab.run()

    def export_report(self):
        default = Path.home() / f"くみ窓レポート_{datetime.now():%Y%m%d_%H%M}.txt"
        path, _ = QFileDialog.getSaveFileName(self, "レポートの保存先", str(default),
                                              "テキストファイル (*.txt)")
        if not path:
            return
        text = report.make_report(APP_VERSION, self.reader.result, self.sensor_tab.latest)
        try:
            Path(path).write_text(text, encoding="utf-8")
        except OSError as exc:
            QMessageBox.warning(self, APP_NAME, f"保存できませんでした。\n{exc}")
            return
        note = "" if self.reader.result else (
            "\n\n※ メモリのスロット情報とSSDの健康状態も入れたいときは、"
            "先に「詳細を読む」でパスワードを入れてから書き出してください。")
        QMessageBox.information(self, APP_NAME, f"保存しました。\n{path}{note}")

    def refresh(self):
        # センサーは最低・最高・グラフ・通知・記録のために、いつも読んでおく
        self.sensor_tab.sample()
        self.update_tray()
        if not self.isVisible():
            return  # 窓を隠しているときは、画面の更新はしない
        # 画面の更新は見ているタブだけにして、無駄にCPUを使わない
        current = self.tabs.currentWidget()
        if hasattr(current, "refresh"):
            current.refresh()


def app_icon():
    """アイコン：インストール済みならテーマから、ソースから動かすときは packaging フォルダから"""
    icon = QIcon.fromTheme("kumimado")
    if icon.isNull():
        for path in (Path(__file__).resolve().parent / "packaging" / "kumimado.svg",
                     Path("/usr/share/icons/hicolor/scalable/apps/kumimado.svg")):
            if path.exists():
                return QIcon(str(path))
    return icon


def main():
    # ランチャー（Dock）が、メニューの「くみ窓」と同じアプリだと分かるように、
    # 窓の名前を kumimado（kumimado.desktop と同じ）にしておく
    app = QApplication(["kumimado"] + sys.argv[1:])
    app.setApplicationName("kumimado")
    app.setDesktopFileName("kumimado")
    app.setWindowIcon(app_icon())
    app.setStyle("Fusion")
    font = QFont()
    font.setFamilies(["Noto Sans CJK JP", "Noto Sans JP", "IPAGothic", "sans-serif"])
    font.setPointSize(10)
    app.setFont(font)
    settings = QSettings("kumimado", "kumimado")
    apply_theme(app, settings.value("view/theme", "auto"))
    app.setQuitOnLastWindowClosed(False)  # バーに残れるように（終了は MainWindow が決める）
    window = MainWindow(start_hidden="--tray" in sys.argv)
    if not window.start_hidden:
        window.show()
    QTimer.singleShot(1500, window.tell_hw_changes)
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
