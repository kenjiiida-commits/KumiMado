"""くみ窓：パソコンの情報を集める部分

第1段階：CPU・マザーボード・メモリ
管理者権限なしで読める /proc と /sys だけを使っています。
"""

import os
import platform
import re
from pathlib import Path

CPU_DIR = Path("/sys/devices/system/cpu")
DMI_DIR = Path("/sys/class/dmi/id")

# メーカーが中身を書き忘れたときによく入っている文字列
_DMI_PLACEHOLDERS = {
    "", "to be filled by o.e.m.", "default string", "system product name",
    "system manufacturer", "system version", "not applicable", "none",
    "o.e.m.", "oem", "not specified", "x.x",
}

NOT_SET = "（未設定）"
UNKNOWN = "（取得できません）"


def _read(path, default=""):
    """ファイルを読んで中身を返す。読めなければ default を返す。"""
    try:
        return Path(path).read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return default


def _read_int(path):
    text = _read(path)
    try:
        return int(text)
    except ValueError:
        return None


def _online_cpus():
    """使える論理CPUのフォルダ（cpu0, cpu1, …）の一覧"""
    dirs = [p for p in CPU_DIR.glob("cpu[0-9]*") if p.name[3:].isdigit()]
    dirs.sort(key=lambda p: int(p.name[3:]))
    result = []
    for d in dirs:
        online = _read(d / "online", "1")  # cpu0 には online が無いことがある
        if online != "0":
            result.append(d)
    return result


# ------------------------------------------------------------
# CPU
# ------------------------------------------------------------

def _cpuinfo_first_block():
    """/proc/cpuinfo の最初のCPUの情報を辞書で返す"""
    info = {}
    text = _read("/proc/cpuinfo")
    for line in text.split("\n\n")[0].splitlines():
        if ":" in line:
            key, value = line.split(":", 1)
            info[key.strip()] = value.strip()
    return info


# 表示したい命令セット（/proc/cpuinfo の flags の名前 → 表示名）
_INSTRUCTION_SETS = [
    ("mmx", "MMX"), ("sse", "SSE"), ("sse2", "SSE2"), ("pni", "SSE3"),
    ("ssse3", "SSSE3"), ("sse4_1", "SSE4.1"), ("sse4_2", "SSE4.2"),
    ("sse4a", "SSE4A"), ("lm", "x86-64"), ("aes", "AES"), ("avx", "AVX"),
    ("avx2", "AVX2"), ("fma", "FMA3"), ("avx512f", "AVX-512"),
    ("avx_vnni", "AVX-VNNI"), ("sha_ni", "SHA"), ("bmi2", "BMI2"),
    ("svm", "AMD-V（仮想化）"), ("vmx", "VT-x（仮想化）"),
]


def _parse_cache_size(text):
    """'32K' や '16384K' をKB単位の数値に"""
    m = re.match(r"(\d+)\s*([KMG]?)", text.upper())
    if not m:
        return 0
    num, unit = int(m.group(1)), m.group(2)
    return num * {"": 1, "K": 1, "M": 1024, "G": 1024 * 1024}[unit]


def _format_kb(kb):
    if kb >= 1024 and kb % 1024 == 0:
        return f"{kb // 1024} MB"
    return f"{kb} KB"


def _caches(cpus):
    """キャッシュを集計する。{'L1データ': '32 KB × 6', ...}"""
    groups = {}  # (level, type) -> {shared_cpu_list: size_kb}
    for cpu in cpus:
        for idx in cpu.glob("cache/index[0-9]*"):
            level = _read(idx / "level")
            ctype = _read(idx / "type")
            size = _parse_cache_size(_read(idx / "size"))
            shared = _read(idx / "shared_cpu_list", cpu.name)
            if not level or not size:
                continue
            groups.setdefault((level, ctype), {})[shared] = size

    names = {
        ("1", "Data"): "L1データ", ("1", "Instruction"): "L1命令",
        ("2", "Unified"): "L2", ("3", "Unified"): "L3",
    }
    result = {}
    for key, label in names.items():
        if key in groups:
            sizes = list(groups[key].values())
            count = len(sizes)
            each = sizes[0]
            total = sum(sizes)
            if count == 1:
                result[label] = _format_kb(each)
            else:
                result[label] = f"{_format_kb(each)} × {count}（合計 {_format_kb(total)}）"
    return result


def cpu_static():
    """変わらないCPU情報（起動時に1回だけ読む）"""
    info = _cpuinfo_first_block()
    cpus = _online_cpus()

    vendor_raw = info.get("vendor_id", "")
    vendor = {"AuthenticAMD": "AMD", "GenuineIntel": "Intel"}.get(vendor_raw, vendor_raw or UNKNOWN)

    # 物理コア数＝（ソケット番号, コア番号）の組み合わせの数
    cores = set()
    packages = set()
    for cpu in cpus:
        pkg = _read(cpu / "topology/physical_package_id", "0")
        core = _read(cpu / "topology/core_id", cpu.name)
        cores.add((pkg, core))
        packages.add(pkg)
    threads = len(cpus) or os.cpu_count() or 0

    flags = set(info.get("flags", "").split())
    instructions = [name for flag, name in _INSTRUCTION_SETS if flag in flags]

    def mhz_from_khz(path):
        value = _read_int(path)
        return f"{value / 1000:.0f} MHz" if value else UNKNOWN

    cpu0 = CPU_DIR / "cpu0/cpufreq"
    driver = _read(cpu0 / "scaling_driver")
    governor = _read(cpu0 / "scaling_governor")
    if driver and governor:
        driver_text = f"{driver}（動作モード：{governor}）"
    else:
        driver_text = driver or UNKNOWN

    microcode = info.get("microcode", "")
    return {
        "name": info.get("model name", UNKNOWN),
        "vendor": vendor,
        "arch": platform.machine() or UNKNOWN,
        "fms": "ファミリー {} ／ モデル {} ／ ステッピング {}".format(
            info.get("cpu family", "?"), info.get("model", "?"), info.get("stepping", "?")),
        "microcode": microcode or UNKNOWN,
        "sockets": f"{len(packages) or 1} 個",
        "cores": f"{len(cores)} コア" if cores else UNKNOWN,
        "threads": f"{threads} スレッド",
        "max_clock": mhz_from_khz(cpu0 / "cpuinfo_max_freq"),
        "min_clock": mhz_from_khz(cpu0 / "cpuinfo_min_freq"),
        "driver": driver_text,
        "caches": _caches(cpus),
        "instructions": instructions,
    }


def cpu_clocks():
    """今のクロック（毎秒読む）。(平均MHz, 最高MHz) を返す。読めなければ None。"""
    values = []
    for cpu in _online_cpus():
        khz = _read_int(cpu / "cpufreq/scaling_cur_freq")
        if khz:
            values.append(khz / 1000)
    if not values:
        # cpufreq が無い環境（仮想マシンなど）は /proc/cpuinfo から
        for line in _read("/proc/cpuinfo").splitlines():
            if line.startswith("cpu MHz"):
                try:
                    values.append(float(line.split(":", 1)[1]))
                except ValueError:
                    pass
    if not values:
        return None
    return sum(values) / len(values), max(values)


def cpu_usage_sample():
    """/proc/stat の合計値。2回読んだ差から使用率を出す。"""
    line = _read("/proc/stat").splitlines()[0].split()
    nums = [int(x) for x in line[1:]]
    idle = nums[3] + (nums[4] if len(nums) > 4 else 0)  # idle + iowait
    return sum(nums), idle


# ------------------------------------------------------------
# マザーボード・BIOS・本体
# ------------------------------------------------------------

def _dmi(name):
    value = _read(DMI_DIR / name)
    if value.strip().lower() in _DMI_PLACEHOLDERS:
        return NOT_SET if (DMI_DIR / name).exists() else UNKNOWN
    return value


_CHASSIS_TYPES = {
    "1": "その他", "2": "不明", "3": "デスクトップ", "4": "薄型デスクトップ",
    "5": "ピザボックス", "6": "ミニタワー", "7": "タワー", "8": "ポータブル",
    "9": "ノート", "10": "ノート", "11": "ハンドヘルド", "13": "一体型",
    "14": "サブノート", "17": "サーバー", "23": "ラックマウント",
    "30": "タブレット", "31": "2-in-1", "32": "着脱式2-in-1",
    "35": "ミニPC", "36": "スティックPC",
}


def _bios_date(text):
    """'03/15/2025' → '2025年3月15日'"""
    m = re.match(r"(\d{1,2})/(\d{1,2})/(\d{4})", text)
    if m:
        month, day, year = m.groups()
        return f"{year}年{int(month)}月{int(day)}日"
    return text


def _os_name():
    for line in _read("/etc/os-release").splitlines():
        if line.startswith("PRETTY_NAME="):
            return line.split("=", 1)[1].strip().strip('"')
    return UNKNOWN


def board_info():
    chassis = _read(DMI_DIR / "chassis_type")
    bios_date = _dmi("bios_date")
    return {
        "board_vendor": _dmi("board_vendor"),
        "board_name": _dmi("board_name"),
        "board_version": _dmi("board_version"),
        "bios_vendor": _dmi("bios_vendor"),
        "bios_version": _dmi("bios_version"),
        "bios_date": _bios_date(bios_date),
        "sys_vendor": _dmi("sys_vendor"),
        "product_name": _dmi("product_name"),
        "chassis": _CHASSIS_TYPES.get(chassis, chassis or UNKNOWN),
        "os": _os_name(),
        "kernel": platform.release() or UNKNOWN,
    }


# ------------------------------------------------------------
# メモリ
# ------------------------------------------------------------

def memory_info():
    """メモリの量（KB単位の数値の辞書）"""
    values = {}
    for line in _read("/proc/meminfo").splitlines():
        m = re.match(r"(\w+):\s+(\d+)", line)
        if m:
            values[m.group(1)] = int(m.group(2))
    total = values.get("MemTotal", 0)
    available = values.get("MemAvailable", values.get("MemFree", 0))
    swap_total = values.get("SwapTotal", 0)
    swap_free = values.get("SwapFree", 0)
    return {
        "total": total,
        "available": available,
        "used": max(total - available, 0),
        "cached": values.get("Cached", 0) + values.get("Buffers", 0),
        "swap_total": swap_total,
        "swap_used": max(swap_total - swap_free, 0),
    }


def format_gb(kb):
    return f"{kb / 1024 / 1024:.1f} GB"


# ------------------------------------------------------------
# 共通：PCIの情報
# ------------------------------------------------------------

import shutil
import subprocess

PCI_DIR = Path("/sys/bus/pci/devices")

# PCIeの転送速度（GT/s）→ 世代
_PCIE_GEN = {"2.5": "1.0", "5.0": "2.0", "5": "2.0", "8.0": "3.0", "8": "3.0",
             "16.0": "4.0", "16": "4.0", "32.0": "5.0", "32": "5.0", "64.0": "6.0", "64": "6.0"}


def _run(cmd, timeout=5):
    """外部コマンドを実行して出力を返す。失敗したら空文字。"""
    if not shutil.which(cmd[0]):
        return ""
    try:
        return subprocess.run(cmd, capture_output=True, text=True,
                              timeout=timeout, check=False).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


def _pcie_text(speed, width):
    """'16.0 GT/s PCIe' と '8' → 'PCIe 4.0 ×8'"""
    m = re.match(r"([\d.]+)\s*GT/s", speed or "")
    if not m or not width or width == "0":
        return None
    gen = _PCIE_GEN.get(m.group(1), m.group(1) + " GT/s")
    return f"PCIe {gen} ×{width}"


def pcie_link(device_dir):
    """PCIeの接続状態（今の速さ と 最大）を文字で返す"""
    d = Path(device_dir)
    now = _pcie_text(_read(d / "current_link_speed"), _read(d / "current_link_width"))
    best = _pcie_text(_read(d / "max_link_speed"), _read(d / "max_link_width"))
    if not now and not best:
        return UNKNOWN
    if now == best or not best:
        return now
    if not now:
        return f"最大 {best}"
    return f"{now}（最大 {best}）"


_pci_ids_cache = None


def _pci_ids():
    """pci.ids（PCI機器の名前辞書）を読む"""
    global _pci_ids_cache
    if _pci_ids_cache is not None:
        return _pci_ids_cache
    vendors, devices = {}, {}
    for path in ("/usr/share/misc/pci.ids", "/usr/share/hwdata/pci.ids"):
        text = _read(path)
        if not text:
            continue
        vendor = None
        for line in text.splitlines():
            if not line or line.startswith("#"):
                continue
            if line.startswith("C "):  # ここから先は機器の分類なので終わり
                break
            if not line.startswith("\t"):
                vid, _, name = line.partition("  ")
                vendor = vid.lower()
                vendors[vendor] = name.strip()
            elif not line.startswith("\t\t") and vendor:
                did, _, name = line.strip().partition("  ")
                devices[(vendor, did.lower())] = name.strip()
        break
    _pci_ids_cache = (vendors, devices)
    return _pci_ids_cache


def pci_names(device_dir):
    """PCI機器の (メーカー名, 機器名, 基板メーカー名, 基板名)"""
    d = Path(device_dir)
    out = _run(["lspci", "-vmm", "-s", d.name])
    if out:
        info = {}
        for line in out.splitlines():
            key, _, value = line.partition(":")
            info[key.strip()] = value.strip()
        if info.get("Device"):
            return (info.get("Vendor", UNKNOWN), info.get("Device", UNKNOWN),
                    info.get("SVendor", ""), info.get("SDevice", ""))
    vid = _read(d / "vendor").replace("0x", "").lower()
    did = _read(d / "device").replace("0x", "").lower()
    svid = _read(d / "subsystem_vendor").replace("0x", "").lower()
    vendors, devices = _pci_ids()
    return (vendors.get(vid, f"ID {vid}"), devices.get((vid, did), f"ID {did}"),
            vendors.get(svid, ""), "")


def _driver_name(device_dir):
    link = Path(device_dir) / "driver"
    try:
        return os.path.basename(os.readlink(link))
    except OSError:
        return ""


# ------------------------------------------------------------
# GPU
# ------------------------------------------------------------

def _short_vendor(name):
    low = name.lower()
    if "nvidia" in low:
        return "NVIDIA"
    if "advanced micro devices" in low or "amd" in low or "ati" in low:
        return "AMD"
    if "intel" in low:
        return "Intel"
    return name


def _nice_gpu_name(name):
    """'GK208B [GeForce GT 730]' → 'GeForce GT 730（GK208B）' のように読みやすく"""
    m = re.match(r"(.*?)\s*\[(.+)\]\s*(\(.*\))?$", name)
    if m:
        chip, product = m.group(1).strip(), m.group(2).strip()
        return f"{product}（{chip}）" if chip else product
    return name


def _integrated_name(device, cpu_name):
    """内蔵GPUは名前が開発コード（Phoenix1など）だけのことがあるので、CPU名から製品名を補う。
    'AMD Ryzen 5 8600G w/ Radeon 760M Graphics' → 'Radeon 760M（Phoenix1）'"""
    nice = _nice_gpu_name(device)
    if "radeon" in nice.lower():
        return nice
    m = re.search(r"w/\s*(radeon[\w\s]*?)\s*graphics", cpu_name, re.IGNORECASE)
    if m:
        product = " ".join(w.capitalize() if w.lower() == "radeon" else w.upper()
                           for w in m.group(1).split())
        return f"{product}（{nice}）"
    return nice


def _nvidia_smi(bus_id):
    """nvidia-smi が使えればNVIDIA公式ドライバの情報を返す"""
    out = _run(["nvidia-smi", "--query-gpu=pci.bus_id,memory.total,memory.used,"
                "utilization.gpu,clocks.gr,temperature.gpu,driver_version",
                "--format=csv,noheader,nounits"])
    for line in out.splitlines():
        cols = [c.strip() for c in line.split(",")]
        if len(cols) >= 7 and cols[0].lower().endswith(bus_id.lower()):
            return {"vram_total": cols[1], "vram_used": cols[2], "busy": cols[3],
                    "clock": cols[4], "temp": cols[5], "version": cols[6]}
    return None


def gpu_list():
    """GPUの一覧（変わらない情報）"""
    cpu_name = _cpuinfo_first_block().get("model name", "").lower()
    gpus = []
    if not PCI_DIR.exists():
        return gpus
    for d in sorted(PCI_DIR.iterdir()):
        cls = _read(d / "class")
        if not cls.startswith("0x03"):  # 0x03xxxx がディスプレイ機器
            continue
        vendor, device, svendor, sdevice = pci_names(d)
        short = _short_vendor(vendor)
        # CPUと同じメーカーで、CPU名にGraphics/Radeonが入っていれば内蔵GPUとみなす
        integrated = ((short == "AMD" and ("radeon" in cpu_name or "graphics" in cpu_name)
                       and "amd" in cpu_name)
                      or (short == "Intel" and "intel" in cpu_name))
        driver = _driver_name(d)
        board = svendor if svendor and svendor != vendor else ""
        if sdevice and board:
            board = f"{board}（{sdevice}）"
        gpus.append({
            "path": str(d),
            "address": d.name,
            "name": _integrated_name(device, cpu_name) if integrated else _nice_gpu_name(device),
            "vendor": short,
            "board": board or "（GPUメーカーと同じ／不明）",
            "kind": "内蔵GPU（CPUの中）" if integrated else "外付けグラフィックボード",
            "integrated": integrated,
            "driver": driver or "なし（ドライバが使われていません）",
            "driver_raw": driver,
            "main": "はい" if _read(d / "boot_vga") == "1" else "いいえ",
            "ids": "{}:{}".format(_read(d / "vendor").replace("0x", ""),
                                  _read(d / "device").replace("0x", "")),
        })
    return gpus


def _bytes_text(num):
    gb = num / 1024 ** 3
    return f"{gb:.1f} GB" if gb >= 1 else f"{num / 1024 ** 2:.0f} MB"


def gpu_live(gpu):
    """GPUの、毎秒変わる情報"""
    d = Path(gpu["path"])
    result = {"pcie": pcie_link(d), "vram": UNKNOWN, "vram_used": UNKNOWN,
              "busy": None, "clock": UNKNOWN, "temp": UNKNOWN, "note": ""}
    driver = gpu["driver_raw"]

    if driver == "amdgpu":
        total = _read_int(d / "mem_info_vram_total")
        used = _read_int(d / "mem_info_vram_used")
        if total:
            result["vram"] = _bytes_text(total)
            if gpu["integrated"]:
                result["vram"] += "（メインメモリから確保）"
        if used is not None:
            result["vram_used"] = _bytes_text(used)
        result["busy"] = _read_int(d / "gpu_busy_percent")
        for line in _read(d / "pp_dpm_sclk").splitlines():
            if line.rstrip().endswith("*"):
                m = re.search(r"(\d+)\s*[Mm]hz", line)
                if m:
                    result["clock"] = f"{m.group(1)} MHz"
    elif driver == "nvidia":
        smi = _nvidia_smi(gpu["address"])
        if smi:
            result["vram"] = f"{smi['vram_total']} MB"
            result["vram_used"] = f"{smi['vram_used']} MB"
            try:
                result["busy"] = int(smi["busy"])
            except ValueError:
                pass
            result["clock"] = f"{smi['clock']} MHz"
            result["temp"] = f"{smi['temp']} ℃"
    elif driver == "nouveau":
        result["note"] = ("nouveau（オープンソース版のドライバ）では、"
                          "ビデオメモリや使用率などの情報が読めません。")
    elif not driver:
        result["note"] = "このGPUはドライバが使われていないため、詳しい情報が読めません。"

    # 温度（hwmon）：amdgpu や nouveau はここに出る
    if result["temp"] == UNKNOWN:
        for temp in d.glob("hwmon/hwmon*/temp1_input"):
            value = _read_int(temp)
            if value:
                result["temp"] = f"{value / 1000:.0f} ℃"
                break
    return result


# ------------------------------------------------------------
# ストレージ
# ------------------------------------------------------------

def _size_text(num):
    """メーカー表記と同じ 1TB=1000GB で表示"""
    if not num:
        return "0"
    if num >= 1000 ** 4:
        return f"{num / 1000 ** 4:.2f} TB"
    if num >= 1000 ** 3:
        return f"{num / 1000 ** 3:.0f} GB"
    return f"{num / 1000 ** 2:.0f} MB"


def _drive_kind(dev):
    tran = (dev.get("tran") or "").lower()
    name = dev.get("name", "")
    rota = dev.get("rota") in (True, "1", 1)
    if tran == "nvme" or name.startswith("nvme"):
        return "NVMe SSD"
    if tran == "usb":
        return "USB接続のドライブ"
    if name.startswith("mmcblk"):
        return "SDカード／eMMC"
    if name.startswith("vd"):
        return "仮想ディスク"
    if rota:
        return "HDD（ハードディスク）"
    if tran == "sata":
        return "SATA SSD"
    return tran.upper() or "不明"


def _nvme_extra(name):
    """NVMeの接続・ファームウェア・温度（管理者権限なしで読める分）"""
    ctrl = re.match(r"(nvme\d+)", name)
    if not ctrl:
        return {}
    base = Path("/sys/class/nvme") / ctrl.group(1)
    extra = {"firmware": _read(base / "firmware_rev") or UNKNOWN,
             "link": pcie_link(base / "device"), "temp": UNKNOWN}
    for temp in list(base.glob("hwmon*/temp1_input")) + list(base.glob("device/hwmon/hwmon*/temp1_input")):
        value = _read_int(temp)
        if value:
            extra["temp"] = f"{value / 1000:.0f} ℃"
            break
    return extra


def storage_list():
    """ドライブの一覧。ループデバイス（Snap）などは除く。"""
    import json
    out = _run(["lsblk", "-J", "-b", "-o",
                "NAME,TYPE,SIZE,MODEL,TRAN,ROTA,RM,REV,FSTYPE,MOUNTPOINT,FSUSED,FSSIZE,LABEL"])
    try:
        data = json.loads(out)
    except ValueError:
        return []
    drives = []
    for dev in data.get("blockdevices", []):
        if dev.get("type") != "disk" or dev.get("name", "").startswith(("zram", "loop")):
            continue
        name = dev["name"]
        parts = []
        for child in dev.get("children", []) or []:
            mount = child.get("mountpoint") or ""
            used, fsize = child.get("fsused"), child.get("fssize")
            usage = ""
            if used is not None and fsize:
                usage = f"{_size_text(int(used))} / {_size_text(int(fsize))}（{100 * int(used) // int(fsize)} %）"
            parts.append({
                "name": child.get("name", ""),
                "fstype": child.get("fstype") or "",
                "size": _size_text(int(child.get("size") or 0)),
                "usage": usage,
                "mount": "スワップ" if mount == "[SWAP]" else mount,
                "label": child.get("label") or "",
            })
        tran = (dev.get("tran") or "").lower()
        kind = _drive_kind(dev)
        extra = _nvme_extra(name) if kind == "NVMe SSD" else {}
        drives.append({
            "name": name,
            "model": (dev.get("model") or UNKNOWN).strip(),
            "kind": kind,
            "size": _size_text(int(dev.get("size") or 0)),
            "link": extra.get("link") or ({"sata": "SATA", "usb": "USB"}.get(tran, tran.upper() or UNKNOWN)),
            "firmware": extra.get("firmware") or (dev.get("rev") or UNKNOWN).strip(),
            "temp": extra.get("temp", UNKNOWN),
            "removable": "はい" if dev.get("rm") in (True, "1", 1) else "いいえ",
            "parts": parts,
        })
    return drives


# ------------------------------------------------------------
# センサー（温度・ファン・消費電力）
# ------------------------------------------------------------

HWMON_DIR = Path("/sys/class/hwmon")

# hwmon の名前 → 日本語の機器名
_HWMON_NAMES = {
    "k10temp": "CPU（AMD）",
    "coretemp": "CPU（Intel）",
    "zenpower": "CPU（AMD）",
    "amdgpu": "GPU（amdgpu）",
    "nouveau": "GPU（nouveau）",
    "radeon": "GPU（radeon）",
    "nvme": "NVMe SSD",
    "drivetemp": "SATAドライブ",
    "spd5118": "メモリ（DDR5）",
    "jc42": "メモリ",
    "acpitz": "マザーボード（ACPI）",
    "asusec": "マザーボード（ASUS EC）",
    "asus": "マザーボード（ASUS）",
    "mt7921_phy0": "Wi-Fi",
    "iwlwifi_1": "Wi-Fi",
}

# センサーのラベル → 日本語
_LABELS = {
    "tctl": "CPU温度（Tctl）",
    "tdie": "CPU温度（Tdie）",
    "edge": "GPU温度",
    "junction": "GPU温度（最も熱い所）",
    "mem": "ビデオメモリ温度",
    "composite": "SSD温度",
    "package id 0": "CPU全体の温度",
    "systin": "マザーボード温度（SYSTIN）",
    "tsi0_temp": "CPU温度（マザーボード経由）",
    "peci agent 0": "CPU温度（マザーボード経由）",
    "cputin": "CPUソケット付近の温度（CPUTIN）",
    "cpu_fan": "CPUファン",
    "chassis_fan1": "ケースファン1",
    "chassis_fan2": "ケースファン2",
    "chassis_fan3": "ケースファン3",
}


def _hwmon_group(hw):
    """hwmon フォルダから、分かりやすい機器名を作る"""
    name = _read(hw / "name")
    if name.startswith("nct") or name.startswith("it87") or name.startswith("it86"):
        return f"マザーボード（{name}）"
    group = _HWMON_NAMES.get(name)
    if group is None:
        if name.startswith("r8169") or name.startswith("igc") or name.startswith("e1000"):
            group = "有線LAN"
        elif "wifi" in name or name.startswith(("mt79", "iwl", "ath")):
            group = "Wi-Fi"
        else:
            group = name or hw.name
    device = hw / "device"
    if name == "nvme":
        model = _read(device / "model")
        ctrl = os.path.basename(os.path.realpath(device))  # nvme0 など
        if not ctrl.startswith("nvme"):
            ctrl = ""
        detail = "／".join(x for x in (model, ctrl) if x)
        if detail:
            group = f"NVMe SSD（{detail}）"
    elif name in ("amdgpu", "nouveau", "radeon"):
        try:
            address = os.path.basename(os.path.realpath(device))
            for gpu in gpu_list_cached():
                if gpu["address"] == address:
                    group = f"GPU（{gpu['name']}）"
        except OSError:
            pass
    return group


_gpu_cache = None


def gpu_list_cached():
    global _gpu_cache
    if _gpu_cache is None:
        _gpu_cache = gpu_list()
    return _gpu_cache


def _nice_label(raw, fallback):
    if not raw:
        return fallback
    low = raw.strip().lower()
    if low in _LABELS:
        return _LABELS[low]
    m = re.match(r"tccd(\d+)", low)
    if m:
        return f"CPUコア温度（CCD{m.group(1)}）"
    m = re.match(r"core (\d+)", low)
    if m:
        return f"コア{m.group(1)}の温度"
    m = re.match(r"sensor (\d+)", low)
    if m:
        return f"センサー{m.group(1)}"
    return raw


def _is_detail_temp(group, label, celsius):
    """マザーボードのチップの、ふだんは見なくていい温度か
    （何もつながっていない端子・使われていない項目は、でたらめな値になることがある）"""
    if not group.startswith("マザーボード"):
        return False
    low = label.lower()
    return (celsius == 0 or low.startswith(("auxtin", "pch_")) or "calibration" in low)


def sensors():
    """今のセンサーの値を全部読む。
    [{'id', 'group', 'label', 'kind', 'value', 'unit'}, ...]"""
    result = []
    if not HWMON_DIR.exists():
        return result
    hwmons = sorted(HWMON_DIR.glob("hwmon*"), key=lambda p: int(p.name[5:] or 0))
    seen = {}
    for hw in hwmons:
        hw = Path(os.path.realpath(hw))
        group = _hwmon_group(hw)
        # 同じ名前の機器が2つ以上ある（メモリ2枚など）ときは番号を付ける
        seen[group] = seen.get(group, 0) + 1
        if _read(hw / "name") in ("spd5118", "jc42"):
            group = f"{group} {seen[group]}枚目"
        elif seen[group] > 1:
            group = f"{group} {seen[group]}"

        temp_files = sorted(hw.glob("temp*_input"), key=lambda p: int(re.sub(r"\D", "", p.name) or 0))
        for f in temp_files:
            value = _read_int(f)
            if value is None:
                continue
            num = f.name.split("_")[0][4:]
            fallback = "温度" if len(temp_files) == 1 else f"温度{num}"
            label = _nice_label(_read(hw / f"temp{num}_label"), fallback)
            # 壊れた値（-40℃以下や150℃以上）は出さない
            celsius = value / 1000
            if -40 < celsius < 150:
                result.append({"id": str(f), "group": group, "label": label,
                               "kind": "temp", "value": celsius, "unit": "℃",
                               "detail": _is_detail_temp(group, label, celsius)})

        for f in sorted(hw.glob("fan*_input"), key=lambda p: int(re.sub(r"\D", "", p.name) or 0)):
            value = _read_int(f)
            if value is None:
                continue
            num = f.name.split("_")[0][3:]
            label = _nice_label(_read(hw / f"fan{num}_label"), f"ファン{num}")
            result.append({"id": str(f), "group": group, "label": label,
                           "kind": "fan", "value": float(value), "unit": "rpm", "detail": False})

        for kind in ("power1_average", "power1_input"):
            value = _read_int(hw / kind)
            if value is not None:
                result.append({"id": str(hw / kind), "group": group, "label": "消費電力",
                               "kind": "power", "value": value / 1_000_000, "unit": "W", "detail": False})
                break
    # 再起動しても変わらない「センサーの名札」（名前の変更・隠す設定の保存に使う）
    for item in result:
        f = Path(item["id"])
        hw = f.parent
        device = os.path.basename(os.path.realpath(hw / "device")) if (hw / "device").exists() else ""
        item["key"] = f"{_read(hw / 'name')}|{device}|{f.name}"
    return result


def format_sensor(kind, value):
    if kind == "temp":
        return f"{value:.1f} ℃"
    if kind == "fan":
        return f"{value:.0f} rpm"
    if kind == "power":
        return f"{value:.1f} W"
    return f"{value}"


# ------------------------------------------------------------
# メモリを使っているソフト（順位）
# ------------------------------------------------------------

_PAGE = os.sysconf("SC_PAGE_SIZE") if hasattr(os, "sysconf") else 4096


def _proc_name(pid_dir):
    """表示用のソフト名。python3 などはスクリプト名を足す"""
    comm = _read(pid_dir / "comm")
    if comm.startswith("python") or comm in ("node", "java", "electron"):
        try:
            args = [a.decode("utf-8", "replace")
                    for a in (pid_dir / "cmdline").read_bytes().split(b"\0")]
            for i, a in enumerate(args[1:], start=1):
                if a == "-m" and i + 1 < len(args):
                    return f"{comm}（{args[i + 1]}）"
                if a == "-c":
                    break
                if a and not a.startswith("-"):
                    return f"{comm}（{os.path.basename(a)[:40]}）"
        except OSError:
            pass
    return comm or pid_dir.name


def _gpu_memory_kb(pid_dir):
    """このプロセスがGPU用に確保したメモリ（KB）。amdgpu などの fdinfo から読む。
    内蔵GPUでLLMを動かすと、モデルの多くはここ（共有メモリ）に置かれる。"""
    total = 0
    seen = set()
    try:
        fds = list((pid_dir / "fdinfo").iterdir())
    except OSError:
        return 0
    for fd in fds:
        text = _read(fd)
        if "drm-client-id" not in text:
            continue
        info = {}
        for line in text.splitlines():
            k, _, v = line.partition(":")
            info[k.strip()] = v.strip()
        client = info.get("drm-client-id")
        if client in seen:
            continue
        seen.add(client)
        for region in ("vram", "gtt"):
            raw = info.get(f"drm-memory-{region}") or info.get(f"drm-total-{region}")
            if raw:
                m = re.match(r"(\d+)\s*(KiB|MiB|GiB)?", raw)
                if m:
                    num = int(m.group(1))
                    total += num * {"KiB": 1, "MiB": 1024, "GiB": 1024 * 1024}.get(m.group(2) or "KiB", 1)
    return total


def top_memory(count=5, with_gpu=True):
    """メモリを多く使っているソフトの上位。同じ名前のプロセスはまとめる。
    [{'name', 'ram_kb', 'gpu_kb', 'total_kb', 'procs'}]"""
    groups = {}
    my_uid = os.getuid()
    for pid_dir in Path("/proc").iterdir():
        if not pid_dir.name.isdigit():
            continue
        statm = _read(pid_dir / "statm").split()
        if len(statm) < 2:
            continue
        rss_kb = int(statm[1]) * _PAGE // 1024
        if rss_kb == 0:
            continue  # カーネルのスレッドなど
        name = _proc_name(pid_dir)
        g = groups.setdefault(name, {"name": name, "ram_kb": 0, "gpu_kb": 0, "procs": 0})
        g["ram_kb"] += rss_kb
        g["procs"] += 1
        if with_gpu:
            try:
                if pid_dir.stat().st_uid == my_uid:
                    g["gpu_kb"] += _gpu_memory_kb(pid_dir)
            except OSError:
                pass
    for g in groups.values():
        g["total_kb"] = g["ram_kb"] + g["gpu_kb"]
    return sorted(groups.values(), key=lambda g: g["total_kb"], reverse=True)[:count]
