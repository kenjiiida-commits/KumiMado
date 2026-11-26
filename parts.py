"""くみ窓：パーツ情報（CPU一覧・相性・価格リンク）のデータ部分

CPU一覧は cpus.json に入っています。
「データ更新」ボタンで、GitHubに置いた最新の cpus.json を取ってきて
~/.local/share/kumimado/cpus.json に保存します。
"""

import json
import re
import urllib.request
from pathlib import Path
from urllib.parse import quote, quote_plus

APP_DIR = Path(__file__).resolve().parent
BUNDLED_FILE = APP_DIR / "cpus.json"
USER_DIR = Path.home() / ".local" / "share" / "kumimado"
USER_FILE = USER_DIR / "cpus.json"
UPDATE_URL = "https://raw.githubusercontent.com/kenjiiida-commits/KumiMado/main/cpus.json"

# チップセット → ソケット
_CHIPSET_SOCKET = {
    **{c: "AM5" for c in ("A620", "B650", "B650E", "X670", "X670E", "B840", "B850", "X870", "X870E")},
    **{c: "AM4" for c in ("A320", "B350", "X370", "B450", "X470", "A520", "B550", "X570")},
    **{c: "LGA1700" for c in ("H610", "B660", "H670", "Z690", "B760", "H770", "Z790")},
    **{c: "LGA1851" for c in ("H810", "B860", "Z890")},
}


def _load(path):
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        if isinstance(data.get("cpus"), list):
            return data
    except (OSError, ValueError, AttributeError):
        pass
    return None


def load_cpus():
    """内蔵データとダウンロード済みデータのうち、新しい方を使う"""
    bundled = _load(BUNDLED_FILE)
    user = _load(USER_FILE)
    candidates = [d for d in (bundled, user) if d]
    if not candidates:
        return {"updated": "（データなし）", "cpus": []}
    return max(candidates, key=lambda d: d.get("updated", ""))


def download_update():
    """GitHubから最新データを取ってくる。(成功したか, メッセージ)"""
    try:
        with urllib.request.urlopen(UPDATE_URL, timeout=15) as res:
            raw = res.read()
        data = json.loads(raw.decode("utf-8"))
        if not isinstance(data.get("cpus"), list):
            return False, "ダウンロードしたデータの形がおかしいため、使いませんでした。"
    except Exception as exc:  # ネットにつながらない・まだ公開していない など
        return False, f"データを取ってこられませんでした（{exc}）"
    current = load_cpus()
    if data.get("updated", "") <= current.get("updated", ""):
        return True, f"すでに最新のデータです（{current.get('updated')}時点）。"
    USER_DIR.mkdir(parents=True, exist_ok=True)
    USER_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    return True, f"データを更新しました（{data.get('updated')}時点・{len(data['cpus'])}件）。"


def _normalize(text):
    text = re.sub(r"\((R|TM|tm|r)\)", "", text)
    return re.sub(r"\s+", " ", text).strip().lower()


def find_current(cpus, model_name):
    """/proc/cpuinfo のCPU名から、一覧の中の今のCPUを探す"""
    model = _normalize(model_name)
    best = None
    for cpu in cpus:
        name = _normalize(cpu["name"])
        # 「Ryzen 5 8600」が「Ryzen 5 8600G」に当たらないように、後ろが文字でないことを確認
        if re.search(re.escape(name) + r"(?![\w-])", model):
            if best is None or len(cpu["name"]) > len(best["name"]):
                best = cpu
    return best


def board_socket(board_name):
    """マザーボードの型番からソケットを推測する（例：B650 → AM5）"""
    for chip in re.findall(r"\b([ABHXZ]\d{3}E?)\b", board_name.upper()):
        if chip in _CHIPSET_SOCKET:
            return _CHIPSET_SOCKET[chip], chip
    return None, None


def full_name(cpu):
    return f"{cpu['maker']} {cpu['name']}"


def links(cpu):
    """(ボタンの文字, URL) の一覧"""
    name = cpu["name"]
    return [
        ("価格.comで価格を見る", f"https://search.kakaku.com/{quote(name)}/"),
        ("Amazonで探す", f"https://www.amazon.co.jp/s?k={quote_plus(name)}"),
        ("ベンチマークを見る（PassMark）",
         f"https://www.cpubenchmark.net/cpu.php?cpu={quote_plus(full_name(cpu))}"),
    ]
