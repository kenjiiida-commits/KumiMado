"""くみ窓：接続機器（USB・PCIe）を調べる部分

管理者権限なしで読める /sys だけを使います（名前は lspci や usb.ids から補います）。
"""

import os
import re
from pathlib import Path

import sysinfo

USB_DIR = Path("/sys/bus/usb/devices")
PCI_DIR = Path("/sys/bus/pci/devices")


def _read(path, default=""):
    return sysinfo._read(path, default)


# ------------------------------------------------------------
# USB
# ------------------------------------------------------------

# 速さ（Mbps）→ 規格の名前
_USB_SPEED = {
    "1.5": "USB 1.0（1.5Mbps）",
    "12": "USB 1.1（12Mbps）",
    "480": "USB 2.0（480Mbps）",
    "5000": "USB 3.2 Gen1（5Gbps）",
    "10000": "USB 3.2 Gen2（10Gbps）",
    "20000": "USB 3.2 Gen2x2（20Gbps）",
    "40000": "USB4（40Gbps）",
    "80000": "USB4 v2（80Gbps）",
}

# USBの機器の種類（クラス番号 → 日本語）
_USB_CLASS = {
    "01": "音声", "02": "通信", "03": "入力機器（キーボード・マウスなど）", "05": "物理入力",
    "06": "画像（カメラ・スキャナ）", "07": "プリンター", "08": "記憶装置（USBメモリ・ドライブ）",
    "09": "ハブ", "0a": "通信データ", "0b": "スマートカード", "0e": "ビデオ（Webカメラ）",
    "0f": "健康機器", "10": "オーディオ／ビデオ", "11": "ビルボード", "e0": "無線（Bluetoothなど）",
    "ef": "その他", "fe": "特定用途", "ff": "メーカー独自",
}

_usb_ids_cache = None


def _usb_ids():
    """usb.ids（USB機器の名前辞書）を読む"""
    global _usb_ids_cache
    if _usb_ids_cache is not None:
        return _usb_ids_cache
    vendors, products = {}, {}
    for path in ("/usr/share/hwdata/usb.ids", "/usr/share/misc/usb.ids", "/var/lib/usbutils/usb.ids"):
        text = _read(path)
        if not text:
            continue
        vendor = None
        for line in text.splitlines():
            if not line or line.startswith("#"):
                continue
            if line.startswith("C "):  # ここから先は分類なので終わり
                break
            if not line.startswith("\t"):
                vid, _, name = line.partition("  ")
                vendor = vid.lower()
                vendors[vendor] = name.strip()
            elif not line.startswith("\t\t") and vendor:
                pid, _, name = line.strip().partition("  ")
                products[(vendor, pid.lower())] = name.strip()
        break
    _usb_ids_cache = (vendors, products)
    return _usb_ids_cache


def _usb_kind(dev):
    cls = _read(dev / "bDeviceClass").lower()
    if cls and cls != "00":
        return _USB_CLASS.get(cls, f"種類 {cls}")
    # 機器全体で決まっていないときは、中のインターフェースの種類を見る
    kinds = []
    for intf in sorted(dev.glob(f"{dev.name}:*")):
        k = _USB_CLASS.get(_read(intf / "bInterfaceClass").lower())
        if k and k not in kinds:
            kinds.append(k)
    return "・".join(kinds) or "不明"


def _usb_name(dev):
    vid, pid = _read(dev / "idVendor").lower(), _read(dev / "idProduct").lower()
    vendors, products = _usb_ids()
    product = _read(dev / "product") or products.get((vid, pid), "")
    maker = _read(dev / "manufacturer") or vendors.get(vid, "")
    if not product:
        product = f"ID {vid}:{pid}"
    return product, maker, f"{vid}:{pid}"


def _parent_name(name):
    """'1-2.3' → '1-2'、'1-2' → 'usb1'"""
    if "." in name:
        return name.rsplit(".", 1)[0]
    bus = name.split("-", 1)[0]
    return f"usb{bus}"


def usb_devices():
    """USB機器の一覧。[{name, parent, product, maker, ids, kind, speed, speed_text, root, port_speed}]
    root はコントローラー（ルートハブ）。"""
    if not USB_DIR.exists():
        return []
    devices = {}
    for d in USB_DIR.iterdir():
        if ":" in d.name:
            continue  # インターフェース（機器の中の機能）は飛ばす
        dev = Path(os.path.realpath(d))
        product, maker, ids = _usb_name(dev)
        speed = _read(dev / "speed")
        root = d.name.startswith("usb")
        info = {
            "name": d.name,
            "parent": None if root else _parent_name(d.name),
            "product": product,
            "maker": maker,
            "ids": ids,
            "kind": "コントローラー" if root else _usb_kind(dev),
            "speed": speed,
            "speed_text": _USB_SPEED.get(speed, f"{speed}Mbps" if speed else "不明"),
            "root": root,
        }
        if root:
            # どのPCI機器（USBコントローラー）につながっているか
            pci = os.path.basename(os.path.dirname(str(dev)))
            if re.match(r"[0-9a-f]{4}:", pci):
                _vendor, device, _sv, _sd = sysinfo.pci_names(PCI_DIR / pci)
                info["product"] = f"{device}（{pci}）"
        devices[d.name] = info

    # つながっているポートの最大の速さ（コントローラーの速さ）を調べる
    for info in devices.values():
        node = info
        while node and not node["root"]:
            node = devices.get(node["parent"])
        info["port_speed"] = node["speed"] if node else ""
    return sorted(devices.values(), key=lambda x: _sort_key(x["name"]))


def _sort_key(name):
    return [int(p) if p.isdigit() else p for p in re.split(r"[-.]|usb", name) if p != ""]


def slow_connection(info):
    """速い規格のポートに、遅い規格でつながっているか（ケーブルや挿す場所の見直しのヒント）"""
    try:
        return (not info["root"] and float(info["speed"]) < 5000 <= float(info["port_speed"])
                and "記憶装置" in info["kind"])
    except (ValueError, KeyError):
        return False


# ------------------------------------------------------------
# PCI／PCIe
# ------------------------------------------------------------

_PCI_CLASS = {
    "01": "ストレージ（SSDなど）", "02": "ネットワーク（LAN・Wi-Fi）", "03": "画面（GPU）",
    "04": "音・映像", "05": "メモリ", "06": "ブリッジ（内部の接続）", "07": "通信",
    "08": "システム", "09": "入力", "0c": "シリアル（USB・SMBusなど）", "0d": "無線",
    "10": "暗号", "11": "信号処理", "12": "処理アクセラレーター（NPUなど）",
    "13": "計測", "40": "コプロセッサー", "ff": "その他",
}
_PCI_SUBCLASS = {
    "0108": "NVMe SSD", "0106": "SATAコントローラー", "0200": "有線LAN", "0280": "Wi-Fi",
    "0300": "GPU", "0302": "GPU（計算用）", "0380": "GPU", "0403": "音（HDオーディオ）",
    "0c03": "USBコントローラー", "0c05": "SMBus", "0d11": "Bluetooth",
}
# 普段は見なくていい種類（内部のブリッジなど）
_MINOR = {"05", "06", "08", "11", "13"}


def _lspci_all():
    """lspci -vmm -D の結果を、場所ごとの辞書にする（1回だけ呼ぶ）"""
    out = sysinfo._run(["lspci", "-vmm", "-D"])
    result, cur = {}, {}
    for line in out.splitlines() + [""]:
        if not line.strip():
            if cur.get("Slot"):
                result[cur["Slot"]] = cur
            cur = {}
            continue
        key, _, value = line.partition(":")
        cur[key.strip()] = value.strip()
    return result


def pci_devices():
    """PCI機器の一覧。[{address, kind, name, maker, link, driver, minor}]"""
    if not PCI_DIR.exists():
        return []
    lspci = _lspci_all()
    devices = []
    for d in sorted(PCI_DIR.iterdir()):
        cls = _read(d / "class").replace("0x", "").lower()
        code, sub = cls[:2], cls[:4]
        kind = _PCI_SUBCLASS.get(sub) or _PCI_CLASS.get(code, f"種類 {code}")
        info = lspci.get(d.name)
        if info:
            name, maker = info.get("Device", ""), info.get("Vendor", "")
        else:
            maker, name, _sv, _sd = sysinfo.pci_names(d)
        has_link = (d / "current_link_speed").exists() and _read(d / "current_link_width") not in ("", "0")
        devices.append({
            "address": d.name,
            "kind": kind,
            "name": sysinfo._nice_gpu_name(name) if name else "不明",
            "maker": sysinfo._short_vendor(maker) if maker else "",
            "link": sysinfo.pcie_link(d) if has_link else "―",
            "driver": sysinfo._driver_name(d) or "なし",
            "minor": code in _MINOR or sub in ("0c05",),
        })
    return devices
