"""沿 EBR 链枚举 eMMC 上的逻辑分区（通过 flash_tool -2 读取）。"""
import os
import struct
import subprocess
import sys

FT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "flash_tool.exe")
TMP = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_ebr.bin")


def read(addr, length, out=TMP):
    if os.path.exists(out):
        os.remove(out)
    r = subprocess.run([FT, "-2", "-n", "-a", hex(addr), "-l", str(length), "-D", out],
                       capture_output=True, text=True, timeout=60)
    if not os.path.exists(out) or os.path.getsize(out) != length:
        raise RuntimeError(f"读取失败 @0x{addr:x}: {r.stdout[-300:]} {r.stderr[-200:]}")
    return open(out, "rb").read()


def entries(d):
    out = []
    for i in range(4):
        e = d[446 + i * 16:446 + (i + 1) * 16]
        if len(e) < 16:
            continue
        typ = e[4]
        lba, cnt = struct.unpack_from("<II", e, 8)
        if typ == 0:
            continue
        out.append((typ, lba, cnt))
    return out


def main():
    parts = []
    ebr = 1024
    seen = set()
    while ebr and ebr not in seen:
        seen.add(ebr)
        d = read(ebr * 512, 512)
        if d[510:512] != b"\x55\xaa":
            print(f"EBR@{ebr}: 无签名，停止")
            break
        nxt = None
        for typ, lba, cnt in entries(d):
            if typ == 0x05:
                nxt = ebr + lba
                continue
            start = (ebr + lba) * 512
            parts.append((start, cnt * 512, typ))
            print(f"  part type=0x{typ:02x} start=0x{start:010x} ({start:>12}) size={cnt * 512:>12} ({(cnt * 512) / 2**20:.1f} MB)")
        ebr = nxt
    print(f"\n共 {len(parts)} 个逻辑分区")
    with open(os.path.join(os.path.dirname(FT), "partitions.txt"), "w", encoding="utf-8") as f:
        for s, sz, t in parts:
            f.write(f"0x{s:010x}\t{sz}\t0x{t:02x}\n")


if __name__ == "__main__":
    sys.exit(main())
