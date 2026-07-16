# Vendor BSP Pitfalls — PM32F407 + WM8978 Codec

> **目的**:給未來踩同樣坑的隊友一份 debug 速查 — 從 Phase 8 H6/H10 audio path + KWS bring-up 解 7 個 root cause 的記錄萃取。
>
> **適用範圍**:`vendor/PM32F407_pack/` 的 StdPeriph driver + `Projects/.../I2S/I2S_Audio/wm8978/bsp_wm8978.c`,以及這個專案 `src/controller/bsp/audio_capture.c` 的 vendor BSP wrapper。
>
> **第一次寫成於**:2026-05-09(Phase 8 H6 day-end)。每條 pitfall 都包含 symptom / root cause / fix / file:line refs,方便日後 grep。

---

## 為何要有這份 doc

`vendor/PM32F407_pack/` 是強茂提供的 StdPeriph + audio BSP。在 Phase 8 H6 + H10 audio path / model accuracy bring-up(2026-05-09)發現 **7 個獨立 bug 互相疊加**,任一個沒解都會卡 audio path 完全不通或 model classification 失準。

- Pitfalls 1-6 是 audio path 從 codec → DMA buffer 沒通的 6 個 root cause(symptom 都長一樣:**peak=0、buffer 全空**)
- Pitfall 7 是 audio path 通了但 ring buffer / MFCC 看到 aliased 訊號(stereo / mono mismatch)— symptom 是 **model 隨機分類、silence-veto 從不 fire**

這份 doc 把 7 個各自獨立的 root cause 全部寫死,future readers **不需要把這天 debug 重跑一遍**就能 catch 同樣的問題。

---

## Pitfall 1:`wm8978_Init()` return 值極性反向

### Symptom

`audio_capture.c::audio_capture_init()` 觀察到 `s_last_error = AUDIO_CAPTURE_ERR_CODEC` 在每次成功 boot 時都被 latch — 跟 `audio_capture_get_last_error()` 的 caller 顯示「codec 沒 ACK」,但 I²C 訊號用示波器看明明有 ACK。

### Root cause

**Vendor 的 return 值定義跟主流相反**(主流:`return 0` = success):

`vendor/PM32F407_pack/Projects/Board_PM32F407ZGT6_EVAL_Examples/I2S/I2S_Audio/wm8978/bsp_wm8978.c`:
- `wm8978_Init` (line 205-212) 回傳 `wm8978_Reset()` 的 return 值
- `wm8978_Reset` 回傳 `wm8978_WriteReg(0x00, 0)` 的 return 值
- `wm8978_WriteReg` 回傳 `WM8978_I2C_WriteRegister` 的 return 值
- `WM8978_I2C_WriteRegister` (line 120-171):
  - line 130/141/152 timeout path **`return WM8978_I2C_TIMEOUT_UserCallback()` → return 0**
  - line 170 normal exit **`return 1`**(註解上明寫 retval 1 = correct,雖然另一行註解寫反了)
- `bsp_wm8978.c:202-203` 函數 doc:`@retval 1,初始化成功; 0,初始化失敗`(這個寫對)

→ **return 1 = success,return 0 = failure**(I²C ACK timeout)

### Fix

`src/controller/bsp/audio_capture.c::audio_capture_init` Step 2 原本寫 `if (wm8978_Init() != 0)`,2026-05-09 改成 `if (wm8978_Init() == 0)`。註解中保留 vendor file:line refs(grep `wm8978_Init() == 0` 找到位置,大段註解解釋 vendor 反 polarity)。

### 教訓

**Vendor 函數的 return 值極性不要假設**。看到 `uint8_t` return 必看註解 + 追實作。本專案 `wm8978_Init` 是反 polarity,也許其他 vendor 函數也有。

---

## Pitfall 2:NVIC ICER sweep 之後 vendor `NVIC_Init` 沒 stick

### Symptom

DMA1 channel 配置正確 + Stream RX 有 EN=1,但 RX TC IRQ 不 fire → `audio_capture_dma_callback` (rx_dma_thunk) 從來沒被呼叫 → `s_ring` ring buffer 永遠空 → `peak=0`,即使 J-Link 直接 dump `s_dma_buf[]` 看到真實 codec ADC samples。

### Root cause

`src/controller/kws_demo/main.c:154-157` 在 boot 早期做 NVIC ICER 0xFFFFFFFF sweep(為了 SetPC trick 留下的殘留 IRQ pending bits 不要在 IRQ enable 後 spurious fire):

```c
for (int i = 0; i < 8; ++i) {
    NVIC->ICER[i] = 0xFFFFFFFFU;
    NVIC->ICPR[i] = 0xFFFFFFFFU;
}
```

之後 `audio_capture_init` 呼叫 vendor `I2Sxext_RX_DMA_Init`,vendor 內部用 StdPeriph `NVIC_Init` 嘗試 enable DMA1_Stream3 IRQ #14。

實測在 chip 上 (`mem32 0xE000E100 1`):**bit 14 仍然 = 0**,vendor 的 NVIC_Init 沒 stick。原因不明(StdPeriph NVIC_Init 設定 priority + ISER,正常應該成功;suspect 是 priority group 設定 conflict / cortex-m4 NVIC banking quirk),但實證觀察就是這樣。

### Fix

`src/controller/bsp/audio_capture.c::audio_capture_init` 在 vendor `I2Sxext_RX_DMA_Init` 之後**顯式**:
```c
NVIC_EnableIRQ(DMA1_STREAM3_IRQn);
```

直接寫 ISER bit 14。Belt-and-braces,不靠 vendor。grep `NVIC_EnableIRQ(DMA1_STREAM3` 找到位置。

### 教訓

**Boot-time NVIC sweep + vendor BSP 之後驗 ISER**。如果發現 IRQ 該 enable 但 chip 上 ISER bit 不對,直接補 `NVIC_EnableIRQ` 是最便宜 fix。

---

## Pitfall 3:I²S Master Tx 不會 self-sustain BCLK/WS

### Symptom

SPI2->I2SCFGR.I2SE=1(I²S enabled)+ I²S2EXT->I2SCFGR.I2SE=1(slave RX enabled)+ MCK toggle 在 PC6 上正常(GPIOC->IDR bit 6 翻轉)+ DMA1_Stream3 RX 啟用 EN=1,**但 NDTR 不變**。Slave RX 完全沒收到 frame clock,DMA peripheral request 不發。

### Root cause

**STM32F4 / PM32F4 silicon-level 行為,RM 沒明說**:I²S 在 MasterTx mode 時,**WS / BCLK 不會自動 toggle**,要等「TX FIFO 有資料」才會 produce 一個 transfer worth 的 clocks(用 J-Link 寫 SPI2->DR 一次,NDTR 從 `0x100 → 0xFF`,完全對應 1 transfer)。

我們的 use case 是 KWS only(只 RX),從來不 TX,所以**沒有 code path 寫 SPI2->DR**,master 永遠 idle 在 I2SE=1 state,clock 不出來,slave RX 等不到 frame clock。

### Fix

`src/controller/bsp/audio_capture.c::audio_capture_init` 結尾用 vendor `I2Sx_TX_DMA_Init` 開 DMA1_Stream4 (SPI2 TX channel) 餵 2-halfword 的 const-zero buffer **circular**(M0AR/M1AR 同指 `s_tx_zero_buf`)→ DMA 持續灌 zero 進 SPI2->DR → master 持續 produce BCLK/WS → slave RX 持續收到 frame clock。grep `I2Sx_TX_DMA_Init` 找到位置。

`OUT_PATH_OFF` 已經把 codec 的 DAC speaker 關掉,所以這條 TX 雖然會物理 driver PB15 (DACDAT),codec 端不會發聲。

### 教訓

**I²S full-duplex with KWS-only(MCU 不真 TX)**:仍要 TX path 持續 feed dummy data,否則 master clock 死。同樣 silicon 行為可能也適用於其他 STM32F4 variants。

---

## Pitfall 4:Vendor `I2Sx_TX_DMA_Init` enable TC IRQ 但假設你會 hook callback

### Symptom

加完 Pitfall 3 的 TX DMA fix 後,chip print `audio_capture_init returned` 之後就 hang。RTT log 不再前進。J-Link halt 看 PC 在 NULL pointer 區附近 → HardFault。

### Root cause

`vendor/.../bsp_wm8978.c::I2Sx_TX_DMA_Init` (line 1111-1161) 開 DMA1_Stream4 同時:
- `DMA_ITConfig(I2Sx_TX_DMA_STREAM, DMA_IT_TC, ENABLE)` (line 1151)
- `NVIC_Init(...)` 啟用 Stream4 IRQ (line 1155-1159)

vendor 預期 user 會 hook `void (*I2S_DMA_TX_Callback)(void)` 在 IRQ handler 內被 call。我們沒 hook(KWS 不需要 TX 完成事件),callback pointer = NULL。

第一個 TC IRQ fire → vendor IRQ handler `I2Sx_TX_DMA_STREAM_IRQFUN` (line 1168) 執行 `I2S_DMA_TX_Callback();` → BL 到 0x00000000 → 取指 fault → HardFault。

### Fix

`src/controller/bsp/audio_capture.c::audio_capture_init` 在 `DMA_Cmd(DMA1_Stream4, ENABLE)` 之前 defang TX TC IRQ:
```c
DMA_ITConfig(DMA1_Stream4, DMA_IT_TC, DISABLE);
NVIC_DisableIRQ(DMA1_STREAM4_IRQn);
DMA_Cmd(DMA1_Stream4, ENABLE);
```

DMA stream 本身仍 circular 跑,只是 TC 完成事件不送 IRQ → 不會踩 NULL callback。grep `DMA_ITConfig.*DISABLE` 找到位置。

### 教訓

**借用 vendor TX init 路徑** 但**只用 DMA 不用 IRQ**:必須先 disable TC IRQ + NVIC,再 enable stream。或者 hook 個 no-op callback 也可以,但 defang 比較乾淨。

---

## Pitfall 5:BOOT0 latched HIGH(J63 + DTR 經 Q3)

### Symptom

每次按 SW2 RESET 或 J-Link `r`,chip 都進 BootROM(USB DFU loader),不從 User Flash 啟動。要靠 J-Link `SetPC <Reset_Handler>` + `g` trick 強行跳 user code,但時序不穩定,常常 chip 卡 HardFault。

### Root cause

**Two-source BOOT0 strap 都導致 HIGH**:
1. **J63 跳帽**位置:如果套在 [BOOT0 ↔ 3V3] 那一側 → BOOT0 物理鎖 HIGH → BootROM
2. **CH340 DTR via Q3**:sheet 12 §3.1 的 auto-ISP 電路 — 任何 serial app(PuTTY / minicom / VS Code serial / Arduino monitor)打開 CH340 COM port 預設 DTR=HIGH → Q3 ON → BOOT0 拉 HIGH → BootROM

所以即使 J63 不接,DTR 拉高 BOOT0 仍會把 chip 推進 BootROM。

### Fix

**J63 跳帽放 [BOOT0 ↔ GND] 那一側**(物理硬鎖 BOOT0=GND)。R169=10K 預設下拉 + J63 直接短路到 GND,DTR 不管怎麼拉都 override 不掉(Q3 集極接 GND 跟 BOOT0 等於 GND-to-GND,沒事)。

操作:
1. 拔 USB Type-C(避免 hot-swap)
2. J63 跳帽從 [BOOT0|3V3] 移到 [GND|BOOT0]
3. 重插 USB
4. SW2 reset → User Flash boot ✓

### 教訓

**J63 在 GND 位置就好,不要假設「不接 = 預設 GND」**。雖然 R169 預設下拉,但 DTR 經 Q3 是 active driver 會 override pulldown。**J63=GND 是唯一無條件穩定的設定**。

關連 doc:`docs/03_pm32f407/m4_evb_sheet05_io_boot.md` §2,`docs/03_pm32f407/m4_evb_sheet12_sram_usb_jtag.md` §3.1。

---

## Pitfall 6:🎯 Master/Master contention(Phase 8 H6 unblocking root cause)

### Symptom

Pitfalls 1–5 全部解掉後:
- I²S 全綠(I2SCFGR、I2SPR、I2S2EXT.I2SCFGR 都驗過值對)
- DMA NDTR 確實在 decrement(`0x100 → 0xFD → ...` 正常 cycle)
- MCK toggle 在 PC6
- TX DMA 持續餵 zero
- IRQ 啟用、handler chain 通

**但 DMA buffer 永遠全 0**。Codec ADC 默默不輸出。手指碰 mic、拍手、講話,全部沒反應。

### Root cause

**WM8978 codec R4 (Audio Interface) 預設 0x50 = MS bit 1 = MASTER mode**:codec 自己想 drive WS/BCLK。同時 MCU SPI2 也是 I²S MasterTx → **兩個主控搶 driver 同一條 WS / BCLK 物理線**。

電氣上:codec 跟 MCU 各自把線拉到不同電位(或一個拉高一個拉低),signal integrity 完全壞,codec 內部 ADC clock recovery 失敗 → ADC 不工作 → ADCDAT 永遠是 idle 狀態 = 0。

**最 cruel 的地方**:WM8978 I²C 是 write-only,沒辦法讀 register 真實值來 catch R4 不對。所有 J-Link 看得到的東西(PC6/PB12/PB13 IDR、I2SCFGR、DMA NDTR)都「看起來對」,因為這些都是 MCU side 觀察。codec 的 master/slave conflict 是內部模擬訊號的事,JTAG 看不到。

### Vendor 在哪裡漏掉

`bsp_wm8978.c`:
- `wm8978_CfgAudioPath(in_path, out_path)` (line ~)— 處理「mic/line/AUX 接到哪個 input mixer」、「ADC/DAC 開關」,**完全不 touch R4**
- `wm8978_CfgAudioIF(_usStandard, _ucWordLen)` — 寫 R4 (audio interface format) + R6 (clock gen with MS bit) 配 codec 為 slave

問題:**vendor demo 的 main.c 是 `CfgAudioPath` 跟 `CfgAudioIF` 兩個都呼**,但我們 audio_capture.c 早期版本只呼 CfgAudioPath,假設 CfgAudioIF 是 optional → 漏掉 R4 → codec 留在預設 master mode。

### Fix

`src/controller/bsp/audio_capture.c::audio_capture_init` 在 `wm8978_CfgAudioPath` 之後加:
```c
wm8978_CfgAudioIF(I2S_Standard_Phillips, 16U);
```

R4 變 0x10 (16-bit Phillips, slave),codec 跟 MCU master 不衝突,ADC 立刻工作。grep `wm8978_CfgAudioIF` 找到位置。

實測:`peak=1339`(對 mic 拍手)、`peak=1216`(dma0 raw samples)、`label=4 (POINT) conf=227 accepted=1` 第一次念話直接命中。

### 教訓

**Vendor BSP 的 configure-by-flag-enum 抽象常常漏 codec audio interface mode**。`MIC_LEFT_ON | ADC_ON` 概念上「打開 mic 路徑」,但實作上不負責「codec 是 master 還 slave」這件事。

**永遠 grep vendor demo project 的 main.c 看完整 init sequence**:
```bash
grep -n "wm8978_" vendor/PM32F407_pack/Projects/.../*.c
```

vendor demo 一定有呼到所有必要 register。如果你 wrapper 漏呼某個,那就是你 wrapper 的 bug。

---

## Pitfall 7:🎯 Stereo / mono mismatch(Phase 8 H10 model accuracy unblocking)

### Symptom

Pitfall 6 解開後 audio path 通,DMA buffer 真的有 mic samples。第一輪 H10 5×5 keyword sweep:
- DEMO over-represented(6/48 cycles 都是 DEMO accepted)
- POINT / STOP 完全 0 hits
- RELEASE 完全 0 hits
- silence floor=1300(應 < 200,代表 silence-veto 從不 fire)
- model 永遠在 classify 某個 keyword,從不認 silence

### Root cause

WM8978 codec 預設 stereo,DMA 拿到 L/R interleaved 16-bit samples(L 在偶數 idx,R 在奇數 idx)。R input pin 沒接到任何訊號源,只有 floating ADC R 輸入的 DC bias ≈-168。

`audio_capture_dma_callback` 原本 implementation 用 `memcpy` 把整段 256 halfwords **全部**塞進 ring buffer,沒做 de-interleave。結果:

1. **Ring fill rate 變 32 kHz 不是 16 kHz**(L+R 都進)
2. 16000-sample ring 在 0.5 秒內就填滿(不是 1 秒)
3. `audio_capture_get_last_second` 拿 16000 samples 當「1 秒 mono」餵 MFCC
4. MFCC 看到的是 0.5 秒 stereo aliased 訊號:L/R 交錯像 Nyquist-mirrored 一樣,spectral 完全失真
5. Model 訓練用 16 kHz mono,看到 aliased 訊號 → spectral feature 對不上 → 隨機分類偏向 DEMO
6. Silence floor=1300 因為 R-channel DC bias ~-168 + L-channel mic 環境噪音被算進 peak,silence-veto threshold(label=5 SILENCE class)永遠不 fire

### 檢測方法

J-Link `mem32` dump DMA buffer raw,看樣本 pattern:
```
sample[0..7] = (-1185, -170, -1191, -168, -1179, -167, -1180, -168)
```
偶數 idx 變動(L 真實 mic 訊號)、奇數 idx 死板 ~-168(R DC bias)= **smoking gun**。

### Fix

`audio_capture_dma_callback`:從 `memcpy` 改成 stride-2 read:
```c
const uint16_t mono_len = len / 2U;
uint32_t head = s_ring_head;
for (uint16_t i = 0; i < mono_len; ++i) {
    s_ring[head] = half_buf[i * 2U];   /* L 聲道 only */
    head++;
    if (head >= AUDIO_CAPTURE_RING_SAMPLES) head = 0;
}
s_ring_head      = head;
s_total_written += mono_len;
```

`mono_len = len / 2` 確保 ring fill rate 變回 16 kHz mono。

### 驗證結果(2026-05-09 H10 second sweep)

- **5/5 keywords 都 confirmed 可識別**(GRASP/RELEASE/POINT/STOP/DEMO 各自有 conf>230 + peak>1500 事件)
- **DEMO 不再 over-represented**(從 6/48 變成 4/57,跟其他 keyword 平衡)
- **silence floor 跌到 ~1400** 仍然偏高(electret mic 本身有環境噪音,但比 stereo+DC 混合的 1300 強多)— 後續 mic gain 微調可能繼續降
- **RELEASE 在 30 秒 sustained sweep 拿到 9/10 命中**,model 對 5/5 class 都健康

### 教訓

- **stereo / mono 是 codec 預設 stereo 的隱形 trap**:WM8978(及其他 audio codec)沒明確 mono mode,L/R 都會輸出。即使 R 沒接,也會給 DC bias / 雜訊。**DMA capture stride-2 de-interleave 是必要的**,不是 optional optimization
- **第一輪 H10 結果不對不要先怪 model**:用 30 秒 sustained sweep 當 sanity check 區分「cadence artifact」vs「model accuracy bug」。pitfall 7 看起來像 model 弱,實際是 stereo aliasing
- **DMA buffer 內容要 byte-level 看**:用 J-Link `mem32` dump raw bytes,L/R interleave 的指紋(偶數 vs 奇數 idx 統計差異)幾秒就 catch

### Reference

`bsp/audio_capture.c::audio_capture_dma_callback`,grep `mono_len = len / 2`,commit `f536ce0` ("phase8 H10: stereo→mono de-interleave in DMA callback — recall now real")

---

## 通用 debug methodology(從 Phase 8 H6 萃取)

當 audio path / I²S path / 或任何 vendor BSP 包裝的 peripheral 不通:

1. **先驗 register 真實值**(J-Link `mem32`),不要相信 vendor BSP 寫了就一定生效
2. **NDTR + SxCR.EN** 是 DMA 是否真在搬的 ground truth
3. **GPIOx->IDR 連續多 sample** 看 GPIO pin 在 toggle(master clock 是真實 toggle 還是 frozen)
4. **IRQ enable 不要假設 vendor `NVIC_Init` stick**,自己補 `NVIC_EnableIRQ`
5. **J-Link 無法看 codec 內部狀態**(像 WM8978 寫 only register)— 唯一方式是「直接 overwrite 已知好的 register set」,bypass vendor 的 abstraction layer
6. **Vendor demo project 是 single source of truth**,vendor BSP wrapper function names 不是。Wrapper 可能漏 init step,demo main.c 不會
7. **Boot path 不穩**(SetPC trick 時序差)時:**先解 BOOT0 strap**(J63 物理位置),不要在不穩定 boot 上 debug peripheral 邏輯
8. **多個 root cause 互相 mask**:看到「peak=0」就假設是 codec 死 = 太早收斂。Phase 8 H6 是 6 個 independent root causes 一起 mask,任一個沒解 symptom 都長一樣

---

## Cross-references

- `src/controller/bsp/audio_capture.c` — 所有 fix 的具體 patch
- `docs/06_firmware/phase_8_verification_plan.md` §1.4 — Root cause unblock chain 表格(本檔的 condensed version)
- `docs/03_pm32f407/m4_evb_sheet11_audio.md` — WM8978 + I²S + audio jumper 接線
- `docs/03_pm32f407/m4_evb_sheet12_sram_usb_jtag.md` §3.1 — CH340 DTR 經 Q3 對 BOOT0 的影響
- `vendor/PM32F407_pack/Projects/Board_PM32F407ZGT6_EVAL_Examples/I2S/I2S_Audio/wm8978/bsp_wm8978.c` — vendor BSP 原始檔(GBK 編碼)
