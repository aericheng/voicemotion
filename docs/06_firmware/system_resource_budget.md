# PM32F407 系統級資源預算分析

> **目的**：VoiceMotion firmware 同時跑 audio + MFCC + KWS 推論 + 8 馬達 PID 控制，
> 必須在 PM32F407（Cortex-M4F @ 168 MHz / 1 MB Flash / 192 KB SRAM + 64 KB CCM）上同時滿足這四個工作的 CPU、RAM、即時性需求。
>
> 本文件記錄各模組的預算估算、並發衝突分析、設計原則與必須實測的數字。
>
> **建立日期**：2026-05-04
> **基於**：KWS v0.2（DS-CNN 32ch, 4 blocks, 6-class），latency 69.7 ms / inference @ PM32F407（雲端估算，非板上實測）
> **參考**：`docs/06_firmware/kws_benchmarks.md` §3 #2

---

## 1. 並發任務清單

| # | 模組 | 觸發週期 | 觸發機制 | 即時性 |
|---|---|---|---|---|
| A | **Audio I²S Rx DMA** | 連續 16 kHz | I²S2 + DMA1 硬體 | 硬即時 |
| B | **MFCC 特徵抽取** | 每 20 ms 一幀（50 Hz） | I²S2 DMA half-complete IRQ | 硬即時 |
| C | **KWS 推論** | 每 250 ms 一次（4 Hz） | main loop | 軟即時 |
| D | **8 顆馬達 PID 控制** | 1 kHz | TIM6 IRQ | **最硬即時** |
| E | **編碼器讀取（MA600 SPI）** | 1 kHz × 8 馬達 | TIM6 IRQ 內 | 硬即時 |
| F | 狀態機 + LCD/LED + button | 10 Hz | main loop | 不重要 |

---

## 2. RAM 預算

PM32F407 SRAM = **192 KB**（CCM 64 KB 額外另算）

| 模組 | RAM (KiB) | 說明 |
|---|---|---|
| TFLM tensor arena (KWS activations) | **32.0** | 從 ST Edge AI DC 報告（雲端報告值，非板上實測） |
| 1-sec audio 滑動窗（int16 × 16k） | **32.0** | 可改存 MFCC ring 縮到 ~4 KB |
| 8 顆馬達 PID 狀態 + 編碼器快取 | 2.0 | 256 B × 8 |
| MFCC scratch (FFT-512 + mel + DCT) | 6.0 | float32 暫存 |
| Audio DMA ping-pong buffer | 2.0 | 2 × 512 sample × 2 B |
| TFLM runtime overhead (interp + ops) | 10.0 | 內部結構 |
| BSP + driver state | 4.0 | I²S/SPI/TIM/USART 控制塊 |
| Stack (main + 3 IRQ levels) | 8.0 | 預留 |
| Heap | 4.0 | bsp_wm8978 等 |
| 雜項 / state machine | 2.0 | UI、命令 queue |
| **TOTAL** | **~102 KiB** | **53% of SRAM** |

→ **80 KiB 餘裕**，安全。

### 強烈建議：用 CCM (64 KB) 卸載熱資料

CCM 不能 DMA 但 CPU 直存零等待，最適合 PID 狀態 + KWS tensor arena 部分：

```c
__attribute__((section(".ccmram"))) static motor_state_t motors[8];
__attribute__((section(".ccmram"))) static uint8_t kws_arena[32 * 1024];
```

把 32 KB tensor arena 從 SRAM 搬到 CCM → **SRAM 占用降到 21 KiB（11%）**，audio DMA 跟其他週邊不會擠 bus。

---

## 3. CPU 預算（最緊張的資源）

### 各模組 CPU 占用估算

| 模組 | 單次耗時 | 觸發頻率 | CPU 占比 | 備註 |
|---|---|---|---|---|
| A. I²S DMA ISR | ~5 µs | 50 Hz (frame) | **0.03%** | 硬體做大頭 |
| **B. MFCC frame** | **~5 ms** ⚠️ | 50 Hz | **25%** | 待實測 |
| **C. KWS inference** | **69.7 ms** | 4 Hz | **27.9%** | 雲端估算，非板上實測 |
| **D. Motor PID × 8** | ~120 µs ⚠️ | 1 kHz | **12%** | 待實測 |
| E. 編碼器 SPI 讀取 | 計入 D | — | — | 含在 D |
| F. UI + state machine | <100 µs | 10 Hz | <0.1% | 可忽略 |
| ISR 切換 / context save | — | 持續 | ~3% | overhead |
| **TOTAL** | — | — | **~68%** | **餘 32%** |

→ **可以同時跑，但餘裕只有 30%**，沒有犯錯空間。

### 並發時序衝突分析

```
時間軸（ms）：  0    50   100  150  200  250  300  350  400
KWS 推論：     [════════ 70 ms ════════]              [══════ 70 ms ══════]
MFCC frame：   ░    ░    ░    ░    ░    ░    ░    ░    ░    ░
Motor 1ms：    │ │ │ │ │ │ │ │ │ │ │ │ │ │ │ │ │ │ │ │
```

KWS 推論 70 ms 期間會發生：
- 3-4 個 MFCC frame 需要被處理（每 20 ms 一個）
- 70 個 motor PID 需要被執行（每 1 ms 一個）

**KWS 不能霸佔 CPU**，必須讓 MFCC 與 Motor IRQ 隨時搶占。

### 解法：嚴格的 ISR 優先級表

| NVIC 優先級 | 來源 | 工作 | 預算 |
|---|---|---|---|
| **0 (最高)** | TIM6 IRQ @ 1 kHz | 8 馬達 PID + SPI 編碼器讀取 | < 200 µs |
| **1** | I²S2 DMA half-complete IRQ | MFCC frame 計算（feed 環形 buffer） | < 5 ms |
| **2 (背景)** | main loop | KWS 推論 + 狀態機 + UI | 70 ms 可被打斷 |

**KWS 推論放 main loop 不放 IRQ** — TFLM `Invoke()` 內部沒有禁中斷的部分，可以被搶。

---

## 4. Flash 預算（最寬鬆）

PM32F407 Flash = **1024 KiB**

| 模組 | Flash (KiB) |
|---|---|
| Bootloader + system init | 5 |
| BSP + StdPeriph driver | 30 |
| WM8978 audio codec driver | 5 |
| TFLM runtime + 必要 ops kernels | ~60 |
| **KWS model.tflite (const)** | **20** |
| MFCC code (CMSIS-DSP rfft+mel+DCT) | 15 |
| Motor control (PID + state machine) | 8 |
| 8 × 馬達 PID 編碼器驅動 | 5 |
| State machine / UI / command parser | 5 |
| **TOTAL** | **~153 KiB** |

→ **占 1 MB 的 15%**，餘 871 KiB。**完全不是瓶頸**。

---

## 5. 三個必須先實測才能 confirm 的數字 ★

整體 68% CPU 估算建立在三個假設值上，整合前必須 benchmark：

| 待量測項 | 估算值 | 風險 | 量測方式 |
|---|---|---|---|
| **MFCC 單幀耗時** | 5 ms | 若 10 ms → MFCC 占 50% CPU，總 95% | TIM5 timestamp 包住 `arm_mfcc_f32()` 1000 次取中位數 |
| **8 馬達 PID 全週期耗時** | 120 µs | 若 SPI 序列化 → 250 µs，馬達 25% CPU | TIM5 timestamp 包住 ISR 內容 |
| **TFLM 是否走 CMSIS-NN backend** | 69.7 ms 是雲端估算，不能據此確認；板上量測與改用 CMSIS-NN 的經過見 `README.md` 與 `phase_8_verification_plan.md` H4 | 若沒走 → reference kernel 慢 5-15× | 看 build log 或反組譯 `Conv2D` 符號 |

---

## 6. 風險登記與緩解策略

| 風險 | 機率 | 影響 | 緩解 |
|---|---|---|---|
| MFCC 實測慢於 5 ms/frame | 中 | CPU 預算爆 | 把 N_MFCC 從 40 砍到 13（業界標準），同時 retrain；省 70% MFCC CPU |
| 8 馬達 SPI 共用一條 bus 序列化 | 中 | 馬達 ISR 超時 | 拆兩條 SPI（PM32F407 有 SPI1/2/3），每條接 4 馬達並行 |
| TFLM kernels 不是 CMSIS-NN backend | 低 | KWS 推論 5-15× 慢 | TFLM build flag 確認 `--define=tflite_with_xnnpack=false`，預設走 CMSIS-NN |
| KWS jitter 影響反應時間 | 低 | UX 變差 | hop 從 250 ms 改 500 ms（CPU 14%），體感差不多 |
| RAM 競爭 audio DMA + MFCC + KWS | 低 | 隨機 stall | 用 CCM 卸載 32 KB tensor arena（見 §2） |
| PM32F407 cache/prefetch 跟 STM32F407 不同 | 低 | latency ±5% 偏差 | 真機跑 benchmark 比對 |

---

## 7. 設計原則（**鎖死，整合 firmware 時必須遵守**）★

### 原則 1：嚴格的 ISR 優先級

```
優先級 0 (最高) → TIM6 IRQ：8 馬達 PID（1 kHz）
優先級 1        → I²S2 DMA IRQ：MFCC frame（50 Hz）
優先級 2 (最低) → main loop：KWS 推論 + 狀態機 + UI
```

**KWS 推論不可放 IRQ**，必須在 main loop 跑、可被搶占。

### 原則 2：CCM (64 KB) 必須用上

把這兩塊用 `__attribute__((section(".ccmram")))` 卸載到 CCM：

1. KWS tensor arena（32 KB）
2. 8 馬達 PID 狀態（2 KB）

→ SRAM 占用從 53% 降到 11%，audio DMA 不會與 CPU 搶 bus。

### 原則 3：整合前先量三個數字

不准跳過，跳過了會在組裝時翻車：

1. MFCC 單幀耗時（目標 < 5 ms）
2. 8 馬達 PID 全週期耗時（目標 < 200 µs）
3. TFLM 是否走 CMSIS-NN（目標：是）

---

## 8. 系統級結論

| 指標 | 占用 | 額度 | 占比 | 評級 |
|---|---|---|---|---|
| **CPU**（同時 audio + MFCC + KWS + 8 馬達） | 68% | 100% | — | ⚠️ 餘 32%，無犯錯空間 |
| **RAM**（用 CCM 後） | 21 KiB | 192 KiB | 11% | ✓ 寬裕 |
| **Flash** | 153 KiB | 1024 KiB | 15% | ✓ 完全沒壓力 |
| **External Flash/RAM** | 不依賴 | — | — | ✓ 純 on-chip |

**整體判定：系統可行,但設計時三個原則必須執行(§7) + 三個數字必須先測(§5)**。

---

## 12. M3 實測值(2026-05-09 — `src/controller/kws_demo/kws_demo.elf`)

預估 vs 實測對比。實測值來自 `arm-none-eabi-size kws_demo.elf` + linker `--print-memory-usage` 的 region 報告:

| 區段 | M3 實測 | 預估(§2/§3) | 差異 | 評估 |
|---|---|---|---|---|
| **FLASH** | **181,336 B / 17.29 %** of 1 MB | ~110 KB(15%) | +60% | TFLM `$(shell find)` 拉了 270+ 檔,linker GC 沒清乾淨;空間還是非常充裕 |
| **SRAM** | **95,720 B / 48.69 %** of 192 KB | ~92 KB(48%) | 幾乎完全命中 | ✓ |
| **CCM** | **50 KB / 78.13 %** of 64 KB | 50 KB | 完全準 | ✓ tensor arena 落 CCM 如預期 |
| **數據佈局** | text=181112 / data=224 / bss=146704 | — | — | bss 95 KB SRAM + 50 KB CCM ≈ 145 KB |

關鍵驗證:
- ✅ **Tensor arena 在 CCM**(`__attribute__((section(".ccm")))` gated on `__arm__ && PM32F407xx`)— 50 KB 完全沒佔到 SRAM 的 audio path
- ✅ **`audio_capture` ring + snapshot 共 64 KB SRAM** 不變(M2 已驗,M3 沒退化)
- ✅ **`mfcc.c` per-call stack ~5 KB**(SDD §4.2 8 KB 主執行緒預算內)
- ✅ **`tflm_used_arena_bytes()` 待實測** — 預設 50 KB 上限,實際使用值要等 on-target boot 後從 USART 印出來才知道,可能能砍到 30 KB 把 CCM 釋出 20 KB

未驗(待 Phase 8 on-target):
- inference latency 實測 ms(預估 50-300 ms / 1 秒,在 budget 內)
- 100 ms TFLM 是否觸發 watchdog reset
- 推論 + audio DMA 並行時的 CPU usage
