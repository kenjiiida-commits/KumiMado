"""くみ窓：BIOS更新の案内と、たずね窓への相談"""

import shutil
from datetime import datetime
from pathlib import Path
from urllib.parse import quote_plus

# メーカー名（dmidecode の board_vendor）→ 公式サイトのドメイン
VENDOR_SITES = [
    ("asus", "asus.com", "ASUS"),
    ("micro-star", "msi.com", "MSI"),
    ("msi", "msi.com", "MSI"),
    ("gigabyte", "gigabyte.com", "GIGABYTE"),
    ("asrock", "asrock.com", "ASRock"),
    ("biostar", "biostar.com.tw", "BIOSTAR"),
    ("lenovo", "lenovo.com", "Lenovo"),
    ("dell", "dell.com", "Dell"),
    ("hewlett", "hp.com", "HP"),
    ("hp", "hp.com", "HP"),
    ("fujitsu", "fujitsu.com", "富士通"),
    ("nec", "nec-lavie.jp", "NEC"),
    ("dynabook", "dynabook.com", "dynabook"),
    ("toshiba", "dynabook.com", "dynabook"),
    ("acer", "acer.com", "Acer"),
    ("mouse", "mouse-jp.co.jp", "マウスコンピューター"),
]


def vendor_site(vendor):
    v = (vendor or "").lower()
    for key, site, name in VENDOR_SITES:
        if key in v:
            return site, name
    return None, vendor or "メーカー"


def bios_support_url(vendor, model):
    """マザーボード（またはパソコン本体）のBIOSのページを探すURL"""
    site, _name = vendor_site(vendor)
    words = f"{model} BIOS"
    if site:
        words = f"site:{site} {words}"
    else:
        words = f"{vendor} {words}"
    return "https://www.google.com/search?q=" + quote_plus(words)


BIOS_CAUTION = (
    "BIOSの更新は、失敗するとパソコンが起動しなくなることがある作業です。\n"
    "・今困っていることがないなら、急いで更新しなくても大丈夫です。\n"
    "・更新するときは、メーカーのページの手順どおりに、USBメモリからBIOSの更新機能"
    "（ASUSならEZ Flash、MSIならM-FLASHなど）を使います。Ubuntuのままでもできます。\n"
    "・ノートPCは電源につないだまま行い、更新中は絶対に電源を切らないでください。\n"
    "・雷の日や停電しそうな日は避けましょう。"
)


# ---- たずね窓に相談する

TAZUNE_COMMANDS = ["tazunemado"]
CONSULT_FILE = Path.home() / ".cache" / "kumimado" / "consult.txt"


def tazunemado_command():
    for c in TAZUNE_COMMANDS:
        path = shutil.which(c)
        if path:
            return path
    return None


def consult_text(sections, level_text, summary_lines):
    """健康診断の結果を、たずね窓のAIに見せる文章にする"""
    lines = [
        "【くみ窓の健康診断】",
        f"くみ窓（パソコンの部品の情報を表示するソフト）で健康診断をしました（{datetime.now():%Y年%m月%d日 %H:%M}）。",
        "「注意」や「ヒント」の項目について、初心者にもわかるように、何が起きていて、どうすればいいかを教えてください。",
        "コマンドが必要なら、安全なものから順番にお願いします。",
        "",
        "■ パソコンの構成",
    ]
    lines += [f"・{s}" for s in summary_lines]
    lines.append("")
    lines.append("■ 診断の結果")
    for title, items in sections:
        lines.append(f"［{title}］")
        for it in items:
            lines.append(f"・{level_text[it['level']]}：{it['title']} … {it['result']}")
            if it.get("advice"):
                lines.append(f"　（くみ窓の案内：{it['advice']}）")
    return "\n".join(lines)


def write_consult(text):
    CONSULT_FILE.parent.mkdir(parents=True, exist_ok=True)
    CONSULT_FILE.write_text(text, encoding="utf-8")
    return CONSULT_FILE
