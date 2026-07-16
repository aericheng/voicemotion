# Keil MDK 5.37 命令列建構 + AC6 retarget 踩雷紀錄

> 2026-04-20 實機驗證。Vendor sample `USART_Printf` 走完：**DFP 安裝 → AC5→AC6 翻轉 → UV4 CLI build → stm32loader 燒錄 → 實機跑起來印字**。同時**發現並修掉** AC5→AC6 遷移的 `__io_putchar` vs `fputc` retarget 不相容 bug。

---

## 0. TL;DR — 從零到板子印字的 5 步

| 步驟 | 動作 | 產出 |
|---|---|---|
| 1 | 安裝 MDK 5.37 + 解壓 vendor pack | `C:\Keil_v5\` + `vendor/PM32F407_pack/` |
| 2 | 透過 `cpackget.exe` 裝 DFP | `C:\Keil_v5\ARM\PACK\Metawells\PM32F4xx_DFP\1.0.0\` |
| 3 | 翻 uvprojx 的 `<uAC6>0</uAC6>` → `1`（AC5→AC6）| project 改用 ARMCLANG 編 |
| 4 | **在任一 .c 加 AC6 `fputc` retarget**（見 §5）| printf 真的能輸出 |
| 5 | `UV4.exe -j0 -b project.uvprojx -o build.log` | `Objects/<name>.hex` 可燒 |

完整流程從乾淨環境做到板子印字大約 **10 分鐘**，不需要 J-Link。

---

## 1. 環境假設

- Windows + Keil MDK 5.37 安裝在 `C:\Keil_v5\`
- Vendor pack 已解壓在 `vendor/PM32F407_pack/`（266 MB，gitignored）
- `pip install stm32loader keystone-engine pyserial intelhex`（純 USB 燒錄流程，不需 J-Link）
- COM3 = PM32F407 M4 EVB 上的 CH340C，J80/J81 跳線帽已插（見 `docs/03_pm32f407/m4_evb_sheet07_serial.md`）

---

## 2. 安裝 DFP (Device Family Pack)

MDK 5.37 預設的 `C:\Keil_v5\ARM\PACK\` 是空的，必須先裝 Metawells 的 DFP 才能認到 `PM32F407ZGT7` 這個 Device。用 `cpackget.exe` CLI：

```bash
CPACKGET="/c/Keil_v5/ARM/ctools/bin/cpackget.exe"
PACK_ROOT='C:\Keil_v5\ARM\PACK'

# 初始化 pack root (只需第一次)
"$CPACKGET" init 'https://www.keil.com/pack/index.pidx' -R "$PACK_ROOT"

# Vendor pack 內的檔名是 Metawells.PM32F407_DFP.PACK，
# cpackget 需要 Vendor.Pack.x.y.z.pack 格式，所以先改名
cp "vendor/PM32F407_pack/Metawells.PM32F407_DFP.PACK" /tmp/Metawells.PM32F4xx_DFP.1.0.0.pack

"$CPACKGET" pack add -R "$PACK_ROOT" -a "$(cygpath -w /tmp/Metawells.PM32F4xx_DFP.1.0.0.pack)"
```

驗證：

```bash
find /c/Keil_v5/ARM/PACK/Metawells -maxdepth 3 -type d
# 應看到 /c/Keil_v5/ARM/PACK/Metawells/PM32F4xx_DFP/1.0.0/
```

**踩雷提醒**：
- Pack 檔名裡的 Vendor / PackName / Version 必須符合 pdsc 裡的宣告。vendor 給的 `.PACK` 檔名是 `PM32F407_DFP`（含 `407`），但 pdsc 裡的 pack name 是 `PM32F4xx_DFP`（含 `4xx`）。**以 pdsc 為準**。
- `-a` 代表同意 pack 內嵌的 license。
- 副檔名 `.PACK` 要改成小寫 `.pack`（cpackget case-sensitive）。

---

## 3. AC5 → AC6 遷移（翻 uvprojx 單一 flag）

Vendor 的 `.uvprojx` 預設 `<uAC6>0</uAC6>`（ARMCC v5 legacy）。**但 MDK 5.37 預設只裝 ARMCLANG v6**，不附 ARMCC v5（要另購 Legacy Support）。若不翻這個 flag，UV4 會拋：

```
*** Target 'PM32F4xx_Demo' uses ARM-Compiler 'Default Compiler Version 5' which is not available.
```

**解法（sed 一行搞定）**：

```bash
PROJ="vendor/PM32F407_pack/Projects/.../MDK-ARM/PM32F4xx_Demo.uvprojx"
sed -i 's|<uAC6>0</uAC6>|<uAC6>1</uAC6>|g' "$PROJ"
```

翻完之後，AC6 會產生**大量 warning**（變數無 extern 宣告、`__weak` 的 function 應該 `static` 等），但 **0 errors**，產物 `.axf` + `.hex` 正常產生。281 warnings 全部無害。

---

## 4. 命令列 Build (`UV4.exe -b`)

```bash
PROJ_WIN='C:\Users\...\PM32F4xx_Demo.uvprojx'
/c/Keil_v5/UV4/UV4.exe -j0 -b "$PROJ_WIN" -o "C:\Users\...\build.log"
echo "UV4 exit code: $?"
```

| exit code | 意義 |
|---|---|
| 0 | success |
| 1 | warnings only |
| 2 | errors |
| 3 | build abort |

輸出產物：

```
Objects/
  ├── PM32F4xx_Demo.axf          ← ELF
  ├── PM32F4xx_Demo.hex          ← 可燒進 flash
  ├── PM32F4xx_Demo.build_log.htm
  └── ...
```

---

## 5. ⚠ 關鍵踩雷：AC6 printf 沒輸出 — **vendor header conditional 的古老 bug**

**症狀**：Build 通、flash 通、verify 100% match，reset 後 UART 完全靜音。

**真正的 root cause**（2026-04-20 實機 step-by-step 驗證）：

Vendor 在 `Libraries/CMSIS/PM32F4xx/Include/pm32f4xx_def.h` 第 56–64 行定義 `PUTCHAR_PROTOTYPE` macro，用來讓 `Boards/Board_PM32F407ZGT6_EVAL/pm32f4xx_eval.c:697` 的 `__weak PUTCHAR_PROTOTYPE { ... USART_SendData ... }` 自動切換成對應編譯器期待的函式名。

原始 vendor 判斷：

```c
#if defined __GNUC__
  #define PUTCHAR_PROTOTYPE int __io_putchar(int ch)    /* for GCC/newlib */
#elif defined __ICCARM__
  #define PUTCHAR_PROTOTYPE int putchar(int ch)         /* for IAR */
#else
  #define PUTCHAR_PROTOTYPE int fputc(int ch, FILE *f)  /* for ARMCC */
#endif
```

這份判斷在 2010-ish 年的 ST StdPeriph 年代是正確的，但是 **ARMCLANG (AC6) 為了與 GCC 相容，也 `#define __GNUC__ 4`**。結果 AC6 之下：
1. `__GNUC__` 被定義 → `PUTCHAR_PROTOTYPE` 展開成 `int __io_putchar(int ch)`
2. `__weak PUTCHAR_PROTOTYPE` 變成 `__weak int __io_putchar(int ch)` — 但 AC6 的 Arm C library 內部 printf 呼叫的是 **`fputc`**，根本不會 call `__io_putchar`
3. 第一次 `printf` → stdlib 的 default `fputc` stub 發 `BKPT 0xAB`（semihosting）→ 無 debugger 附掛時觸發 HardFault → 預設 handler 進無窮迴圈

這是 **STM32 StdPeriph 2010 年代老 bug** — ST 自己 2015 年就在 HAL 裡修成 `#if defined(__GNUC__) && !defined(__ARMCC_VERSION)`。Panjit/Metawells 這份 pack v1.0.0 fork 時沒把 ST 的修正拿過來。

### 影響範圍不只 USART_Printf

```bash
$ grep -rl 'PUTCHAR_PROTOTYPE' vendor/PM32F407_pack/Projects/ | wc -l
19
```

19 個 vendor example projects 都受影響。只是其中大多數在 `main.c` 自己宣告 `PUTCHAR_PROTOTYPE { ... }` 做成 **strong symbol** 蓋掉 `__weak` 默認；USART_Printf 偏偏沒這樣做（它靠 `__weak` default），才最早撞到。

### 決定性診斷（實機驗過）

在 `USART_Config()` 之後、`printf` 之前塞 10 個 raw `USART_SendData('Z')`：

- 看到 `ZZZZZZZZZZ` → USART/clock/PLL/GPIO 全部正常
- 但後續的 printf 仍靜音 → 100% 是 retarget 的鍋
- 然後只改 `pm32f4xx_def.h` 一行條件 → 連 fputc 都不用補，printf 立即通

### 最終修正 — **vendor header 一行條件改**

```c
#if defined(__GNUC__) && !defined(__ARMCC_VERSION)
  /* Real GCC / RAISONANCE only */
  #define PUTCHAR_PROTOTYPE int __io_putchar(int ch)
#elif defined __ICCARM__
  #define PUTCHAR_PROTOTYPE int putchar(int ch)
#else
  /* ARMCC v5 and ARMCLANG v6 (AC5 / AC6) */
  #define PUTCHAR_PROTOTYPE int fputc(int ch, FILE *f)
#endif
```

本 repo 提供 **idempotent patch script**：

```bash
./patches/apply_vendor_patches.sh
# [OK] patched: vendor/PM32F407_pack/Libraries/CMSIS/PM32F4xx/Include/pm32f4xx_def.h
```

每次重新解壓 vendor pack 後跑一次即可；已 patch 的檔案會 skip。

### 為什麼 **不需要** 自己寫 fputc

Vendor 的 `__weak PUTCHAR_PROTOTYPE` 機制本身是對的 —— 只要 macro 正確展開成 `fputc`，`pm32f4xx_eval.c:697` 的 `__weak int fputc(int ch, FILE *f)` 就能自動被 stdlib 認出、成為 printf 的 output sink。User code 想 override 把 printf 改輸出到別地方（LCD、SD、USB CDC）時才需要在自己 module 定義 strong `fputc` 蓋掉 vendor 的 weak 版本。

### 上游修正狀態（2026-04-20 實機比對後結論）

- **Metawells PM32F4xx_DFP**：我們手上是 v1.0.0 (2026-03-03)。沒有公開 repo 或更新通道，**無法確認**有無新版修正，官方管道只有強茂技術窗口。
- **Geehy APM32F4xx_DFP v1.0.11**（Keil 官方 pack index 登記, vendor ID 68）：手動從 geehy.com 抓下來拆解比對。**Geehy 根本沒這個 bug**，因為他們完全不走 StdPeriph-era PUTCHAR_PROTOTYPE macro 這套 —— 整個 pack 沒有 `__io_putchar` 與 `PUTCHAR_PROTOTYPE`，CMSIS headers 一律用 `__ARMCC_VERSION` 判斷（現代 CMSIS 5 style）。Geehy Blinky 範例也沒用 printf。Geehy **是獨立 codebase，非 Metawells 上游**。兩家只是恰好都做 STM32F407 clone。
- **回報 Metawells 的建議論點**：現代 Arm 生態系（CMSIS 5、ST HAL 2015+、Geehy APM32F4xx_DFP 2025）都用 `#if defined(__GNUC__) && !defined(__ARMCC_VERSION)`。Metawells 的 pack 停留在 pre-Clang 2012-era ST StdPeriph 的條件，在 Clang 加入 `__GNUC__` 相容定義後就 broken。MDK 5.37 移除 AC5 後，任何用此 pack 的客戶都會撞到。修一行對齊 CMSIS 5 standard 就能讓所有 19 個 vendor examples 恢復。

---

## 6. 一鍵燒錄（Keil build 產物透過 stm32loader 走 USB）

注意 stm32loader CLI 預設 DTR/RTS 極性**跟 PM32F407 M4 EVB 不相容**（見 `docs/03_pm32f407/m4_evb_sheet12_sram_usb_jtag.md` §3.3）。用 `scripts/m0_hello.py` 的 bootloader client（ESP-style Sequence C）來燒：

```bash
# .hex → .bin
python -c "
from intelhex import IntelHex
ih = IntelHex('.../Objects/PM32F4xx_Demo.hex')
ih.tobinfile('/tmp/fw.bin', start=0x08000000)
"

# 用 m0_hello.py 裡的 flash 函式燒
python -c "
import sys, time; sys.path.insert(0, 'scripts')
import m0_hello as m; import serial
fw = open('/tmp/fw.bin', 'rb').read()
ser = serial.Serial('COM3', 115200, parity='E', bytesize=8, stopbits=1, timeout=2)
m.enter_bootloader(ser); m.handshake(ser)
m.extended_erase_all(ser)
pad = fw + b'\xff' * ((4 - len(fw) % 4) % 4)
for off in range(0, len(pad), 256):
    chunk = pad[off:off+256]
    while len(chunk) % 4: chunk += b'\xff'
    m.write_block(ser, 0x08000000+off, chunk)
m.release_to_flash(ser); ser.close(); time.sleep(0.4)
print(m.monitor('COM3', 8).decode('utf-8', errors='replace'))
"
```

實測時序（7 KB firmware）：
- Erase: ~10 ms（已清空時）
- Write: ~1.0 s
- Verify: ~0.9 s
- 從 reset 到印第一個字：**< 50 ms**（HSI/HSE 啟動時間內）

---

## 7. 綜合實測結果表（2026-04-20）

| 項目 | 值 |
|---|---|
| MDK 版本 | 5.37 (MDK537.EXE 安裝) |
| 編譯器 | ARMCLANG v6.x (AC6) |
| 專案 | `USART_Printf` (vendor Board_PM32F407ZGT6_EVAL_Examples) |
| DFP | `Metawells.PM32F4xx_DFP 1.0.0` |
| Device | `PM32F407ZGT7` (回報 PID `0x0413` = STM32F407 clone) |
| Build 時間 | ~4 s (初次 full rebuild) / ~1 s (incremental) |
| Code 大小 | 6192 B（原版）/ 6334 B（加 fputc + Z 診斷） |
| 燒錄路徑 | CH340 auto-ISP @ 115200 8E1，Sequence C 觸發 |
| 執行後 UART 輸出 | 170 bytes（10× 'Z' + 兩行 printf 正常） |

---

## 8. 下一步建議

1. **把 `fputc` retarget 抽成 `src/common/retarget_uart1.c`** — 跨專案共用（M0 以上所有 firmware 需要）。
2. **檢視其他 vendor 範例**（TIM_PWMOutput、TIM_EncoderMode 等）— 同樣 AC5 假設，燒進去前可能都要補 `fputc`。
3. **考慮 GCC path**（arm-none-eabi-gcc + 手寫 Makefile，SDD §8 已有）— 若 TFLM + DS-CNN 超過 MDK-Lite 32 KB 上限時的備援。
4. **擋這個 retarget 再踩一次的 linter**：build log 如果有 `__io_putchar` 但無 `fputc`，CI 應警告。
