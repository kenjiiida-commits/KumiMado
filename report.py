"""くみ窓：全部の情報をテキストのレポートにまとめる部分"""

import platform
from datetime import datetime

import admin
import sysinfo


def _section(lines, title):
    lines.append("")
    lines.append(f"■ {title}")
    lines.append("-" * 40)


def _row(lines, label, value):
    lines.append(f"  {label}：{value}")


def make_report(version, admin_result=None, sensors=None):
    lines = [f"くみ窓 Ver.{version} パソコン情報レポート",
             f"作成日時：{datetime.now():%Y年%m月%d日 %H:%M}",
             f"コンピューター名：{platform.node()}"]

    # CPU
    cpu = sysinfo.cpu_static()
    _section(lines, "CPU")
    _row(lines, "名前", cpu["name"])
    _row(lines, "コア／スレッド", f"{cpu['cores']}／{cpu['threads']}")
    _row(lines, "クロック", f"最大 {cpu['max_clock']}、最小 {cpu['min_clock']}")
    for key, value in cpu["caches"].items():
        _row(lines, f"キャッシュ {key}", value)
    _row(lines, "対応している命令", "、".join(cpu["instructions"]))

    # マザーボード
    b = sysinfo.board_info()
    _section(lines, "マザーボード・BIOS・OS")
    _row(lines, "マザーボード", f"{b['board_vendor']} {b['board_name']}（{b['board_version']}）")
    _row(lines, "BIOS", f"{b['bios_vendor']} バージョン {b['bios_version']}（{b['bios_date']}）")
    _row(lines, "OS", f"{b['os']}（カーネル {b['kernel']}）")

    # メモリ
    m = sysinfo.memory_info()
    _section(lines, "メモリ")
    _row(lines, "合計", sysinfo.format_gb(m["total"]))
    _row(lines, "使用中", sysinfo.format_gb(m["used"]))
    mem = (admin_result or {}).get("memory", {})
    if mem.get("slots"):
        if mem.get("max_capacity"):
            _row(lines, "最大で載せられる量", mem["max_capacity"])
        for x in mem["slots"]:
            if x["installed"]:
                _row(lines, f"スロット {x['locator']}",
                     f"{x['size']} {x['type']} 定格 {x['speed']}／今 {x['configured']}"
                     f"　{x['manufacturer']} {x['part']}")
            else:
                _row(lines, f"スロット {x['locator']}", "空き")
    else:
        _row(lines, "スロット情報", "（管理者権限で読んでいません）")

    # GPU
    _section(lines, "GPU")
    if not sysinfo.gpu_list():
        lines.append("  （見つかりません）")
    for gpu in sysinfo.gpu_list():
        live = sysinfo.gpu_live(gpu)
        lines.append(f"  ・{gpu['name']}（{gpu['kind']}）")
        _row(lines, "  ドライバ", gpu["driver"])
        _row(lines, "  PCIe接続", live["pcie"])
        _row(lines, "  ビデオメモリ", live["vram"])

    # ストレージ
    _section(lines, "ストレージ")
    drives = (admin_result or {}).get("storage", {}).get("drives", {})
    for d in sysinfo.storage_list():
        lines.append(f"  ・{d['model']}（{d['name']}）")
        _row(lines, "  種類・容量", f"{d['kind']}、{d['size']}")
        _row(lines, "  接続", d["link"])
        health = admin.drive_health(drives.get(d["name"]))
        if health:
            _row(lines, "  健康状態", health["status"])
            _row(lines, "  残り寿命の目安", health["life"])
            _row(lines, "  書き込んだ量", health["written"])
            _row(lines, "  電源が入っていた時間", health["hours"])
        for p in d["parts"]:
            _row(lines, f"  {p['name']}", f"{p['fstype']} {p['size']} {p['usage']} {p['mount']}".strip())

    # センサー
    if sensors:
        _section(lines, "センサー（書き出した瞬間の値）")
        group = None
        for s in sensors:
            if s["group"] != group:
                group = s["group"]
                lines.append(f"  ・{group}")
            _row(lines, f"  {s['label']}", sysinfo.format_sensor(s["kind"], s["value"]))

    lines.append("")
    return "\n".join(lines)
