"""连上设备后自动跑完的一次性快照 —— 全程只读，不写任何字节。

阶段：
  0  等 DA（设备不在就每 2s 重试，最长 ~10 分钟）
  1  逐个读关键分区，能算 MD5 的和出厂值直接比对 → 得出「完好 / 已清零 / 被改过」
  2  读 nvp 候选分区，本地搜 ufn / fup / fur / .UPG
  3  打印判决表

设计要点：
  * 每块独立落盘，DA 中途掉线也不丢已读到的数据
  * 已存在且大小正确的文件直接跳过（可反复重跑）
  * 没有任何 -F 写入调用
"""
import hashlib
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
os.chdir(HERE)

FT = os.path.join(HERE, "flash_tool.exe")
DA = os.path.join(HERE, "DA_8590.bin")
LOG = os.path.join(HERE, "session_read.log")

# 有出厂 MD5 的：读全量，直接判真伪
VERIFY = [
    ("bootimg",  0x02180000, 6606848, "upg_parts/boot.img", "dca444295067dc5f4e02b0a20e90983f"),
    ("secro",    0x04180000,  135168, "upg_parts/secro.img", "4f307dfc826c45ecce841afe9f3d2281"),
    ("tee1",     0x05500000,  716800, "upg_parts/tz.img",   "eb6fd0ba7314252a8f2f5d7771b7a55b"),
    ("tee2",     0x05A00000,  716800, "upg_parts/tz.img",   "eb6fd0ba7314252a8f2f5d7771b7a55b"),
]

# 只读头部判状态的（地址都已由之前的 MD5 比对确认）
HEADS = [
    ("recovery", 0x03180000, 0x00002000, b"ANDROID!"),
]

# nvp 候选，按可能性排序
NVP_CAND = [
    ("nvp_a",  0x05F00000, 0x00100000),
    ("nvp_b",  0x02100000, 0x00020000),
    ("nvp_c",  0x01700000, 0x00100000),
    ("low_24m", 0x00000000, 0x01700000),
    ("contents", 0x48780000, 0x00080000),
]


def say(msg):
    line = "[%s] %s" % (time.strftime("%H:%M:%S"), msg)
    print(line, flush=True)
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(line + "\n")


def run(args, timeout=600):
    try:
        return subprocess.run([FT] + args, capture_output=True, text=True,
                              errors="replace", timeout=timeout)
    except subprocess.TimeoutExpired:
        say("  !!! 超时: %s" % " ".join(args[:8]))
        return None


def read(addr, length, out):
    """返回 bytes 或 None。已存在同尺寸文件则直接复用。"""
    if os.path.exists(out) and os.path.getsize(out) == length:
        return open(out, "rb").read()
    if os.path.exists(out):
        os.remove(out)
    r = run(["-2", "-n", "-a", hex(addr), "-l", str(length), "-D", out])
    if os.path.exists(out) and os.path.getsize(out) == length:
        return open(out, "rb").read()
    if r is not None:
        tail = [l for l in r.stdout.splitlines() if "rror" in l or "ail" in l]
        if tail:
            say("    " + tail[-1].strip()[:140])
    return None


def da_alive():
    return read(0, 512, "_alive.bin") is not None


def grab(rounds=3, each=240):
    """flash_tool 自己会无限期等设备，所以一次调用就挂着等，别反复重启打断它。
    每轮给 each 秒，超时（说明这轮没等到）再开下一轮。"""
    say("开始等设备 —— 请按住 播放/暂停 + 音量- ，插 USB，设备一有反应立刻松开")
    for k in range(1, rounds + 1):
        if os.path.exists("GPT.bin"):
            os.remove("GPT.bin")
        say("  第 %d/%d 轮，最长等 %ds …" % (k, rounds, each))
        run(["-d", DA, "-n", "-a", "0", "-l", "17408", "-D", "GPT.bin"], timeout=each)
        if os.path.exists("GPT.bin") and os.path.getsize("GPT.bin") > 0:
            say("########## 已连上（第 %d 轮）##########" % k)
            return True
        say("  本轮未连上")
    say("########## 等超时 ##########")
    return False


def verdict(data, expected_md5):
    if data is None:
        return "读取失败"
    if not any(data):
        return "★全零（已被擦除）"
    md5 = hashlib.md5(data).hexdigest()
    if expected_md5 and md5 == expected_md5:
        return "出厂原版 ✓"
    if expected_md5:
        return "非出厂 (md5=%s)" % md5[:12]
    return "有数据 (md5=%s)" % md5[:12]


def main():
    open(LOG, "w", encoding="utf-8").close()
    say("=== 快照开始（只读）===")

    if not da_alive():
        if not grab():
            return 1

    rows = []

    say("--- 关键分区（全量读 + MD5 比对）---")
    for label, addr, size, _src, exp in VERIFY:
        out = "snap_%s.bin" % label
        say("读 %-8s @0x%08X %8d B ..." % (label, addr, size))
        t0 = time.time()
        data = read(addr, size, out)
        v = verdict(data, exp)
        say("  %-28s %.1fs" % (v, time.time() - t0))
        rows.append((label, addr, v))

    say("--- 头部检查 ---")
    for label, addr, size, magic in HEADS:
        out = "snap_%s.bin" % label
        data = read(addr, size, out)
        if data is None:
            v = "读取失败"
        elif not any(data):
            v = "★全零"
        elif magic and data.startswith(magic):
            v = "引导头完好 ✓"
        else:
            v = "有数据 (前2字节 %s)" % data[:2].hex()
        say("  %-10s @0x%08X  %s" % (label, addr, v))
        rows.append((label, addr, v))

    say("--- nvp 候选 ---")
    for label, addr, size in NVP_CAND:
        out = "snap_%s.bin" % label
        say("读 %-9s @0x%08X %8d B ..." % (label, addr, size))
        data = read(addr, size, out)
        if data is None:
            say("  读取失败")
            continue
        nz = sum(1 for b in data[:65536] if b)
        say("  OK  非零(前64K)=%d" % nz)
        for kw in (b"ufn", b"fup", b"fur", b".UPG", b"NW_WM", b"nvp"):
            i, offs = 0, []
            while len(offs) < 5:
                j = data.find(kw, i)
                if j < 0:
                    break
                offs.append(hex(j))
                i = j + 1
            if offs:
                say("    %-6s -> %s" % (kw.decode(), offs))

    say("=== 判决表 ===")
    for label, addr, v in rows:
        say("  %-10s 0x%08X  %s" % (label, addr, v))

    if os.path.exists("_alive.bin"):
        os.remove("_alive.bin")
    say("=== 快照结束，未写入任何字节 ===")
    return 0


if __name__ == "__main__":
    sys.exit(main())
