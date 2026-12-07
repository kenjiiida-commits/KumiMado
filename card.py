"""くみ窓：スペックカード（パソコンの構成を1枚の画像にしたもの）を描く部分

16:9（1600×900）の画像にします。YouTubeの動画やSNSにそのまま使える大きさです。
"""

from datetime import datetime

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontMetrics, QImage, QLinearGradient, QPainter, QPen

import sysinfo

WIDTH, HEIGHT = 1600, 900
FONT_FAMILIES = ["Noto Sans CJK JP", "Noto Sans JP", "IPAGothic", "sans-serif"]


def collect(admin_result=None, bench=None):
    """カードに書く内容を集める"""
    cpu = sysinfo.cpu_static()
    board = sysinfo.board_info()
    mem = sysinfo.memory_info()
    mem_text = f"{round(mem['total'] / 1024 / 1024)} GB"
    slots = [s for s in ((admin_result or {}).get("memory") or {}).get("slots", []) if s.get("installed")]
    if slots:
        s = slots[0]
        mem_text = f"{mem_text}（{s['size']} × {len(slots)}枚　{s['type']} {s['configured'] or s['speed']}）"
    rows = [
        ("CPU", f"{cpu['name']}"),
        ("", f"{cpu['cores']}／{cpu['threads']}　最大 {cpu['max_clock']}"),
        ("マザーボード", f"{board['board_vendor']} {board['board_name']}".strip()),
        ("メモリ", mem_text),
    ]
    for i, g in enumerate(sysinfo.gpu_list()):
        rows.append(("GPU" if i == 0 else "", f"{g['name']}（{'内蔵' if g['integrated'] else 'グラフィックボード'}）"))
    for i, d in enumerate(d for d in sysinfo.storage_list() if d["kind"] != "USB接続のドライブ"):
        rows.append(("ストレージ" if i == 0 else "", f"{d['model']}　{d['size']}（{d['kind']}）"))
    rows.append(("OS", f"{board['os']}"))
    if bench and (bench.get("single") or bench.get("multi")):
        rows.append(("くみ窓ベンチ", f"1コア {bench.get('single') or '―'}　／　全コア {bench.get('multi') or '―'}"))
    return rows


def _font(px, bold=False):
    f = QFont()
    f.setFamilies(FONT_FAMILIES)
    f.setPixelSize(px)
    f.setBold(bold)
    return f


def render(title, rows, badge_image=None, app_version=""):
    """カードの画像（QImage）を作る"""
    img = QImage(WIDTH, HEIGHT, QImage.Format_ARGB32)
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing)
    p.setRenderHint(QPainter.TextAntialiasing)

    # 背景（夜空のような紺のグラデーション）
    grad = QLinearGradient(0, 0, WIDTH, HEIGHT)
    grad.setColorAt(0, QColor("#0f2a44"))
    grad.setColorAt(1, QColor("#1d4e7a"))
    p.fillRect(img.rect(), grad)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(255, 255, 255, 18))
    p.drawEllipse(QRectF(WIDTH - 520, -260, 820, 820))

    # タイトル
    p.setPen(QColor("#ffffff"))
    p.setFont(_font(64, True))
    p.drawText(QRectF(80, 60, WIDTH - 420, 90), Qt.AlignLeft | Qt.AlignVCenter, title)
    p.setPen(QColor("#9fc7ee"))
    p.setFont(_font(26))
    p.drawText(QRectF(84, 150, WIDTH - 420, 40), Qt.AlignLeft | Qt.AlignVCenter,
               f"{datetime.now():%Y年%m月%d日}　のパソコンの中身")

    # CPUマーク
    if badge_image is not None:
        size = 230
        p.drawImage(QRectF(WIDTH - 80 - size, 50, size, size), badge_image)

    # 表
    top, line_h = 230, 50
    max_rows = (HEIGHT - top - 110) // line_h
    label_w = 230
    p.setPen(QPen(QColor(255, 255, 255, 40), 1))
    for i, (label, value) in enumerate(rows[:max_rows]):
        y = top + i * line_h
        if label:
            p.drawLine(80, y - 4, WIDTH - 80, y - 4)
        p.setFont(_font(28, True))
        p.setPen(QColor("#8cc4ff"))
        p.drawText(QRectF(80, y, label_w, line_h), Qt.AlignLeft | Qt.AlignVCenter, label)
        p.setFont(_font(30))
        p.setPen(QColor("#ffffff"))
        width = WIDTH - 160 - label_w
        text = QFontMetrics(_font(30)).elidedText(value, Qt.ElideRight, int(width))
        p.drawText(QRectF(80 + label_w, y, width, line_h), Qt.AlignLeft | Qt.AlignVCenter, text)
        p.setPen(QPen(QColor(255, 255, 255, 40), 1))

    # 下の帯
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(0, 0, 0, 70))
    p.drawRect(QRectF(0, HEIGHT - 70, WIDTH, 70))
    p.setPen(QColor("#cfe3f5"))
    p.setFont(_font(24))
    p.drawText(QRectF(80, HEIGHT - 70, WIDTH - 160, 70), Qt.AlignLeft | Qt.AlignVCenter,
               f"くみ窓 {app_version} で作成")
    p.drawText(QRectF(80, HEIGHT - 70, WIDTH - 160, 70), Qt.AlignRight | Qt.AlignVCenter,
               "github.com/kenjiiida-commits/KumiMado")
    p.end()
    return img
