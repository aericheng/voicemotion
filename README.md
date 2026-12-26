# VoiceMotion

> 🏆 **MakeNTU 2026 強茂集團企業獎 第一名（首獎）**
>
> 對著麥克風說「grasp」，機械手就握拳。語音辨識**完全離線**跑在一顆 MCU 上——不用網路、不用電腦、不用雲端。

VoiceMotion 是 MakeNTU 2026（台大電機 36 小時創客松）強茂企業獎的首獎作品：在強茂 PM32F407 主控板上跑 **KWS**（Keyword Spotting，關鍵詞辨識——只聽特定命令詞的輕量語音辨識），聽懂命令後驅動 5 顆空心杯馬達，拉動腱繩式靈巧手做出對應動作。

> 📌 **本 repo 是公開發佈版**：只包含隊伍自寫的 firmware、ML pipeline、測試與設計文件。強茂（Panjit/Metawells）原廠 datasheet、EVB 電路圖、sample firmware 與 DFP pack 皆為原廠版權物，**不在本 repo 內**，需向強茂窗口索取。語音訓練資料（隊員錄音）屬個人資料，亦不隨 repo 發佈——錄音規格與收集方法見 [`docs/07_team/recording_guide.md`](./docs/07_team/recording_guide.md)。
>
> 👥 **Authorship**：本 repo 由我（[@aericheng](https://github.com/aericheng)）賽後單人整理上傳，commit 歸屬**不代表**團隊實際分工。我負責語音模型的第一版 **v0.2**（賽前完成）與它的訓練／資料流程：錄音與 Whisper 自動標註工具、DS-CNN 訓練、INT8 量化、電腦端即時推論，以及相關文件。賽前隊友重新訓練了 v0.8；比賽現場上場的 **v0.11** 是隊友加入現場錄音重新訓練的，`src/ml/models/` 內附的就是 v0.11。`src/ml/scripts/` 裡處理現場錄音的腳本（`slice_venue_silence.py`、`whisper_verify_silence.py`、`whisper_label_venue_record.py`、`add_venue_keywords.py`、`eval_v08_quick.py`、`eval_v10_3way.py`）也是隊友寫的。`src/controller/` 韌體由團隊共同開發，靈巧手機構與馬達校正由隊友負責。原始逐人開發歷史在團隊 private repo。

---

## 1. 它怎麼運作

```
 🎤 麥克風                                                       🖐 靈巧手
   │                                                              ▲
   ▼                                                              │ 腱繩
 WM8978 audio codec ──► MFCC 特徵擷取 ──► CNN 模型推理 ──► 命令 ──► PWM ×5 ──► FOC 馬達驅動 ×5
 （收音晶片）           （把 1 秒聲音壓成    （TFLM，跑在        │        （PM30225V-0401）
                         頻譜特徵圖）        MCU 上的 TensorFlow） │
                                                                  └─ grasp / release / point / stop / demo
```

- **MFCC**（Mel-Frequency Cepstral Coefficients）：把聲音波形轉成「頻譜特徵圖」的標準做法，讓模型看圖而不是聽波形。
- **TFLM**（TensorFlow Lite for Microcontrollers）：讓神經網路在沒有作業系統的小晶片上跑的推理框架。
- **FOC**（Field-Oriented Control，磁場導向控制）：讓三相無刷馬達平順精準出力的控制演算法，由 PM30225V 驅動板內建處理。
- **腱繩式靈巧手**：馬達不裝在手指裡，而是像人類肌腱一樣用線拉動手指——機構參考 ETH Zurich 的開源 [ORCA Hand](https://www.orcahand.com)。

支援 5 個命令詞：**grasp**（握拳）、**release**（張開）、**point**（指向）、**stop**（停止）、**demo**（展示動作）。

## 2. 成果數字

| 指標 | 數字 | 來源 |
|---|---|---|
| 量化後辨識準確率（v0.2） | **99.33%**（test set；我訓練的賽前版本 v0.2，不是比賽上場的 v0.11） | [`docs/06_firmware/kws_benchmarks.md`](./docs/06_firmware/kws_benchmarks.md) §2 |
| 單次推理時間（雲端估算） | **69.7 ms**：ST Edge AI Developer Cloud 在 NUCLEO-G474RE 量到 68.9 ms，依時脈比 170/168 換算到 PM32F407；不是板上實測 | [`docs/06_firmware/kws_benchmarks.md`](./docs/06_firmware/kws_benchmarks.md) §2 |
| 單次推理時間（PM32F407 板上） | TFLM reference kernels 實測 3666 ms（`-Os`）／2515 ms、2453 ms（`-O2`），未達 500 ms 目標；改用 CMSIS-NN 後，程式註解記載推理節奏約 150–200 ms | [`docs/06_firmware/phase_8_verification_plan.md`](./docs/06_firmware/phase_8_verification_plan.md) H4；[`src/controller/kws_demo/main.c`](./src/controller/kws_demo/main.c) 註解 |
| 模型足跡 | Flash 35 KiB / RAM 32 KiB（int8 量化） | [`docs/06_firmware/kws_benchmarks.md`](./docs/06_firmware/kws_benchmarks.md) §2 |
| MCU 資源占用 | RAM 16.7%、Flash 3.4%；CPU 27.9%（4 Hz 推理）是以 69.7 ms 估算值 ÷ 250 ms 推得，不是板上實測 | [`docs/06_firmware/kws_benchmarks.md`](./docs/06_firmware/kws_benchmarks.md) §2 |
| 上機驗收 | 5 個命令詞 keyword detection 全數命中（functional pass） | [`docs/06_firmware/phase_8_verification_plan.md`](./docs/06_firmware/phase_8_verification_plan.md) |

> 表中 99.33%、69.7 ms、模型足跡與 MCU 資源占用都是 **v0.2**（我訓練的賽前版本）的數字，出處是 `kws_benchmarks.md` §2；repo 內附、比賽上場的 v0.11 是隊友重訓的版本，這幾項不是對 v0.11 量的。板上推理時間與上機驗收是團隊韌體上的量測。

## 3. 硬體

| 元件 | 型號 | 角色 |
|---|---|---|
| 主控板 | 強茂 **PM32F407ZGT7**（Cortex-M4 @ 168 MHz、1 MB Flash、192 KB SRAM + 64 KB CCM） | 收音、跑 KWS、發 PWM 命令 |
| 馬達驅動板 ×5 | 強茂 **PM30225V-0401**（Cortex-M0 @ 64 MHz，內建 FOC 與功率級） | 每張板獨立閉環控制一顆馬達 |
| 馬達 ×5 | **B1044** 三相空心杯 BLDC + 1:125 齒輪箱 | 拉腱繩 |
| 編碼器 | **MPS MA600** 磁編碼器（datasheet 見 [MPS 官網](https://www.monolithicpower.com/)） | 回報馬達角度 |
| 音訊 | 板上 **WM8978** codec + 電容麥克風 | 16 kHz 收音 |

## 4. Repo 結構

```
src/
├── controller/            PM32F407 主控 firmware
│   ├── ai/                MFCC 移植 + TFLM wrapper + KWS engine
│   ├── bsp/               audio capture / clock / PWM motor 驅動
│   ├── kws_demo/          ★ 主 demo firmware（GCC + Makefile）
│   ├── audio_demo/ hello/ 階段性驗證用小 firmware
│   └── logic/             手指動作控制邏輯
├── ml/                    KWS 訓練 pipeline（Docker + TensorFlow 2.15）
│   ├── voicemotion_kws/   訓練 / 量化 / 匯出模組
│   ├── scripts/           資料收集與 demo 工具
│   └── models/            訓練好的模型（.h5 / .tflite / model_kws.c）
└── driver/                PM30225V 端客製（參數配置為主）
tests/                     Unity C 單元測試 + Python golden 測試
docs/                      設計文件（見下方導覽）
proposals/                 賽前提案書（VoiceMotion / ProprioSense / 靈巧手調研）
third_party/               SEGGER RTT、pm_flasher（皆為可散布授權）
```

## 5. 快速上手

### A. 只想玩語音模型（不需要任何硬體）

```bash
cd src/ml
make build        # 建 Docker image（TF 2.15，第一次 ~10 min）
make pipeline     # 訓練 + 評估 + 量化 + 匯出（GPU ~5 min / CPU ~30 min）
python scripts/demo_mic.py   # 對著電腦麥克風喊命令詞，即時看辨識結果
```

> 訓練資料不隨 repo 發佈，要先照 [`docs/07_team/recording_guide.md`](./docs/07_team/recording_guide.md) 自己錄。已訓練好的模型在 `src/ml/models/`（隊友以現場錄音重訓的 v0.11，也就是比賽上場的版本），`demo_mic.py` / `demo_predict.py` 可直接用，不用重訓。

### B. 想燒進開發板

需要：PM32F407 EVB、J-Link、強茂 vendor pack（向強茂索取後解壓到 `vendor/`，已 gitignore）。

```bash
cd src/controller/kws_demo
make all          # GCC 建置（會印 Flash / SRAM 用量）
make flash-jlink  # J-Link SWD 燒錄
```

跳線與 mic 接法、RTT log 判讀等上機細節，見 [`docs/07_team/model_retrain_sop.md`](./docs/07_team/model_retrain_sop.md) §8.5–8.6 與 [`docs/06_firmware/vendor_bsp_pitfalls.md`](./docs/06_firmware/vendor_bsp_pitfalls.md)。

### C. 想重訓自己的模型

完整 8 步 SOP（錄音 → 訓練 → 量化 → 整合 → 燒錄 → 驗收，約 50 分鐘）：[`docs/07_team/model_retrain_sop.md`](./docs/07_team/model_retrain_sop.md)。

## 6. 文件導覽

| 想知道… | 看這裡 |
|---|---|
| 架構為什麼這樣設計（7 條決策紀錄） | [`docs/06_firmware/ADR.md`](./docs/06_firmware/ADR.md) |
| 完整軟體設計（模組 / 腳位 / 狀態機 / 記憶體） | [`docs/06_firmware/SDD_VoiceMotion.md`](./docs/06_firmware/SDD_VoiceMotion.md) |
| 模型效能演進與瘦身過程（記錄到 v0.2；v0.8／v0.11 的重訓紀錄在團隊 private repo） | [`docs/06_firmware/kws_benchmarks.md`](./docs/06_firmware/kws_benchmarks.md) |
| CPU / RAM / Flash 全系統預算 | [`docs/06_firmware/system_resource_budget.md`](./docs/06_firmware/system_resource_budget.md) |
| 靈巧手機構 + 全系統配線設計 | [`docs/06_firmware/orca_hand_system_design.md`](./docs/06_firmware/orca_hand_system_design.md) |
| 原廠 BSP 的 9 大踩坑（audio path 除錯必讀） | [`docs/06_firmware/vendor_bsp_pitfalls.md`](./docs/06_firmware/vendor_bsp_pitfalls.md) |
| Keil / GCC 工具鏈與 AC6 相容性修正 | [`docs/05_toolchain/keil_build.md`](./docs/05_toolchain/keil_build.md) |
| 馬達校正交接 | [`docs/01_motor_encoder/calibration_handoff.md`](./docs/01_motor_encoder/calibration_handoff.md) |

## 7. 比賽資訊

- **賽事**：MakeNTU 2026（台大電機創客松，36 小時），強茂集團企業獎——主題「驅動 AI，感知未來」
- **成績**：**第一名（首獎）**

## 8. License & 版權注意

- 隊伍自寫內容（`src/`、`tests/`、`docs/`、`proposals/`、`scripts/`）以 **MIT License** 授權，見 [`LICENSE`](./LICENSE)
- `third_party/` 內元件依各自授權散布（SEGGER RTT license、MIT），不適用本 repo 的 LICENSE
- 強茂（Panjit/Metawells）的 datasheet / EVB 電路圖 / sample firmware / Keil DFP **皆為原廠版權物，不包含在本 repo**；建置需要的 vendor pack 請向強茂索取後解壓到 `vendor/`（已 gitignore）
- 語音訓練資料（隊員錄音）屬個人資料，不隨 repo 發佈；重建資料集請照 [`docs/07_team/recording_guide.md`](./docs/07_team/recording_guide.md) 自行收集
