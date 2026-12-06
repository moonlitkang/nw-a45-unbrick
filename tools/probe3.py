"""第三轮：读 var（15MB，含 /var/update.log）+ 周边未确认分区。

分区表已从 MBR@0x80000 + EBR 链解出，绝对偏移 = (EBR自身LBA + 表内LBA) * 512。

全程只读。
"""
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
os.chdir(HERE)

FT = os.path.join(HERE, "flash_tool.exe")
DA = os.path.join(HERE, "DA_8590.bin")
LOG = os.path.join(HERE, "probe3.log")

READS = [
    ("var_15m",   0x39E80000, 0x00F00000),   # ← 重点：/var/update.log
    ("p39E0",     0x39E00000, 0x00080000),   # 512KB
    ("db_8m",     0x47F80000, 0x00800000),   # 8MB
    ("protf_10m", 0x04B00000, 0x00A00000),   # 10MB
    ("proinfo_3m", 0x04800000, 0x00300000),  # 3MB
    ("p478",      0x04780000, 0x00080000),   # 512KB
]

KW = (b"update.log", b"PARTITION=", b"fwpup", b"INIT SEQUENCE", b"UPDATED",
      b"ufn", b"fup", b"fur", b".UPG", b"NW_WM", b"error", b"nvpstr",
      b"nvpflag", b"md5.txt", b"fwup_err")


def say(m):
    line = "[%s] %s" % (time.strftime("%H:%M:%S"), m)
    print(line, flush=True)
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(line + "\n")


def run(args, timeout=900):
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
    say("等设备 —— 长按电源 10-15s 断电，按住 播放/暂停 + 音量- 插 USB，有反应立刻松开")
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


def main():
    open(LOG, "w", encoding="utf-8").close()
    say("=== probe3 启动（只读）===")

    if read(0, 512, "_a.bin") is None:
        if not grab():
            return 1
    else:
        say("DA 还活着")

    for label, addr, size in READS:
        say("读 %-11s @0x%08X %9d B" % (label, addr, size))
        t0 = time.time()
        d = read(addr, size, "p3_%s.bin" % label)
        if d is None:
            say("  失败")
            continue
        nz = sum(1 for b in d[:65536] if b)
        say("  OK %.1fs  非零(前64K)=%d" % (time.time() - t0, nz))
        hit = False
        for kw in KW:
            i, offs = 0, []
            while len(offs) < 4:
                j = d.find(kw, i)
                if j < 0:
                    break
                offs.append(hex(j))
                i = j + 1
            if offs:
                hit = True
                say("    %-14s -> %s" % (kw.decode(), offs))
        if not hit:
            say("    （无关键字命中）")

    if os.path.exists("_a.bin"):
        os.remove("_a.bin")
    say("=== probe3 结束，未写入任何字节 ===")
    return 0


if __name__ == "__main__":
    sys.exit(main())
