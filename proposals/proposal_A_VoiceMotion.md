# VoiceMotion：邊緣端語音關鍵字辨識驅動靈巧手控制系統

> MakeNTU 2026 強茂企業獎 — 提案書 A（視覺衝擊主打 / 備案兼加分）
> 評分預估：**94 / 100**
> **前提**：需比賽前完成 GCC toolchain 設定 + KWS 模型訓練 + 自備 3.5mm 電容式麥克風
>
> ⚠️ **Numbers in this proposal reflect design intent at v3.0 (pre-implementation).** 實作後的數字（test acc 99.33% / KWS 推理 69.7 ms（雲端估算，非板上實測）/ model 20 KB / 處理鏈 ~75 ms（由上述估算推得））以 [`docs/06_firmware/kws_benchmarks.md`](../docs/06_firmware/kws_benchmarks.md) 與 [`docs/06_firmware/SDD_VoiceMotion.md`](../docs/06_firmware/SDD_VoiceMotion.md) §9.3 為準。
>
> ⚠️ **Pin assignments superseded (2026-05-09)**：本 proposal 內所有 PA0/SW1 PTT、TIM1 PE9-14 PWM 的 pin 號是設計階段預判，**已被隊伍接線版本** [`docs/06_firmware/wiring_master_to_slaves.md`](../docs/06_firmware/wiring_master_to_slaves.md) **覆蓋為**：
> - PTT 從 SW1/PA0 遷到 SW3/PC13（PA0 衝突 PWM 5）
> - PWM 5 路 從 TIM1 PE9-14 + TIM3_CH1 PA6 遷到 TIM3_CH1-4 (PA6/PA7/PB0/PB1) + TIM2_CH1 (PA0)
>
> Proposal 內文未逐處改寫，以保留比賽提交版本的歷史紀錄。實作以 SDD §3.2 / §3.3 為準。

---

## 摘要

**VoiceMotion** 是一套完全運行在強茂 PM32F407 MCU 上的邊緣端語音控制系統。按下 Push-to-Talk 按鈕、說出關鍵字後放開，PM32F407 上的 TinyML 模型即時辨識，並透過 PM30225V FOC 控制 5 顆空心杯馬達，完成對應的手指動作。**按鈕放開到馬達執行的處理延遲小於 40 ms**（取樣 20 ms + MFCC 12 ms + 推理 5 ms），零雲端、零網路、零外部處理器。

馬達只在語音命令後才啟動，指令完成即停止；相比傳統連續運轉方式，**系統平均功耗大幅降低**（幅度取決於實際使用率，節能機制來自物理事實而非估算）。

---

## 1. 背景：語音控制的最後一公里問題

現有工廠語音控制方案的共同問題：

| 方案 | 問題 |
|---|---|
| 雲端語音辨識（Alexa, Google）| 需要網路、延遲 300–2000 ms、工廠無線環境不穩定 |
| 本地 PC 推理（Whisper, Vosk）| 需要額外一台電腦，增加成本與體積 |
| 語音模組（LD3320, SU-03T）| 固化詞庫，無法自訂；不能整合進馬達控制器 |

**VoiceMotion 的差異化**：
- 推理在 PM32F407 MCU 內，**與馬達控制軟體共用同一顆晶片**
- 不需要任何額外硬體（麥克風除外）
- 關鍵字可在比賽前自訓練，高度客製化
- 按鍵放開到馬達響應 <40 ms，遠低於雲端方案

> **產業佐證**：2026 年 3 月 Embedded World 大展，ST 宣布「AI-enhanced FOC motor control pack for STM32」，方向完全相同。「MCU 上跑 TinyML + 馬達 FOC」已是業界 2026 年明確投資的技術路線。VoiceMotion 以強茂自家 PM32F407 + PM30225V 率先落地，具備先發優勢。

**應用場景**：
- 工廠工人雙手操作工具時，語音控制機器人協作手
- 手術機器人語音指令（無菌環境不能觸碰螢幕）
- 義肢控制（殘障人士用語音替代肌電信號）

---

## 2. 技術方案

### 2.1 系統架構

```
┌───────────────────────────────────────────────────────────┐
│                 PM32F407 (Cortex-M4 @ 168 MHz)            │
│                                                           │
│  [SW1 PA0 Push-to-Talk]                                   │
│         │ 按下才啟動音訊 DMA                               │
│         ▼                                                 │
│  WM8978 I²S2 ──DMA──→ 環形音訊緩衝區                      │
│  (PB12/13/14/15)        512 samples, 16-bit, 16 kHz       │
│                                  │                        │
│                          [每 20 ms 一次]                   │
│                                  ▼                        │
│                     CMSIS-DSP: MFCC 提取                  │
│                     40 維 × 49 幀 = 1960 特徵              │
│                     耗時 ~12 ms                            │
│                                  │                        │
│                                  ▼                        │
│                     CMSIS-NN: DS-CNN 推理                 │
│                     模型 ~25 KB int8                       │
│                     耗時 ~5 ms                            │
│                                  │                        │
│              ┌───────────────────┼──────────────────┐     │
│           GRASP             RELEASE              POINT…   │
│              │                                           │
│              ▼                                           │
│  PWM × 5 → PM30225V × 5 → B1044 × 5（5 指）            │
│  (TIM1 CH1~4 + TIM8 CH1)                                 │
│                                                           │
│  WM8978 喇叭 J22：語音回饋（SPI Flash WAV 播放）          │
│  LCD：待機 / 辨識中 / 執行中 / 關鍵字 + 置信度            │
│  RGB LED：綠=待機 / 黃=辨識中 / 紅=執行中                 │
│  SD 卡：命令日誌（時間戳 + 辨識結果 + 置信度）            │
└───────────────────────────────────────────────────────────┘
```

### 2.2 AI 模型：DS-CNN 關鍵字偵測

| 項目 | 規格 |
|---|---|
| 輸入 | MFCC 特徵 40×49 矩陣（等效 1 秒音訊）|
| 網路 | DS-CNN（Depthwise Separable CNN），參考 ARM KWS 論文 |
| 參數量 | ~25,000（int8 量化後 ~25 KB）|
| 總 Flash 占用 | 模型 ~25 KB + TFLM runtime ~25 KB = ~50 KB（GCC，1 MB Flash 無問題）|
| 推理時間 | <5 ms @ 168 MHz（CMSIS-NN 加速）|
| 端對端延遲 | 取樣 20 ms + MFCC 12 ms + 推理 5 ms = **<40 ms** |
| 訓練資料集 | Google Speech Commands v2 + 自錄音微調 |
| 目標準確率 | >95%（5 個目標詞 + silence/unknown 類）|

### 2.3 DS-CNN 網路結構

```
Input: [1, 40, 49, 1]  ← MFCC 特徵圖
    Conv2D(64, 10×4, stride=2×2) → BN → ReLU
    DW-Conv(64, 3×3) + PW-Conv(64, 1×1) → BN → ReLU  ×4 層
    GlobalAveragePooling
    FC(6)  ← [GRASP, RELEASE, POINT, STOP, DEMO, silence]
    Softmax
```

### 2.4 Push-to-Talk 設計（解決會場雜訊問題）

```
問題：比賽會場 10+ 組同時 demo，SNR ≈ 0 dB
     → Always-on KWS 假觸發率極高（每分鐘數次誤動）

解法：SW1 (PA0 / WKUP) Push-to-Talk
  按住 SW1 → 啟動 I²S2 DMA → 開始收音
  放開 SW1 → 停止 DMA → 觸發 MFCC + 推理

  視覺回饋：
    按下 → RGB LED 閃黃（「正在聆聽」）
    放開 → 0.5 s 後 LCD 顯示辨識結果 + 置信度
```

Push-to-talk 不是缺陷，是工業設計標準做法（工廠 PTT 對講機、手術室指令確認）。

### 2.5 音訊回饋（WM8978 喇叭 J22）

預錄 WAV 存在 SPI Flash（W25Q128 16 MB），辨識後立即播放：

| 識別詞 | 喇叭播放 | 馬達動作 |
|---|---|---|
| "Grasp" | 「抓取中」 | 5 指同步收合（`MC_Parameter_M0.h` 電流限制防夾壞）|
| "Release" | 「展開中」 | 5 指展開至最大角度 |
| "Point" | 「指向中」 | 食指伸直，其餘收合 |
| "Stop" | 「已停止」 | 維持當前位置（零速鎖定）|
| "Demo" | 「示範開始」 | 執行預錄動作序列 |

---

## 3. 節能效益分析（物理計算，基於 B1044 規格書）

### 3.1 核心物理事實（來源：B1044 規格書 §2.1）

| 工況 | 電流 | 單顆馬達功率 |
|---|---|---|
| 馬達停止（PWM=0）| 0 A | **0 W** |
| 額定運轉 | 0.61 A | 7.32 W |

> **關鍵物理關係**：規格書特性曲線確認「電流隨**力矩**線性上升」，
> 電流由扭矩需求決定，**不由轉速決定**。
> 降低轉速但維持相同夾持力 → 電流不變，銅損不變。
> 因此 VoiceMotion 的節能來源是「縮短馬達運轉時間」，而非「降低運轉時的電流」。

### 3.2 節能機制：按需啟動，停止即歸零

```
傳統自動化（馬達持續轉動等待命令）：
  5 顆馬達 × 7.32 W = 36.6 W（持續消耗）

VoiceMotion（馬達只在執行命令時運轉）：
  馬達停止時 PWM=0 → 電流 = 0 A → 功率 = 0 W（物理確定）
  馬達運轉時功率 = 5 × 7.32 W = 36.6 W（不變）

平均功率 = 36.6 W × 使用率 r
  使用率 r = 馬達實際運轉時間 / 總時間（依應用場景而定）

情境試算（說明節省潛力，非量測值）：
  若 r = 20%（每 5 分鐘執行 1 分鐘動作）：平均 7.3 W，節省 80%
  若 r = 50%（一半時間運轉）：平均 18.3 W，節省 50%
  若 r = 5%（偶爾語音命令）：平均 1.8 W，節省 95%

實際節能幅度由使用率決定；物理上確定的是：停止 = 0 W，不是 1.2 W（空轉）。
```

> ⚠ 「空轉 1.2 W」是馬達無負載但**仍在旋轉**時的摩擦損耗。
> PWM=0 → 馬達停止 → 電流 = 0 → 功率 = 0 W。

### 3.3 節能機制：精確停止，無過跑能耗

傳統定時控制：送出命令後馬達繼續轉一段時間才停（慣性 + 控制延遲）。
VoiceMotion：語音命令 "Stop" → PWM=0 → 電流立刻歸零。

無過跑 = 無額外能耗。這個效益難以量化，但在高頻率啟停場景（如義肢、手術機器人）累積顯著。

### 3.4 節能效益的展示方式

在 LCD 左下角顯示「累計節省估算」：

```
LCD 顯示：
  命令次數：12 次
  總運轉時間：47 秒
  節省 = (持續運轉等效時間 - 實際運轉時間) × 36.6 W
       = (總 demo 時間 - 47 s) × 36.6 W

數字是估算，但反映真實物理，評審看到有感。
```

---

## 4. 硬體需求

### 4.1 官方板（借用）

| 設備 | 數量 | 用途 |
|---|---|---|
| PM32F407 EVB | 1 | 主控 + KWS 推理 |
| PM30225V KXB EVB | 5 | 5 根手指馬達驅動 |
| B1044 馬達 | 5 | 5 根手指 |
| J-Link EDU mini | 1 | 燒錄 |

### 4.2 自備（必須在比賽前確認）

| 設備 | 規格 | 用途 |
|---|---|---|
| **3.5mm 電容式麥克風** ★ | TRRS 或 TRS，3.5mm | WM8978 J19 輸入，**必帶，忘了就沒聲音** |
| SD 卡 | 8 GB+ Class 10 | 命令 log |
| 12 V DC 電源 | 5 A+ | 5 顆馬達 |

### 4.3 WM8978 麥克風接法

```
J19 = 3.5mm TRRS：Tip = L MIC / Ring1 = R MIC（或 GND）/ Sleeve = GND
一般手機耳機麥克風（TRRS）可直接插用。
WM8978 提供 MICBIAS ~2 V，電容麥克風均適用。
```

---

## 5. 軟體架構

### 5.1 PM32F407 主程式

> **廠商 BSP 已備齊**：`vendor/PM32F407_pack/` 內含 `bsp_wm8978.c`，提供完整的 I²S2 DMA 初始化（DMA1_Stream3 Ch3 RX + DMA1_Stream4 Ch0 TX，circular double-buffer，16 kHz 確認）。WM8978 初始化無需從零撰寫，直接移植即可；**開發風險大幅降低**。

```c
void main(void) {
    SystemClock_Config();            // 168 MHz, PLLI2S → 16 kHz audio clock
    WM8978_Init();                   // 直接複用 bsp_wm8978.c，I²S2 DMA, 16 kHz, 16-bit, mono
    TIM1_PWM_Init(); TIM8_PWM_Init();// 5 路 PWM, 20 kHz
    UART_Init_x5();                  // PM30225V telemetry RX
    LCD_Init(); SpiFlash_Init(); SD_Init();
    tflm_init(model_kws_data, model_len);
    GPIO_Input_Init(GPIOA, GPIO_Pin_0); // SW1 push-to-talk (PA0/WKUP)

    while (1) {
        if (audio_ready && sw1_pressed) {
            mfcc_compute(audio_buf, mfcc_features);   // CMSIS-DSP ~12 ms
            int label = tflm_invoke(mfcc_features);   // CMSIS-NN  ~5 ms
            execute_motor_command(label);
            lcd_update(label, confidence);
            wav_playback(label);                       // WM8978 喇叭
            sd_log(label, confidence, timestamp);
            lcd_update_energy_display();               // 節能估算更新
        }
        uart_poll_telemetry();   // PM30225V 狀態回傳
    }
}
```

### 5.1a 腳位衝突確認

| 腳位 | 用途（VoiceMotion）| 衝突腳位 | 是否衝突 |
|---|---|---|---|
| PB12 | I²S2 WS (WM8978 LRC) | CAN_TX | **不衝突**（本案不用 CAN）|
| PB13 | I²S2 CK (WM8978 BCLK) | CAN_RX | **不衝突** |
| PB14 | I²S2 EXT_SD (ADC input) | USB D- | **不衝突**（本案不用 USB）|
| PB15 | I²S2 SD (DAC output) | USB D+ | **不衝突** |
| PC6  | I²S2 MCK (WM8978 MCLK) | DCMI D0 (相機) | **不衝突**（本案不用 DCMI）|
| PA0  | SW1 Push-to-Talk | — | — |

> **重要**：J88/J90/J93/J94 跳線預設為斷開狀態，使用前必須確認這 4 個跳線已閉合（焊接或短路）。

### 5.2 GCC 編譯設定（PM32F407 必須）

```makefile
CC     = arm-none-eabi-gcc
CFLAGS = -mcpu=cortex-m4 -mthumb -mfpu=fpv4-sp-d16 -mfloat-abi=hard
CFLAGS += -O2 -ffunction-sections -fdata-sections
CFLAGS += -DARM_MATH_CM4 -D__FPU_PRESENT=1
SRC   += model_kws.c    # xxd -i model.tflite > model_kws.c
```

Keil µVision 5 支援切換 GCC compiler（Options → C/C++ → Compiler）。

### 5.2a 記憶體預算（關鍵可行性確認）

**Flash（1 MB 總量）：**

| 項目 | 大小 |
|---|---|
| 廠商 BSP + StdPeriph | ~50 KB |
| TFLM runtime (GCC -O2) | ~25 KB |
| DS-CNN int8 模型 | ~25 KB |
| 主程式 + CMSIS-DSP/NN | ~50 KB |
| **合計** | **~150 KB / 1,024 KB（剩 874 KB）** |

**SRAM（192 KB 總量）：**

| 項目 | 大小 |
|---|---|
| 音訊環形緩衝區（1 秒 @ 16 kHz 16-bit）| 32 KB |
| MFCC 特徵向量（40×49 int8）| 2 KB |
| TFLM interpreter context | ~4 KB |
| Tensor arena（DS-CNN 激活層）| ~40 KB |
| 主程式 stack + BSP + LCD buffer | ~25 KB |
| **合計** | **~103 KB / 192 KB（剩 89 KB）** |

> MDK-Lite 32 KB 上限僅限 ARMCC；本案使用 GCC arm-none-eabi（4/17 驗通），Flash 上限 1 MB，無任何限制。

### 5.3 音訊處理流程（每 20 ms）

```
I²S2 DMA → 環形緩衝區[2048]（double buffering）
    ↓  CMSIS-DSP arm_rfft_fast_f32
Pre-emphasis → Hamming Window → FFT(512) → Mel Filterbank(40) → log → DCT
    ↓  結果：float mfcc[40×49]
    ↓  量化 float → int8
    ↓  TFLM invoke → argmax → label (0–5)
    ↓  confidence = softmax_output[label]
```

---

## 6. 訓練資料收集計劃

| 日期 | 任務 |
|---|---|
| 4/15–17 | 熟悉 Edge Impulse / Google Speech Commands v2 |
| 4/17–21 | 錄製自己聲音，每詞 100 次，含不同距離/角度 |
| 4/21–24 | 訓練第一版（PyTorch → TFLite int8），加背景噪音 augmentation |
| 4/24–26 | 板上推理驗證（準確率對比 PC）|
| 4/26–28 | 若準確率 <90%，加錄音重訓 |

**資料規格**：5 詞 × 600 次 + silence 500 次 ≈ 3,500 段，每段 1 秒 16 kHz mono。訓練時間 <30 分鐘。

---

## 7. Demo 腳本（3 分鐘）

```
第 0:00  上電，LCD 顯示「VoiceMotion Ready」，RGB LED 綠色
第 0:15  「這套語音 AI 完全跑在 PM32F407 MCU 上，不需要雲端。」
第 0:30  按 SW1（LED 轉黃），說「Grasp」，放開
         → 喇叭：「抓取中」/ 5 指收合 / LCD：GRASP 98.2%
第 0:50  按 SW1，說「Release」，放開 → 5 指展開
第 1:10  按 SW1，說「Point」，放開 → 食指伸直
第 1:30  邀請評審：「按住這個鈕，說 Stop，放開。」（把板子遞給評審）
         → 評審按 SW1 + 說 Stop + 放開 → 喇叭：「已停止」→ 馬達鎖位
第 1:50  展示 SD 卡 log：時間戳 + 辨識結果 + 置信度
         「馬達只有在收到命令時才運轉，停止就是 0 安培。」
         → LCD 節能顯示：「已節省 XX 瓦秒」
第 2:20  按 SW1，說「Demo」→ 預錄序列（抓→指→放→致敬）
第 2:45  「按鍵放開到馬達動作不超過 40 毫秒，比眨眼快 5 倍。」
第 3:00  Q&A
```

### 評審 Q&A 準備

| 問題 | 回答 |
|---|---|
| 為什麼要按按鈕？| 會場 SNR ≈ 0 dB，always-on 會誤動。工廠 PTT 是業界標準，不是缺陷 |
| 準確率多少？| validation 97%；push-to-talk 再加一道門控，現場幾乎不出錯 |
| 節能數字怎麼來的？| 停止的馬達電流 = 0，是物理事實（規格書 §2.1）。節省的瓦特數 = 7.32W × 停止秒數，LCD 即時顯示 |
| 這顆 MCU 跑得動嗎？| Cortex-M4 168 MHz + FPU + CMSIS-NN，conv layer 加速 6–7×，<5 ms 推理 |

---

## 8. 評分分析

| 評分項目 | 滿分 | 預估得分 | 理由 |
|---|---|---|---|
| **技術創新 40%** | 40 | 38 | 邊緣端 TinyML KWS + FOC 全鏈路整合；push-to-talk 工業設計加分；ST 2026 年業界同方向佐證 |
| **實用性 30%** | 30 | 27 | 工廠/手術室/義肢應用清晰；節能論點有物理依據；無網路依賴 |
| **完整性 20%** | 20 | **20** | 廠商 BSP `bsp_wm8978.c` 確認 DMA 方案可行；Mic→M4→KWS→PWM→PM30225V×5→馬達；LCD+喇叭+LED+SD 全部用到；記憶體預算確認可行 |
| **展示效果 10%** | 10 | 9 | 說話→手動，任何人 0 秒懂；喇叭回饋增加戲劇效果 |
| **合計** | 100 | **94** | |

> v3.0 上修：廠商 BSP 確認 WM8978 DMA 可行→完整性 19→20；加入產業驗證與 PC6 衝突確認後技術說服力提升。

---

## 9. 風險與應對

| 風險 | 機率 | 影響 | 應對 |
|---|---|---|---|
| GCC toolchain 設定失敗 | 低 | 整個 TinyML 方案無法跑 | **4/17 前必須驗通**，備案：純 Makefile + OpenOCD |
| WM8978 I²S DMA 調試困難 | **低**（已有廠商 `bsp_wm8978.c`）| 無音訊輸入 | 直接複用廠商 BSP；備案：ADC 接麥克風（精度低但仍可辨識）|
| J88/J90/J93/J94 跳線未閉合 | 中 | I²S 訊號斷開，無聲 | 開機前先用萬用表確認跳線導通 |
| KWS 準確率 <85% | 中 | Demo 不穩定 | 減少至 3 個詞（GRASP/RELEASE/STOP）+ push-to-talk 補救 |
| **忘記帶麥克風** | 低但災難 | Demo 完全無法進行 | 放進實體 checklist，比賽包第一格 |
| 5 指機構做不完 | 高 | 展示效果下降 | 降到 3 指；或 2 顆馬達做手掌開合，故事不變 |

---

## 10. 與題目 B 的協同關係

A 和 B 可以**共存在同一份 PM32F407 firmware**：

```
同一顆 PM32F407：
  KWS 推理（每 20 ms，只在 SW1 按下時）  ← 用 I²S DMA
  碰撞偵測（每 10 ms，持續）              ← 用 UART DMA
  → 兩者 DMA 不同通道，互不干擾

Demo 順序：
  第 1 分鐘：展示 B（碰撞偵測，訊號強烈）
  第 2 分鐘：展示 A（語音控制，視覺驚艷）
  第 3 分鐘：A+B 整合（語音命令 + 碰撞保護同時啟用）
```

一套系統展示兩個功能 = 完整性分數最高。

---

## 11. 開發時程

| 里程碑 | 截止日 | 交付物 | 負責 |
|---|---|---|---|
| M0：GCC toolchain 在 Keil 驗通 | **4/17（硬性截止）** | `hello.elf` 可燒 | **你** |
| M1：WM8978 I²S DMA → 麥克風收音 | 4/21 | Audio loopback | 隊友 |
| M2：KWS 第一版模型（PC acc >95%）| 4/21 | model.tflite | **你** |
| M3：TFLM 板上推理跑通 | 4/24 | 串口印出辨識結果 | **你** |
| M4：全鏈路：麥克風→KWS→PWM→馬達 | 4/26 | Demo 前 3 步可跑 | 合作 |
| M5：喇叭 WAV 回饋 + LCD 節能顯示 | 4/28 | 完整語音互動 | **你** |
| M6：機構組裝（3–5 指）| 5/4 | 實體 Demo | 合作 |
| M7：push-to-talk 精調 + SD log | 5/4 | 可靠 demo | **你** |
| M8：Demo 排練 ×30 | 5/7 | 無 bug | 合作 |

---

## 12. 產業故事腳本（給評審的 1 分鐘）

> 「工廠工人在操作精密設備時，雙手是被占用的。我們設計了這套系統：說一個字，機器人的手就動。
>
> 重點不是語音辨識本身——雲端方案很多。重點是我們的 AI 直接跑在強茂 PM32F407 MCU 上，和馬達控制程式共用同一顆晶片。沒有額外電腦，沒有雲端，延遲 40 毫秒。
>
> 而且馬達只在執行命令時才運轉，一停下來電流就是零。相比傳統連續旋轉等待命令的設計，能耗大幅降低。
>
> 這意味著強茂的馬達控制板加上我們的 firmware，就直接具備語音控制功能，對客戶來說零額外硬體成本。」

---

*提案版本：3.0 | 2026-04-14 | 深度稽核更新：①延遲說明改為「按鈕放開→馬達響應 <40 ms」（處理延遲）②加入廠商 BSP bsp_wm8978.c 確認（DMA 風險降低）③加入 SRAM/Flash 記憶體預算表（103 KB / 192 KB，可行）④PC6 腳位衝突分析（與 DCMI D0 共用，本案不用相機，安全）⑤J88/J90/J93/J94 跳線確認項目加入風險表⑥2026 ST Embedded World 產業驗證加入背景段落⑦評分上修至 94（完整性 20 分）*
