# Software Design Document — VoiceMotion Firmware

> MakeNTU 2026 強茂企業獎 / Proposal A VoiceMotion  
> 硬體目標：PM32F407ZGT7 (Cortex-M4 @ 168 MHz, 1 MB Flash, 192 KB SRAM)  
> 工具鏈：arm-none-eabi-gcc + 手寫 Makefile  
> 版本：1.0 | 2026-04-16  
> 關聯文件：`proposals/proposal_A_VoiceMotion.md`、`docs/06_firmware/ADR.md`

---

## 1. 系統範圍

VoiceMotion firmware 完整負責以下功能鏈：

```
麥克風 (J19) → I²S2 DMA → 音訊 ring buffer
    → MFCC（CMSIS-DSP）
    → DS-CNN 推理（TFLM + CMSIS-NN）
    → 關鍵字分類（GRASP / RELEASE / POINT / STOP / DEMO）
    → 5× PWM 輸出 → 5× PM30225V → 5× B1044 馬達
    → LCD 狀態 + RGB LED + SD 卡 log
```

> ⚠ **2026-05-09 修正**：原系統範圍含 `WM8978 喇叭回饋（WAV 播放）`，但實機沒有喇叭（只有 PZ1 蜂鳴器 + J20 EAR_JACK 3.5mm 耳機孔），且 demo 不需要聲音回饋。已從系統範圍移除（連帶 §5 模組樹的 `audio_playback.c`、§7 狀態機的 WAV 播放節點、§11 M5 milestone 的「喇叭」項都跟著刪）。WM8978 codec 仍保留輸入路徑（mic → I²S2 RX → ring buffer），M2 acceptance 改用 J20 EAR_JACK 戴耳機驗。

**不在此 SDD 範圍內**：
- PM30225V firmware 本身（閉源 lib，只能改 `MC_Parameter_M0.h` + `config.h`）
- 機構設計（見 `proposals/dexterous_hand_research.md`）
- KWS 模型訓練（見 §9 訓練規格）

---

## 2. 原始碼目錄結構

```
src/controller/
├── Makefile                        ← GCC 建構系統（見 §8）
├── app/
│   ├── main.c                      ← 系統初始化 + super loop
│   └── ptalk.c / ptalk.h           ← Push-to-Talk 狀態機（見 §5）
├── audio/
│   ├── audio_capture.c / .h        ← I²S2 DMA → ring buffer 管理
│   └── mfcc.c / .h                 ← CMSIS-DSP MFCC pipeline
│       (audio_playback.c / .h 已移除 — 沒喇叭，§1 已刪該範圍)
├── ai/
│   ├── kws_engine.c / .h           ← KWS 執行協調器
│   ├── tflm_wrapper.c / .h         ← TensorFlow Lite Micro 初始化 / invoke
│   └── model/
│       └── model_kws.c             ← 自動生成：xxd -i model.tflite > model_kws.c
├── control/
│   ├── hand_control.c / .h         ← KWS label → 馬達命令映射
│   └── finger_motion.c / .h        ← 單指 PWM 輪廓（速度斜坡 + 持續時間）
├── driver/
│   ├── pwm_motor.c / .h            ← TIM3 (CH1-4) + TIM2 (CH1) PWM 初始化 + duty 更新
│   └── uart_telemetry.c / .h       ← PM30225V UART RX 遙測解析（可選）
├── ui/
│   ├── lcd_display.c / .h          ← FSMC LCD 狀態顯示 + 節能計數器
│   ├── led_status.c / .h           ← RGB LED 狀態機
│   └── sd_logger.c / .h            ← SD 卡命令 log（時間戳 + label + 置信度）
└── bsp/
    ├── bsp_clock.c / .h            ← 168 MHz + PLLI2S 時鐘初始化
    ├── bsp_wm8978.c / .h           ← 複製自 vendor pack，改為 16 kHz ring buffer 模式
    ├── bsp_spiflash.c / .h         ← W25Q128 WAV 儲存讀取
    └── bsp_gpio.c / .h             ← SW1、RGB LED、GPIO init
```

---

## 3. 腳位分配表

> ⚠ 帶 `[V]` 的已從電路圖 / 規格書驗證；帶 `[C]` 的需要在開工前對照 PM32F407 user manual AF table 再次確認。

### 3.1 音訊（WM8978 I²S2）

| 訊號 | PM32F407 腳 | 狀態 | 跳線 |
|---|---|---|---|
| I²S2_WS (LRCK) | PB12 | `[V]` | J88 需閉合 |
| I²S2_CK (BCLK) | PB13 | `[V]` | J93 需閉合 |
| I²S2_SD (DACDAT) | PB15 | `[V]` | J90 需閉合 |
| I²S2_EXT_SD (ADCDAT) | PB14 | `[V]` | 直接連 |
| I²S2_MCK | PC6 | `[V]` | J94 需閉合 |
| WM8978 I²C SCL | PB8 | `[V]` | — |
| WM8978 I²C SDA | PB9 | `[V]` | — |

> ⚠ **比賽前必查**：J88 / J90 / J93 / J94 四個跳線是否已閉合，否則 I²S 訊號完全斷開。

### 3.2 Push-to-Talk 按鈕

> ⚠ **2026-05-09 修正**：原本指派的 SW1 = PA0/WKUP **已被 §3.3 的 PWM 5 (TIM2_CH1) 佔用**（依 `docs/06_firmware/wiring_master_to_slaves.md` 隊伍正式接線版本）。PTT 改用 SW3 = PC13/TAMPER，硬體去抖（R196=4.7K 上拉 + C96=100nF）已內建，跟 §3.3 / §3.4 / §3.1 全部不衝突。

| 訊號 | 腳位 | 狀態 | 備注 |
|---|---|---|---|
| SW3（Push-to-Talk）| PC13 / TAMPER | `[V]` | 低電平有效，EVB 已內建 4.7K 上拉 + 100nF debounce + ESD。EXTI13 中斷觸發 |

> 軟體層：`logic/ptalk.c` 是 pure logic 不綁 pin，pin 號只在 `app/main.c` 的 GPIO/EXTI init 時用到。換 pin 不用改 logic 模組。

### 3.3 速度控制輸出 → PM30225V（5 路，走 VSP 類比模式）

> ⚠ **2026-05-09 修正（v3）**：之前的 v2 用 TIM1 (PE9–PE14) + TIM3_CH1 (PA6) 是設計階段預判。隊伍實際接線（`docs/06_firmware/wiring_master_to_slaves.md`）落在 **TIM3_CH1–CH4 + TIM2_CH1**，因為：
> - TIM3 一顆 timer 4 channel 一次到位，省得 TIM1 + TIM3 兩顆 timer 同步
> - 第 5 路改用 TIM2_CH1 (PA0) — 跟原本 SW1 PTT 衝突，**PTT 已遷移到 SW3/PC13（見 §3.2）**
> - 不需要 TIM1 advanced timer 的死區/互補 PWM 功能 — Slave 已內建三相驅動，Master 只送類比速度命令
>
> 控制鏈：PM32F407 PWM (20 kHz duty 0–100%) → 板外 RC 低通 (1 kΩ + 10 µF) → DC 電壓 0–3.3 V → KXB → PM30225V 內 ADC 讀為 VSP 類比速度命令。

| 馬達 | Slave # | PM32F407 TIM Channel | PM32F407 腳 | AF | 板外 RC 濾波 | 狀態 |
|---|---|---|---|---|---|---|
| 1（拇指）| Slave 1 | TIM3_CH1 | PA6 | AF2 | 1 kΩ + 10 µF | `[V]` 隊伍接線版本 |
| 2（食指）| Slave 2 | TIM3_CH2 | PA7 | AF2 | 1 kΩ + 10 µF | `[V]` |
| 3（中指）| Slave 3 | TIM3_CH3 | PB0 | AF2 | 1 kΩ + 10 µF | `[V]` |
| 4（無名指）| Slave 4 | TIM3_CH4 | PB1 | AF2 | 1 kΩ + 10 µF | `[V]` |
| 5（小指）| Slave 5 | TIM2_CH1 | PA0 | AF1 | 1 kΩ + 10 µF | `[V]` |

Slave 端進 PM30225V `PA0 / AIN5（VSP 類比入）`，所有 5 顆 Slave 都跑 vendor `DEMO1-電壓控制模式` 的 `P_CONTROL_VSP` mode（`Vqcmd = 0–16000` ↔ 輸出電壓 0–100%）。

> ⚠ **每顆 Slave 出貨前要單獨校正編碼器 offset** — 跟著 vendor `DEMO1-電壓控制模式.pdf` p.4–7 跑：先 `P_MOTOR_THETA_CALIBR_EN=1` 編譯/燒/debug 讀 `gS_Motor.mS_Ctr.unTheta_offset` → 寫回 `app_sub.h` 的 `THETA_OFFSET` → 改回 `=0` 重編重燒。**5 顆要 5 份不同 binary**。整個流程**必須用 J-Link + Keil**。
>
> ⚠ **Slave 5 / PA0 的 §3.2 vs §3.3 衝突**：v2 之前 SW1 (PA0) = PTT，現在 PA0 改作 TIM2_CH1 PWM 輸出。PTT 必須改 SW3/PC13，硬體鏈不衝突。

> **已排除的替代路徑**：
> - **P_CONTROL_DUTY（PM30225V 直接吃 PWM）**：vendor sample 的 `Capture_Init()`（`APP/C/user_app_sub.c:131`）把 PWM 捕捉綁在 PA7 / AF2。但 schematic 指出 Slave 側 PA7 net = `SPI_CS`，是編碼器 SPI chip-select。啟用 P_CONTROL_DUTY 會**廢掉 MA600 encoder**，不可行。
> - **TIM1 advanced timer**：v2 用過，但需要兩顆 timer 同步且 PE9-14 與 LCD/Eth 部分腳衝突。v3 改 TIM3 + TIM2 後省一顆 timer 又能對齊隊伍接線。

### 3.4 UART 單向遙測（5 路，Slave → Master）

> ⚠ **2026-05-09 修正（v3）**：之前 v2 把 UART 標 Phase 2 「等 KWS 跑通再說」。隊伍實際接線（`docs/06_firmware/wiring_master_to_slaves.md`）已把 5 路 UART RX 拉好，**必須跟 §3.3 同期啟用**。Slave 不再純跑 vendor DEMO1，需要再加 USART1_TX 輸出回 telemetry — 詳見下方 Slave 改動清單。

控制流程是**單向不對稱**：
- Master → Slave：5 路 PWM 經 RC → DC → VSP 類比（§3.3，命令通道）
- Slave → Master：5 路 UART TX-only（本節，遙測通道）

Master 永遠不透過 UART 發指令給 Slave，UART 只接收 Slave 回來的狀態（rpm、Iq、eFSM、alarm code 等）。

| Slave # | PM32F407 端 UART | PM32F407 腳（RX）| Slave 端 UART | 狀態 |
|---|---|---|---|---|
| 1 | USART2_RX | PA3 | PM30225V USART1_TX (PA0/AF1) | `[V]` |
| 2 | USART3_RX | PB11 | PM30225V USART1_TX (PA0/AF1) | `[V]` |
| 3 | UART4_RX | PC11 | PM30225V USART1_TX (PA0/AF1) | `[V]` |
| 4 | UART5_RX | PD2 | PM30225V USART1_TX (PA0/AF1) | `[V]` |
| 5 | USART6_RX | PC7 | PM30225V USART1_TX (PA0/AF1) | `[V]` |

> ⚠ **Slave 端 PA0 衝突警告**：Slave PM30225V 的 PA0 同時是 (a) VSP 類比輸入（§3.3 速度命令）和 (b) USART1_TX 輸出（本節遙測）。PA0 物理上**只能做一件事**。
>
> **解法**：vendor DEMO1 sample 預設 PA0 = AIN5 類比模式（VSP）。要同時跑 UART_TX 必須改 sample，把 PA0 重映射成 AF1 USART1_TX，**並把 VSP 改用其他 ADC channel** — 例如 PA1 = AIN6 也可以做 VSP 入。整套修改：
> 1. `APP/H/user_app_sub.h`：`P_CONTROL_MODE` 維持 `P_CONTROL_VSP`，但把 ADC channel 從 AIN5 改 AIN6
> 2. `APP/H/config.h`：對應 ADC channel buffer index 修正
> 3. PA0 GPIO init：mode=AF1，AF=USART1
> 4. Sample 加 USART1 init + Tx-only DMA + 自訂 telemetry packet 編碼（搭配既有 `logic/telemetry_packet.c`）
> 5. KXB EVB 接線：Slave PA0 線（telemetry TX）+ Slave PA1 線（VSP 類比入）+ GND 共地（3 條線）
>
> ⚠ 整個 Slave 改動**每一顆都要重編重燒**（5 份 binary），且**只能用 Keil + J-Link**。

| 共同接線 | 說明 |
|---|---|
| GND | Master ↔ 所有 5 顆 Slave 共地，**必要**，否則 UART 訊號會嚴重失真 |
| 12 V VIN | 每顆 Slave 獨立電源 |
| 3.3 V VDD | 每顆 Slave 獨立邏輯供電 |

### 3.5 其他 HMI

| 功能 | 腳位 | 狀態 |
|---|---|---|
| RGB LED Red | 查 `m4_evb_sheet10_hmi.md` | `[C]` |
| RGB LED Green | 查 `m4_evb_sheet10_hmi.md` | `[C]` |
| RGB LED Blue | 查 `m4_evb_sheet10_hmi.md` | `[C]` |
| LCD（FSMC-8080）| PD0–PD15, PE0–PE10 | `[V]` 見 sheet06 |
| SD Card（SDIO）| PC8–PC12, PD2 | `[C]` 見 sheet08 |

---

## 4. 記憶體配置

### 4.1 Flash（0x08000000，1 MB = 1024 KB）

| 區段 | 大小 | 說明 |
|---|---|---|
| 啟動向量 + startup | ~1 KB | 固定 |
| 廠商 BSP + StdPeriph | ~50 KB | 直接複用 |
| TFLM runtime (GCC -O2) | ~25 KB | TensorFlow Lite Micro |
| DS-CNN int8 模型 | ~20 KB | `model_kws.c`（n_ds_blocks=4 / 32ch / Option A，實測 20.3 KB）|
| 主 firmware + CMSIS | ~50 KB | 含 MFCC、hand control 等 |
| WAV 回饋音檔（SPI Flash）| 不占 Flash | 存在 W25Q128 |
| **合計** | **~146 KB / 1024 KB** | **剩餘 878 KB** |

### 4.2 SRAM（0x20000000，192 KB）

| 區段 | 大小 | 變數名 | 說明 |
|---|---|---|---|
| 音訊 ring buffer | **32 KB** | `g_audio_ring[16000]` (int16_t) | 1 秒 16 kHz 16-bit |
| DMA 雙 buffer（I²S ISR 用）| 1 KB | `g_i2s_dma_buf[2][256]` | 每 ISR 填 ring |
| MFCC 浮點中間暫存 | 4 KB | 在 MFCC 函數內（stack）| FFT 暫存 |
| MFCC int8 特徵輸出 | 2 KB | `g_mfcc_features[40*49]` (int8_t) | 送入 TFLM |
| TFLM interpreter context | 4 KB | `g_tflm_ctx[]` | 靜態分配 |
| Tensor arena（激活層）| **32 KB** | `g_tensor_arena[32768]` | TFLM 運算記憶體（Option A 雲端報告值 31.98 KiB，非板上實測）|
| 主程式 stack | 8 KB | linker script | |
| BSP globals + LCD framebuf | ~25 KB | 各 BSP 模組 | |
| **合計** | **~108 KB / 192 KB** | **剩餘 84 KB** | |

> 進階：把 `g_tensor_arena` 與 8 顆馬達 PID 狀態用 `__attribute__((section(".ccmram")))`
> 卸到 64 KB CCM SRAM，剩餘 SRAM 升到 ~160 KB。詳見 `docs/06_firmware/system_resource_budget.md` §2 / §7 原則 2。

### 4.3 CCM SRAM（0x10000000，64 KB）

| 用途 | 說明 |
|---|---|
| MFCC float 暫存（可選）| 不可被 DMA 存取，但 CPU 速度最快 |
| 推理計算輔助 buffer | 若 tensor arena 放 CCM 可加速，但 TFLM 需確認支援 |

---

## 5. Push-to-Talk 狀態機

```
                    ┌─────────────────────┐
                    │        IDLE          │
                    │  LED: 綠             │
                    │  LCD: "Ready"        │
                    │  DMA: OFF            │
                    └──────┬──────────────┘
                           │ SW3 按下（PC13=0）
                           ▼
                    ┌─────────────────────┐
                    │      RECORDING       │
                    │  LED: 閃黃（250ms）  │
                    │  DMA: ON，填 ring   │
                    │  計時：最長 3 秒     │
                    └──────┬──────────────┘
                           │ SW1 放開 OR 超時 3s
                           ▼
                    ┌─────────────────────┐
                    │     PROCESSING       │
                    │  LED: 黃（常亮）     │
                    │  MFCC ~5ms (TBD)     │
                    │  TFLM invoke ~70ms   │
                    └──────┬──────────────┘
                      ┌────┴─────┐
               conf > 0.85    conf ≤ 0.85
                      │              │
                      ▼              ▼
               ┌──────────┐   ┌──────────────┐
               │ EXECUTING │   │    IDLE       │
               │ LED: 紅   │   │ LCD: Unknown  │
               │ PWM 控制  │   └──────────────┘
               │ LCD 更新  │
               │ SD log   │
               └────┬─────┘
                    │ 動作完成（time-based）
                    ▼
                   IDLE
```

### 狀態轉換表

| 當前狀態 | 事件 | 下一狀態 | 動作 |
|---|---|---|---|
| IDLE | SW1 按下 | RECORDING | 啟動 I²S2 DMA，LED 閃黃 |
| RECORDING | SW1 放開 | PROCESSING | 停 DMA，記錄實際錄音長度 |
| RECORDING | 超時 3 秒 | PROCESSING | 同上（取最後 1 秒）|
| PROCESSING | conf > 0.85 | EXECUTING | 執行對應馬達命令 |
| PROCESSING | conf ≤ 0.85 | IDLE | LCD 顯示 Unknown |
| EXECUTING | 動作完成 | IDLE | PWM=0，LED 轉綠 |

---

## 6. 模組介面規格

### 6.1 `audio_capture`

```c
/* 初始化 I²S2 DMA，ring buffer 清零 */
void audio_capture_init(void);

/* 啟動錄音（由 PTT 狀態機呼叫）*/
void audio_capture_start(void);

/* 停止錄音，回傳實際收集到的有效 samples 數（最多 16000）*/
uint16_t audio_capture_stop(void);

/* ISR callback（DMA half/full transfer）：由 bsp_wm8978 呼叫 */
void audio_capture_dma_callback(int16_t *half_buf, uint16_t len);

/* 讀取 ring buffer 最後 16000 samples 到輸出陣列 */
void audio_capture_get_last_second(int16_t *out_buf);

/* 外部可見 flag（DMA ISR 設定，主迴圈清除）*/
extern volatile uint8_t g_audio_new_data;
```

### 6.2 `mfcc`

```c
/*
 * 輸入：16-bit PCM 1 秒音訊（16000 samples）
 * 輸出：40×49 int8 MFCC 特徵（column-major，TFLM 輸入格式）
 * 執行時間：~12 ms @ 168 MHz
 */
void mfcc_compute(const int16_t *pcm_in, int8_t *features_out);

/* 內部使用 CMSIS-DSP arm_rfft_fast_instance_f32 */
```

> **Implementation note (M3 landed 2026-05-09)**: actual signatures landed
> at `src/controller/ai/mfcc.{c,h}` (see `src/controller/ai/MFCC_PORTING.md`)
> are float32-throughout, with int8 quantisation pushed into the TFLM
> wrapper:
>
> ```c
> typedef float mfcc_features_t[40][49];
> void mfcc_compute    (const float   *audio_in, mfcc_features_t out);
> void mfcc_compute_i16(const int16_t *pcm_in,   mfcc_features_t out);  /* avoids 64 KB float intermediate */
> ```
>
> The float-output design lets `confidence_from_int8_softmax()` (Phase 4
> module) own the int8 boundary at the TFLM-output side, not the input
> side — keeps the firmware's only quant-arithmetic in one place.
> 5 deterministic-signal goldens + a numpy mirror test
> (`tests/python/test_mfcc_c_mirror.py`, 5/5 PASS) lock the algorithm
> to `voicemotion_kws.config` to within 5e-3 max abs.

### 6.3 `kws_engine`

```c
typedef enum {
    KWS_LABEL_GRASP   = 0,
    KWS_LABEL_RELEASE = 1,
    KWS_LABEL_POINT   = 2,
    KWS_LABEL_STOP    = 3,
    KWS_LABEL_DEMO    = 4,
    KWS_LABEL_SILENCE = 5,
    KWS_LABEL_UNKNOWN = 6,
} kws_label_t;

typedef struct {
    kws_label_t label;
    float       confidence;   /* softmax 輸出最大值，0.0~1.0 */
} kws_result_t;

/* 一次性 init（在 main() 最開始呼叫）*/
void kws_engine_init(void);

/* Implementation note (M3 landed 2026-05-09): the actual return type
 * landed in `src/controller/ai/kws_engine.h` as `kws_decision_t` (defined
 * in `src/controller/logic/confidence.h`, Phase 4 module), NOT
 * `kws_result_t` from this design draft. The decision struct stores
 * `confidence_q8` as uint8 Q8 instead of float — preserves all the bits
 * the int8 softmax produces, lets the PTT state machine compare against
 * `KWS_CONFIDENCE_THRESHOLD_Q8 = 217` (= round(0.85 * 255)) without any
 * floating-point arithmetic on the hot path. The kws_label_t enum order
 * is preserved exactly. */

/*
 * 輸入：MFCC int8 特徵陣列（40×49）
 * 輸出：分類結果（label + confidence）
 * 執行時間：~70 ms（Option A 雲端估算，非板上實測，含 TFLM invoke；見 docs/06_firmware/kws_benchmarks.md #2）
 */
kws_result_t kws_engine_run(const int8_t *mfcc_features);
```

### 6.4 `pwm_motor`

> **實作 landed 2026-05-09** at `src/controller/bsp/pwm_motor.{c,h}`，bring-up firmware 在 `src/controller/pwm_smoke/`。腳位以 `docs/06_firmware/wiring_master_to_slaves.md` §1 為準（**TIM3_CH1-4 + TIM2_CH1**），下方早期草稿提到的 TIM1+TIM3 已被 wiring doc 取代——TIM1 在 SDD §3.1 已挪做高級 timer 的保留用途。

```c
/* 初始化 TIM3（CH1–4 → PA6/PA7/PB0/PB1）+ TIM2（CH1 → PA0），20 kHz，duty=0 */
void pwm_motor_init(void);

/*
 * motor_id: 0–4（對應 5 顆手指馬達；超出範圍靜默忽略）
 * duty_pct: 0–100（百分比，>100 自動 clamp，0=停止，100=全速）
 */
void pwm_motor_set_duty(uint8_t motor_id, uint8_t duty_pct);

/* 全部馬達緊急停止（PWM=0；timer 持續跑，下一個 set_duty 即時生效）*/
void pwm_motor_stop_all(void);
```

### 6.5 `hand_control`

```c
/* 根據 KWS label 執行對應的手指動作序列 */
void hand_control_execute(kws_label_t label);

/* 查詢當前動作是否已完成（time-based）*/
uint8_t hand_control_is_done(void);

/* 內部命令定義（傳遞給 finger_motion）*/
typedef struct {
    uint8_t motor_id;
    uint8_t target_duty;   /* 0=停止，50=慢速，100=快速 */
    uint16_t duration_ms;  /* 持續多少 ms 後停止 */
} finger_cmd_t;
```

### 6.6 `lcd_display`

```c
/* 初始化 LCD（FSMC-8080，複用廠商 BSP）*/
void lcd_init(void);

/* 更新主狀態區（狀態文字 + label + 置信度）*/
void lcd_update_status(const char *state, kws_label_t label, float conf);

/* 更新節能計數區（累計節省 W·s）*/
void lcd_update_energy(uint32_t motor_run_ms, float power_watt);

/* 每 100 ms 呼叫一次（在主迴圈計時刷新）*/
void lcd_tick_100ms(void);
```

---

## 7. 主迴圈結構

```c
int main(void) {
    /* --- 初始化（順序不可交換）--- */
    bsp_clock_init();               // 168 MHz + PLLI2S
    bsp_gpio_init();                // SW1、LED、其他 GPIO
    bsp_wm8978_init();              // I²S2 DMA，16 kHz，但 DMA 暫不啟動
    pwm_motor_init();               // TIM1/TIM3，duty=0
    lcd_init();
    bsp_spiflash_init();
    sd_logger_init();
    kws_engine_init();              // TFLM + 載入模型（最慢，約 100ms）
    ptalk_init();                   // PTT 狀態機 reset

    lcd_update_status("VoiceMotion Ready", KWS_LABEL_UNKNOWN, 0);
    led_set(LED_GREEN);

    /* --- Super Loop --- */
    while (1) {
        /* 1. 處理 PTT 狀態機（每迴圈，< 0.1µs）*/
        ptalk_tick();

        /* 2. 若 PTT 剛轉入 PROCESSING 狀態 */
        if (ptalk_state_changed_to_processing()) {
            int16_t pcm[16000];
            audio_capture_get_last_second(pcm);

            int8_t features[40 * 49];
            mfcc_compute(pcm, features);           /* ~5 ms estimated, TBD per system_resource_budget.md §5 */

            kws_result_t r = kws_engine_run(features); /* 69.7 ms：雲端估算，非板上實測（Option A, kws_benchmarks.md #2） */

            if (r.confidence > 0.85f &&
                r.label != KWS_LABEL_SILENCE &&
                r.label != KWS_LABEL_UNKNOWN) {
                ptalk_enter_executing();
                hand_control_execute(r.label);
                sd_logger_write(r.label, r.confidence);
            } else {
                ptalk_enter_idle();
                lcd_update_status("Unknown", r.label, r.confidence);
            }
        }

        /* 3. 若 EXECUTING 完成 → 回 IDLE */
        if (ptalk_is_executing() && hand_control_is_done()) {
            pwm_motor_stop_all();
            ptalk_enter_idle();
            lcd_update_status("Ready", KWS_LABEL_UNKNOWN, 0);
            led_set(LED_GREEN);
        }

        /* 4. 每 100 ms：LCD 節能計數刷新
         *    注意：步驟 2 的 KWS 推論會阻塞 main loop ~70 ms（雲端估算），
         *    這個 tick 因此會被推遲一次（最遲 ~170 ms）。視覺上無感，可接受。
         *    若要完全消除抖動，把 KWS 推論放低優先 RTOS task 即可。
         */
        if (tick_100ms_elapsed()) {
            uint32_t run_ms = hand_control_total_run_ms();
            lcd_update_energy(run_ms, 36.6f);  /* 5 顆 × 7.32W */
        }

        /* 5. UART 遙測（Phase 2，先空著）*/
        // uart_telemetry_poll();
    }
}
```

---

## 8. 建構系統（Makefile 關鍵段落）

```makefile
# =====================================================================
# 工具鏈設定
# =====================================================================
CC      = arm-none-eabi-gcc
AS      = arm-none-eabi-as
LD      = arm-none-eabi-gcc
OBJCOPY = arm-none-eabi-objcopy
SIZE    = arm-none-eabi-size

# =====================================================================
# CPU / FPU 旗標（缺一不可）
# =====================================================================
CPU_FLAGS  = -mcpu=cortex-m4 -mthumb
FPU_FLAGS  = -mfpu=fpv4-sp-d16 -mfloat-abi=hard
ARCH_FLAGS = $(CPU_FLAGS) $(FPU_FLAGS)

# =====================================================================
# 編譯最佳化（TFLM + CMSIS-NN 效能必要）
# =====================================================================
OPT_FLAGS = -O2 -ffunction-sections -fdata-sections

# =====================================================================
# 前置處理器定義
# =====================================================================
DEFS  = -DARM_MATH_CM4
DEFS += -D__FPU_PRESENT=1
DEFS += -DPM32F407xx                    # 廠商 BSP 識別 MCU 型號
DEFS += -DUSE_STDPERIPH_DRIVER          # 廠商 StdPeriph 模式

# =====================================================================
# 包含路徑（視實際目錄調整）
# =====================================================================
INC  = -Ibsp -Iapp -Iaudio -Iai -Icontrol -Idriver -Iui
INC += -I../../../vendor/PM32F407_pack/Libraries/PM32F4xx_StdPeriphDriver/inc
INC += -I../../../vendor/PM32F407_pack/Libraries/CMSIS/Include
INC += -Iai/tflm/include                # TFLM headers

# =====================================================================
# 完整 CFLAGS
# =====================================================================
CFLAGS = $(ARCH_FLAGS) $(OPT_FLAGS) $(DEFS) $(INC)
CFLAGS += -Wall -Wextra -std=c11

# =====================================================================
# 連結旗標
# =====================================================================
LDFLAGS  = $(ARCH_FLAGS)
LDFLAGS += -Wl,--gc-sections
LDFLAGS += -Wl,-Map=$(TARGET).map
LDFLAGS += -T pm32f407_flash.ld         # linker script（從廠商 BSP 複製修改）
LDFLAGS += -lm                           # libm（CMSIS-DSP 需要）

# =====================================================================
# 模型嵌入（xxd 生成 C 陣列）
# =====================================================================
ai/model/model_kws.c: model.tflite
	xxd -i $< > $@
	sed -i 's/unsigned char/const uint8_t/g' $@
	sed -i 's/unsigned int/const uint32_t/g' $@

# =====================================================================
# 燒錄目標
# =====================================================================
flash: $(TARGET).hex
	JLinkExe -device PM32F407ZGT7 -if SWD -speed 5000 \
	         -CommandFile flash.jlink

.PHONY: clean flash
```

**Linker Script 關鍵段落（pm32f407_flash.ld）**：

```ld
MEMORY {
    FLASH  (rx)  : ORIGIN = 0x08000000, LENGTH = 1024K
    SRAM   (rwx) : ORIGIN = 0x20000000, LENGTH = 192K
    CCMRAM (rwx) : ORIGIN = 0x10000000, LENGTH = 64K
}

/* tensor arena 放在普通 SRAM（DMA 可存取）*/
/* MFCC float 暫存可視情況放 CCMRAM 加速 */
```

---

## 9. KWS 模型訓練規格

### 9.1 資料集要求

| 項目 | 規格 |
|---|---|
| 目標詞彙 | GRASP / RELEASE / POINT / STOP / DEMO（英文）|
| 每詞錄音數 | 每詞 ≥ 600 句（含不同距離、角度、語速）|
| Silence / Unknown 類 | ≥ 500 句 + Google Speech Commands v2 背景噪聲 |
| 格式 | 16 kHz，16-bit，mono，1 秒 WAV |
| 訓練時加入的噪聲增強 | 混入比賽場地錄音（SNR -5 ~ +10 dB）|

### 9.2 MFCC 設定（必須與推理端一致）

| 參數 | 值 |
|---|---|
| 取樣率 | 16,000 Hz |
| 幀長 | 25 ms（400 samples）|
| 幀移 | 20 ms（320 samples）|
| 幀數 | 49（覆蓋 ~1 秒）|
| Mel bins | 40 |
| FFT 長度 | 512 |
| 特徵形狀 | [40, 49, 1]（CHW 格式）|
| 量化 | float32 → int8（-128~127，zero-point=0）|

### 9.3 模型規格

| 項目 | 值 |
|---|---|
| 架構 | DS-CNN（Depthwise Separable CNN）|
| 輸入 | [1, 40, 49, 1] int8 |
| 輸出 | [1, 6] int8（GRASP/RELEASE/POINT/STOP/DEMO/silence）|
| 參數量 | 7,366（int8 量化後 20.3 KB；test acc 99.33%；2026-05-04 Option A）|
| 訓練框架 | PyTorch（或 Edge Impulse 備案）|
| 匯出格式 | `.tflite`（int8 全量化）|
| 板上精度目標 | ≥ 95%（validation set，push-to-talk 場景）|

### 9.4 量化指令參考

```python
# TFLite int8 全量化
converter = tf.lite.TFLiteConverter.from_keras_model(model)
converter.optimizations = [tf.lite.Optimize.DEFAULT]
converter.representative_dataset = representative_dataset_gen
converter.target_spec.supported_ops = [tf.lite.OpsSet.TFLITE_BUILTINS_INT8]
converter.inference_input_type  = tf.int8
converter.inference_output_type = tf.int8
tflite_model = converter.convert()
open("model.tflite", "wb").write(tflite_model)
```

---

## 10. PM30225V 控制介面規格

> 詳見 ADR-003。以下是 PM32F407 側需要提供的訊號規格。

### 10.1 VSP 類比輸入規格（PM30225V 預設 P_CONTROL_VSP 模式）

**Primary source evidence**（`vendor/PM30225_pack/PM30225/PM30225V_0405BH_2R_Sample/`）：
- `APP/H/user_app_sub.h:26` — `#define P_CONTROL_MODE  P_CONTROL_VSP`（原廠預設值）
- `APP/H/user_app_sub.h:38-40` — 電壓門檻常數
- `APP/H/config.h:30` — `#define ADC0_VSP_CHANNEL  (ADC_CHANNEL_4)`
- `BSP_DRV/inc/board.h:54` — `#define AIN5  VSP_CH_BUFFER`

| 參數 | 值 | 說明 |
|---|---|---|
| 輸入型態 | **類比電壓 DC** | 不是 PWM；是 slow-moving DC voltage |
| 接入 KXB 腳位 | **P1 Pin 2** | silk 印 `UART1_TX`（誤導）；實際是 chip PA0 / AIN5 |
| ADC 通道 | `ADC_CHANNEL_4`（DMA buffer idx 3）| — |
| 停止門檻 | **< 0.2 V** | `P_VSP_STOP` |
| 啟動門檻 | **0.5 V** | `P_VSP_START`，低於此視為停 |
| 滿速電壓 | **4.5 V** | `P_VSP_MAX`，高於此不增速 |
| 3.3 V 軌道可達範圍 | ~70% 滿速 | `(3.3-0.5)/(4.5-0.5) = 70%` |

**訊號生成（PM32F407 → KXB）**：20 kHz PWM → 1 kΩ 串電阻 → 10 µF 對地電容 → P1 Pin 2。RC τ = 10 ms ≫ PWM 週期 50 µs，輸出乾淨 DC。

| PM32F407 PWM duty | RC 輸出 DC | 馬達行為 |
|---|---|---|
| 0% | 0 V | 停（< 0.2 V STOP 門檻）|
| 15% | 0.50 V | 啟動門檻 |
| 50% | 1.65 V | 中速 |
| 100% | 3.3 V | 最快可達（~70% 機械滿速）|

> ⚠ **必做校準**（M1 里程碑前）：對單顆馬達掃 PWM duty 0–100%，量測輸出軸轉速，建立 duty → rpm 映射表（5 點校準即可）。若 70% 滿速不足（實測後判斷），可選：  
> (a) 改用 PM32F407 DAC1 (PA4) 或 DAC2 (PA5)，但只有 2 軌可用；  
> (b) 加 1 顆 op-amp（LM358 / MCP6002）升壓到 0.5–4.5 V 全段；  
> (c) 直接接受 70%（MakeNTU 手部 demo 大概率夠用）。

### 10.2 UART 遙測格式（PM30225V → PM32F407，Phase 2，需先改 vendor sample）

⚠ **先決條件（見 §3.4）**：vendor sample 預設**完全沒啟用 UART**。以下 frame 格式是**未來目標規格**，要真正生效必須先改 sample 重燒 PM30225V。啟用後必失去 §10.1 VSP 類比控制（PA0 同時只能做一件事）。

```
Frame:  [0xAA][Ibus_H][Ibus_L][SPD_H][SPD_L][XOR]
  Ibus: gS_Motor.mS_Ctr.unIbus（ADC 電流，~0~4095 counts）
  SPD:  ABS(LIB_OB_MOTOR_SPD)（轉速，rpm 出力軸）
  XOR:  Ibus_H ^ Ibus_L ^ SPD_H ^ SPD_L
週期:    每 10 ms 一次
波特率:  115200, 8N1
物理路徑: PM30225V PA0（需重配為 USART1_TX AF1）→ KXB P1 Pin 2 → 跳線 → PM32F407 UART4_RX (PC11)
```

---

## 11. 開發里程碑與驗收標準

| 里程碑 | 截止日 | 驗收標準 | 相關模組 |
|---|---|---|---|
| **M0：GCC 工具鏈** | **4/17** | `hello.elf` 在 PM32F407 燒錄成功，串口印 "Hello" | `Makefile`, `bsp_clock.c` |
| **M1：PWM → 馬達轉動** | 4/19 | 單顆 B1044 在 duty=50% 下穩定轉動 | `pwm_motor.c`, `finger_motion.c` |
| **M2：WM8978 收音** | 4/21 | 麥克風收音 loop-back 到 **J20 EAR_JACK 耳機**（戴耳機聽自己回授清晰無雜音）| `bsp_wm8978.c`, `audio_capture.c` |
| **M3：MFCC + 推理** | 4/24 | 板上推理印出正確 label（≥3 詞正確）| `mfcc.c`, `tflm_wrapper.c`, `kws_engine.c` |
| **M4：全鏈路** | 4/26 | 說 GRASP → 馬達轉動；說 STOP → 停止 | 全部模組整合 |
| **M5：LCD 顯示**（原「喇叭 + LCD」，喇叭部分已刪）| 4/28 | LCD 顯示 label + 置信度 | `lcd_display.c` |
| **M6：機構組裝** | 5/4 | 3–5 指完整靈巧手組裝，5 指可獨立動作 | 機構 |
| **M7：可靠度** | 5/4 | 連續 20 次 demo，成功率 ≥ 19/20 | Push-to-talk + 整合 |
| **M8：Demo 排練** | 5/7 | 3 分鐘 demo 腳本無 bug 跑 30 次 | 全系統 |

---

## 12. 已知風險與降級計畫

| 風險 | 觸發條件 | 降級方案 |
|---|---|---|
| GCC 工具鏈 4/17 未驗通 | Makefile / LD script 問題 | 換 OpenOCD + VSCode + CMake |
| WM8978 I²S DMA 不穩定 | 跳線問題 or PLLI2S 設定錯誤 | ADC 直接接麥克風（PA1，精度低但可用）|
| KWS 準確率 < 90% | 訓練資料不足 or 噪聲增強不夠 | 減至 3 詞（GRASP / RELEASE / STOP）|
| 機構 5 指做不完 | 3D 列印時間不足 | 3 指（拇 + 食 + 中）；故事不變 |
| TIM8_CH1 pin 衝突確認後仍有問題 | AF table 確認 | 已改為 TIM3_CH1 PA6（ADR-003 已處理）|

---

*文件版本：1.1 | 2026-04-22 | **重大修正**：§3.3 / §3.4 / §10.1 / §10.2 依原廠 vendor sample V-variant primary source（`APP/H/user_app_sub.h` + `config.h` + `board.h` + `APP/C/user_app_sub.c`）全面改寫。關鍵事實更正：①原廠預設不是 P_CONTROL_DUTY PWM，是 P_CONTROL_VSP 類比電壓；②控制入口是 P1 Pin 2（silk 誤導性地印 UART1_TX），不是 Pin 3；③vendor sample 完全沒啟用 UART，走 UART 路徑需改 sample 重燒；④P_CONTROL_DUTY 模式的 PWM 捕捉腳 PA7 和 encoder SPI_CS 衝突，不可行。*

*文件版本：1.0 | 2026-04-16 | 初版：完整模組分解、腳位表、狀態機、介面規格、記憶體配置、里程碑驗收標準*
