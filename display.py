"""くみ窓：画面（モニター）の情報を調べる部分

- 今の解像度・リフレッシュレート・拡大率 … Qt（QScreen）から
- モニターの名前・最大のリフレッシュレート・大きさ・接続端子 … /sys/class/drm の EDID から
"""

import os
import re
from pathlib import Path

import sysinfo

DRM_DIR = Path("/sys/class/drm")

_CONNECTOR_NAMES = {
    "HDMI": "HDMI", "DP": "DisplayPort", "eDP": "ノートPCの内蔵画面（eDP）", "DVI": "DVI",
    "VGA": "VGA（アナログ）", "LVDS": "ノートPCの内蔵画面（LVDS）", "USB": "USB-C",
}


def _connector_type(name):
    """'HDMI-A-1' → 'HDMI'"""
    base = re.sub(r"-\d+$", "", name)
    for key, label in _CONNECTOR_NAMES.items():
        if base.startswith(key):
            return label
    return base


def parse_edid(data):
    """EDID（モニターが自分で持っている情報）を読む。読めなければ None。"""
    if len(data) < 128 or data[:8] != b"\x00\xff\xff\xff\xff\xff\xff\x00":
        return None
    raw = (data[8] << 8) | data[9]
    maker = "".join(chr(((raw >> s) & 0x1F) + 64) for s in (10, 5, 0))
    info = {"maker_id": maker, "name": "", "serial_text": "", "width_cm": data[21],
            "height_cm": data[22], "year": data[17] + 1990 if data[17] else None,
            "max_hz": None, "min_hz": None, "native": None}
    for i in range(4):
        d = data[54 + i * 18: 72 + i * 18]
        if d[0] == 0 and d[1] == 0:
            tag = d[3]
            text = d[5:18].split(b"\x0a")[0].decode("ascii", "replace").strip()
            if tag == 0xFC:
                info["name"] = text
            elif tag == 0xFD:
                # 対応しているリフレッシュレートの範囲
                min_v, max_v = d[5], d[6]
                if d[4] & 0x01:
                    min_v += 255
                if d[4] & 0x02:
                    max_v += 255
                info["min_hz"], info["max_hz"] = min_v, max_v
        elif i == 0:
            # いちばん最初の詳しいタイミング＝そのモニター本来の解像度
            w = d[2] | ((d[4] & 0xF0) << 4)
            h = d[5] | ((d[7] & 0xF0) << 4)
            if w and h:
                info["native"] = (w, h)
    return info


# よく見かけるメーカー記号
_MAKERS = {
    "ACR": "Acer", "AUS": "ASUS", "BNQ": "BenQ", "DEL": "Dell", "GSM": "LG",
    "HWP": "HP", "IOD": "アイ・オー・データ", "LEN": "Lenovo", "MSI": "MSI", "NEC": "NEC",
    "PHL": "Philips", "SAM": "Samsung", "SNY": "Sony", "VSC": "ViewSonic", "EIZ": "EIZO",
    "MEI": "Panasonic", "SHP": "シャープ", "BOE": "BOE", "AUO": "AU Optronics",
    "CMN": "Chimei Innolux", "SDC": "Samsung", "LGD": "LG Display", "GBT": "GIGABYTE",
    "AOC": "AOC", "HKC": "HKC", "IVM": "iiyama", "MAX": "Maxdata", "TOS": "東芝",
}


def drm_connectors():
    """つながっている画面の端子の一覧（EDIDつき）"""
    result = []
    if not DRM_DIR.exists():
        return result
    gpu_names = {g["address"]: g["name"] for g in sysinfo.gpu_list_cached()}
    for d in sorted(DRM_DIR.glob("card*-*")):
        if sysinfo._read(d / "status") != "connected":
            continue
        connector = d.name.split("-", 1)[1]  # card1-HDMI-A-1 → HDMI-A-1
        card = d.name.split("-", 1)[0]
        pci = os.path.basename(os.path.realpath(DRM_DIR / card / "device"))
        try:
            edid = parse_edid((d / "edid").read_bytes())
        except OSError:
            edid = None
        modes = sysinfo._read(d / "modes").splitlines()
        result.append({
            "connector": connector,
            "type": _connector_type(connector),
            "gpu": gpu_names.get(pci, pci),
            "edid": edid,
            "best_mode": modes[0] if modes else "",
        })
    return result


def _match(screen_name, model, connectors):
    """Qt の画面と DRM の端子を結びつける"""
    norm = lambda s: re.sub(r"[^a-z0-9]", "", s.lower())
    for c in connectors:
        if norm(c["connector"]) == norm(screen_name):
            return c
    for c in connectors:
        if c["edid"] and model and norm(c["edid"]["name"]) == norm(model):
            return c
    return connectors[0] if len(connectors) == 1 else None


def monitors(screens):
    """Qt の QScreen の一覧と EDID を合わせた、画面ごとの情報"""
    connectors = drm_connectors()
    result = []
    for s in screens:
        ratio = s.devicePixelRatio()
        geo = s.geometry()
        width, height = round(geo.width() * ratio), round(geo.height() * ratio)
        hz = s.refreshRate()
        c = _match(s.name(), s.model(), connectors)
        edid = c["edid"] if c else None
        maker = ""
        if edid:
            maker = _MAKERS.get(edid["maker_id"], edid["maker_id"])
        elif s.manufacturer():
            maker = s.manufacturer()
        name = (edid["name"] if edid and edid["name"] else s.model()) or s.name()
        size = ""
        inch = None
        if edid and edid["width_cm"] and edid["height_cm"]:
            inch = (edid["width_cm"] ** 2 + edid["height_cm"] ** 2) ** 0.5 / 2.54
            size = f"約 {inch:.1f} インチ（{edid['width_cm']} × {edid['height_cm']} cm）"
        elif s.physicalSize().width() > 0:
            w, h = s.physicalSize().width(), s.physicalSize().height()
            inch = (w ** 2 + h ** 2) ** 0.5 / 25.4
            size = f"約 {inch:.1f} インチ"
        max_hz = edid["max_hz"] if edid else None
        native = edid["native"] if edid else None
        result.append({
            "name": name,
            "maker": maker or "不明",
            "qt_name": s.name(),
            "connector": f"{c['type']}（{c['connector']}）" if c else "不明",
            "gpu": c["gpu"] if c else "不明",
            "resolution": f"{width} × {height}",
            "width": width, "height": height,
            "hz": hz,
            "scale": ratio,
            "size": size or "不明",
            "year": f"{edid['year']}年ごろ" if edid and edid["year"] else "不明",
            "max_hz": max_hz,
            "native": native,
            "primary": False,
        })
    return result


def advice(m):
    """この画面について、気をつけたほうがいいこと（なければ空のリスト）"""
    notes = []
    if m["max_hz"] and m["hz"] and m["max_hz"] - m["hz"] >= 10:
        notes.append(f"このモニターは最大 {m['max_hz']}Hz まで出せますが、今は {m['hz']:.0f}Hz で動いています。"
                     "「設定」→「ディスプレイ」の「リフレッシュレート」で上げられることがあります"
                     "（ケーブルや端子によっては出せないこともあります）。")
    if m["native"] and (m["width"], m["height"]) != m["native"] and m["scale"] == 1:
        nw, nh = m["native"]
        notes.append(f"このモニター本来の解像度は {nw} × {nh} です。今の {m['resolution']} だと、"
                     "文字が少しぼやけて見えることがあります。")
    return notes
