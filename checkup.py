"""くみ窓：パソコンの健康診断

いろいろな情報をまとめて見て、「良好／注意／要対応／ヒント／調べられない」を
理由と対処のしかたつきで返します。画面は kumimado.py の CheckupTab が作ります。
"""

import re
import shutil
from datetime import date
from pathlib import Path

import admin
import battery
import devices
import display
import support
import sysinfo

OK, HINT, WARN, BAD, UNKNOWN = "ok", "hint", "warn", "bad", "unknown"
LEVEL_TEXT = {OK: "良好", HINT: "ヒント", WARN: "注意", BAD: "要対応", UNKNOWN: "未確認"}


def item(level, title, result, advice="", link=None):
    """link は (ボタンの文字, URL) — 画面に「開く」ボタンを出したいとき"""
    return {"level": level, "title": title, "result": result, "advice": advice, "link": link}


# ------------------------------------------------------------
# ひとつずつの診断
# ------------------------------------------------------------

def check_temps(sensors, highest):
    """CPU・GPU・SSDの温度（今と、くみ窓を起動してからの最高）"""
    items = []
    groups = (("CPU", lambda s: s["group"].startswith("CPU"), 80, 90),
              ("GPU", lambda s: s["group"].startswith("GPU"), 80, 90),
              ("SSD", lambda s: s["group"].startswith(("NVMe", "SATA")), 70, 80))
    for label, match, warn, bad in groups:
        temps = [s for s in sensors if s["kind"] == "temp" and not s.get("detail") and match(s)]
        if label == "SSD":
            # SSDは「SSD温度（Composite）」で判断する（センサー1・2は部品ごとの値で高めに出やすい）
            main = [s for s in temps if s.get("orig_label", s["label"]).startswith("SSD温度")]
            temps = main or temps
        if not temps:
            continue
        hottest = max(temps, key=lambda s: highest.get(s["id"], s["value"]))
        top = highest.get(hottest["id"], hottest["value"])
        now = hottest["value"]
        text = f"今 {now:.0f}℃、くみ窓を起動してからの最高 {top:.0f}℃（{hottest['group']} ― {hottest['label']}）"
        if top >= bad:
            items.append(item(BAD, f"{label}の温度", text,
                              f"{bad}℃を超えています。ファンやヒートシンクのほこりを掃除し、"
                              "ケースの風通しを確かめてください。熱は部品の寿命を縮めます。"))
        elif top >= warn:
            items.append(item(WARN, f"{label}の温度", text,
                              f"{warn}℃を超えたことがあります。重い作業のときだけなら問題ありませんが、"
                              "普段から高いようなら、ファンの掃除や風通しを見直してください。"))
        else:
            items.append(item(OK, f"{label}の温度", text))
    return items


def check_fans(sensors):
    fans = [s for s in sensors if s["kind"] == "fan"]
    if not fans:
        return [item(UNKNOWN, "ファン", "ファンの回転数が読めません。",
                     "端末で  sudo modprobe nct6775  を実行すると読めるようになることがあります"
                     "（センサータブの説明も見てください）。")]
    spinning = [s for s in fans if s["value"] > 0]
    if not spinning:
        return [item(WARN, "ファン", "ファンが1つも回っていません。",
                     "ファンが止まる設定（低温時停止）の場合もありますが、CPUファンが止まっていないか、"
                     "ケースを開けて確かめてください。")]
    text = "、".join(f"{s['label']} {s['value']:.0f} rpm" for s in spinning)
    return [item(OK, "ファン", f"{len(spinning)}個が回っています（{text}）")]


def check_memory():
    m = sysinfo.memory_info()
    items = []
    used = m["used"] / m["total"] * 100 if m["total"] else 0
    swap_gb = m["swap_used"] / 1024 / 1024
    text = f"使用中 {sysinfo.format_gb(m['used'])} / {sysinfo.format_gb(m['total'])}（{used:.0f}%）"
    if used >= 90:
        items.append(item(WARN, "メモリの空き", text,
                          "メモリがほとんど残っていません。使っていないソフトを閉じてください。"
                          "メモリタブの「メモリを使っているソフト」で、何が多く使っているか見られます。"))
    else:
        items.append(item(OK, "メモリの空き", text))
    if swap_gb >= 1:
        items.append(item(WARN, "スワップ", f"{swap_gb:.1f} GB 使っています",
                          "メモリが足りなくなって、SSDを代わりに使った跡があります。動きが遅くなる原因です。"
                          "LLMなど大きなソフトを動かしたあとなら心配いりません。"))
    return items


def check_disk():
    items = []
    seen = set()
    for path, label in (("/", "システム（/）"), (str(Path.home()), "ホーム")):
        try:
            usage = shutil.disk_usage(path)
        except OSError:
            continue
        if (usage.total, usage.used) in seen:
            continue  # 同じドライブなら1回だけ
        seen.add((usage.total, usage.used))
        pct = usage.used / usage.total * 100
        free_gb = usage.free / 1000 ** 3
        text = f"空き {free_gb:.0f} GB（{pct:.0f}% 使用中）"
        if pct >= 95:
            items.append(item(BAD, f"ドライブの空き：{label}", text,
                              "ほとんどいっぱいです。空きがなくなると、アップデートや保存に失敗します。"
                              "いらないファイルを消すか、別のドライブに移してください。"))
        elif pct >= 85:
            items.append(item(WARN, f"ドライブの空き：{label}", text,
                              "残りが少なくなってきました。写真や動画の置き場所を見直しておくと安心です。"))
        else:
            items.append(item(OK, f"ドライブの空き：{label}", text))
    return items


def check_ssd_health(admin_result):
    if not admin_result:
        return [item(UNKNOWN, "SSD/HDDの健康状態", "まだ調べていません。",
                     "「パスワードを入れて詳しく診断」を押すと調べられます。")]
    storage = admin_result.get("storage", {})
    if storage.get("error"):
        return [item(UNKNOWN, "SSD/HDDの健康状態", storage["error"])]
    items = []
    names = {d["name"]: d["model"] for d in sysinfo.storage_list()}
    for name, data in storage.get("drives", {}).items():
        h = admin.drive_health(data)
        if not h:
            continue
        label = f"{names.get(name, name)}（{name}）"
        text = f"{h['status']}、残り寿命 {h['life']}"
        if h["status"].startswith("危険"):
            items.append(item(BAD, f"健康状態：{label}", text,
                              "すぐに大事なファイルをバックアップして、交換を考えてください。"))
        elif h["status"] != "良好":
            items.append(item(WARN, f"健康状態：{label}", text,
                              "弱ってきている兆しがあります。バックアップを取っておき、様子を見てください。"))
        else:
            items.append(item(OK, f"健康状態：{label}", text))
    return items or [item(UNKNOWN, "SSD/HDDの健康状態", "読めるドライブがありませんでした。")]


def check_memory_slots(admin_result):
    if not admin_result:
        return [item(UNKNOWN, "メモリの挿し方と速さ", "まだ調べていません。",
                     "「パスワードを入れて詳しく診断」を押すと調べられます。")]
    mem = admin_result.get("memory", {})
    slots = mem.get("slots") or []
    used = [s for s in slots if s.get("installed")]
    if not used:
        return [item(UNKNOWN, "メモリの挿し方と速さ", "スロットの情報が読めませんでした。")]
    items = []
    channels = {re.sub(r".*CHANNEL\s*", "", (s.get("bank") or "").upper()).strip() for s in used}
    channels.discard("")
    if len(used) == 1 and len(slots) >= 2:
        items.append(item(HINT, "メモリの挿し方", "メモリが1枚だけ挿さっています。",
                          "同じメモリを2枚にすると「デュアルチャネル」になり、特に内蔵GPUが速くなります。"))
    elif len(used) >= 2 and len(channels) == 1:
        items.append(item(WARN, "メモリの挿し方", f"{len(used)}枚とも同じチャネル（{channels.pop()}）に挿さっています。",
                          "マザーボードの説明書で、デュアルチャネルになる挿し方（例：A2とB2）を確かめてください。"
                          "挿し直すだけで速くなることがあります。"))
    else:
        items.append(item(OK, "メモリの挿し方", f"{len(used)}枚が、{len(channels) or '複数の'}チャネルに分かれて挿さっています。"))
    slow = [s for s in used if s.get("speed") and s.get("configured") and s["speed"] != s["configured"]]
    if slow:
        s = slow[0]
        items.append(item(HINT, "メモリの速さ", f"定格 {s['speed']} に対して、今は {s['configured']} で動いています。",
                          "CPUが公式に対応している速さに合わせて下げていることが多く、故障ではありません。"
                          "BIOSでEXPO（XMP）を有効にすると速くなることがありますが、保証外の設定です。"))
    else:
        items.append(item(OK, "メモリの速さ", f"定格どおり {used[0].get('configured') or used[0].get('speed')} で動いています。"))
    return items


def check_gpu_drivers():
    items = []
    for g in sysinfo.gpu_list_cached():
        if not g["driver_raw"]:
            items.append(item(WARN, f"GPUのドライバ：{g['name']}", "ドライバが使われていません。",
                              "このGPUは今、働いていません。グラフィックボードなら、"
                              "「ソフトウェアとアップデート」の「追加のドライバー」を見てください。"))
        else:
            items.append(item(OK, f"GPUのドライバ：{g['name']}", f"{g['driver_raw']} で動いています。"))
    return items


def _width(text):
    m = re.search(r"×(\d+)", text or "")
    return int(m.group(1)) if m else None


def check_pcie():
    """GPUとNVMeが、本来より少ないレーン数でつながっていないか"""
    items = []
    targets = [(f"GPU：{g['name']}", g["path"]) for g in sysinfo.gpu_list_cached() if not g["integrated"]]
    for d in sysinfo.storage_list():
        if d["kind"] == "NVMe SSD":
            ctrl = re.match(r"(nvme\d+)", d["name"])
            if ctrl:
                targets.append((f"SSD：{d['model']}", f"/sys/class/nvme/{ctrl.group(1)}/device"))
    for label, path in targets:
        link = sysinfo.pcie_link(path)
        m = re.match(r"PCIe [\d.]+ ×(\d+)（最大 PCIe [\d.]+ ×(\d+)）", link)
        if m and int(m.group(1)) < int(m.group(2)):
            now_w, max_w = int(m.group(1)), int(m.group(2))
            cpu = sysinfo.cpu_static()["name"]
            reason = ""
            if label.startswith("GPU") and re.search(r"\b8[0-9]00G\b|\b8[0-9]00F\b", cpu):
                reason = "Ryzen 8000Gシリーズは、グラボ用スロットに最大8レーン（8500Gなどは4レーン）しか出さない仕様なので、そのせいです。"
            items.append(item(HINT, f"PCIeのつながり方：{label}", f"×{now_w} でつながっています（機器は ×{max_w} まで対応）。",
                              reason or "挿しているスロットのレーン数が少ないか、マザーボードの設定で分けられている可能性があります。"
                              "説明書でスロットの仕様を確かめてください。"))
        elif link and link != sysinfo.UNKNOWN:
            items.append(item(OK, f"PCIeのつながり方：{label}", link))
    return items


def check_bios():
    board = sysinfo.board_info()
    m = re.match(r"(\d{4})年(\d{1,2})月(\d{1,2})日", board["bios_date"])
    if not m:
        return [item(UNKNOWN, "BIOSの新しさ", "BIOSの日付が読めませんでした。")]
    built = date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    years = (date.today() - built).days / 365
    text = f"バージョン {board['bios_version']}（{board['bios_date']}、約{years:.1f}年前）"
    _site, maker = support.vendor_site(board["board_vendor"])
    link = None if "取得できません" in board["board_vendor"] + board["board_name"] else (
            f"{maker}のBIOSのページを探す",
            support.bios_support_url(board["board_vendor"], board["board_name"]))
    if years >= 2:
        return [item(HINT, "BIOSの新しさ", text,
                     "2年以上前のBIOSです。更新すると、安定性や新しいCPUへの対応が良くなることがあります。"
                     "ただし失敗すると起動しなくなることがあるので、困っていることがなければ急がなくて大丈夫です。"
                     "更新するときは、メーカーのページの手順をよく読んでから。", link)]
    return [item(OK, "BIOSの新しさ", text)]


CPUINFO = Path("/proc/cpuinfo")
DEV_KVM = Path("/dev/kvm")
MODULE_DIR = Path("/sys/module")


def check_virtualization():
    """仮想マシン（GNOME Boxes・VirtualBox など）を速く動かす機能が使えるか"""
    try:
        info = CPUINFO.read_text()
    except OSError:
        return [item(UNKNOWN, "仮想化機能", "CPUの情報が読めませんでした。")]
    flags = set()
    for line in info.splitlines():
        if line.startswith("flags"):
            flags = set(line.split(":", 1)[1].split())
            break
    amd = "AuthenticAMD" in info
    name = "SVM（AMD-V）" if amd else "VT-x"
    bios_word = "SVM Mode" if amd else "Intel Virtualization Technology（VT-x）"
    how = (f"BIOSの設定で「{bios_word}」を Enabled にすると使えるようになります"
           "（ASUSなら Advanced → CPU Configuration の中にあります）。")
    has_flag = "svm" in flags or "vmx" in flags
    if DEV_KVM.exists():
        return [item(OK, "仮想化機能", f"{name} がオンです。GNOME Boxes や VirtualBox が速く動きます。")]
    module = MODULE_DIR / ("kvm_amd" if amd else "kvm_intel")
    if not has_flag:
        if amd:
            return [item(HINT, "仮想化機能", f"{name} がオフになっています。仮想マシンが動かないか、とても遅くなります。", how)]
        return [item(HINT, "仮想化機能", "仮想化機能が見つかりません（オフか、CPUが対応していません）。", how)]
    if module.exists():
        return [item(HINT, "仮想化機能", f"{name} はありますが、BIOSで止められているようです。", how)]
    return [item(HINT, "仮想化機能", f"{name} はありますが、まだ使える状態になっていません。",
                 "GNOME Boxes を入れると、必要な仕組みも一緒に入ります。")]


def check_battery():
    items = []
    for b in battery.batteries():
        label = "バッテリーの劣化具合"
        h = b["health"]
        result = f"新品の時の {battery.health_text(h)}"
        if b["cycles"]:
            result += f"、充電回数 {b['cycles']}回"
        if h is None:
            items.append(item(UNKNOWN, label, "容量が読めませんでした。"))
        elif h < 60:
            items.append(item(WARN, label, result,
                              "バッテリーがかなり弱っています。メーカーで交換できるか確かめてみてください。"))
        elif h < 80:
            items.append(item(HINT, label, result,
                              "少し弱ってきています。いつも満充電にしたままより、80%くらいで止めると長持ちします。"))
        else:
            items.append(item(OK, label, result))
    return items


def check_usb():
    slow = [u for u in devices.usb_devices() if devices.slow_connection(u)]
    if slow:
        return [item(HINT, "USBのつながり方",
                     "、".join(u["product"] for u in slow) + " が、速いポートに遅い規格（USB 2.0）でつながっています。",
                     "ケーブルや機器がUSB 3に対応しているか、奥まで挿さっているか確かめてください。")]
    return [item(OK, "USBのつながり方", "遅い規格でつながっている記憶装置はありません。")]


def check_monitors(monitors):
    items = []
    for m in monitors:
        notes = display.advice(m)
        label = f"画面：{m['name']}"
        if notes:
            items.append(item(HINT, label, f"{m['resolution']}、{m['hz']:.0f}Hz", "　".join(notes)))
        else:
            items.append(item(OK, label, f"{m['resolution']}、{m['hz']:.0f}Hz"))
    return items


# ------------------------------------------------------------
# まとめて診断
# ------------------------------------------------------------

def run_all(sensors, highest, admin_result, monitors):
    """全部の診断をして、[(分類, [項目…])] を返す"""
    sections = [
        ("温度とファン", check_temps(sensors, highest) + check_fans(sensors)),
        ("メモリ", check_memory() + check_memory_slots(admin_result)),
        ("ストレージ", check_disk() + check_ssd_health(admin_result)),
        ("部品のつながり方", check_gpu_drivers() + check_pcie() + check_usb()),
        ("画面", check_monitors(monitors)),
        ("バッテリー", check_battery()),
        ("BIOSと仮想化", check_bios() + check_virtualization()),
    ]
    return [(title, items) for title, items in sections if items]


def summary(sections):
    counts = {level: 0 for level in LEVEL_TEXT}
    for _title, items in sections:
        for it in items:
            counts[it["level"]] += 1
    return counts
