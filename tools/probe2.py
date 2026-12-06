"""第二轮：找 nvp / var / db，并复验 bootimg、tee 是否被再次破坏。

重点目标：
  0x6000000 - 0x6200000  2MB  —— 夹在 0x5F00000(1MB,全零) 和 system(0x6200000) 之间，
                                 按分区表顺序 (cm4, nvp, var, db, option1) 极可能是 nvp/var/db
  var 分区里有 /var/update.log —— 上一次升级失败的完整日志，能直接看出死在哪一步

全程只读。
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
LOG = os.path.join(HERE, "probe2.log")

VERIFY = [
    ("bootimg", 0x02180000, 6606848, "dca444295067dc5f4e02b0a20e90983f"),
    ("tee1",    0x05500000,  716800, "eb6fd0ba7314252a8f2f5d7771b7a55b"),
    ("tee2",    0x05A00000,  716800, "eb6fd0ba7314252a8f2f5d7771b7a55b"),
]

READS = [
    ("gap_2m",    0x06000000, 0x00200000),   # ← 本轮重点：nvp/var/db 候选
    ("cm4_1m",    0x05F00000, 0x00100000),   # 复验
    ("cache_hd",  0x38200000, 0x00010000),   # /cache 头 64KB
    ("contents1m", 0x48780000, 0x00100000),  # contents 头 1MB（看有没有 .UPG 目录项）
]


def say(m):
    line = "[%s] %s" % (time.strftime("%H:%M:%S"), m)
    print(line, flush=True)
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(line + "\n")


def run(args, timeout=600):
    try:
        return subprocess.run([FT] + args, capture_output=True, text=True,
                              errors="replace", timeout=timeout)
    except subprocess.TimeoutExpired:
        say("  !!! 超时")
        return None


def read(addr, length, out):
    if os.path.exists(out) and os.path.getsize(out) == length:
        return open(out, "rb").read()
    if os.path.exists(out):
        os.remove(out)
    run(["-2", "-n", "-a", hex(addr), "-l", str(length), "-D", out])
    if os.path.exists(out) and os.path.getsize(out) == length:
        return open(out, "rb").read()
    return None


def grab(rounds=3, each=240):
    say("等设备 —— 先长按电源 10-15 秒强制断电，再按住 播放/暂停 + 音量- 插 USB，一有反应立刻松开")
    for k in range(1, rounds + 1):
        if os.path.exists("GPT.bin"):
            os.remove("GPT.bin")
        say("  第 %d/%d 轮，最长 %ds" % (k, rounds, each))
        run(["-d", DA, "-n", "-a", "0", "-l", "17408", "-D", "GPT.bin"], timeout=each)
        if os.path.exists("GPT.bin") and os.path.getsize("GPT.bin") > 0:
            say("########## 已连上 ##########")
            return True
        say("  本轮未连上")
    return False


def strings(data, minlen=5, limit=60):
    import re
    out = []
    for s in re.findall(rb"[ -~]{%d,}" % minlen, data):
        out.append(s.decode("ascii", "replace"))
        if len(out) >= limit:
            break
    return out


def main():
    open(LOG, "w", encoding="utf-8").close()
    say("=== probe2 启动（只读）===")

    if read(0, 512, "_a.bin") is None:
        if not grab():
            return 1
    else:
        say("DA 还活着")

    say("--- 复验关键分区 ---")
    for label, addr, size, exp in VERIFY:
        d = read(addr, size, "p2_%s.bin" % label)
        if d is None:
            say("  %-8s 读取失败" % label)
        elif not any(d):
            say("  %-8s ★全零（又被擦了！）" % label)
        else:
            m = hashlib.md5(d).hexdigest()
            say("  %-8s md5=%s  %s" % (label, m[:16], "出厂值 ✓" if m == exp else "★与出厂值不符"))

    say("--- 重点区域 ---")
    for label, addr, size in READS:
        say("读 %-11s @0x%08X %8d B" % (label, addr, size))
        d = read(addr, size, "p2_%s.bin" % label)
        if d is None:
            say("  失败")
            continue
        nz = sum(1 for b in d[:65536] if b)
        say("  OK 非零(前64K)=%d" % nz)
        for kw in (b"ufn", b"fup", b"fur", b".UPG", b"NW_WM", b"update.log",
                   b"fwup", b"nvp", b"ext4", b"FAT32", b"boot-recovery"):
            i, offs = 0, []
            while len(offs) < 4:
                j = d.find(kw, i)
                if j < 0:
                    break
                offs.append(hex(j))
                i = j + 1
            if offs:
                say("    %-13s -> %s" % (kw.decode(), offs))
        ss = strings(d, 6, 25)
        if ss:
            say("    串: %s" % ss[:12])

    if os.path.exists("_a.bin"):
        os.remove("_a.bin")
    say("=== probe2 结束，未写入任何字节 ===")
    return 0


if __name__ == "__main__":
    sys.exit(main())
