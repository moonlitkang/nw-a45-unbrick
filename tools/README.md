# tools

所有脚本都假设**当前工作目录**下有 `flash_tool`（打过补丁的 MTK 刷写工具）和 `DA_8590.bin`。
脚本本身用 `os.path.dirname(os.path.abspath(__file__))` 定位，所以从任意目录调用都可以，但 `flash_tool` / `DA_8590.bin` 必须放在脚本同级目录。

| 脚本 | 类型 | 作用 |
|---|---|---|
| `session_read.py` | 只读 | 抓 preloader → 读关键分区全量 → MD5 比对出厂值 → 输出判决表 |
| `fix_tee.py` | 写入 | 回写 `tee1` / `tee2`，写完回读 MD5 校验 |
| `clear_ufn.py` | 写入 | 备份 nvp → 只写 8KB 簇 → 回读逐字节校验 |
| `restore_nvp.py` | 回滚 | 从 nvp 备份原样还原 |
| `fix_parts.py` | 写入 | 分区体检 + 按需回写；**默认 dry-run**，加 `--write` 才写 |
| `ebr_chain.py` | 只读 | 沿 MBR/EBR 链枚举分区（注意 LBA 是相对 EBR 自身的） |
| `usb_desc.py` | 只读 | 用标准 `GET_DESCRIPTOR` 控制请求 dump 配置描述符 |
| `usb_probe.py` | 只读 | 直接 ctypes libusb 探测，验证 `0x20` 控制请求与 `0xA0` 握手 |
| `probe2.py` / `probe3.py` | 只读 | 定点读取（找 nvp / var / contents 时的探索脚本，留作方法参考） |

## 写操作的共同安全约定

1. **先整块读回备份**，落盘带时间戳，再做修改。
2. **只写地址已实测确认的分区**，不猜。
3. **写完立刻回读比对**，不一致就报错停下。
4. 任何一步失败即中止，不连续盲写。

## 常用命令

```bash
# 进 preloader 后，所有读写都走 -2（持久 DA 通道）
./flash_tool -2 -n -a 0x2180000 -l 4096 -D head.bin          # 读
./flash_tool -2 -n -a 0x5500000 -l 716800 -F tz.img          # 写
./flash_tool -2 -n -a 0 -l 512 -D _rb.bin -R                 # 重启

# 注意：-a / -l 必须在 -F / -D 之前
```
