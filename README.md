# Sony NW-A45 变砖救援实录

> MediaTek MT8590（Cortex-A7）· MTK preloader · 全程 USB，未拆机、未用专用盒子

一次真实的救砖记录。设备从「卡在升级进度条」恶化到「黑屏、只亮充电灯、按键无反应」，最后恢复出厂状态并正常开机，**601 个音乐文件 / 11.74 GB 全部完好**。

这里记的是每一步怎么判断的，也包括我自己搞错的那两步。

---

## TL;DR — 两个真正的根因

| # | 根因 | 症状 | 修复 |
|---|---|---|---|
| 1 | `tee1` / `tee2`（TrustZone）被整块清零，LK 加载 TEE 失败 | 黑屏、只亮充电灯、按键无反应、USB 反复枚举失败 | 从出厂 `tz.img` 回写这两个分区 |
| 2 | `nvp` 里 `ufn` 非空（`NW_WM_FW`），但 `/contents` 内没有对应 `.UPG` | 开机卡在固件升级进度条，永不动 | 清空 `nvp` 里的 `ufn` 值 |

只修第 1 个 → 设备能显示界面，但还是卡进度条。
只修第 2 个 → 修不动，因为设备根本起不来。
**必须先修 TEE，再清 ufn。**

---

## 症状演进（这条链很重要）

```
用户刷改版固件中断
   ↓
nvp.ufn 被设为 NW_WM_FW，设备每次开机都进升级流程
   ↓
update.sh 找不到 /contents/NW_WM_FW.UPG，卡在进度条
   ↓
（某次 update.sh 的 tz.img 步骤把 tee1/tee2 清零）
   ↓
LK 加载 TrustZone 失败 → 复位循环
   ↓
黑屏、只亮充电灯、USB 反复出现又消失（ProblemCode 43）
```

"越修越坏"的观感就来自这条链——**每次失败的开机都在破坏下一层**。

---

## 工具链

| 工具 | 用途 |
|---|---|
| `flash_tool`（打了 3 处补丁，见下） | MTK DA 上传 + 分区读写 |
| `DA_8590.bin` | MT8590 Download Agent（从官方 updater 的 `$PLUGINSDIR/DA.bin` 提取） |
| Python 3（仅标准库） | 流程编排、MD5 校验、分区解析 |
| libusb + WinUSB 驱动 | 直连探测描述符与握手 |

### flash_tool 必须打的补丁

| 偏移 | 原值 | 补丁 | 作用 |
|---|---|---|---|
| `0x2b46` | `78 5c` (`js`) | `90 90` (nop) | **忽略 `0x20` 控制请求失败**——不打这个补丁握手永远过不去 |
| `0x345eb` | `b9 50 c3 00 00` | `b9 00 00 00 00` | 去掉 50ms 死等，否则 DA 传到 98% 就断 |
| 16 处 | `… E8 03 00 00` (1000ms) | `… 10 27 00 00` (10000ms) | bulk 超时 1s→10s |

---

## 关键发现

### 1. 进 preloader 的按键是**三个键**，且要**先按住再插线**

```
1. 长按电源 10–15 秒，强制断电（屏幕和灯必须全灭）
2. 同时按住：音量−  +  播放/暂停  +  电源
3. 保持按住，插入 USB
4. 全程不要松开，一直按到电脑端工具接手为止
```

> 两个关键点，都踩过：
> - **只按两个键（音量− + 播放）是错的** —— 设备会短暂枚举一下然后掉进更新模式。
> - **按住了就别松** —— 松手会让设备以为按键动作结束，转头继续正常启动流程，preloader 窗口就没了。

### 2. preloader 窗口只有 0.8–1.5 秒

实测 USB 时间线（300ms 精度轮询）：

```
11:31:06.363  + VID_0E8D:PID_2000  [MT65xx Preloader]
11:31:07.156  -                                           ← 0.79 秒后消失
```

**所以监听必须"短间隔反复试"，不能单次长等待。** 而且设备在更新模式下**也会**枚举成 `0E8D:2000`（CDC 串口假壳，不响应 preloader 协议），此时工具会立刻报 `Unable to detect MediaTek device` 并退出——这个假信号会骗掉你的重试计数。

### 3. MBR 在 `0x80000`，不在 `0x0`

`0x0` 处也有 `55 AA`，但那是假的，分区项全是 0。

**更坑的是 EBR**：EBR 表里的起始 LBA 是**相对于该 EBR 自身位置**的，算绝对偏移必须加上 EBR 自己的 LBA：

```python
absolute_offset = (ebr_self_lba + entry_lba) * 512
```

漏加这一步，整张分区表全错位。我在这里绕了很久。

### 4. `update.sh` 里藏着一个「清零分区」的逻辑

原厂 `update.sh`（见 `docs/update.sh.txt`）的核心循环：

```sh
SOURCE_FILES=" boot.img secro.img logo.bin tz.img system.img cm4.bin fwup_bg.dat "

cat md5.txt.0 | busybox grep $SOURCE_FILE > md5.txt
MD5_INFO=`cat md5.txt`

if [ "$MD5_INFO" = "" ]; then
    # 找不到条目 → 先把整个分区清零！
    dd if=/dev/zero of=$OUT_PARTITION bs=32768 count=...
    fwpup -f $FWUP_FILE_PATH -$ORDER_PARTITION $OUT_PARTITION
    ...
fi
```

**找不到 UPG 里的条目时，它会先把目标分区整块清零，然后再去写——写必然失败。** 而 `boot.img` 是列表里第一个。

这就是「刷机失败后设备一次比一次更坏」的机制来源。

### 5. `nvp` 是 8KB 一簇的 KV 存储，键名不在分区里

- 分区内只有**值**，零填充到 8KB 边界
- 键名（`ufn` / `fup` / `fur` / `kas` / `ser` …）是编译进 `nvpstr` / `nvpflag` 的数值 ID
- 所以**在 nvp 分区里搜 `ufn` 字符串永远搜不到**——这也是我早期误判「nvp 不在这」的原因

---

## 分区表（实测）

绝对偏移 = `(EBR自身LBA + 表内LBA) × 512`

| 偏移 | 大小 | 名称 |
|---|---|---|
| `0x00080000` | 512B | MBR |
| `0x00100000`–`0x00480000` | 每 512KB | EBR1–EBR8 |
| `0x00800000` | 5.1MB | nvram（WiFi / BT / ADC 校准） |
| `0x01700000` | 10MB | 全零 |
| `0x02100000` | 128KB | 全零 |
| `0x02120000` | 384KB | uboot (LK) |
| `0x02180000` | 16MB | boot |
| `0x03180000` | 16MB | recovery |
| `0x04180000` | 6MB | sec_ro |
| `0x04780000` | 512KB | — |
| `0x04800000` | 3MB | — |
| `0x04B00000` | 10MB | — |
| `0x05500000` | 5MB | **tee1** |
| `0x05A00000` | 5MB | **tee2** |
| `0x05F00000` / `0x06000000` / `0x06080000` | 各 1MB | 全零 |
| `0x06200000` | 800MB | system |
| `0x37F00000` | 28MB | cache |
| `0x39E00000` | 512KB | — |
| **`0x39E80000`** | **15MB** | **nvp** |
| `0x3AE00000` | 110MB | option1 |
| `0x41B80000` | 100MB | option2 |
| `0x47F80000` | 8MB | — |
| `0x48780000` | 128MB | contents（ext4） |
| `0x50780000` | 1GB | option3 |
| `0x90780000` | 40MB | userdata |
| `0x92F00000` | 12.26GB | FAT32 用户存储（MUSIC） |

---

## nvp 布局（15MB，8KB 一簇）

| 簇偏移 | 内容 |
|---|---|
| `0x0000A000` | 型号（`NW-A40Series`） |
| `0x0000C000` | MD5 |
| `0x0000C600` | 主板 ID |
| **`0x0000E000`** | **`ufn` —— 升级包名，本次清空的就是这里** |
| `0x00010000` / `0x12000` / `0x14000` | `Sony` / `WALKMAN` / `SONY` |
| `0x0001C000` | 序列号 |
| `0x00028000` | SHA256 |
| `0x00038000` | `[END]` + RF 校准 + 主板/整机 ID + 追溯信息 |
| `0x00042000` | 蓝牙配对设备列表 |
| `0x0005C000` | gzip 数据块 |

> 序列号、主板 ID、蓝牙配对列表等**没有**写进本仓库。

---

## 修复步骤（可复现）

前提：`tools/` 里的脚本都假设你在同一目录下放了 `flash_tool` 和 `DA_8590.bin`。

### 第 0 步：只读体检（不改任何东西）

```bash
python tools/session_read.py
```

它会在抓到 preloader 后依次读关键分区、算 MD5 与出厂值比对，输出判决表：

```
bootimg    0x02180000  出厂原版 ✓
secro      0x04180000  出厂原版 ✓
tee1       0x05500000  ★全零（已被擦除）
tee2       0x05A00000  ★全零（已被擦除）
recovery   0x03180000  引导头完好 ✓
```

### 第 1 步：修 TrustZone

```bash
python tools/fix_tee.py
```

写 `tz.img` 到 `tee1` / `tee2`，写完立刻回读 MD5 比对。当前内容是全零，写坏也不会比现状更糟。

### 第 2 步：清 `ufn`

```bash
python tools/clear_ufn.py
```

流程：整块备份 15MB nvp → 确认簇 7 起始确实是目标字符串 → 只写 8KB 对齐块（仅 8 字节置零，其余原样）→ 回读逐字节校验。

### 第 3 步：重启

```bash
./flash_tool -2 -n -a 0 -l 512 -D _rb.bin -R
```

正常的话 USB 会变成：

```
+ VID_054C:PID_0B8B  [WALKMAN]              ← MTP
+ VID_054C:PID_0C71  [USB 大容量存储设备]    ← 存储模式
```

---

## 回滚

| 目标 | 命令 |
|---|---|
| nvp | `python tools/restore_nvp.py <nvp_backup_*.bin>` |
| tee1/tee2 | `python tools/fix_tee.py`（内容已是出厂值，重复执行无副作用） |
| 其他分区 | `python tools/fix_parts.py --write`（默认 dry-run） |

---

## 踩过的坑（完整清单）

1. 按键只按两个 → 设备掉进更新模式。**要三个键（音量− + 播放 + 电源）**。
2. 一有反应就松手 → 设备继续走正常启动，窗口没了。**要一直按住别松**。
3. `-P` 不是"跳过同步"，它是 `DEVICE_STATE_PRELOADER`；`-2` 才是 `DEVICE_STATE_DA_STAGE2`（持久通道）。
4. 参数顺序：`-a` / `-l` 必须在 `-F` / `-D` 之前，否则报 `Cannot perform zero-length operation`。
5. 判断分区是否被清零，**要读全量算 MD5**，不能只看头部 4KB（`ANDROID!` 头可能还在而正文已被清）。
6. 官方 updater 的 exe **不含** UPG 本体，包是安装时单独下载的，删了无法从 exe 恢复。
7. **不要在没有整块备份的前提下写 nvp**——里面是序列号、RF 校准、蓝牙配对。

---

## 我搞错的两步（留作反面教材）

1. **没备份就清零了 `/cache` 和 `/data`**。`/data` 里的设置、播放列表、媒体库索引**永久丢失**（音乐在独立 FAT32 分区，未受影响）。设备后来自己重建了空库。
2. **早期报告"bootimg MD5 与出厂一致"时，没说清这个结论的时效性**——那次验证发生在"下一次开机可能把它清零"之前。结论对，但表述不严谨。

---

## 免责声明

- 仅供个人设备维修参考。**刷机有风险，所有写入操作请先整块备份。**
- 仓库内**不包含**任何官方固件、DA 二进制、设备专属数据（序列号 / 校准 / 配对列表）。
- 自行取得 DA 与固件请注意版权与当地法律。

## License

MIT（仅适用于本仓库的脚本与文档）

---

## 联系

- 邮箱：`vkfy4t66tj@privaterelay.appleid.com`
- Issue：https://github.com/moonlitkang/nw-a45-unbrick/issues/new

有问题、建议或想交流，发邮件或提 Issue 都行。
