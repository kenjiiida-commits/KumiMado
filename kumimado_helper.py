#!/usr/bin/python3
"""くみ窓：管理者権限で詳しい情報を読む係

くみ窓の「詳細を読む」ボタンから pkexec（パスワード入力）で呼ばれます。
読むだけで、パソコンの設定は何も変更しません。
結果は JSON にして画面（標準出力）に出します。

- メモリのスロット情報 … dmidecode
- SSD/HDDの健康状態 … smartctl（smartmontools）
"""

import json
import os
import re
import shutil
import subprocess

# 管理者権限で動くので、決まった場所のコマンドだけを使う
os.environ["PATH"] = "/usr/sbin:/usr/bin:/sbin:/bin"


def run(cmd):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=30,
                              check=False).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


def parse_dmidecode(text):
    """dmidecode の出力を、区切りごとの辞書のリストにする"""
    blocks, cur = [], None
    for line in text.splitlines():
        if line and not line.startswith(("\t", " ")):
            if cur:
                blocks.append(cur)
            cur = {"_title": line.strip()}
        elif cur is not None and ":" in line and line.startswith("\t") and not line.startswith("\t\t"):
            key, _, value = line.strip().partition(":")
            cur[key.strip()] = value.strip()
    if cur:
        blocks.append(cur)
    return blocks


def memory():
    if not shutil.which("dmidecode"):
        return {"error": "dmidecode が入っていません（sudo apt install dmidecode）"}
    arrays = [b for b in parse_dmidecode(run(["dmidecode", "-t", "16"]))
              if b["_title"].startswith("Physical Memory Array")]
    devices = [b for b in parse_dmidecode(run(["dmidecode", "-t", "17"]))
               if b["_title"].startswith("Memory Device")]
    slots = []
    for d in devices:
        size = d.get("Size", "")
        installed = bool(re.match(r"\d", size))
        slots.append({
            "locator": d.get("Locator", ""),
            "bank": d.get("Bank Locator", ""),
            "installed": installed,
            "size": size if installed else "",
            "type": d.get("Type", "") if installed else "",
            "form": d.get("Form Factor", ""),
            "speed": d.get("Speed", "") if installed else "",
            "configured": d.get("Configured Memory Speed", "") if installed else "",
            "manufacturer": d.get("Manufacturer", "") if installed else "",
            "part": d.get("Part Number", "").strip() if installed else "",
            "rank": d.get("Rank", "") if installed else "",
            "voltage": d.get("Configured Voltage", "") if installed else "",
        })
    max_capacity = arrays[0].get("Maximum Capacity", "") if arrays else ""
    return {"slots": slots, "max_capacity": max_capacity}


def storage():
    if not shutil.which("smartctl"):
        return {"error": "smartctl が入っていません（sudo apt install smartmontools）"}
    try:
        scan = json.loads(run(["smartctl", "--scan-open", "-j"]) or "{}")
    except ValueError:
        scan = {}
    drives = {}
    for dev in scan.get("devices", []):
        path = dev.get("name", "")
        if not path.startswith("/dev/"):
            continue
        try:
            data = json.loads(run(["smartctl", "-a", "-j", path]) or "{}")
        except ValueError:
            continue
        # NVMe は /dev/nvme0 → くみ窓の画面では nvme0n1 として扱う
        name = os.path.basename(path)
        if re.fullmatch(r"nvme\d+", name):
            name += "n1"
        drives[name] = data
    return {"drives": drives}


def main():
    print(json.dumps({"memory": memory(), "storage": storage()}, ensure_ascii=False))


if __name__ == "__main__":
    main()
