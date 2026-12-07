"""くみ窓：パーツ交換の記録

起動するたびに今の構成（CPU・マザーボード・BIOS・メモリ・GPU・ストレージ）を調べて、
前回と違っていたら、何が変わったかを年表に残します。
記録は ~/.local/share/kumimado/hardware_history.json に保存します。
"""

import json
from datetime import datetime
from pathlib import Path

import sysinfo

HISTORY_FILE = Path.home() / ".local" / "share" / "kumimado" / "hardware_history.json"


def snapshot(admin_result=None):
    """今の構成をまとめる（くらべやすいように、文字の一覧にする）"""
    cpu = sysinfo.cpu_static()
    board = sysinfo.board_info()
    mem = sysinfo.memory_info()
    snap = {
        "CPU": cpu["name"],
        "マザーボード": f"{board['board_vendor']} {board['board_name']}".strip(),
        "BIOS": f"{board['bios_version']}（{board['bios_date']}）",
        # メモリは内蔵GPUの取り分などで少しぶれるので、GB単位に丸める
        "メモリ": f"約 {round(mem['total'] / 1024 / 1024)} GB",
        "GPU": sorted(g["name"] for g in sysinfo.gpu_list()),
        "ストレージ": sorted(f"{d['model']}（{d['size']}）" for d in sysinfo.storage_list()
                         if d["kind"] != "USB接続のドライブ"),
        "OS": board["os"],
    }
    slots = ((admin_result or {}).get("memory") or {}).get("slots")
    if slots:
        snap["メモリの内訳"] = sorted(f"{s['size']} {s['type']} {s['manufacturer']} {s['part']}".strip()
                                 for s in slots if s.get("installed"))
    return snap


def load():
    try:
        data = json.loads(HISTORY_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except (OSError, ValueError):
        return []


def save(history):
    try:
        HISTORY_FILE.parent.mkdir(parents=True, exist_ok=True)
        HISTORY_FILE.write_text(json.dumps(history, ensure_ascii=False, indent=1), encoding="utf-8")
    except OSError:
        pass


def diff(old, new):
    """2つの構成をくらべて、変わったところを日本語の文の一覧で返す"""
    changes = []
    for key, value in new.items():
        if key not in old:
            if key == "メモリの内訳":
                continue  # 管理者権限で初めて読めただけなので、変化ではない
            changes.append(f"{key}：（新しく記録）{_text(value)}")
            continue
        before = old[key]
        if before == value:
            continue
        if isinstance(value, list):
            added = [v for v in value if v not in before]
            removed = [v for v in before if v not in value]
            for v in removed:
                changes.append(f"{key}を外した：{v}")
            for v in added:
                changes.append(f"{key}を追加：{v}")
        else:
            changes.append(f"{key}：{before} → {value}")
    return changes


def _text(value):
    return "、".join(value) if isinstance(value, list) else str(value)


def record(admin_result=None):
    """今の構成を記録する。返り値：(今回の変更点のリスト, 初めての記録か)"""
    history = load()
    snap = snapshot(admin_result)
    now = f"{datetime.now():%Y-%m-%d %H:%M}"
    if not history:
        history.append({"date": now, "snapshot": snap, "changes": ["はじめての記録"]})
        save(history)
        return [], True
    last = history[-1]["snapshot"]
    changes = diff(last, snap)
    if changes:
        history.append({"date": now, "snapshot": snap, "changes": changes})
        save(history)
    elif snap.get("メモリの内訳") and not last.get("メモリの内訳"):
        # 内訳が初めて読めたときは、最新の記録に書き足しておく（変化としては数えない）
        history[-1]["snapshot"]["メモリの内訳"] = snap["メモリの内訳"]
        save(history)
    return changes, False
