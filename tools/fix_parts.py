"""检查并修复关键分区。

默认 dry-run：只读头部判断状态，不动任何东西。
加 --write 才真正回写（只回写判定为「已清零」的分区）。

用法：
    python fix_parts.py            # 只看
    python fix_parts.py --write    # 修
"""
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
os.chdir(HERE)

FT = os.path.join(HERE, "flash_tool.exe")
LOG = os.path.join(HERE, "fix_parts.log")

# 地址均由之前 verify_parts.py 的 MD5 比对确认过（bootimg/secro/tee1/tee2 与出厂一致）
# 未确认地址的分区一律不列，绝不猜着写
PARTS = [
    ("bootimg",  0x02180000, 0x01000000, "upg_parts/boot.img",  b"ANDROID!"),
    ("recovery", 0x03180000, 0x01000000, None,                  b"ANDROID!"),
    ("secro",    0x04180000, 0x00600000, "upg_parts/secro.img", None),
    ("tee1",     0x05500000, 0x00500000, "upg_parts/tz.img",    None),
    ("tee2",     0x05A00000, 0x00500000, "upg_parts/tz.img",    None),
]


def say(msg):
    line = "[%s] %s" % (time.strftime("%H:%M:%S"), msg)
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


def read(addr, length, out="_r.bin"):
    if os.path.exists(out):
        os.remove(out)
    run(["-2", "-n", "-a", hex(addr), "-l", str(length), "-D", out])
    if os.path.exists(out) and os.path.getsize(out) == length:
        return open(out, "rb").read()
    return None


def write_file(addr, path, chunk=8 * 1024 * 1024):
    """分块写，避免一次超时。"""
    total = os.path.getsize(path)
    done = 0
    with open(path, "rb") as f:
        while done < total:
            blk = f.read(chunk)
            if not blk:
                break
            tmp = "_w.bin"
            with open(tmp, "wb") as g:
                g.write(blk)
            r = run(["-2", "-n", "-a", hex(addr + done), "-l", str(len(blk)), "-F", tmp],
                    timeout=600)
            tail = [l for l in (r.stdout if r else "").splitlines()
                    if "Progress" in l or "rror" in l]
            say("    %s +0x%X  %s" % (os.path.basename(path), done,
                                      tail[-1].strip()[:80] if tail else "?"))
            if r is None or (tail and "rror" in tail[-1]):
                return done
            done += len(blk)
    if os.path.exists("_w.bin"):
        os.remove("_w.bin")
    return done


def main():
    write_mode = "--write" in sys.argv
    open(LOG, "w", encoding="utf-8").close()
    say("=== fix_parts  %s ===" % ("写入模式" if write_mode else "只读检查"))

    if read(0, 512) is None:
        say("DA 未连接，退出")
        return 1

    todo = []
    for label, addr, psize, src, magic in PARTS:
        if addr is None:
            continue
        head = read(addr, 4096)
        if head is None:
            say("%-9s @0x%08X  读取失败" % (label, addr))
            continue
        nz = sum(1 for b in head if b)
        ok = True
        note = ""
        if magic and not head.startswith(magic):
            ok = False
            note = "缺少 %s" % magic.decode()
        elif nz == 0:
            ok = False
            note = "全零"
        else:
            note = "前4K非零=%d" % nz
        say("%-9s @0x%08X  %s  %s" % (label, addr, "OK  " if ok else "坏!", note))
        if not ok and src and os.path.exists(src):
            todo.append((label, addr, src))

    if not todo:
        say("没有需要回写的分区")
        return 0

    say("待回写: %s" % ", ".join(t[0] for t in todo))
    if not write_mode:
        say("（dry-run，未写入。加 --write 执行）")
        return 0

    for label, addr, src in todo:
        say("回写 %-9s <- %s (%d 字节)" % (label, src, os.path.getsize(src)))
        n = write_file(addr, src)
        say("  写入 %d 字节" % n)

    say("=== 回写完成，请重新检查 ===")
    if os.path.exists("_r.bin"):
        os.remove("_r.bin")
    return 0


if __name__ == "__main__":
    sys.exit(main())
