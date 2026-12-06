"""清空 nvp 里的 ufn 值（升级包名），让 update.sh 不再去找不存在的 UPG。

位置：nvp 分区 @0x39E80000，簇 7 @+0xE000，值 "NW_WM_FW"（8 字节）
改写：把该簇 8KB 整块写回，仅这 8 字节置零，其余字节保持原样

安全：
  * 写前先整块备份 15MB nvp 到 nvp_backup_<时间戳>.bin
  * 只写 8KB（对齐块），不动其他簇
  * 写完立刻回读校验：目标 8 字节为 0，且整块与预期一致
  * 失败可用 restore_nvp.py 从备份原样还原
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
LOG = os.path.join(HERE, "clear_ufn.log")

NVP_ADDR = 0x39E80000
NVP_SIZE = 0x00F00000          # 15MB
CLUSTER = 0x2000               # 8KB
UFN_OFF = 0x0000E000           # 簇 7 起点
UFN_STR = b"NW_WM_FW"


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
    if os.path.exists(out):
        os.remove(out)
    run(["-2", "-n", "-a", hex(addr), "-l", str(length), "-D", out])
    if os.path.exists(out) and os.path.getsize(out) == length:
        return open(out, "rb").read()
    return None


def grab(budget=600, each=30):
    """按时间预算循环。

    注意：设备在更新模式下也会枚举成 0E8D:2000（CDC 假壳），
    flash_tool 碰到它会立刻报 Entity not found 退出，所以不能靠单次长等待，
    必须短间隔反复试，才能撞上真正的 preloader 窗口（实测仅 0.8-1.5 秒）。
    """
    say("等设备 —— 长按电源 10-15s 断电，按住 播放/暂停 + 音量- 插 USB，有反应立刻松开")
    deadline = time.time() + budget
    n = 0
    while time.time() < deadline:
        n += 1
        if os.path.exists("GPT.bin"):
            os.remove("GPT.bin")
        run(["-d", DA, "-n", "-a", "0", "-l", "17408", "-D", "GPT.bin"], timeout=each)
        if os.path.exists("GPT.bin") and os.path.getsize("GPT.bin") > 0:
            say("########## 已连上（第 %d 次）##########" % n)
            return True
        if n % 20 == 0:
            say("  已试 %d 次，仍在等（剩 %ds）" % (n, int(deadline - time.time())))
        time.sleep(2)
    say("########## 等超时 ##########")
    return False


def main():
    open(LOG, "w", encoding="utf-8").close()
    say("=== 清空 nvp.ufn ===")

    if read(0, 512, "_a.bin") is None:
        if not grab():
            return 1
    else:
        say("DA 还活着")

    # 1) 备份整个 nvp
    ts = time.strftime("%Y%m%d_%H%M%S")
    bak = "nvp_backup_%s.bin" % ts
    say("备份 nvp 15MB -> %s" % bak)
    full = read(NVP_ADDR, NVP_SIZE, bak)
    if full is None:
        say("★ 备份失败，中止（不做无备份的写入）")
        return 1
    say("  备份完成 md5=%s" % hashlib.md5(full).hexdigest())

    # 2) 构造新的簇 7
    cl = bytearray(full[UFN_OFF:UFN_OFF + CLUSTER])
    if bytes(cl[:len(UFN_STR)]) != UFN_STR:
        say("★ 簇 7 起始不是 %r（实际 %r），地址可能不对，中止"
            % (UFN_STR, bytes(cl[:16])))
        return 1
    say("  确认簇 7 = %r" % bytes(cl[:len(UFN_STR)]))
    cl[:len(UFN_STR)] = b"\x00" * len(UFN_STR)
    with open("_cl7.bin", "wb") as f:
        f.write(cl)

    # 3) 写入 8KB
    say("写入簇 7 @0x%08X  %d 字节" % (NVP_ADDR + UFN_OFF, CLUSTER))
    r = run(["-2", "-n", "-a", hex(NVP_ADDR + UFN_OFF), "-l", str(CLUSTER),
             "-F", "_cl7.bin"], timeout=300)
    tail = [l for l in (r.stdout if r else "").splitlines() if "Progress" in l or "rror" in l]
    say("  %s" % (tail[-1].strip()[:90] if tail else "无输出"))

    # 4) 回读校验
    chk = read(NVP_ADDR + UFN_OFF, CLUSTER, "_v7.bin")
    if chk is None:
        say("★ 回读失败")
        return 2
    if chk == bytes(cl):
        say("  回读一致 ✓  ufn 已清空")
    else:
        diff = [i for i in range(CLUSTER) if chk[i] != cl[i]]
        say("★ 回读不一致，差异 %d 字节 @%s" % (len(diff), diff[:8]))
        return 2

    for f in ("_a.bin", "_v7.bin", "_cl7.bin"):
        if os.path.exists(f):
            os.remove(f)
    say("=== 完成。备份在 %s ===" % bak)
    return 0


if __name__ == "__main__":
    sys.exit(main())
