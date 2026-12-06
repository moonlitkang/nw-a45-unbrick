"""直接通过 libusb 与 MT8590 preloader 对话，用于诊断握手。

用法:
    python usb_probe.py [--tries N] [--delay MS] [--ctl-timeout MS]
"""
import argparse
import ctypes
import os
import sys
import time

DLL_CANDIDATES = [
    r"C:\Program Files\Sony\Imaging Edge\LjAdapter\libusb-1.0.dll",
    r"C:\Program Files (x86)\Steam\libusb-1.0.dll",
    r"E:\qemu\libusb-1.0.dll",
    r"C:\Program Files\Tencent\Weixin\4.1.15.13\libusb-1.0.dll",
    r"C:\Program Files\Blackmagic Design\DaVinci Resolve\CrAdapter\libusb-1.0.dll",
]

VID, PID = 0x0E8D, 0x2000
EP_OUT, EP_IN = 0x01, 0x81
IFACE = 0

ERR = {
    -1: "IO", -2: "INVALID_PARAM", -3: "ACCESS", -4: "NO_DEVICE",
    -5: "NOT_FOUND", -6: "BUSY", -7: "TIMEOUT", -8: "OVERFLOW",
    -9: "PIPE(stall)", -10: "INTERRUPTED", -11: "NO_MEM", -12: "NOT_SUPPORTED",
    -99: "OTHER",
}


def ename(e):
    return f"{e} ({ERR.get(e, '?')})"


def load_libusb():
    last = None
    for p in DLL_CANDIDATES:
        if not os.path.exists(p):
            continue
        try:
            lib = ctypes.CDLL(p)
            lib.libusb_init.argtypes = [ctypes.POINTER(ctypes.c_void_p)]
            lib.libusb_init.restype = ctypes.c_int
            lib.libusb_open_device_with_vid_pid.argtypes = [
                ctypes.c_void_p, ctypes.c_uint16, ctypes.c_uint16]
            lib.libusb_open_device_with_vid_pid.restype = ctypes.c_void_p
            lib.libusb_claim_interface.argtypes = [ctypes.c_void_p, ctypes.c_int]
            lib.libusb_claim_interface.restype = ctypes.c_int
            lib.libusb_control_transfer.argtypes = [
                ctypes.c_void_p, ctypes.c_uint8, ctypes.c_uint8, ctypes.c_uint16,
                ctypes.c_uint16, ctypes.c_char_p, ctypes.c_uint16, ctypes.c_uint]
            lib.libusb_control_transfer.restype = ctypes.c_int
            lib.libusb_bulk_transfer.argtypes = [
                ctypes.c_void_p, ctypes.c_uint8, ctypes.c_char_p,
                ctypes.c_int, ctypes.POINTER(ctypes.c_int), ctypes.c_uint]
            lib.libusb_bulk_transfer.restype = ctypes.c_int
            lib.libusb_clear_halt.argtypes = [ctypes.c_void_p, ctypes.c_uint8]
            lib.libusb_clear_halt.restype = ctypes.c_int
            lib.libusb_release_interface.argtypes = [ctypes.c_void_p, ctypes.c_int]
            lib.libusb_close.argtypes = [ctypes.c_void_p]
            print(f"[dll] {p}")
            return lib
        except Exception as e:  # noqa: BLE001
            last = e
    raise SystemExit(f"无法加载 libusb-1.0.dll: {last}")


def write8(lib, h, val, tmo):
    buf = ctypes.c_char_p(bytes([val]))
    n = ctypes.c_int(0)
    r = lib.libusb_bulk_transfer(h, EP_OUT, buf, 1, ctypes.byref(n), tmo)
    return r, n.value


def read8(lib, h, tmo):
    buf = ctypes.create_string_buffer(64)
    n = ctypes.c_int(0)
    r = lib.libusb_bulk_transfer(h, EP_IN, buf, 1, ctypes.byref(n), tmo)
    return r, (buf.raw[0] if n.value else None)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tries", type=int, default=20)
    ap.add_argument("--delay", type=int, default=200, help="每次重试间隔 ms")
    ap.add_argument("--ctl-timeout", type=int, default=1000)
    ap.add_argument("--io-timeout", type=int, default=2000)
    a = ap.parse_args()

    lib = load_libusb()
    ctx = ctypes.c_void_p()
    print("[init]", ename(lib.libusb_init(ctypes.byref(ctx))))

    h = lib.libusb_open_device_with_vid_pid(ctx, VID, PID)
    if not h:
        raise SystemExit("打不开设备（VID_0E8D&PID_2000 不在线或驱动没绑）")
    print("[open] ok")

    r = lib.libusb_claim_interface(h, IFACE)
    print("[claim]", ename(r))
    if r != 0:
        raise SystemExit("接口 0 被占用")

    # ---- 阶段 1：反复尝试控制请求 0x20 ----
    print("\n=== 阶段 1：控制请求 bmRequestType=0x20 bRequest=0x20 ===")
    ctl_ok = False
    for i in range(1, a.tries + 1):
        r = lib.libusb_control_transfer(h, 0x20, 0x20, 0, 0, None, 0, a.ctl_timeout)
        print(f"  try {i:02d}: {ename(r)}")
        if r >= 0:
            ctl_ok = True
            break
        time.sleep(a.delay / 1000.0)
    print("控制请求结果:", "成功" if ctl_ok else "全部失败")

    # ---- 阶段 2：握手 0xA0 0x0A 0x50 0x05 ----
    print("\n=== 阶段 2：握手字节 0xA0 0x0A 0x50 0x05 ===")
    start = [0xA0, 0x0A, 0x50, 0x05]
    i = 0
    attempts = 0
    ok = False
    t0 = time.time()
    while i < len(start) and attempts < 40:
        attempts += 1
        r, _ = write8(lib, h, start[i], a.io_timeout)
        if r < 0:
            print(f"  write 0x{start[i]:02X} -> {ename(r)}")
            if r == -9:
                lib.libusb_clear_halt(h, EP_OUT)
                lib.libusb_clear_halt(h, EP_IN)
                print("    (已 clear_halt)")
            time.sleep(a.delay / 1000.0)
            continue
        r, val = read8(lib, h, a.io_timeout)
        if r < 0:
            print(f"  read  <- {ename(r)}  (写入 0x{start[i]:02X} 后)")
            if r == -9:
                lib.libusb_clear_halt(h, EP_IN)
            time.sleep(a.delay / 1000.0)
            continue
        exp = (~start[i]) & 0xFF
        print(f"  0x{start[i]:02X} -> 0x{val:02X} (期望 0x{exp:02X}) {'✓' if val == exp else '✗ 重置'}")
        i = i + 1 if val == exp else 0
    ok = i == len(start)
    print(f"\n握手{'成功' if ok else '失败'}，用时 {time.time()-t0:.2f}s，尝试 {attempts} 次")

    if ok:
        # 读 HW code：0xFD 是 GET_HW_CODE 的回显命令
        print("\n=== 阶段 3：GET_HW_CODE (0xFD) ===")
        r, _ = write8(lib, h, 0xFD, a.io_timeout)
        print("  write 0xFD ->", ename(r))
        buf = ctypes.create_string_buffer(16)
        n = ctypes.c_int(0)
        r = lib.libusb_bulk_transfer(h, EP_IN, buf, 4, ctypes.byref(n), a.io_timeout)
        print("  read ->", ename(r), "bytes:", n.value, buf.raw[:n.value].hex(" "))

    lib.libusb_release_interface(h, IFACE)
    lib.libusb_close(h)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
