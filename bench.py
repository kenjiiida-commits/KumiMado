#!/usr/bin/python3
"""くみ窓：CPUの速さを測る係（ベンチマーク）

くみ窓のベンチマークタブから、別のプロセスとして呼ばれます。
  python3 bench.py --threads 1 --seconds 10
決めた秒数のあいだ、決まった量の計算（1単位）を何回できたかを数えて、
くみ窓独自のスコアにします。結果は JSON で出します。

スコアは「くみ窓どうしで比べるための数字」で、CPU-Z などのスコアとは比べられません。
"""

import argparse
import hashlib
import json
import multiprocessing as mp
import os
import time
import zlib

# 1単位の計算に使うデータ（毎回同じ）
_DATA = bytes((i * 7919 + 13) % 251 for i in range(64 * 1024))
_TEXT = (b"kumimado benchmark " * 4096)[:64 * 1024]


def work_unit():
    """1単位の計算：整数の計算・小数の計算・ハッシュ・圧縮をまぜたもの"""
    # 整数（素数を数える）
    count = 0
    for n in range(2, 6000):
        is_prime = True
        d = 2
        while d * d <= n:
            if n % d == 0:
                is_prime = False
                break
            d += 1
        count += is_prime
    # 小数（マンデルブロ集合を少し計算する）
    inside = 0
    for yi in range(24):
        for xi in range(24):
            c = complex(-2 + xi / 8, -1.5 + yi / 8)
            z = 0j
            for _ in range(40):
                z = z * z + c
                if abs(z) > 2:
                    break
            else:
                inside += 1
    # ハッシュと圧縮（C で書かれた部分。メモリの速さも少し効く）
    h = hashlib.sha256(_DATA).digest()
    for _ in range(8):
        h = hashlib.sha256(h + _DATA[:4096]).digest()
    zlib.compress(_TEXT, 6)
    return count + inside


def _worker(seconds, start_at, out):
    # 全員そろって始める
    while time.time() < start_at:
        time.sleep(0.001)
    end = start_at + seconds
    done = 0
    while time.time() < end:
        work_unit()
        done += 1
    out.put(done)


# スコア＝1秒あたりにできた単位の数
SCORE_PER_UNIT_PER_SEC = 1


def run(threads, seconds):
    ctx = mp.get_context("fork")
    out = ctx.Queue()
    start_at = time.time() + 0.5
    procs = [ctx.Process(target=_worker, args=(seconds, start_at, out)) for _ in range(threads)]
    for p in procs:
        p.start()
    units = sum(out.get() for _ in procs)
    for p in procs:
        p.join()
    score = round(units / seconds * SCORE_PER_UNIT_PER_SEC)
    return {"threads": threads, "seconds": seconds, "units": units, "score": score}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--threads", type=int, default=1)
    ap.add_argument("--seconds", type=float, default=10)
    args = ap.parse_args()
    threads = max(1, min(args.threads, os.cpu_count() or 1))
    print(json.dumps(run(threads, args.seconds)), flush=True)


if __name__ == "__main__":
    main()
