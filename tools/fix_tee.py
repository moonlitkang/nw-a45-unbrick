"""回写 tee1 / tee2（TrustZone）。

安全性：
  * 目标当前内容 = 全零（快照已证实），写坏了也不会比现在更糟
  * 源文件 upg_parts/tz.img MD5 = eb6fd0ba7314252a8f2f5d7771b7a55b（出厂值，已核）
  * 偏移 0x5500000 / 0x5A00000 由之前 verify_parts.py 的 MD5 比对确认
  * 写完立刻回读比对 MD5，不一致就报错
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
SRC = os.path.join(HERE, "upg_parts", "tz.img")
EXPECT = "eb6fd0ba7314252a8f2f5d7771b7a55b"
LOG = os.path.join(HERE, "fix_tee.log")

TARGETS = [("tee1", 0x05500000), ("tee2", 0x05A00000)]


def say(m):
    line = "[%s] %s" % (time.strftime("%H:%M:%S"), m)
    print(line, flush=True)
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(line + "\n")


def run(args, timeout=300):
    try:
        return subprocess.run([FT] + args, capture_output=True, text=True,
                              errors="replace", timeout=timeout)
    except subprocess.TimeoutExpired:
        say("  !!! 超时")
        return None


def read(addr, length, out):
    if os.path.exists(out):
        os.remove(out)
    run(["-2", "-n", "-a", hex(addr), "-l", str(length), "-D", out])
    if os.path.exists(out) and os.path.getsize(out) == length:
        return open(out, "rb").read()
    return None


def grab(rounds=3, each=240):
    say("等设备 —— 按住 播放/暂停 + 音量- ，插 USB，一有反应立刻松开")
    for k in range(1, rounds + 1):
        if os.path.exists("GPT.bin"):
            os.remove("GPT.bin")
        say("  第 %d/%d 轮，最长 %ds" % (k, rounds, each))
        run(["-d", DA, "-n", "-a", "0", "-l", "17408", "-D", "GPT.bin"], timeout=each)
        if os.path.exists("GPT.bin") and os.path.getsize("GPT.bin") > 0:
            say("  已连上")
            return True
    return False


def main():
    open(LOG, "w", encoding="utf-8").close()
    say("=== 回写 TEE ===")

    src = open(SRC, "rb").read()
    md5 = hashlib.md5(src).hexdigest()
    say("源 tz.img  %d B  md5=%s" % (len(src), md5))
    if md5 != EXPECT:
        say("★ 源文件 MD5 与出厂值不符，中止")
        return 1

    if read(0, 512, "_a.bin") is None:
        say("DA 不在，重新抓")
        if not grab():
            return 1
    else:
        say("DA 还活着")

    ok_all = True
    for label, addr in TARGETS:
        say("--- %s @0x%08X ---" % (label, addr))
        cur = read(addr, len(src), "bak_%s.bin" % label)
        if cur is None:
            say("  读不到当前内容，跳过（不盲写）")
            ok_all = False
            continue
        say("  当前内容: %s" % ("全零（无损失）" if not any(cur) else "有数据，已备份 bak_%s.bin" % label))

        r = run(["-2", "-n", "-a", hex(addr), "-l", str(len(src)), "-F", SRC], timeout=300)
        tail = [l for l in (r.stdout if r else "").splitlines() if "Progress" in l or "rror" in l]
        say("  写入: %s" % (tail[-1].strip()[:90] if tail else "无输出"))

        chk = read(addr, len(src), "_v.bin")
        if chk is None:
            say("  ★ 回读失败")
            ok_all = False
        else:
            m = hashlib.md5(chk).hexdigest()
            say("  回读 md5=%s  %s" % (m, "一致 ✓" if m == EXPECT else "★不一致★"))
            if m != EXPECT:
                ok_all = False

    for f in ("_a.bin", "_v.bin"):
        if os.path.exists(f):
            os.remove(f)

    say("=== %s ===" % ("全部成功" if ok_all else "有失败项，见上"))
    return 0 if ok_all else 2


if __name__ == "__main__":
    sys.exit(main())
