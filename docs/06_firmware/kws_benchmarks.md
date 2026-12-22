# KWS Model Benchmarks (ST Edge AI Developer Cloud)

> 每次 `make quantize` 出新版 `.tflite` 就 append 一筆。
> Baseline 在第一行（MiniResNet v1 ESC-10），用來判斷自家 model 的「相對位置」。

---

## 0. 量測協議（**鎖死、不准動**）

| 變數 | 鎖定值 | 為什麼 |
|---|---|---|
| ST Edge AI Core version | **4.0.0-20500** | runtime/kernel 不同版會差 ±10% cycles |
| Optimization | **balanced** | `ram` / `time` 會大幅改 footprint vs latency 取捨 |
| Target board | **NUCLEO-G474RE** | Cortex-M4F @ 170 MHz，PM32F407 (168 MHz) 最準代理（誤差 1.2%） |
| External Flash | **false** | PM32F407 KWS 不可依賴 QSPI |
| External RAM | **false** | PM32F407 沒接 SDRAM |

**動到任何一條 → 該筆只能跟同條件的歷史比，不能跟 baseline 比。**

PM32F407 latency 換算公式：

```
t_PM32F407 (ms) = t_G474 (ms) × (170 / 168) ≈ t_G474 × 1.012
```

---

## 1. 上傳 SOP

```bash
# 0. 訓練 + 量化（會生 src/ml/models/model.tflite）
cd src/ml
make train
make quantize          # int8 full quant, input/output int8

# 1. 瀏覽器到 https://stedgeai-dc.st.com/home → Tools → Developer Cloud → Login
# 2. Optimize 頁面 → New model ↑ → 選 src/ml/models/model.tflite
# 3. 選 STM32 MCUs（左上卡片，Tool version 12.0.0+）
# 4. Schedule benchmark → NUCLEO-G474RE
# 5. 等 1~3 分鐘 → 複製整列 → 回來 append 到下面表格
```

---

## 2. Benchmark 紀錄表

| # | Date | Model | Latency PM32F407 (ms) | Flash (KiB) | RAM (KiB) | MACC (M) | Test Acc | Notes |
|---|---|---|---|---|---|---|---|---|
| 0 | 2026-05-04 | **baseline: MiniResNet v1 ESC-10** | **103.7** | 155.6 | 60.98 | 7.49 | 92%* | ST 官方 Model Zoo 範本，10 類環境聲音，**架構天花板參考** |
| 1 | 2026-05-04 | **v0.1 ds_cnn_4blk (64ch, 6-class)** | **169.6** | 49.4 | 64.08 | 10.66 | TBD | ⚠️ **比 baseline 還慢 60%**，MACC 偏高（10.66M vs baseline 7.49M）。weights 有瘦（23.4 KiB），但 spatial map 太大導致 PW conv 爆 MACC。**必須瘦身**（見 §4 診斷） |
| 2 | 2026-05-04 | **v0.2 ds_cnn_4blk (32ch) — Option A ✓** | **69.7** | 35.0 | 31.98 | 3.28 | **99.33%** | ✓ Option A (channels 64→32) 成功。Latency -59% vs v0.1，量化後 accuracy 99.33%（val 99.24%），PM32F407 占用 RAM 16.7% / Flash 3.4% / CPU @ 4Hz 27.9% |

\* baseline accuracy 引用 ST Model Zoo README 報告值（ESC-10 任務），**不是**我們的 6-class Mandarin 命令詞。架構可借，weights 不可借。

### 預算對照（PM32F407 168 MHz / 1 MB Flash / 192 KB SRAM）

| 資源 | Baseline 占比 | 自家 model 目標 | 安全閾值 |
|---|---|---|---|
| Flash | 15.6% | < 5%（< 48 KiB tflite per SDD §4.1） | < 30% |
| RAM | 31.8% | < 20%（< 40 KiB activations） | < 50% |
| CPU @ 4 Hz hop (250 ms) | 42% | < 25% | < 60% |

---

## 3. 詳細紀錄（per-record dump，方便 audit）

### #0 — baseline: MiniResNet v1 ESC-10  (2026-05-04 20:50:39)

```
Model:           miniresnetv1_s1_64x50_tl_int8_audio_event_detection_esc10.tflite
Source:          ST Model Zoo (audio_event_detection / esc10)
ST Edge AI Core: 4.0.0-20500 359356bb0
Optimization:    balanced
Target:          STM32 MCU (Cortex-M4F)
Device:          NUCLEO-G474RE @ 170 MHz
External Flash:  false
External RAM:    false

Input:           int8 (1, 64, 50, 1)   mel-spec, scale=0.3137 zp=127
Output:          f32 (1, 10)            10 ESC-10 classes
Params:          125,386 items / 123.6 KiB
MACC:            7,489,076 / inference
Weights (RO):    123.6 KiB
Activations:     59.89 KiB
Flash total:     155.6 KiB  (RT 32 KiB + weights 124 KiB)
RAM total:       60.98 KiB
Latency G474:    102.5 ms   (measured)
Latency PM32F407: 103.7 ms  (× 170/168 scaling)

Top hot layers (MACC % / ROM %):
  conv2d_1   33.5% /  2.7%   (first 3×3 conv 1→64ch)
  conv2d_6   27.6% / 29.3%   (residual block 64→64)
  conv2d_9   27.6% / 29.3%   (residual block 64→64)
  gemm_12     0.5% / 28.3%   (FC 3584→10, ROM-heavy)
```

### #1 — v0.1 ds_cnn_4blk (64ch, 6-class)  (2026-05-04 21:10:05)

```
Model:           src/ml/models/model.tflite
Source:          voicemotion_kws.model.build_ds_cnn(n_ds_blocks=4)  per SDD §9.3
                 Input (40, 49, 1) MFCC → Conv2D(64, 10×4, s=2) → 4× DSConv(64) → GAP → Dense(6)
ST Edge AI Core: 4.0.0-20500 359356bb0
Optimization:    balanced
Target:          STM32 MCU (Cortex-M4F)
Device:          NUCLEO-G474RE @ 170 MHz
External Flash:  false
External RAM:    false

MACC:            10,657,056 / inference   ⚠️ 10.66 M (baseline 7.49 M)
Weights (RO):    23.4 KiB                 ✓ 瘦 (baseline 123.6 KiB)
Activations:     63.38 KiB                ⚠️ 大 (baseline 59.89 KiB) — spatial map 大
Flash total:     49.4 KiB  (RT 26 KiB + weights 23 KiB)
RAM total:       64.08 KiB
Latency G474:    167.6 ms   (measured)
Latency PM32F407: 169.6 ms  (× 170/168 scaling)

Test accuracy:   TBD（需跑 quantize.py 的 _eval_tflite）
```

> ⚠️ Flash 49.4 KiB 是 **ST X-CUBE-AI runtime** 假設下的報告值 — 我們實際用 TFLM，
> 真正進 PM32F407 ROM 的是：`model.tflite` 檔大小（≈ weights + 少量 graph metadata，~25 KiB）+ TFLM runtime（在 firmware 端，另計 ~50 KiB）。
> 所以 **以 .tflite 檔大小對齊 SDD §4.1 的 48 KiB hard limit**，不要拿這 49.4 KiB 比。

### #2 — v0.2 ds_cnn_4blk (32ch, 6-class) — Option A ✓  (2026-05-04 21:51:38)

```
Model:           src/ml/models/model.tflite  (.tflite file size = 20.3 KiB)
Source:          voicemotion_kws.model.build_ds_cnn(n_ds_blocks=4)  ← Option A applied
                 channels reduced 64→32 (commit on 2026-05-04, see model.py docstring)
                 Input (40, 49, 1) MFCC → Conv2D(32, 10×4, s=2) → 4× DSConv(32) → GAP → Dense(6)
ST Edge AI Core: 4.0.0-20500 359356bb0
Optimization:    balanced
Target:          STM32 MCU (Cortex-M4F)
Device:          NUCLEO-G474RE @ 170 MHz
External Flash:  false
External RAM:    false

Params:          7,366 (28.77 KB Keras)
MACC:            3,280,576 / inference   ✓ -69% vs v0.1 (10.66M → 3.28M)
Weights (RO):    7.71 KiB                ✓ -67% vs v0.1 (23.4 → 7.71)
Activations:     31.69 KiB               ✓ -50% vs v0.1 (63.4 → 31.7)
Flash total:     34.96 KiB  (RT 27 KiB + weights 7.7 KiB)
RAM total:       31.98 KiB
Latency G474:    68.90 ms   (measured)
Latency PM32F407: 69.72 ms  (× 170/168 scaling)

Training accuracy:
  best_model.h5 val_accuracy = 99.24% @ epoch 18
  Early stopping triggered at epoch 33 (patience=15)
  Total params 7366; total wall time ~3 min on RTX 5070 Ti

Post-quant test accuracy: 99.33%   (target ≥ 95%, SDD §9.3) ✓✓
  TFLite quantization params (firmware needs these):
    Input:  scale=0.04886917  zero_point=12
    Output: scale=0.00390625  zero_point=-128

PM32F407 budget consumption:
  Flash (.tflite alone):   20.3 / 1024 KiB = 2.0%
  Flash (incl. ST RT report): 35.0 / 1024 KiB = 3.4%
  RAM:                     32.0 / 192  KiB = 16.7%
  CPU @ 4 Hz hop (250 ms): 27.9%   leaves 72% for audio + 8 motors

Cycles/MACC ratio: 3.57   (v0.1: 2.67; baseline: 2.33)
  → Smaller model has higher per-MACC overhead (layer setup, less SIMD utilisation)
  → Latency 69.7 ms (cloud estimate) vs predicted 49 ms (+42%) explained by this ratio degradation
  → Still well within budget; no further action needed
```

---

## 4. 診斷：為什麼 v0.1 慢？

| 指標 | baseline | v0.1 | 差異 |
|---|---|---|---|
| MACC | 7.49 M | **10.66 M** | +42% |
| Weights | 124 KiB | 23 KiB | -81% ✓ |
| Latency | 104 ms | **170 ms** | +63% |

**根因**：weights 雖瘦，但 MACC 是「乘加次數」≈ 推論時間的決定因素，跟 weights 大小**不直接成比例**。

回推 `model.py` 算 MACC：

```
Input (40, 49, 1) → Conv2D(64, 10×4, stride 2×2) →  (20, 25, 64)
  conv1 MACC = 20 × 25 × 64 × 10 × 4 × 1 = 1.28 M

每個 DS block on (20, 25, 64):
  DW 3×3:  20 × 25 × 64 × 9         = 0.29 M
  PW 1×1:  20 × 25 × 64 × 64        = 2.05 M  ← 元凶
  ─────────────────────────────────── 2.34 M / block

Total = 1.28 + 4 × 2.34 = 10.64 M  ✓ 符合實測 10.66 M
```

**PW conv 1×1 在 (20, 25, 64) feature map 上做 64→64 通道映射，每個 block 自己貢獻 2 M MACC**，4 個 block 就 8 M。

## 5. 三個瘦身選項（按建議優先級）

### Option A：channels 64 → 32（**推薦先試**）

`src/ml/voicemotion_kws/model.py`：
- L48: `64, (10, 4)` → `32, (10, 4)`
- L56: `_ds_block(x, filters=64, ...)` → `_ds_block(x, filters=32, ...)`
- L84: `Conv2D(filters, ...)` 已是參數化，跟著調

預估後：
- conv1: 0.64 M
- block PW: 0.51 M each → 4 blocks 共 2.05 M
- 總 MACC ≈ **3.0 M** (3.5× 縮減)
- Latency PM32F407 ≈ **48 ms**（170 / 10.66 × 3 ≈ 48）
- Weights ≈ 6 KiB
- 準確率損失：通常 < 2 個百分點（KWS 任務 64 ch 過剩）

### Option B：n_ds_blocks 4 → 2

只改一行：`build_ds_cnn(n_ds_blocks=2)`
- 砍 2 × 2.34M = 4.68M MACC
- 總 MACC ≈ **5.96 M** → ~94 ms
- 仍超 30 ms 目標
- **單獨用不夠**，搭配 A 才好

### Option C：A + B 組合（最瘦）

channels=32 + n_ds_blocks=2
- 總 MACC ≈ **2.0 M** → ~32 ms
- Weights ≈ 4 KiB
- ⚠️ 可能出現 underfitting，要看你資料量

### 建議路徑

1. **先跑 A**（最低風險） → benchmark → 看 latency 與 accuracy
2. 如果 A 過 30 ms 但 accuracy 掉 > 3% → 試 B 補回 depth
3. 如果 A 已達標 + accuracy 好 → 不用動 B

每跑一個版本就 append 一行到 §2 表格。

---

## 6. 快速判讀新版 model 的 checklist

每次 append 新行後，看這幾條：

- [ ] **Latency PM32F407 < 100 ms**？  → 才能撐 250 ms hop @ 4 Hz with 馬達控制
- [ ] **Flash ≤ 48 KiB**？  → SDD §4.1 hard limit（含 TFLM runtime 自己另算 ~30 KiB 在 firmware 那邊）
- [ ] **RAM ≤ 40 KiB activations**？  → 留空間給 audio DMA buffer (32 KB)、MFCC buffer、stack
- [ ] **External Flash/RAM 都是 `false`**？  → 不能依賴 QSPI / SDRAM
- [ ] **Test accuracy ≥ 95%** on held-out test set？  → SDD §9.3
- [ ] **Top hot layer ≠ FC 層** ？  → 如果 gemm 占 ROM 主導，改用 GAP 或縮 conv channels

---

## 7. 演進紀錄（Latency 欄為雲端估算，非板上實測）

| 版本 | Latency PM32F407 | Flash (ST RT 報告) | RAM | 備註 |
|---|---|---|---|---|
| 0 (baseline) | 104 ms | 156 KiB | 61 KiB | 10 類 ESC-10，架構天花板參考 |
| v0.1 (64ch) | 169.6 ms | 49.4 KiB | 64.1 KiB | ❌ MACC 爆預算，棄用 |
| **v0.2 (32ch / Option A)** | **69.7 ms** | **35.0 KiB** | **32.0 KiB** | ✅ 6 類命令詞 / test acc 99.33% / 整合用此版 |
| v1.0 (final demo, TBD) | ≤ 70 ms 目標 | ≤ 48 KiB hard limit | ≤ 40 KiB 目標 | 整合 firmware 後若需噪音穩健性再回來 retrain |

**警示訊號**：未來 retrain 若 latency > baseline × 1.5（即 > 156 ms），架構回退錯，回 `model.py` 檢查 channels 是否被改回 64 或 spatial map 變大。
