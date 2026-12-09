"""くみ窓：ノートPCのバッテリーを調べる部分（/sys/class/power_supply を読むだけ）"""

from pathlib import Path

POWER_DIR = Path("/sys/class/power_supply")

STATUS_TEXT = {
    "Charging": "充電中",
    "Discharging": "バッテリーで動いています",
    "Full": "満充電",
    "Not charging": "充電していません（つないだまま止めています）",
    "Unknown": "不明",
}


def _read(path):
    try:
        return path.read_text().strip()
    except OSError:
        return ""


def _num(path):
    text = _read(path)
    try:
        return int(text)
    except ValueError:
        return None


def batteries():
    """バッテリーの一覧。デスクトップPCでは空のリスト"""
    result = []
    if not POWER_DIR.is_dir():
        return result
    for d in sorted(POWER_DIR.iterdir()):
        if _read(d / "type") != "Battery":
            continue
        if _read(d / "scope") == "Device":  # マウスやキーボードの電池は除く
            continue
        # 容量は energy（µWh）か charge（µAh）のどちらかで出てくる
        full = _num(d / "energy_full") or _num(d / "charge_full")
        design = _num(d / "energy_full_design") or _num(d / "charge_full_design")
        now = _num(d / "energy_now") or _num(d / "charge_now")
        rate = _num(d / "power_now") or _num(d / "current_now")
        unit = "Wh" if _num(d / "energy_full") else "mAh"
        scale = 1_000_000 if unit == "Wh" else 1000
        b = {
            "name": d.name,
            "maker": _read(d / "manufacturer"),
            "model": _read(d / "model_name"),
            "tech": _read(d / "technology"),
            "status": STATUS_TEXT.get(_read(d / "status"), _read(d / "status") or "不明"),
            "raw_status": _read(d / "status"),
            "percent": _num(d / "capacity"),
            "cycles": _num(d / "cycle_count"),
            "unit": unit,
            "full": full / scale if full else None,
            "design": design / scale if design else None,
            "health": round(full / design * 100) if full and design else None,
            "minutes_left": None,
            "voltage": (_num(d / "voltage_now") or 0) / 1_000_000 or None,
        }
        if now and rate and rate > 0:
            if b["raw_status"] == "Discharging":
                b["minutes_left"] = round(now / rate * 60)
            elif b["raw_status"] == "Charging" and full:
                b["minutes_left"] = round((full - now) / rate * 60)
        result.append(b)
    return result


def health_text(health):
    if health is None:
        return "不明"
    if health >= 80:
        return f"{health}%（元気です）"
    if health >= 60:
        return f"{health}%（少し弱ってきています）"
    return f"{health}%（かなり弱っています。交換を考える時期です）"


def time_text(b):
    m = b["minutes_left"]
    if not m:
        return "―"
    label = "満充電まで" if b["raw_status"] == "Charging" else "残り"
    return f"{label} 約{m // 60}時間{m % 60}分"
