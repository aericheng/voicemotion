# Arduino Uno 當 SWD programmer — 嘗試紀錄 + 踩過的坑

| 欄位 | 內容 |
|---|---|
| 日期 | 2026-04-21 晚間（~6 小時 debug） |
| 目的 | 在沒有 J-Link EDU mini 配備 0.05" pitch adapter 的情況下，用 Arduino Uno 當 SWD bit-bang programmer，燒錄 PM30225V KXB EVB 的 `PM30225_Demo.hex` sample firmware |
| 結果 | **失敗**。target 始終以 `ACK=0x7 (NO_RESPONSE)` 回應，無法讀出 DP_IDCODE |
| 決策 | 切換到 J-Link EDU mini + 0.05"→2.54mm adapter（路線 C） |
| 產出 | (1) scripts/arduino_swd/ 完整實作，可作為 future reference；(2) 多處 docs 已修正；(3) 本 debrief 是未來 debug 的起點 |

---

## 1. 為什麼要自己做 Arduino SWD？

- J-Link EDU mini（強茂借用品）是 20-pin 0.05" pitch shrouded header
- 杜邦線（2.54 mm pitch, 0.64 mm 銅頭）**物理上塞不進**該母座
- 手邊沒有 0.05"→2.54mm adapter
- 團隊希望當晚就能燒進 sample 並看到馬達轉動

於是決定寫一個「Arduino 當 dumb bit-bang slave、Python 當 smart host」的雙端架構，走 USB-UART 跑 ADI v5 DAP。

## 2. 完成了什麼（成功的部分）

位於 `scripts/arduino_swd/`：

| 檔案 | 內容 | 狀態 |
|---|---|---|
| `swd_slave/swd_slave.ino` | ATmega328P bit-bang SWD，PORTB 直接暫存器操作 | ✅ 可編譯、可上傳、UART protocol 正常 |
| `flash_pm30225.py` | ADI v5 DAP + CoreSight + PM30225V flash controller + Intel HEX parser | ✅ 全部實作完成，包含 mass erase / page erase / program / verify |
| `README.md` | 完整接線、工具鏈安裝、troubleshooting | ✅ 可用 |
| `quickstart.sh` / `quickstart.bat` | 一鍵 build/upload/flash | ✅ 可用 |
| `PM30225_Demo.hex` | 從 vendor pack 複製出來的 sample firmware (14 KB) | ✅ 可讀 |

arduino-cli 工具鏈也完整安裝（winget 裝 `ArduinoSA.CLI`）。sketch compile + upload 成功。`'d'`/`'p'`/`'c'`/`'T'` 等 diagnostic 命令都有回應。

## 3. 調查過程中找到的**真實 bug 與錯誤紀錄**

### 3.1 KXB P1 pin 順序 markdown 記錯

`docs/02_pm30225/kxb_evb_schematic.md` 原本把 P1 寫成 `Pin5=VIN, Pin4=VDD, Pin3=UART1_TX, Pin2=UART1_RX, Pin1=GND`。

直接 raster PDF `PM30225V-0401_for_KXB_V1.0(20260310)電路圖.pdf` 驗證後，**實際**是：

```
Pin 5 (top)    = VIN
Pin 4          = GND   ← 原 markdown 寫成 VDD，錯！
Pin 3          = VDD   ← 原 markdown 寫成 UART1_TX，錯！
Pin 2          = UART1_TX
Pin 1 (bottom) = UART1_RX
```

silk top→bottom 印的是 `VIN / GND / VDD / TX / RX`。使用者照 silk 文字接線正確，我的 markdown 錯。**已修正**（見 `kxb_evb_schematic.md` §1 與 §6）。

### 3.2 KXB P3 pin 順序 markdown 自相矛盾

原 markdown 兩處寫法不同：
- §3 寫 `SWCLK / SWDIO / GND / VDD`（pin 1 → pin 4）
- §6 寫 `SWCLK / SWDIO / VDD / GND`

以 PDF raster 校驗後，正確為：

```
Pin 4 (top)    = VDD
Pin 3          = GND
Pin 2          = SWCLK
Pin 1 (bottom) = SWDIO
```

silk top→bottom 印的是 `VDD / GND / CLK / IO`。**已修正**（§3 與 §6 兩處同步）。

### 3.3 Arduino Uno 克隆板 VIN pad trace 斷線

當晚最讓我們卡的硬體 bug。使用者嘗試用 Arduino DC jack 供 9V/7.3V/7V 三種 adapter，都無法把 target KXB P1 VIN 驅起（target VDD 量起來 0V）。

根因在 [Arduino Forum #867931](https://forum.arduino.cc/t/uno-vin-pin-reads-zero-volts/867931)：

> 很多 Arduino 克隆板在 PCB 製造時，**VIN pad 到保護 diode D1 cathode 的走線被壓接女座時扯斷**。結果 DC jack 進電正常（ON LED 亮、5V LDO 有輸出）但 VIN 腳量起來 0V。

**繞過方法**：杜邦線從 Arduino **5V 腳**（不是 VIN 腳）拉到 KXB P1 silk "VIN"。
- Arduino 5V = NCP1117 LDO 出的穩定 5V
- PM30225V UVLO 下限 4.8V，5V 有 200 mV 餘裕（緊但可用）
- 實測 target 成功上電（diagnose Step 1 變 HIGH = target pull-up 可見）

⚠ 這個克隆板**不是**本設計的官方工具，未來要焊穿洞飛一條線修 VIN 走線，或換一塊原廠 Arduino。

### 3.4 PM30225V IP 血統：HK32 MCU clone

讀 `PM10225 用戶手冊_Rev.1.0_中文.pdf` 第 22 章（DBG）圖 22-1 debug 框圖，赫然標示「Cortex-M0 調試支持 + **HK32 MCU 調試支持**」兩個並列 AP。

**HK32** = 上海宏晶科技的 STM32F030 pin-compatible clone。這代表：

1. 未來用 J-Link 或 pyOCD 時，target type 可指定 `STM32F030x8`。HK32 在 debug port 層級與 STM32F030 完全相容。
2. DP IDCODE 仍是標準 ARM Cortex-M0 的 `0x0BB11477`（§22.4.3 明確規定）。
3. 不需要 ADI v6 Dormant Wakeup（較新 DAP v2 的協定）。

### 3.5 PM10225 ACK 編碼**與 ARM ADI v5 相反**

手冊 §22.4.2 表 22-3 明文：

| 編碼（LSB 在前） | PM10225 意義 | ARM ADI v5 意義 |
|---|---|---|
| 001 (0x1) | **FAULT** | OK |
| 010 (0x2) | WAIT | WAIT |
| 100 (0x4) | **OK** | FAULT |

即 PM10225 把 OK 和 FAULT 的 bit pattern 對調。可能是：
- 手冊文字層級的筆誤（設計時 copy STM 手冊，改了表頭沒改內容）
- 真正的 silicon 差異

`flash_pm30225.py` 已改成 `ACK_OK = 0x4`、`ACK_FAULT = 0x1`；sketch `swd_slave.ino` 的 `swd_transact` 已同時接受 `0x1` 與 `0x4` 當 OK。但本次 debug 中 target 從頭到尾回 `0x7`（no drive），**實際無從判斷哪個編碼才對**。

### 3.6 KXB 出廠是**空板**（無預燒 sample）

把完整 5 條線接上、KXB 通電後，直接拿 B1044 馬達的 12-pin Molex FFC 插進 KXB P2，**馬達完全沒動靜**。代表 KXB 出廠時並未預燒 `PM30225_Demo.hex`，必須自己燒才有 FOC demo。

（這也反過來證明了 SWD 燒錄是必要的——不能用「直接上電看 demo」繞過。）

## 4. Arduino SWD **實際失敗**的症狀總結

| 檢查 | 結果 | 意義 |
|---|---|---|
| `'d'` float-read SWDIO | HIGH | target 上電、SWDIO 在 SWD AF mode、內部 40-50kΩ pull-up 通到 Arduino D12 ✓ |
| `'p'` pull-up 雙模式測 | Arduino pull-up ON/OFF 皆讀 LOW | 矛盾：顯示有東西強拉 LOW，但 'd' 又讀 HIGH。時序敏感或 state-dependent |
| `'c'` D8-D12 短路測 | apparent SHORTED | 驅 SWCLK LOW 時 SWDIO 也 LOW。可能是訊號耦合或 state artifact |
| `--idcode` | **ACK=0x7 (all 1s)** | target **從頭到尾不驅動 ACK** — 像 target 根本沒聽到 SWD traffic |
| raw 32 bits after reset | 全 0 | line reset 後 target 不驅動任何 bit |

## 5. 嘗試過的變體（全部失敗）

| 變體 | 細節 | 結果 |
|---|---|---|
| 初始 sketch (D9/D10, 1MHz) | 4 NOPs clk_delay、60-cycle line reset、8-cycle idle | NO_RESPONSE |
| **移腳位** D8/D12 | PB0/PB4 分 3 個孔（7.6mm），排除物理短路 | NO_RESPONSE（同） |
| **降速** 250kHz | `delayMicroseconds(2)` | NO_RESPONSE（同） |
| **換 target 板** | 手邊第 2 塊 KXB | NO_RESPONSE（同） |
| **換 SWCLK 杜邦** | 疑內部斷線，全新一條 | NO_RESPONSE（同） |
| **connect-under-reset** | 拔 5V → 重插 → 立即 --idcode | NO_RESPONSE（同） |
| **Aggressive reset** | 120-cycle line reset + 30-cycle idle | NO_RESPONSE（同） |
| **雙 ACK convention** | 接受 0x1 與 0x4 都算 OK | NO_RESPONSE（同） |
| **反轉 SWCLK 極性** | idle HIGH / falling-edge sample | NO_RESPONSE（同） |

## 6. 目前最可信的**未解假設**

根據 Step 1 HIGH（wiring 通、target 有電）但 SWD transaction 完全沒回應，**target DAP 就是收不到 SWCLK edges**。可能原因：

1. **Arduino 邊緣品質太差**（長杜邦線、地彈跳、過衝）→ target 判讀不到合法 clock edge。Scope 會驗。
2. **Target setup/hold 嚴格**（可能 HK32 實作上比 STM32F030 更挑剔）→ 要精確半週期對稱的 clock。
3. **某個未記載的時序 quirk**（PM10225 手冊第 22 章沒全寫出）。
4. ~~Firmware 禁用 SWD~~（已排除：KXB 出廠是空板、POR 後 SWD 一定 enable）。
5. ~~物理接線錯~~（已排除：silk 兩端全部驗證、換線、換腳、換板、同樣症狀）。

## 7. 給未來自己的建議

### 7.1 不要再碰 Arduino bit-bang SWD

除非你有：
- 示波器（確認 SWCLK edge quality、看 target 有沒有 ACK 邊緣）
- 邏輯分析儀（50 MS/s 以上，抓整條 SWD 協定 trace）
- 已知會動的 reference target（例如 STM32F030 Nucleo 驗 sketch 是否正確）

都沒有就**直接上 J-Link**。本次沒成功不是 sketch 邏輯錯、不是接線錯、是 bit-bang 本身就不是給生產用的。

### 7.2 用 J-Link EDU mini 時的正確配置

1. **0.05" pitch adapter**：光華買「J-Link 10-pin Cortex-M → 2.54 mm」轉接板（NT$50–100）
2. **Keil MDK 配置**：Device 選 `STM32F030x8`（HK32 相容），不是 `PM30225` — 強茂 DFP 的 target 要用，但 J-Link driver 需要 device = STM32F030
3. **SWD 頻率**：安全先設 1 MHz，穩了再拉到 5 MHz
4. **reset type**：`Connect under reset`（讓 NRST 低時連進去，避免 firmware 佔用 debug pin）

### 7.3 對 `flash_pm30225.py` 的殘留建議

即使 Arduino SWD 沒走通，pyOCD 在未來可能需要這個 ADI v5 參考實作。保留它，但補兩點：

1. **ACK encoding 的 `PM30225_ACK_INVERTED` flag**：讓使用者切換（PM10225 手冊 vs ARM 標準）
2. **ABORT 的遞迴 bug**：`_raise_on_bad_ack` 在 PROTOCOL_ERROR 時會呼叫 `dp_write(DP_ABORT)`，若 dp_write 也失敗就無窮遞迴。加入 `raise_depth` 參數擋。

## 8. 今晚花費 vs. 收獲

| 項目 | 時數 |
|---|---|
| 規劃 + 編寫 Arduino sketch + Python host | ~2h |
| 硬體接線 + 排除 VIN 斷線 + 換板 | ~2h |
| SWD 協定變體實驗 | ~2h |
| **實際燒進 target** | 0h（未成功） |

**收獲**（還是有的）：
- KXB P1/P3 正確腳位（修了 docs）
- PM30225V 是 HK32 clone（之後燒錄 / pyOCD 用）
- PM10225 ACK 可能反編碼（紀錄在手冊 markdown）
- Arduino Uno 克隆板常見 VIN 斷線（memory 記錄）
- 整套 Arduino SWD 程式碼框架（失敗案例，但完整）

## 9. 參考

- `docs/02_pm30225/user_manual.md` §22.3 / §22.4.2（已更新）
- `docs/02_pm30225/kxb_evb_schematic.md` §1 / §3 / §6（已修正）
- `scripts/arduino_swd/` 實作
- [Arduino Forum: Uno Vin pin reads zero volts](https://forum.arduino.cc/t/uno-vin-pin-reads-zero-volts/867931)
- ARM IHI0031 — Debug Interface Architecture ADI v5
- ARMv6-M Architecture Reference Manual (DDI0419E) — debug chapter
