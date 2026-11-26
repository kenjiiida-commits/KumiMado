"""くみ窓：管理者権限で読んだ情報を、画面に出す形に整える部分"""

import shutil
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
HELPER = APP_DIR / "kumimado_helper.py"
INSTALLED_HELPER = Path("/usr/lib/kumimado/kumimado_helper.py")


def helper_command():
    """pkexec で helper を動かすコマンド。使えなければ None。"""
    if not shutil.which("pkexec"):
        return None
    if HELPER == INSTALLED_HELPER and INSTALLED_HELPER.exists():
        # DEBでインストールした場合：polkitの設定で日本語の説明が出る
        return ["pkexec", str(INSTALLED_HELPER)]
    return ["pkexec", "/usr/bin/python3", "-I", str(HELPER)]


def _hours_text(hours):
    if hours is None:
        return "（取得できません）"
    days = hours / 24
    if days >= 365:
        return f"{hours:,} 時間（約{days / 365:.1f}年分）"
    return f"{hours:,} 時間（約{days:.0f}日分）"


def _tb_text(num_bytes):
    if num_bytes is None:
        return "（取得できません）"
    if num_bytes >= 1e12:
        return f"{num_bytes / 1e12:.1f} TB"
    return f"{num_bytes / 1e9:.0f} GB"


def drive_health(data):
    """smartctl の結果（JSON）から、画面に出す項目を作る"""
    if not data:
        return None
    passed = (data.get("smart_status") or {}).get("passed")
    nvme = data.get("nvme_smart_health_information_log")
    result = {"status": "良好", "life": "（取得できません）", "written": "（取得できません）",
              "hours": _hours_text((data.get("power_on_time") or {}).get("hours")),
              "cycles": "（取得できません）", "errors": "なし", "warnings": []}

    if nvme:
        used = nvme.get("percentage_used")
        if used is not None:
            result["life"] = f"{max(100 - used, 0)} %（使った量 {used} %）"
            if used >= 90:
                result["warnings"].append("寿命の目安の9割以上を使っています")
        units = nvme.get("data_units_written")
        if units is not None:
            result["written"] = _tb_text(units * 512_000)  # 1単位＝512,000バイト
        result["hours"] = _hours_text(nvme.get("power_on_hours"))
        if nvme.get("power_cycles") is not None:
            result["cycles"] = f"{nvme['power_cycles']:,} 回"
        media = nvme.get("media_errors") or 0
        if media:
            result["errors"] = f"記録面のエラー {media:,} 件"
            result["warnings"].append("記録面のエラーがあります")
        if nvme.get("critical_warning"):
            result["warnings"].append("SSD自身が警告を出しています")
        spare, threshold = nvme.get("available_spare"), nvme.get("available_spare_threshold")
        if spare is not None and threshold is not None and spare < threshold:
            result["warnings"].append("予備の領域が少なくなっています")
        unsafe = nvme.get("unsafe_shutdowns")
        if unsafe is not None:
            result["unsafe"] = f"{unsafe:,} 回"
    else:
        table = {a.get("id"): a for a in
                 (data.get("ata_smart_attributes") or {}).get("table", [])}

        def raw(attr_id):
            a = table.get(attr_id)
            return (a.get("raw") or {}).get("value") if a else None

        if data.get("power_cycle_count") is not None:
            result["cycles"] = f"{data['power_cycle_count']:,} 回"
        for attr_id in (231, 177, 233, 202):  # メーカーごとに違う「寿命」の項目
            if attr_id in table and table[attr_id].get("value") is not None:
                result["life"] = f"{table[attr_id]['value']} %（メーカーの目安）"
                break
        lbas = raw(241)
        if lbas is not None:
            result["written"] = _tb_text(lbas * 512)
        bad = {"代替処理済みのセクタ": raw(5), "代替待ちのセクタ": raw(197),
               "回復できないセクタ": raw(198)}
        bad = {k: v for k, v in bad.items() if v}
        if bad:
            result["errors"] = "、".join(f"{k} {v:,}" for k, v in bad.items())
            result["warnings"].append("不良セクタがあります")

    if passed is False:
        result["status"] = "危険：すぐにバックアップを取ってください"
    elif result["warnings"]:
        result["status"] = "注意：" + "／".join(result["warnings"])
    return result
