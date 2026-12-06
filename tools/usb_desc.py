"""读出 MTK 设备真实的配置描述符与端点表（用标准 GET_DESCRIPTOR）。"""
import ctypes
import sys

DLL = r"C:\Program Files\Sony\Imaging Edge\LjAdapter\libusb-1.0.dll"
VID, PID = 0x0E8D, 0x2000


def main():
    lib = ctypes.CDLL(DLL)
    lib.libusb_init.argtypes = [ctypes.POINTER(ctypes.c_void_p)]
    lib.libusb_init.restype = ctypes.c_int
    lib.libusb_open_device_with_vid_pid.argtypes = [ctypes.c_void_p, ctypes.c_uint16, ctypes.c_uint16]
    lib.libusb_open_device_with_vid_pid.restype = ctypes.c_void_p
    lib.libusb_control_transfer.argtypes = [ctypes.c_void_p, ctypes.c_uint8, ctypes.c_uint8,
                                            ctypes.c_uint16, ctypes.c_uint16, ctypes.c_char_p,
                                            ctypes.c_uint16, ctypes.c_uint]
    lib.libusb_control_transfer.restype = ctypes.c_int

    ctx = ctypes.c_void_p()
    print("init", lib.libusb_init(ctypes.byref(ctx)))
    h = lib.libusb_open_device_with_vid_pid(ctx, VID, PID)
    if not h:
        raise SystemExit("设备不在线")
    print("open ok")

    def get_desc(wvalue, length):
        buf = ctypes.create_string_buffer(length)
        r = lib.libusb_control_transfer(h, 0x80, 0x06, wvalue, 0, buf, length, 2000)
        return r, buf.raw[:max(r, 0)]

    r, d = get_desc(0x0200, 9)
    print("cfg head ->", r)
    if r < 9:
        raise SystemExit("读不到配置描述符")
    total = d[2] | (d[3] << 8)
    print("wTotalLength =", total)
    r, data = get_desc(0x0200, total)
    print("cfg full ->", r)
    print("raw:", data.hex(" "))

    i = 0
    while i + 2 <= len(data):
        blen = data[i]
        btype = data[i + 1]
        if blen == 0:
            break
        seg = data[i:i + blen]
        if btype == 0x02 and blen >= 9:
            print(f"\n[CONFIG] total={seg[2] | seg[3] << 8} ifaces={seg[4]} cfgval={seg[5]} "
                  f"attr=0x{seg[7]:02x} maxpower={seg[8] * 2}mA")
        elif btype == 0x04 and blen >= 9:
            print(f"[IFACE ] num={seg[2]} alt={seg[3]} eps={seg[4]} "
                  f"class=0x{seg[5]:02x} sub=0x{seg[6]:02x} proto=0x{seg[7]:02x}")
        elif btype == 0x05 and blen >= 7:
            addr = seg[2]
            attr = seg[3] & 0x03
            mps = seg[4] | (seg[5] << 8)
            ep_type = {0: "control", 1: "isochronous", 2: "bulk", 3: "interrupt"}[attr]
            print(f"[EP    ] 0x{addr:02x} {'IN ' if addr & 0x80 else 'OUT'} "
                  f"{ep_type:11s} maxpacket={mps} interval={seg[6]}")
        i += blen

    # 顺手把设备描述符也打出来
    r, dd = get_desc(0x0100, 18)
    if r >= 18:
        print(f"\n[DEVICE] bcdUSB=0x{dd[2] | dd[3] << 8:04x} class=0x{dd[4]:02x} sub=0x{dd[5]:02x} "
              f"proto=0x{dd[6]:02x} maxpacket0={dd[7]} "
              f"VID=0x{dd[8] | dd[9] << 8:04x} PID=0x{dd[10] | dd[11] << 8:04x} "
              f"bcdDevice=0x{dd[12] | dd[13] << 8:04x} nconf={dd[17]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
