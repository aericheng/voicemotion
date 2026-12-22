# Architecture Decision Records — VoiceMotion Firmware

> MakeNTU 2026 強茂企業獎 / Proposal A VoiceMotion  
> 對象：PM32F407 主控 firmware 開發團隊  
> 格式：每條 ADR = 狀態 / 背景 / 決策 / 後果  
> 版本：1.0 | 2026-04-16

---

## ADR-001：使用 GCC arm-none-eabi 而非 Keil MDK-Lite ARMCC

**狀態**：`ACCEPTED`（4/17 前必須驗通，為所有後續開發的硬性前提）

**背景**

| 比較項目 | Keil MDK-Lite (ARMCC v5) | GCC arm-none-eabi |
|---|---|---|
| Code size 上限 | **32 KB**（Lite 授權限制）| 無限制（1 MB Flash）|
| TFLM runtime | ~25 KB → 超限 | ~25 KB → 可行 |
| DS-CNN int8 模型 | 再 +20 KB → 嚴重超限 | +20 KB → 總 ~145 KB，沒問題 |
| 廠商 BSP 相容性 | 原生相容 | 需移除 ARMCC pragma，加 __attribute__ |

**決策**

使用 `arm-none-eabi-gcc` 搭配手寫 Makefile 建構整個 PM32F407 firmware。Keil µVision 5 仍作為燒錄與除錯前端（OpenOCD 備案）。

PM30225V firmware 維持用 Keil/ARMCC（封閉 `.lib` 的 ABI 鎖定於 ARMCC，不可更換）。

**後果**

- 需要在 Linux / Windows 驗通 GCC 工具鏈（截止 **4/17**）
- 廠商 BSP 中的 ARMCC pragma（`#pragma anon_unions` 等）需逐一改為 GCC 等效
- 優化旗標 `-O2 -mfpu=fpv4-sp-d16 -mfloat-abi=hard` 是 TFLM 效能的基礎，**不能省略**

---

## ADR-002：Push-to-Talk 取代 Always-On KWS

**狀態**：`ACCEPTED`

**背景**

比賽場地同時有 10+ 組 demo，環境噪聲接近 0 dB SNR。Always-on KWS 在此環境下的估算誤觸率為數次 / 分鐘，會讓手指在 demo 中隨機亂動，嚴重影響展示效果。

**決策**

以 **SW3（PC13 / TAMPER）** 作為錄音觸發：
```
按住 SW3 → I²S2 DMA 開始錄音 → LED 閃黃
放開 SW3 → 停止錄音 → 立即觸發 MFCC + 推理
```
系統在 `IDLE` 狀態時，I²S2 DMA 完全停止，CPU 不做任何 AI 計算。

> ⚠ **2026-05-09 修正**：原指派的 SW1 (PA0 / WKUP) 已被 SDD §3.3 第 5 路 PWM (TIM2_CH1) 佔用，詳見 SDD §3.2。本 ADR 的決策（PTT 取代 always-on）未變，只是 pin 號從 SW1/PA0 遷移到 SW3/PC13。`logic/ptalk.c` 是 pure logic 不綁 pin，pin 切換只在 `app/main.c` GPIO/EXTI init 動到。

**後果**

- 使用者體驗：需要按鈕動作，比 always-on 多一步
- 正面影響：會場完全不誤觸、節省 I²S2 和 CMSIS 計算功耗
- Demo 說明：「PTT 是工廠/手術室標準做法，不是缺陷」（已加入 Q&A 腳本）

---

## ADR-003：PM32F407 以 PWM 訊號控制 PM30225V（不使用 UART 命令協議）

**狀態**：`ACCEPTED`

**背景**

深度審查廠商 sample code 後確認：`app.c` 的 `TaskScheduler()` 與 `user_app_sub.c` 中**沒有任何 UART 命令接收迴圈**。PM30225V 只支援兩種控制輸入：

| 模式 | 巨集 | 控制訊號 |
|---|---|---|
| P_CONTROL_VSP | 類比電壓模式 | KXB EVB P1 Pin2（PA0 ADC）|
| P_CONTROL_DUTY | PWM 捕捉模式 | KXB EVB P1 Pin3（PA1 TIM capture）|

PM32F407 只有 2 個 DAC 通道，無法同時驅動 5 顆馬達的 VSP。

**決策**

採用 **P_CONTROL_DUTY**：PM32F407 輸出 5 路 PWM（20 kHz），每路接到對應 KXB EVB 的 PA1 腳。PM30225V 內部 ATU 捕捉 PWM duty → 換算目標速度。

UART 仍用於 PM30225V **→ PM32F407 的單向遙測**（速度 + 電流 TX，每 10 ms），約 30 行自訂 code 加在 `UserControlMode()` 中（**僅 TX，非命令接收**）。

```c
/* UserControlMode() 尾端加入 TX 遙測（~30 行，單向）*/
uint8_t pkt[6];
pkt[0] = 0xAA;
pkt[1] = (uint8_t)(gS_Motor.mS_Ctr.unIbus >> 8);
pkt[2] = (uint8_t)(gS_Motor.mS_Ctr.unIbus & 0xFF);
pkt[3] = (uint8_t)(ABS(LIB_OB_MOTOR_SPD) >> 8);
pkt[4] = (uint8_t)(ABS(LIB_OB_MOTOR_SPD) & 0xFF);
pkt[5] = pkt[1] ^ pkt[2] ^ pkt[3] ^ pkt[4];  /* XOR checksum */
for (int i = 0; i < 6; i++) UART_SendData(UART1, pkt[i]);
```

**後果**

- 5 路 20 kHz PWM 佔用 PM32F407 TIM1 + TIM3（TIM8_CH1 與 I²S2 MCK 衝突，已迴避）
- PWM duty → 速度的校準需要在 M4 里程碑前完成一次標定
- UART 遙測只有 TX 方向，若連接失敗仍可運作（降級 demo 不顯示電流值）

---

## ADR-004：DS-CNN int8 + TensorFlow Lite Micro + CMSIS-NN

**狀態**：`ACCEPTED`

**背景**

KWS 推理需要在 PM32F407 上 ≤ 100 ms 完成（per `kws_benchmarks.md` §6 checklist），同時符合 Flash 預算（~20 KB 模型 + ~25 KB runtime）。

| 方案 | Flash | 推理時間 | 備注 |
|---|---|---|---|
| **DS-CNN int8 + TFLM + CMSIS-NN** | ~45 KB | 69.7 ms（雲端估算，非板上實測） | ✅ 選用 — 詳見 `kws_benchmarks.md` #2 |
| Whisper Tiny | > 40 MB | 數秒 | ❌ 需要 NPU |
| 傳統 MFCC + SVM | < 5 KB | < 1 ms | ❌ 準確率低（<80%）|
| Edge Impulse EON Compiler | ~25 KB（無 TFLM overhead）| < 5 ms | ✅ 備案 |

**決策**

主方案：PyTorch 訓練 → TFLite int8 量化 → TFLM 在板推理，CMSIS-NN 加速 Conv 層 6–7×。

備案（若 TFLM 整合遇到困難）：Edge Impulse 雲端訓練 + EON compiler，可省去 TFLM 環境設定，直接輸出 C 陣列。

**後果**

- 需要 4/17 前建立 GCC 工具鏈（ADR-001 的前提也成立）
- 訓練截止 4/21，若準確率 < 90% 需降至 3 詞（GRASP / RELEASE / STOP）
- 推理結果置信度門檻設為 **0.85**（低於此值視為 Unknown，不執行動作）

---

## ADR-005：直接移植廠商 `bsp_wm8978.c` 而非從零實作 I²S2 DMA

**狀態**：`ACCEPTED`

**背景**

`vendor/PM32F407_pack/` 內的 `bsp_wm8978.c` 已包含完整 I²S2 DMA 實作：
- DMA1_Stream3 Ch3（I²S2 RX，麥克風輸入），circular double-buffer
- DMA1_Stream4 Ch0（I²S2 TX，喇叭輸出），circular double-buffer
- PLLI2S 配置（`RCC_I2SCLKConfig(RCC_I2S2CLKSource_PLLI2S)`）
- `I2S_AudioFreq_16k = 16000` 已在 StdPeriph 確認

從零撰寫 I²S DMA 在 36 小時黑客松中需要 2–4 天，風險極高。

**決策**

直接複製 `vendor/PM32F407_pack/` 中的 `bsp_wm8978.c` 和 `bsp_wm8978.h` 到 `src/controller/bsp/`，僅修改：
1. 採樣率設定確認為 16 kHz
2. 錄音 buffer 從喇叭 demo 模式改為 ring buffer 模式
3. DMA ISR callback 改為設定 `audio_ready` flag 供主迴圈讀取

**後果**

- WM8978 I²S DMA 風險從「中」降為「低」
- 需確認 J88/J90/J93/J94 四個跳線已閉合（否則 I²S 訊號斷開）
- PC6 (I²S2_MCK) 與 DCMI_D0 衝突：本案不用 DCMI，無問題

---

## ADR-006：Polling 排程器（不使用 RTOS）

**狀態**：`ACCEPTED`

**背景**

| 任務 | 週期 / 觸發 | 最差執行時間 |
|---|---|---|
| 音訊 DMA ISR | 每 8ms（128 samples）| < 5 µs（僅設 flag）|
| MFCC 計算 | SW1 放開後一次 | ~5 ms（估算，TBD per system_resource_budget.md §5）|
| TFLM 推理 | MFCC 後一次 | ~70 ms（Option A 雲端估算，非板上實測，kws_benchmarks.md #2）|
| LCD 刷新 | 每 100 ms | ~5 ms |
| UART 遙測輪詢 | 主迴圈 | < 1 ms |
| SW1 狀態讀取 | 主迴圈（或 EXTI）| < 0.1 µs |

任務數量少、沒有硬即時多工需求，引入 FreeRTOS 只增加 debug 難度。

**決策**

使用 **ISR + flag + 主迴圈輪詢** 的簡單架構（類 Arduino super loop）。所有 ISR 只設 flag，不做任何計算。主迴圈依 flag 執行對應處理。

**後果**

- 架構簡單，容易 debug
- 整個推理鏈（MFCC + 推理）在主迴圈執行，期間 LCD 等任務會暫停 ~75 ms（5ms MFCC + 70ms TFLM，皆為估算，非板上實測）；
  100ms LCD tick 最遲被推遲到 175 ms，視覺上短暫卡頓但可接受。詳見 system_resource_budget.md §3 並發時序。
- 若日後需要多工，可以在 super loop 內加計時器 tick，不需要換架構

---

## ADR-007：1 秒固定窗口推理（不使用滑動窗口）

**狀態**：`ACCEPTED`

**背景**

DS-CNN 模型輸入是 40×49 MFCC 矩陣，對應 **1 秒音訊**（16 kHz，20 ms frame shift × 49 frames）。

滑動窗口（每 20 ms 推理一次）雖然響應更快，但：
- 需要持續佔用 MFCC + TFLM 計算資源
- 配合 PTT 設計後，滑動窗口優勢消失（已知錄音起終點）

**決策**

使用 **固定 1 秒窗口**：按住 SW1 錄音（若超過 1 秒，取最後 1 秒）→ 放開 SW1 → 一次性 MFCC + 推理。

```
實際使用流程：
  按住 SW1（LED 閃黃）→ 說關鍵字（~1 秒）→ 放開 → 40 ms 後馬達動
  總 UX 延遲：說話 ~1 s + 處理 <40 ms = ~1.04 秒
```

**後果**

- 使用者需要等說完話才放開按鈕（PTT 標準用法）
- 若使用者按太短（< 0.5 s），MFCC 特徵不完整，推理輸出 Unknown → 不執行動作（安全）
- buffer 大小確認：16000 samples × 2 B = **32 KB**（SRAM 預算已含）

---

## ADR-008：firmware quantisation 採 dynamic from model（合併時 Aeri 設計勝出）

**狀態**：ACCEPTED — 2026-05-09，會場 demo 前 v0.10 deploy。

**背景**

v0.10 venue-tuned model 部署到 Aeri branch firmware 過程中，發現 main 跟 Aeri 在 KWS quantisation parameter 的處理走了**兩條不同設計**：

| 維度 | main (`src/controller/ai/`) | Aeri (`src/controller/`) |
|---|---|---|
| MFCC output | int8（in-place quantise，hardcoded scale/zp macros）| float32 |
| Quant 來源 | `mfcc.c #define MFCC_INPUT_SCALE / _ZERO`（編譯期常數）| `tflm_wrapper.cc` 在 boot 時 `s_in_tensor->params.scale` 動態讀 |
| Engine 名 | `kws_engine.cpp` | `tflm_wrapper.cc` |
| Tensor arena | `__attribute__((section(".ccmram")))` 36→40 KB | `__attribute__((section(".ccm")))` 50 KB |
| Op resolver | `kNumOps=5`（恰好對 v0.10）| `kNumOps=5` |
| Threshold 設定處 | `kws_engine.h` `KWS_CONF_THRESHOLD = 0.88f` | `confidence.h` `KWS_CONFIDENCE_THRESHOLD_Q8 = 225U` |
| Threshold 比較 | float `top1_p < KWS_CONF_THRESHOLD` | uint8 `maxp <= KWS_CONFIDENCE_THRESHOLD_Q8` |

main 是純 Python ML 團隊自己寫 firmware skeleton 時的設計（編譯期常數，理論上少一次 runtime indirection）。Aeri 是會場硬體驗證走出來的設計（runtime 動態讀，每次換 model 不用改 firmware）。

v0.10 deploy 過程中，main 改 firmware 用了 **3 處同步修改**：`mfcc.c` macros（v0.8→v0.10 quant params）+ `mfcc.h` doc + `kws_engine.h` threshold。Aeri 只需 **1 處修改**：confidence.h threshold。模型 quant params 完全不用碰，因為 `tflm_wrapper.cc` 自動 sync。

**決策**

1. **未來合併時 Aeri 設計勝出**。具體：
   - 採用 `tflm_wrapper.cc` runtime dynamic quant 模式
   - main 端的 `kws_engine.cpp` + `mfcc.c` hardcoded macros 視為**設計死路**（dead branch）
   - 但 `mfcc.c` 的 STFT / mel / DCT / pre-emphasis 演算法本體**仍要保留**，僅最後的 quantise step 改由 `tflm_wrapper.cc` 接手

2. **本 hackathon 期間（demo 前）兩條 branch 並行不合併**：
   - Aeri firmware 已上機驗證 PASS（phase8 H10 5/5 detection），不動
   - main 留一個「ML 團隊角度的 reference 設計」，未上機

3. **threshold 數值兩邊一致**：v0.10 optimum = 0.88 = Q8 225（main `0.88f` / Aeri `225U`）。**規則：每換一次 model，跑一次 fine-grained sweep，兩邊 threshold 一起改**。

**後果**

- 本 ADR 之後 main branch 的 firmware 端工作（`kws_engine.cpp` / `mfcc.c` quant macros）標記為**重構候選**。下一個 firmware milestone 改成 dynamic 設計。
- 模型 deploy SOP 簡化：對 Aeri-form firmware，**只需把 .tflite 經 `voicemotion_kws.export` 變 byte array 換進 `src/ml/models/model_kws.c`**。tflm_wrapper.cc 自動接住新 quant。
- 對 main-form firmware（理論存在但未上機），**每次換 model 還是要改 mfcc.c macros**。已有 risk note 寫在 v0.10 commit message。
- threshold tuning 結果記錄在 `docs/06_firmware/kws_benchmarks.md`（待補 v0.10 entry）。
- 兩邊 Q8 vs float threshold 之間的轉換公式：`Q8 = ceil(thresh_float * 255)`（per Aeri convention）。例：0.88 → 225。
