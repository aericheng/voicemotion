# VoiceMotion — MakeNTU 2026 強茂企業獎

> 語音 KWS（keyword spotting）× 靈巧手控制：PM32F407 主控跑 on-device 語音辨識，驅動 PM30225V-0401 × 8 顆空心杯馬達。
>
> **本 repo 是公開發佈版**：只包含隊伍自寫的 firmware、ML pipeline、測試與設計文件。強茂（Panjit/Metawells）原廠 datasheet、EVB 電路圖、sample firmware 與 DFP pack 皆為原廠版權物，**不在本 repo 內**，參賽時由強茂提供、或向強茂窗口索取。語音訓練資料（隊員錄音）因屬個人資料，亦不隨 repo 發佈——錄音規格與收集 SOP 見 [`docs/07_team/recording_guide.md`](./docs/07_team/recording_guide.md)。

## 1. 三秒懂這比賽

| 項目 | 內容 |
|---|---|
| 主題 | 「驅動 AI，感知未來」— 機器人智能應用 |
| 任務 | 用強茂的核心零組件做出創新的智能驅動系統 |
| 時間 | MakeNTU 2026 36 小時極限創客松 |
| 評分 | 技術創新 40% / 實用性 30% / 完整性 20% / 展示 10% |
| 獎金 | 第一 5 萬 / 第二 3 萬 / 第三 2 萬 |

完整賽事說明見 [MakeNTU 官網](https://make.ntuee.org/)。

## 2. 借用零件清單

| 數量 | 物品 | 注意 |
|---|---|---|
| 1 | J-Link EDU mini | 完賽當天歸還 |
| **8** | 空心杯馬達 B1044-MA14MP125-12.0-0084（含 MA600 磁編碼器） | **4/10 才到貨**，完賽當天歸還 |
| **8** | PM30225V-0401 馬達驅動板 (KXB v1.0) | 完賽當天歸還 |
| 1 | PM32F407 開發板 | 完賽當天歸還 |

詳細規格：原廠 datasheet／EVB 電路圖為強茂版權物，不在本 repo；MA600 編碼器 datasheet 可在 [MPS 官網](https://www.monolithicpower.com/)下載。隊伍自寫的校正交接文件見 [`docs/01_motor_encoder/calibration_handoff.md`](./docs/01_motor_encoder/calibration_handoff.md)。

## 3. 進場前必備

### 軟體
- [ ] **Windows 電腦**（Keil µVision 5 只跑 Windows）
- [ ] Keil MDK-Lite 安裝（免費版，限 32 KB code — sample 只用 14 KB 夠用）
  - 安裝檔（`MDK537.EXE` 或 `MDK522.EXE`）向強茂技術窗口索取，或從 [Keil 官網](https://www.keil.com/download/product/) 下載

- [ ] 安裝 Keil DFP pack：`vendor/PM30225_DFP/Metawells.PM30225_DFP.pdsc` 與 `vendor/PM32F407_DFP/Metawells.PM32F4xx_DFP.pdsc`

### 硬體
- [ ] **12 V DC 電源** (馬達額定電壓)
- [ ] **6–12 V DC 電源** (PM32F407 EVB)
- [ ] **0.5mm Pitch 12-pin FFC 排線** ★ 需要驗證 same-side / opposite-side
- [ ] J-Link 接 SWD 的杜邦線 (4 線：SWCLK / SWDIO / 3V3 / GND)
- [ ] (建議自備) Logic Analyzer 8 ch，1 MHz 以上 — 抓 PWM / SPI 用
- [ ] (建議自備) 萬用電表

## 4. 第一天工作坊待確認清單

| # | 待確認事項 | 為什麼重要 |
|---|---|---|
| 1 | 馬達 12-pin Molex (MOLEX 52745-1297) FFC 排線方向 | 買錯方向 → U/W 互換 + SPI MOSI/MISO 互換，馬達會反轉 + 編碼器讀不到 |
| 2 | 馬達實際到貨數量 (應 8 顆) | 4/10 之後才會發 |
| 3 | KXB EVB 上 LDOSW 是否真的鎖在 3.3V (電路圖標 = 0) | 想用 5V 編碼器供電要飛線 |
| 4 | J-Link EDU mini 連線正常 (能跑 sample) | demo 不能燒就完蛋 |
| 5 | DC 12V 電源是否足夠 (8 顆馬達同時跑 ≈ 4.9 A) | 桌上電源至少 12V/5A |
| 6 | Keil MDK-Lite 32 KB 上限會不會撞到 | sample 只用 14 KB，先跑看看 |

## 5. 快速指引：怎麼把第一顆馬達轉起來

```
1. 解開 vendor/ (如果還沒) — 見下節
2. 用 Keil 打開 vendor/PM30225_pack/PM30225/PM30225V_0405BH_2R_Sample/KEIL_PRJ/PM30225_Demo.uvprojx
3. Build (F7) — 應該 0 errors
4. 接 J-Link 到 KXB EVB 的 P3 (4-pin SWD)
5. KXB EVB P1 接 12V 電源 (注意 Pin5=VIN，Pin1=GND！)
6. KXB EVB P2 用 12-pin Molex FFC 接馬達
7. Download (F8) → 馬達會自動跑 sample 預設的 spd loop
```

> 如果馬達不轉：先量 PWM (HO1/LO1 = PB10/PB13) 是否有訊號；再量 sense 電阻 (RS1/RS2/RS3) 是否有電流。**90% 的問題是電源 / 線序錯**。

## 6. 解開 vendor sample (266 MB)

`vendor/` 已經被 .gitignore 排除，每個人自己解一次：

```bash
# Linux / macOS
unzip "PM30225V-0401/PM30225V pack包和例程/PM30225 pack包和例程.zip" -d vendor/PM30225_pack
unzip "PM30225V-0401/PM30225V pack包和例程/Metawells.PM30225_DFP_1.0.1(1).pack" -d vendor/PM30225_DFP
unzip "PM32F407/PM32F407pack包和例程.zip" -d vendor/PM32F407_pack
unzip "vendor/PM32F407_pack/Metawells.PM32F407_DFP.PACK" -d vendor/PM32F407_DFP
```

```powershell
# Windows PowerShell
Expand-Archive "PM30225V-0401\PM30225V pack包和例程\PM30225 pack包和例程.zip" vendor\PM30225_pack
Expand-Archive "PM30225V-0401\PM30225V pack包和例程\Metawells.PM30225_DFP_1.0.1(1).pack" vendor\PM30225_DFP
Expand-Archive "PM32F407\PM32F407pack包和例程.zip" vendor\PM32F407_pack
Expand-Archive "vendor\PM32F407_pack\Metawells.PM32F407_DFP.PACK" vendor\PM32F407_DFP
```

## 7. 程式碼結構

```
src/
├── controller/                 ← PM32F407 主控 firmware
│   ├── ai/                     ←   MFCC + TFLM KWS engine
│   ├── bsp/                    ←   audio capture / clock / PWM motor
│   ├── kws_demo/               ←   主 demo firmware（GCC + Makefile）
│   ├── audio_demo/ hello/ ...  ←   階段性驗證 firmware
│   └── logic/                  ←   手指動作控制邏輯
├── ml/                         ← KWS 訓練 pipeline（Docker + TF 2.15）
│   ├── voicemotion_kws/        ←   訓練/量化/匯出模組
│   ├── scripts/                ←   資料收集與 demo 工具
│   └── models/                 ←   訓練好的模型（.h5 / .tflite / model_kws.c）
└── driver/                     ← PM30225V 端客製（參數配置為主）
tests/                          ← Unity C 單元測試 + Python golden 測試
third_party/                    ← SEGGER RTT、pm_flasher（皆可散布授權）
```

詳細起手式見 [`src/README.md`](./src/README.md)。

> 不要直接改 `vendor/` 內的 sample — 它應該保持 read-only 作為對照組。**fork** 出一份 `src/driver/` 然後改。

## 8. 重訓 model + 替換 + 測試 — 給組員的完整 SOP

> 給想要重新 train 一版 model 然後**整套替換掉現在 firmware 內 model** 的組員。從新錄音資料 → 訓練 → 整合 → 燒上 PM32F407 → 驗準確率,8 個步驟全程 ~50 分鐘(GPU 機器)。
>
> **現況基準**(2026-05-09 測):
> - 現役 model 訓練資料:**1 個 speaker (speaker-01) × 750 samples**(grasp 133, release 122, point 150, stop 140, demo 132, unknown 73)
> - 現役 model 在 chip 上 functional pass:**5/5 keyword detection 都 alive**,RELEASE 30s sustained sweep 拿 9/10
> - **如果你的隊友念話聲音跟speaker-01差太多 → recall 會低,要走 8.3 重訓**
> - **如果環境有大量背景噪音 → 一樣建議重訓**(現役 model 對噪音 robust 性有限)
>
> 詳細的 ML pipeline 文件在 [`src/ml/README.md`](./src/ml/README.md);本節是**只看這一段就能完成替換**的 condensed SOP。

### 8.1 全流程速查表

```
[A. 一次性環境設定 — 第一次才做,~15 min]
   make build (Docker image)  ─────────────────► 跳過 (已建好就不用)

[B. 準備新錄音資料 — 看你錄多少而定]
   1. 收齊 .m4a / .wav        ──► <repo>/recorder_labeled/
   2. python scripts/ingest_m4a.py  (轉 wav + 自動 augment 30×)

[C. 訓練 + 量化 + 匯出 — ~30-40 min]
   3. make analyze            ──► 看資料量是否夠
   4. make download-noise     ──► 一次性,抓 background noise
   5. make pipeline           ──► train + eval + quantize + export
                                  (output: src/ml/models/model_kws.c)

[D. 整合進 firmware — ~5 min]
   6. cd src/controller/kws_demo && make all
                              ──► firmware 自動拉新 model_kws.c
   7. make flash-jlink        ──► 燒進 chip

[E. 驗準確率 — ~10 min]
   8. 開 RTT logger 念 keyword,看 label / conf / peak 對不對
```

### 8.2 一次性環境設定(第一次才需要)

```bash
# 0a. 確認 Docker 跟 GPU 都 ready (WSL2 / Linux)
docker --version          # 要有 24+
nvidia-smi                # 要看到 GPU(訓練 ~3-5 min;若無 GPU CPU 會跑 ~30 min)

# 0b. 第一次建 Docker image (TF 2.15.0-gpu, ~2-10 min 看網速)
cd src/ml
make build

# 0c. host 端 demo_mic.py / demo_predict.py 套件 (Windows PowerShell)
python -m pip install tensorflow==2.15.0 numpy==1.26.4 scipy==1.12.0 \
    librosa==0.10.2 soundfile==0.12.1 sounddevice==0.4.7
# demo_predict.py 還要 ffmpeg 解 m4a:
#   winget install Gyan.FFmpeg
```

### 8.3 準備新錄音資料

**錄音規格(必須符合,否則 ingest 會丟掉)**:

| 規格 | 值 |
|---|---|
| 取樣率 | 16 kHz mono(用手機錄會自動轉) |
| 每筆長度 | 1 秒附近(< 2 秒,>= 0.5 秒;ingest 自動 trim/pad)|
| 格式 | `.m4a` / `.wav` / `.mp3` / `.ogg` 都收 |
| 命名 | **`<label>_xxx.m4a`** 例如 `grasp_001.m4a`、`release_007.m4a`|
| Label 必須是 | `grasp` / `release` / `point` / `stop` / `demo` / `silence` / `unknown` 之一 |
| 推薦數量 | **每個 keyword ≥ 50 筆**(每多一個 speaker 至少 +30 筆/keyword)|

**錄音方法**:看 [`docs/07_team/recording_guide.md`](./docs/07_team/recording_guide.md) 完整 SOP。簡單版:每人對著手機 recorder 念 5 個 keyword × 50 次,加上 60 秒環境靜音(後面切成 60 個 1 秒 silence)。

**放到專案**:把錄音放到 `<repo>/recorder_labeled/<speaker_id>/` 底下,例如:

```
recorder_labeled/
├── speaker-01/                         # 已有的訓練資料
│   ├── grasp_001.m4a
│   └── ...
├── 你的隊友/                     # 新錄的
│   ├── grasp_001.m4a
│   ├── grasp_002.m4a
│   ├── release_001.m4a
│   └── ...
```

**轉成 training 用的 wav + 自動 augment**:

```bash
cd src/ml
python scripts/ingest_m4a.py --src ../../recorder_labeled --augment 30
# 30× = 每 1 個原始錄音生 30 個變化版(時間偏移 ±100ms、音量 ±6dB、混背景噪音)
# 如果原始錄音 < 30 筆/keyword,改 --augment 50
```

執行後產出:`src/ml/data/raw/{grasp,release,point,stop,demo,silence}/*.wav`。

### 8.4 訓練 + 量化 + 匯出 model_kws.c

**Step 1:檢查資料量**

```bash
cd src/ml
make analyze
```

期望輸出每個 keyword ≥ 600 樣本(原始 + augmented),不夠就回 8.3 多錄一些或拉高 `--augment` 倍率。

**Step 2:抓 background noise(只第一次,後續可跳過)**

```bash
make download-noise
# 從 Google Speech Commands v2 下載 ~68 個 1 分鐘 noise clips
```

**Step 3:跑完整 pipeline(train → eval → quantize → export)**

```bash
make pipeline
# = make train (~3-5 min on GPU, 30 min CPU)
#   + make eval (~30 sec)
#   + make quantize (~30 sec, 印 input/output scale)
#   + make export (~5 sec, 寫 src/ml/models/model_kws.c)
```

**期望輸出**:

```
=== train ===
Epoch 100/100: val_accuracy=0.972

=== eval (test set) ===
Test accuracy: 0.961   ← 至少 ≥ 0.95 才算過

=== quantize ===
Input  scale=0.04886917  zero_point=12      ← 記下這兩個值
Output scale=0.00390625  zero_point=-128
Post-quantization test accuracy: 0.957     ← 應該跟 eval 差 < 1%

=== export ===
src/ml/models/model_kws.c (size: 21 KB)    ← 替換用 byte array 寫好了
```

**Step 4(只在 input scale / zero_point 跟原本不同時做)**:**手動 sync 量化參數到 firmware**

如果 `quantize` 印出的 `Input scale=0.04886917 zero_point=12` 跟之前**不同**,要去 `src/controller/ai/tflm_wrapper.cc` 找對應的常數改掉(grep `input_scale` / `input_zero_point`)。如果只是 fine-tune 訓練資料、模型架構沒動,**通常 scale/zero_point 不會變,可跳過 step 4**。

```bash
# 一次驗:
grep -nE "input_scale|input_zero_point|0\.0488|zp.*12" src/controller/ai/tflm_wrapper.cc
```

### 8.5 把新 model 整合進 firmware

**重點:firmware Makefile 直接從 `src/ml/models/model_kws.c` link**,**不需要手動 copy 檔案**。`make export` 寫好那個檔之後直接重 build firmware 就會自動帶新 model。

```bash
cd src/controller/kws_demo
make clean       # 清掉舊 build artifacts
make all         # 重 build firmware (會 print Flash / SRAM 用量)
```

期望 `make all` 結尾印的 size 表:

```
Memory region         Used Size  Region Size  %age Used
   FLASH:        ~230 KB         1 MB     ~22%
    SRAM:        ~145 KB       192 KB     ~76%
     CCM:         ~50 KB        64 KB     ~78%
```

如果 Flash > 50% 或 SRAM > 90% 表示 model 太大,回去縮 channels / blocks。

**燒進 chip**(J-Link SWD):

```bash
make flash-jlink JLINK_EXE='/c/Program Files/SEGGER/JLink_V942/JLink.exe'
# 或 J-Link 不在預設路徑就改成你的路徑
```

第一次燒之前確認 EVB:
- ✅ J63 跳帽在 `BOOT0 ↔ GND` 那一側(否則會卡 BootROM,詳見 [`docs/06_firmware/phase_8_verification_plan.md`](./docs/06_firmware/phase_8_verification_plan.md) Hardware Quick-reference)
- ✅ J88 / J89 / J90 / J93 / J94 全部跳帽都裝(audio path)
- ✅ J19 mic jack 插了 **2 環(TRS)** 規格 mic — 不是 3 環(TRRS) 耳機 mic,不然 mic 訊號會被接地短路

### 8.6 驗準確率 — 三條路徑

#### 8.6.1 上機跑(最重要,真實 chip + 真實 mic)

開 J-Link RTT Logger 看 firmware 印的 inference 結果:

```bash
# 在 src/controller/kws_demo 下
"/c/Program Files/SEGGER/JLink_V942/JLinkRTTLogger.exe" \
    -Device STM32F407ZG -If SWD -Speed 4000 -RTTAddress 0x20014BC4 \
    h10_test.log
```

按 SW2 reset chip,然後做 H10 sweep:

```
1. 安靜 8 秒                                          ← 看 silence floor (peak < 200 OK)
2. "grasp grasp grasp grasp grasp"(快速 5 次,間隔 ~0.5 秒)
3. 安靜 3 秒
4. "release release release release release"
5. 安靜 3 秒
6. "point point point point point"
7. 安靜 3 秒
8. "stop stop stop stop stop"
9. 安靜 3 秒
10. "demo demo demo demo demo"
11. 拍手 / 敲桌 5 秒                                  ← 確認 mic 路徑通
```

**期望 RTT log 樣式**:

```
#1  label=6 conf=255 accepted=0 dt_ms=162 peak=87       ← silence,正常
#5  label=0 conf=247 accepted=1 dt_ms=162 peak=2103     ← GRASP 命中
#11 label=1 conf=251 accepted=1 dt_ms=162 peak=1890     ← RELEASE 命中
#17 label=2 conf=234 accepted=1 dt_ms=162 peak=2410     ← POINT 命中
#23 label=3 conf=240 accepted=1 dt_ms=162 peak=1758     ← STOP 命中
#29 label=4 conf=243 accepted=1 dt_ms=162 peak=1925     ← DEMO 命中
```

**判讀標準**(M3 SDD §11):
- ✅ **5 個 keyword 各 ≥ 4/5 命中** = strict acceptance pass
- 🟡 **5 個各至少 1 次命中** = functional pass(可 demo,但 recall 偏低)
- 🔴 **某個 keyword 0 次命中** = 該 keyword 訓練資料不足或聲音特徵跟訓練 speaker 差太遠

`label` 對照: 0=GRASP, 1=RELEASE, 2=POINT, 3=STOP, 4=DEMO, 5=SILENCE, **6=UNKNOWN(silence-veto / threshold 拒絕)**。

`peak`:正常範圍 50-200(silence)、500-3000(講話)、> 5000(很大聲);**如果一直 = 0** → 回去看 [`docs/06_firmware/vendor_bsp_pitfalls.md`](./docs/06_firmware/vendor_bsp_pitfalls.md) 的 audio path 7 個踩坑。

#### 8.6.2 Host 端即時測試 — `demo_mic.py`

不用上機,在電腦對著 mic 喊就能測新 model:

```bash
cd src/ml
python scripts/demo_mic.py                  # 用系統預設 mic
python scripts/demo_mic.py --list-devices   # 看可用 mic
python scripts/demo_mic.py --device 5       # 指定 mic
python scripts/demo_mic.py --threshold 0.50 # 信心門檻
```

按 ENTER 觸發 1 秒錄音 → 印預測 + 信心 + 前 3 名 bar chart:

```
predicted: grasp    @ 96.5%   margin=87.0%   peak=0.42   => FIRE -> GRASP
   grasp     96.5%  ##############################
   stop       9.5%  ##
   release    1.2%
```

關鍵 flag:

| 旗標 | 預設 | 何時調 |
|---|---|---|
| `--threshold` | 0.50 | 預測一直被擋掉 → 降(e.g. 0.40);亂吼也通過 → 升(e.g. 0.70) |
| `--vad-peak` | 0.10 | 系統 mic gain 小、講話被當 silence → 降(e.g. 0.05) |
| `--margin` | 0.30 | 雜音/咳嗽被誤判 fire → 升(e.g. 0.40) |

#### 8.6.3 Host 端批次測試 — `demo_predict.py`

對 `recorder_labeled/` 整個資料夾跑 model,產整體準確率報告:

```bash
cd src/ml
python scripts/demo_predict.py
# 或指向其他資料夾:
python scripts/demo_predict.py --src ../../recorder_labeled
```

期望輸出末尾:

```
class       samples   correct  rejected  accuracy
grasp           50        49         0     98.0%
release         48        46         1     95.8%
point           50        50         0    100.0%
stop            48        47         1     97.9%
demo            45        44         0     97.8%
overall        241       236               97.9%

Demo verdict: model behaves correctly on the original recordings (97.9%).
```

### 8.7 預期準確率對照表

| 跑出來的數字 | 意義 | 動作 |
|---|---|---|
| `make eval` test set ≥ 95% + `demo_predict` ≥ 95% + `demo_mic` 對清楚發音穩定 | ✅ Model 沒問題 | 8.5 整合進 firmware |
| `make eval` test set ≥ 95% 但 `demo_mic` 一直亂判 | ⚠️ Mic gain / 環境噪音跟訓練資料分布差太遠 | 增加 augment 倍率重 train,或調 `--vad-peak` |
| `make eval` test set < 95% | 🔴 訓練資料不夠 / 不平衡 / 雜訊太多 | 看 [`docs/06_firmware/kws_benchmarks.md`](./docs/06_firmware/kws_benchmarks.md) §6 checklist |
| 上機 RTT 看到 5/5 keyword 各 ≥ 4 次命中 | ✅ M3 SDD §11 strict acceptance 通過 | 收工 commit |
| 上機 RTT 5/5 keyword 各至少 1 次命中 | 🟡 functional pass,demo 可用 | 累積更多 sample 後重 train |
| 上機 RTT 某 keyword 0 命中(host 卻 ≥ 95%)| ⚠️ Cadence / mic 物理鏈路 / 訓練 speaker mismatch | 用 30 秒 sustained sweep 隔離問題:對 mic 狂念那個 keyword 30 秒,如果有命中 = cadence 問題;如果還 0 命中 = 物理 / speaker 問題 |

### 8.8 其他調試工具

- `scripts/auto_label.py` — 用 Whisper 把錄音自動命名成 `label_xxx.m4a`(處理大量未標記資料)
- `scripts/record_garbage.py` — 錄非命令詞噪音(咳嗽、拍手、環境聲)切 1 秒片段給 silence 類
- `scripts/analyze_dataset.py` — 詳細 dump 每個 class 的 sample 數、長度分布、RMS 能量直方圖
- `make tensorboard` — Docker 內開 :6006 看訓練 loss/accuracy 曲線
- `make infer WAV=path/to/file.wav LABEL=grasp` — 對單檔跑 inference 看 softmax 分佈

完整 model 性能基準(latency / footprint)看 [`docs/06_firmware/kws_benchmarks.md`](./docs/06_firmware/kws_benchmarks.md);系統級 CPU / RAM 預算看 [`docs/06_firmware/system_resource_budget.md`](./docs/06_firmware/system_resource_budget.md);上機驗證的 9 大踩坑看 [`docs/06_firmware/vendor_bsp_pitfalls.md`](./docs/06_firmware/vendor_bsp_pitfalls.md)。

## 9. 文件導覽

- `docs/01_motor_encoder/` — 馬達校正交接文件（隊伍自寫）
- `docs/05_toolchain/` — Keil / GCC build、燒錄 recipe、外部依賴
- `docs/06_firmware/` — ★ ADR、SDD、KWS benchmarks、系統資源預算、驗證計畫、踩坑紀錄
- `docs/07_team/` — 錄音收集 SOP

## 10. 聯絡窗口

強茂企業獎相關問題請洽 MakeNTU 主辦單位或強茂官方（[panjit.com.tw](https://www.panjit.com.tw/)）。

## 11. License & 版權注意

- 強茂（Panjit/Metawells）的 datasheet / EVB 電路圖 / sample firmware / Keil DFP **皆為原廠版權物，不包含在本 repo**；建置需要的 vendor pack 請向強茂索取後解壓到 `vendor/`（已 gitignore）
- 語音訓練資料（隊員錄音）屬個人資料，不隨 repo 發佈；重建資料集請照 [`docs/07_team/recording_guide.md`](./docs/07_team/recording_guide.md) 自行收集
- `third_party/` 內元件依各自授權散布（SEGGER RTT license、MIT）
- 其餘隊伍自寫內容（`src/`、`tests/`、`docs/`、`proposals/`）版權屬 VoiceMotion 隊伍
