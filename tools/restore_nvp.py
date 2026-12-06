"""从 nvp 备份原样还原 nvp 分区（回滚用）。

用法：
    python restore_nvp.py nvp_backup_20261206_113000.bin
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
NVP_ADDR = 0x39E80000
CHUNK = 4 * 1024 * 1024


def run(args, timeout=900):
    try:
        return subprocess.run([FT] + args, capture_output=True, text=True,
                              errors="replace", timeout=timeout)
    except subprocess.TimeoutExpired:
        print("  !!! 超时")
        return None


def read(addr, length, out):
    if os.path.exists(out):
        os.remove(out)
    run(["-2", "-n", "-a", hex(addr), "-l", str(length), "-D", out])
    if os.path.exists(out) and os.path.getsize(out) == length:
        return open(out, "rb").read()
    return None


def main():
    if len(sys.argv) < 2 or not os.path.exists(sys.argv[1]):
        print("用法: python restore_nvp.py <备份文件>")
        return 1
    src = sys.argv[1]
    data = open(src, "rb").read()
    print("源 %s  %d 字节  md5=%s" % (src, len(data), hashlib.md5(data).hexdigest()))

    if read(0, 512, "_a.bin") is None:
        print("DA 不在，请按住 播放/暂停 + 音量- 插 USB 后重跑")
        return 1

    done = 0
    while done < len(data):
        blk = data[done:done + CHUNK]
        with open("_w.bin", "wb") as f:
            f.write(blk)
        r = run(["-2", "-n", "-a", hex(NVP_ADDR + done), "-l", str(len(blk)), "-F", "_w.bin"])
        tail = [l for l in (r.stdout if r else "").splitlines() if "Progress" in l or "rror" in l]
        print("  +0x%X  %s" % (done, tail[-1].strip()[:80] if tail else "?"))
        done += len(blk)

    chk = read(NVP_ADDR, len(data), "_v.bin")
    if chk is None:
        print("★ 回读失败")
        return 2
    m1, m2 = hashlib.md5(data).hexdigest(), hashlib.md5(chk).hexdigest()
    print("回读 md5=%s  %s" % (m2, "一致 ✓" if m1 == m2 else "★不一致★"))
    for f in ("_a.bin", "_w.bin", "_v.bin"):
        if os.path.exists(f):
            os.remove(f)
    return 0 if m1 == m2 else 2


if __name__ == "__main__":
    sys.exit(main())
