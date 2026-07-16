# Flash Master (PM32F407) recipe

> 從零到把任意 `.bin` 燒進 PM32F407 EVB。
>
> 這份記錄**三條路徑**：
>
> 0. **J-Link SWD**（**預設，2026-05-09 實測通過**）— Segger JLink.exe 走 SWD，不經 USART1，跳過所有 CH340 + BOOT0 那組麻煩。
> 1. **UART auto-ISP**（per `third_party/pm_flasher/README.md`）— `stm32flash` 自動 auto-ISP，**理論上**靠 CH340 DTR/RTS 自己處理 BOOT0 進入 BootROM。在這塊 EVB 上實測 timeout。
> 2. **UART 手動 BOOT0 + 9600 baud**（per 隊伍 `GEMINI.md`）— `stm32flash -b 9600` + 物理按 BOOT0 鍵 + SW2 reset，繞過 auto-ISP 的不穩定。
>
> **有 J-Link 直接走 Path 0**（最快、不用裝 J80/J81、不用 BOOT0 dance）。沒 J-Link 才走 Path 2，**Path 1 此板實測不通，知道為什麼即可**。

---

## Path 0 — J-Link SWD（預設）

### 0.0 接線

J-Link 排線接 PM32F407 EVB 的 **J2 SIP**（4-pin SWD header）：

| J-Link pin | EVB J2 pin | MCU 腳 |
|---|---|---|
| SWDIO | (見 silk) | PA13 |
| SWCLK | (見 silk) | PA14 |
| GND | GND | GND |
| VTref | 3V3 | 3V3（讓 J-Link 偵測 target 電壓）|

EVB 由 USB Type-C 自己供電，**J-Link 那條 5V 不要接**（VTref 接 3V3 即可，Ultra V7 / EDU Mini V2 都是這樣）。

### 0.1 燒錄

```bash
cd src/controller/kws_demo
make flash-jlink JLINK_EXE='/c/Program Files/SEGGER/JLink_V942/JLink.exe'
```

`JLINK_EXE` 預設找 `/c/Program Files/SEGGER/JLink/JLink.exe`，安裝路徑不同的話手動指定。Makefile 自動產生 `flash.jlink`：

```
h
loadbin kws_demo.bin, 0x08000000
r
g
q
```

依序：halt → 寫 flash @ 0x08000000 → reset → go → quit。**全自動 batch，不用人手介入**。

### 0.2 燒錄成功 looks like

```
Connecting to target via SWD
DAP initialized successfully.
Found SW-DP with ID 0x2BA01477
CPUID register: 0x410FC241. Implementer code: 0x41 (ARM)
Found Cortex-M4 r0p1, Little endian.
...
J-Link: Flash download: Bank 0 @ 0x08000000: 3 ranges affected (262144 bytes)
J-Link: Flash download: Total: 5.722s (... Verify: 0.138s ...)
J-Link: Flash download: Program & Verify speed: 64 KB/s
O.K.
```

關鍵看兩件事：
1. `CPUID register: 0x410FC241` + `Found Cortex-M4 r0p1` — 真的 SWD 上線、認得 chip
2. `Flash download: ... Verify: 0.xxxs` 後跟著 `O.K.` — Verify 過 = binary 真的進去了

### 0.3 已知良性 warning

```
WARNING: CPU did not halt after bootloader.
```

J-Link 用 `DEMCR.VC_CORERESET` + `AIRCR.SYSRESETREQ` 走 NORMAL reset；STM32F4 family 在 reset 後跑一小段 system bootloader 才跳到使用者 vector，J-Link 在那段空窗 poll halt 狀態時 CPU 還沒停 → 印 warning，後續會繼續重試直到 halt 成功。**Verify 已經過就代表寫入動作完成**。詳見 SEGGER KB「J-Link Reset Strategies」。

### 0.4 EDU Mini V2 注意事項

- USB Full-Speed only（12 MBit/s），燒錄速度約 64 KB/s,256 KB binary 約 5–6 秒
- 第一次插上去 J-Link Commander 可能會 auto-update probe firmware（等 ~5 秒、新版 boot 起來即可，無害）
- VTref 量到 3.3V 才算正常;若量到 5.1V 表示接到 EVB 的 5V 軌而不是 3V3,SWD 不會通

---

## 0. 硬體前置（**只 Path 1 / Path 2 需要**;Path 0 J-Link 走 SWD 不經 USART1，本節整段可跳過）

開始前確認三件事：

### 0.1 J80 + J81 跳線都裝了

`J80` 和 `J81` 是 1×2 排針（位置在 USB Type-C 旁邊的 UART 接頭區，Sheet 7）。**沒套跳帽 = CH340 跟 USART1 完全斷開**，stm32flash 怎麼跑都 timeout。

| 跳線 | 功能 |
|---|---|
| `J80` | CH340 RXD ↔ PA9（USART1_TX） |
| `J81` | CH340 TXD ↔ PA10（USART1_RX） |

裝法：兩根 pin 都用跳帽**直立**短接。Sheet 7 line 36 寫得很清楚：「J80/J81 是 1×2 排針，**有跳線帽才會把 USB 串列接到 USART1**」。

### 0.2 BOOT0 有方法可以拉高

兩種方法都行，路徑 1 / 路徑 2 各自需要不同的：

- **路徑 1**（auto-ISP）：靠 CH340 DTR 拉高 BOOT0（Q3 NPN 電路），不用人手介入。電路圖 sheet 12 §3.1。
- **路徑 2**（手動）：物理短路 J63 的「BOOT0 ↔ 3V3」端，**或**按板上的 BOOT0 控制按鍵（隊伍俗稱 **"U1"**，物理位置以實機為準 — 文件電路圖標的 `U1` 是 5V power-switch IC，**跟隊伍口語的 "U1 = BOOT0 鍵" 不同層級**，是 silk 跟 schematic 的命名落差）。

### 0.3 Windows + WSL 共用 CH340 — usbipd 必須 unattach

如果你之前把 CH340 透過 `usbipd` attach 到 WSL（為了 WSL 內 build），**燒錄前必須 unattach**：

```powershell
usbipd list                      # 看 CH340 的 BUSID
usbipd detach --busid <BUSID>    # 拔下來給 Windows 用
```

Windows 端 stm32flash 沒辦法跟 WSL 同時開同一個 COM port。

---

## Path 1 — `stm32flash` auto-ISP（**實測在這板 timeout，知道為什麼即可**）

`third_party/pm_flasher/README.md` 給的 recipe：

```bash
stm32flash -P COM3 -w firmware/build/fw.bin -v -g 0x0
```

`stm32flash` 預設會用 DTR/RTS 自動 toggle BOOT0 + RESET，理論上不用人手介入。

### 為什麼這板會 timeout

PM32F407 EVB 的 CH340 + 74HC1G66 自動 ISP 電路（sheet 12 §3.1）走的是 **ESP-style Sequence C** 的 DTR/RTS 極性：

```
step 1: DTR=False, RTS=True   (init)
step 2: DTR=True,  RTS=False  (NRST edge — BOOT0 latched high)
step 3: DTR=True,  RTS=True   (release NRST, BOOT0 stays high)
```

但 `stm32flash` 預設用的是 **classic stm32duino 極性**（DTR=BOOT0 直送、RTS=NRST 直送，不繞 NPN 反向），跟這板的 Q3/Q5 sequence 對不上。**兩個序列不相容**，stm32flash 開 COM port 後送出的 reset/boot 訊號被 EVB 上的 74HC1G66 + Q3/Q5 解讀成「不要進 BootROM」，BootROM 從不啟動，sync byte 永遠等不到 ACK。

`docs/03_pm32f407/m4_evb_sheet12_sram_usb_jtag.md:149` 對這件事的原文：

> ⚠ **不要** 用 `stm32flash -R` 預設的「DTR assert / RTS pulse」序列（對應 classic stm32duino 極性）—— 此板不響應。

### 如果你還是想試路徑 1

可以 — 大概有 1% 機率某些 stm32flash 版本（Linux 上的 0.7+ 部分 patch 過）跟這板序列剛好對上。**5 秒內出結果就走，timeout 立刻切路徑 2**，不要在路徑 1 鑽超過 1 分鐘。

---

## Path 2 — 手動 BOOT0 + 9600 baud（**沒 J-Link 才走這個;UART 路徑唯一可用版本**）

整套流程：

### 2.1 進入 BootROM

1. **EVB 通電**（USB Type-C 接 PC，板子應該有電源 LED）
2. 在板子物理上按住 **BOOT0 控制鍵**（隊伍俗稱 "U1"，**確認你按的位置**）
   - **或** 把 J63 跳帽改套到「BOOT0 ↔ 3V3」端
3. 維持 BOOT0 高的同時，按一下 **SW2 (RESET)**
4. **先放開 SW2**，BOOT0 還按住
5. 等 ~0.5 秒，**才放開 BOOT0**

完成後 chip 跑在 BootROM，listening 在 USART1 (PA9 TX / PA10 RX) 等 sync byte。

### 2.2 跑 stm32flash

```powershell
stm32flash.exe -b 9600 -w master.bin -v -g 0x0 COM5
```

**為什麼是 9600 而不是 115200？**

實測經驗法則 — 隊伍踩坑後發現：

- 115200 baud 在這塊 Windows + CH340 組合會偶發 timeout（CH340 driver 緩衝區 / Win32 SerialPort timing 問題之一）
- 嘗試降到 57600、38400、19200，都比 115200 穩，但偶爾還是會 timeout
- **9600 100% 穩**，是隊伍實測能跑通的 baseline

PM32F407 BootROM 自動偵測 baud rate，9600 是它支援的最低速率，最寬的時序容錯區間。**不是 chip 限制，是 PC 端 serial 路徑限制**。代價是 11 KB 的 master.bin 燒錄時間從 ~1 秒變成 ~12 秒，可接受。

### 2.3 燒錄成功 looks like

```
stm32flash 0.7
http://stm32flash.sourceforge.net/

Using Parser : Raw BINARY
Size         : 11092
Interface serial_w32: 9600 8E1
Version      : 0x31
Option 1     : 0x00
Option 2     : 0x00
Device ID    : 0x0413 (STM32F40xxx/F41xxx)
- RAM        : Up to 192KiB  (4096b reserved by bootloader)
- Flash      : Up to 1024KiB (size first sector: 1x16384)
- Option RAM : 16b
- System RAM : 30KiB

Write to memory
Erasing memory
Wrote and verified address 0x08002b54 (100.00%) Done.
Starting execution at address 0x08000000... done.
```

如果你看不到 `Device ID : 0x0413`，flash 沒進去，回到 §2.1 重新進 BootROM。

### 2.4 燒完讓 chip 跑 user code

stm32flash 帶 `-g 0x0` 自動跳到 reset vector，**user firmware 立刻開跑**。如果沒 `-g`，user firmware 不會自動執行，要手動：

- 把 J63 跳帽**移回原位**（BOOT0 接 GND），或鬆開 BOOT0 鍵
- 按一次 SW2 (RESET)
- 這次 chip 從 user flash 啟動

---

## 隊伍「dual-role Master」工作流（per `GEMINI.md`）

VoiceMotion Master 同個 PM32F407 兩個角色：

### Role A — Programmer（用 `fw.bin`）

從 `third_party/pm_flasher/` 編出 `firmware/build/fw.bin`：

```bash
# Inside WSL, after vendor toolchain unzipped per pm_flasher README:
cd third_party/pm_flasher
bash tools/gen_target_blob.sh /path/to/slave.bin
python tools/build.py
# → firmware/build/fw.bin
```

把 fw.bin 燒進 Master（**有 J-Link 走 Path 0;沒 J-Link 走 Path 2**）。Master 重啟後跑 SWD bit-bang firmware：拉 PC0/PC2 (SWDIO/SWCLK) 到任一 Slave，按 Master 的 SW2，目標 Slave 就被燒。**5 顆 Slave 各按一次 SW2 燒一次**。

### Role B — Controller（用 `master.bin`）

5 顆 Slave 都燒完後，把 Master 改燒成真正的 KWS 控制 firmware：

```bash
# 預設:Path 0 J-Link
cd src/controller/kws_demo && make flash-jlink

# 備援:Path 2 UART 9600 baud + 手動 BOOT0
stm32flash.exe -b 9600 -w master.bin -v -g 0x0 COM5
```

之後 Master 跑的就是 `src/controller/` 下我們自己寫的 KWS pipeline + 5 路 PWM + 5 路 UART RX。

> ⚠ **Physical Isolation**：燒 Master 任何一個 firmware 前，**先把 PC0/PC2/PWM 那些連到 Slave 的線拔掉**。Path 2 走 USART1 BootROM 同步,Slave 端 SWD 線意外回灌訊號會打斷 sync;Path 0 走 J-Link 不經 USART1,但 Master 重置時 PC0/PC2 會被驅動成 bit-bang SWD master output,Slave 一連串重新進 target 也是干擾源。任一路徑都建議先拔。

---

## Troubleshooting checklist

### Path 0 J-Link 失敗排查

1. ❓ `Failed to initialize DAP` / `Cannot connect to CPU`
   - **VTref = 5.1V**:接到 EVB 的 5V 軌而不是 3V3,SWD 線沒接到正確的 J2 pin。改插 3V3。
   - **VTref = 0.000V**:target 沒上電。USB Type-C 確認接好,EVB 電源 LED 亮。
   - SWDIO/SWCLK 接反:對調看看
   - GND 沒接共地
2. ❓ `WARNING: CPU did not halt after bootloader`
   - 看 `Verify` 那行有沒有跟 `O.K.`。有 = cosmetic warning 可忽略,binary 已寫入。詳見 §0.3
3. ❓ EDU Mini V2 第一次接卡在 `Connecting to J-Link via USB`
   - 八成在 auto-update probe firmware,等 ~10 秒看會不會繼續走;不行就拔插 J-Link USB 重試

### Path 1 / Path 2 stm32flash 失敗排查

按這個順序排查：

1. ❓ `Failed to init device, timeout`
   - J80/J81 跳帽真的有套？拍照看一下
   - BOOT0 是不是真的拉高了？三用電表量 chip pin 138（BOOT0），應該 = 3.3 V
   - usbipd attach 到 WSL 沒？`usbipd list` 看
   - baud 真的是 9600？stm32flash 命令裡有 `-b 9600`？
   - 換條 USB Type-C 線，原本那條可能 D+/D- 接觸不良

2. ❓ `Device ID : 0x0000` 或讀到奇怪的 ID
   - chip 處於半 BootROM 狀態。重新進 BootROM (§2.1) 從頭來
   - 之前燒進去的 firmware 可能踩 NRST，rs reset chain 沒復原。等 30 秒再試

3. ❓ 燒到一半 `Verify failed @ address`
   - 這通常是電源不穩（USB 供電不夠）。改用獨立 12V 電源 + USB 只當資料線
   - 或 baud 太快，從 9600 降到 4800

4. ❓ 燒完跑 user code 沒反應
   - BOOT0 沒回到 0，chip 重啟還在 BootROM。J63 跳帽復位、按 SW2

---

## 參考來源

- `third_party/pm_flasher/README.md` §"Flash PM32F407 (two paths)" — 路徑 1 原文，作者預期可行的方式
- 隊伍 `GEMINI.md` §2 Stage A/B — 路徑 2 經驗法則
- `docs/03_pm32f407/m4_evb_sheet07_serial.md` line 33-36 — J80/J81 跳線定義
- `docs/03_pm32f407/m4_evb_sheet12_sram_usb_jtag.md` §3 — CH340 auto-ISP 電路 + ESP Sequence C
- `docs/03_pm32f407/m4_evb_sheet05_io_boot.md` — J63 BOOT0 跳線
- `docs/03_pm32f407/m4_evb_sheet10_hmi.md` line 67-72 — SW1/SW2/SW3 按鈕定義（注意：SW1 = PA0/WKUP 是 GPIO 按鈕、不是 BOOT0；BOOT0 沒專屬按鈕，需經 J63 或 CH340 DTR）
