---
title: "ORCA-Inspired Dexterous Hand — System Wiring Design"
author: "thc1006"
date: "2026-04-20"
lang: zh-TW
toc: true
toc-depth: 3
---

# Executive Summary

本文件為 **MakeNTU 2026 強茂企業獎** *Proposal A VoiceMotion* 的**電路 + 機構一體設計規劃**。目標：語音指令驅動 **ORCA-inspired 腱繩式靈巧手**，基於強茂 **PM32F407 主控 + 5 張 PM30225V-0401 FOC 驅動板 + 5 顆 B1044 BLDC 馬達 + 板上 WM8978 音訊 codec**。

::: {.at-glance}
::: {.cell}
::: {.k}
主控 MCU
:::
::: {.v}
Cortex-M4 @ 168 MHz
:::
:::

::: {.cell}
::: {.k}
自由度 (DoF)
:::
::: {.v}
5 (欠驅動簡化)
:::
:::

::: {.cell}
::: {.k}
機構參考
:::
::: {.v}
ORCA Hand v2
:::
:::

::: {.cell}
::: {.k}
FOC 驅動板
:::
::: {.v}
5 × PM30225V
:::
:::

::: {.cell}
::: {.k}
馬達 + 編碼器
:::
::: {.v}
5 × B1044 + MA600
:::
:::

::: {.cell}
::: {.k}
音訊
:::
::: {.v}
WM8978 I²S2
:::
:::

::: {.cell}
::: {.k}
供電
:::
::: {.v}
12 V 5 A DC
:::
:::

::: {.cell}
::: {.k}
燒錄路徑
:::
::: {.v}
CH340 USB-ISP
:::
:::

::: {.cell}
::: {.k}
文件版本
:::
::: {.v}
v3.0 · 2026-04-20
:::
:::
:::

![系統總覽：PC 透過 USB/CH340 燒進 PM32F407；5× PWM 控制前臂 5 張 KXB 驅動板；FFC 連 5 顆 B1044 馬達；5 條腱繩拉 ORCA 手掌 5 指；12V PSU 並聯供電；WM8978 在板上負責收音 + 播放](img/system_block.png)

::: {.info}
**關鍵設計決策**：ORCA 原版 17-DoF 用 17 顆 Feetech 伺服；本案硬體只有 5 顆 B1044，因此取 **ORCA 的機構設計哲學**（腱繩、popping joints、被動復位）配上 **5 自由度欠驅動簡化**：每顆 B1044 透過單腱繩拉整指 MCP+PIP 合併彎曲，放棄外展與腕關節。
:::

---

# 1. ORCA Hand 官方規格

資料取自 arXiv 論文 **2504.04259**（2025-04）+ 官方 GitHub `orca_core` 的 `config.yaml` v2。

## 1.1 基本參數

| 項目 | 值 | 來源 |
|---|---|---|
| 全名 | **O**pen-source **R**eliable **C**ost-effective **A**nthropomorphic hand | paper |
| 自由度 | **17-DoF** | abstract |
| 驅動方式 | 腱繩驅動，馬達全部在前臂底座 | abstract |
| 內建校正 | auto-calibration + tensioning system | abstract |
| 觸覺感測 | 整合 tactile sensors | abstract |
| 關鍵特色 | **Popping joints** — 關節過載自動彈出不斷裂 | abstract |
| 組裝時間 | < 8 小時（單人） | abstract |
| 材料成本 | < **2,000 CHF** (~USD 2,200) | abstract |
| 耐久度 | > 10,000 cycles (~20 小時) | abstract |
| 機構 | ETH Zurich, Soft Robotics Lab | srl.ethz.ch |
| 官網 | <https://www.orcahand.com> | |
| 程式庫 | <https://github.com/orcahand/orca_core> | |
| 機構檔 | <https://github.com/orcahand/orcahand_description> | |
| 授權 | MIT License | |

## 1.2 17 個 joint 完整定義 (v2)

| # | Joint | 部位 | 範圍 (°) | motor ID |
|---|---|---|---|---|
| 1 | wrist | 手腕 | −65 ~ +35 | −1 |
| 2 | thumb_cmc | 拇指腕掌 | −45 ~ +33 | 17 |
| 3 | thumb_abd | 拇指外展 | −18 ~ +55 | 14 |
| 4 | thumb_mcp | 拇指掌指 | −25 ~ +100 | 15 |
| 5 | thumb_dip | 拇指遠端 | −15 ~ +107 | 16 |
| 6 | index_abd | 食指外展 | −30 ~ +25 | 4 |
| 7 | index_mcp | 食指 MCP | — | 3 |
| 8 | index_pip | 食指 PIP | — | 2 |
| 9 | middle_abd | 中指外展 | — | 5 |
| 10 | middle_mcp | 中指 MCP | — | 10 |
| 11 | middle_pip | 中指 PIP | — | 9 |
| 12 | ring_abd | 無名外展 | — | 6 |
| 13 | ring_mcp | 無名 MCP | — | −7 |
| 14 | ring_pip | 無名 PIP | — | 8 |
| 15 | pinky_abd | 小指外展 | — | −13 |
| 16 | pinky_mcp | 小指 MCP | — | 12 |
| 17 | pinky_pip | 小指 PIP | — | −11 |

原版走 **單一 serial bus daisy-chain** (baudrate 1 Mbps)；負號 = 邏輯反向。

## 1.3 為何不能 1:1 復刻

| 限制 | 原版 ORCA | 我們硬體 |
|---|---|---|
| 馬達數量 | 17 | **5**（+3 備） |
| 馬達類型 | Feetech 伺服（內建編碼器 + 位置環） | **三相 BLDC**（外掛 FOC）|
| 通訊介面 | 單一 serial daisy-chain | **5 獨立 PWM** 各自 FOC 閉環 |
| 腕 / 外展 | 獨立馬達 | 不做（5 顆都給手指）|
| 觸覺 | 整合 PCB | 選配 FSR |

::: {.tip}
**取捨原則**：**機構抄 ORCA，電子用自家**。我們拿 ORCA 的 STL（palm、finger、popping joint、tensioner）配上自己的 PM32F407 + PM30225V + B1044 電氣架構。
:::

---

# 2. 我們的簡化變形：5-DoF 欠驅動

## 2.1 動作取捨

| 動作 | 需要 DoF | 我們提供 |
|---|---|---|
| 五指握拳 (GRASP) | 5 | ✅ |
| 五指張開 (RELEASE) | 反向 | ✅ 被動彈簧復位 |
| 指向 (POINT) | 逐指獨立 | ✅ 5 獨立 PWM |
| 拇指對掌 | +2 | ❌ palm geometry 固定 |
| 手腕動作 | +1 | ❌ |
| 指獨立外展 | +5 | ❌ |

demo 動作集：**GRASP / RELEASE / POINT / STOP / DEMO** — 對應 Proposal A §2.5 KWS 詞彙表。

## 2.2 每根手指的機構細節

![單指腱繩路徑：馬達軸 → 捲輪 → 前臂導孔 → 手腕軸承 → 掌內導槽 → 指關節 → 指尖 anchor；背側彈簧負責復位](img/tendon_routing.png)

::: {.info}
**欠驅動原理** (RUKA Hand, arXiv 2504.13165 驗證方案)：一根腱繩同時連 MCP、PIP、DIP 關節。拉繩 → 三個關節依序彎曲 → 整指合攏。鬆繩 → 彈簧被動拉回伸直。複雜度最低。
:::

## 2.3 力矩 Budget 驗證

> 圖（略）：B1044-MA14MP125 馬達力矩 vs. 轉速特性曲線 — 見原廠規格 PDF（強茂提供，不隨公開 repo 發佈）。

| 工況 | 單指力矩 | 五指總計 |
|---|---|---|
| B1044 齒輪箱連續額定 | 300 mN·m | 1,500 mN·m |
| 扣除腱繩 70% 效率 | **210 mN·m** | **1,050 mN·m** |
| 單指點按 (50–100 mN·m) | ✅ 綽綽有餘 | — |
| 輕握 < 200 g 物品 | — | ✅ 200-400 mN·m |
| 夾果汁盒 | — | ✅ ~500 mN·m |
| 強力夾壓 | — | ⚠ demo 不需要 |

::: {.info}
所有 demo 操作在 **連續額定以下**，不會進堵轉區（367 mN·m 也低於齒輪箱瞬間容許 400 mN·m）。
:::

---

# 3. 完整電路設計

本章按子系統分解，每節都有 diagram + 對應表格 + 常踩坑的警告。

## 3.1 主控 ↔ 驅動板：PWM × 5 配線

![PWM 5 路信號流：每路獨立杜邦線從 MCU CN2/CN3 連到對應 KXB EVB P1 Pin 3；共地必要](img/pwm_routing.png)

| 馬達 | 指位 | TIM channel | MCU 腳 | AF | KXB 接口 |
|---|---|---|---|---|---|
| 1 | 拇指 | TIM3_CH1 | **PA6** | AF2 | **P1 Pin 3** |
| 2 | 食指 | TIM3_CH2 | **PA7** | AF2 | P1 Pin 3 |
| 3 | 中指 | TIM3_CH3 | **PB0** | AF2 | P1 Pin 3 |
| 4 | 無名 | TIM3_CH4 | **PB1** | AF2 | P1 Pin 3 |
| 5 | 小指 | TIM2_CH1 | **PA0** | AF1 | P1 Pin 3 |

> ⚠ **2026-05-09 更新**：v1 用 TIM1 PE9-14 + TIM3_CH1 PA6，已被隊伍接線版本（`docs/06_firmware/wiring_master_to_slaves.md`）取代為 TIM3_CH1-4 + TIM2_CH1。新版用一顆 timer (TIM3) 包 4 channel + TIM2 補第 5 路，省同步邏輯。Slave 已內建三相驅動，Master 不需要 TIM1 advanced timer 的死區/互補 PWM。詳見 SDD §3.3。

::: {.warn}
**EMI 風險**：PWM 線盡量避免與 12V 動力線捆綁。實測有雜訊可換 Ø22 AWG 絞線 / 屏蔽線。**共地是必要的**——沒共地時 duty 讀數會飄。
:::

> 圖（略）：PM30225V KXB EVB silkscreen（P1 控制接頭 + P2 馬達 Molex + P3 SWD + 驅動 IC 與 sense 電阻位置）— 見原廠 EVB 標示圖（強茂提供，不隨公開 repo 發佈）。

## 3.2 馬達 ↔ 編碼器：Molex 12-pin FFC × 5

![Molex 52745-1297 12-pin 腳位：6 條 UVW 相電流（各相 duplicate）+ VDD/GND + 4 條 SPI 給 MA600 encoder](img/molex_ffc.png)

::: {.crit}
**FFC 採購陷阱**：0.5 mm pitch FFC 有 **same-side** 與 **opposite-side** 兩種排列。**買錯 → UVW 相線接到 SPI 邏輯腳 → 上電瞬間燒 MA600 編碼器**。

**SOP**：收到馬達後，先微距拍兩端 Molex 金屬觸點方向，對比後再下單；建議**兩種各 3 條**備用。
:::

**FFC 長度**：馬達與 KXB 都放前臂同一盒 → 10-15 cm 夠用，太長增加相電流線損。

> 圖（略）：MA600 magnetic encoder 內部結構（TMR 磁感陣列 + CORDIC 角度運算 + SPI / ABZ / UVW / PWM 多種輸出）— 見 [MPS MA600 datasheet](https://www.monolithicpower.com/) 功能方塊圖。

## 3.3 電源架構

![12V 電源分配：AC → PSU → 5-way 分電板 → 5 張 KXB + PM32F407 EVB 並聯掛上同條 12V bus，GND 共地](img/power_dist.png)

### 電流預算

| 工況 | 單張 KXB | 5 張合計 | 12V PSU 需求 |
|---|---|---|---|
| 全部空轉 | 0 A | 0 A | <1 A idle |
| 全部輕負載 | 0.3 A | 1.5 A | ≥ 2 A |
| 一指輕握其他空 | 1.2 + 4×0.1 | 1.6 A | ≥ 2 A |
| **5 指同時堵轉（瞬間）** | 1.8 A | **9 A** | ⚠ 5 A PSU **會跳電** |

::: {.tip}
保守結論：**12V 5 A PSU 夠用 demo**，5 指同堵機率極低。想保險改 **12V 10 A**。
:::

### PM32F407 EVB 自動 Power Path

依 `docs/03_pm32f407/m4_evb_sheet03_power.md` §2：EVB 接 12V 時 Q1 AO3401 自動斷開 USB 5V 灌流；不接 12V 時 USB 5V 經 Q1 體二極體供電。**單 USB 供電或 USB + 12V 雙供電都自動處理**。

## 3.4 音訊路徑 (M2 階段)

![WM8978 I²S + I²C 完整接線：4 顆跳線帽 (J88/J93/J90/J94) 串在 I²S 訊號路徑上；PB8/PB9 I²C 透過 100Ω 阻抗匹配電阻接到 SCLK/SDIN；類比 I/O 走 3.5mm 孔](img/wm8978_wiring.png)

> 圖（略）：PM32F407 M4 EVB 完整 silkscreen（J88/J93/J90/J94 跳線、WM8978 U17、J19 MIC / J20 EAR 位置）— 見原廠 EVB 標示圖（強茂提供，不隨公開 repo 發佈）。

::: {.info}
**WM8978 I²C address**: `0x1A` (7-bit) / `0x34` (8-bit)。與板上 EEPROM (0x50) 及相機 (0x21-0x30) 同匯流排，**address 不衝突**。
:::

::: {.warn}
**PB14/PB15 共用衝突**：同時是 USB OTG D-/D+。用 I²S2 時 **USB OTG 不能啟動**；我們的 flash 走 CH340 USART (Type-C J8) 不是 OTG，不衝突。
:::

**外接音訊**：🎧 耳機 (3.5mm TRS) → J20 EAR_JACK；🎤 電容麥克風 → J19 MIC_JACK（板上 ~2 V MICBIAS）。

## 3.5 觸覺感測 (選配, M3 後)

![FSR 電壓分壓電路：10 kΩ 上拉 + FSR-402 對地，中點接 ADC；按壓 → FSR 電阻變小 → V_adc 降低](img/fsr_divider.png)

| 指 | FSR 型號 | MCU ADC |
|---|---|---|
| 拇指 | Interlink FSR-402 (Ø12.5mm) | **PA4** (ADC1_CH4) |
| 食指 | 同 | **PA5** (ADC1_CH5) |
| 中指 | 同 | **PC4** (ADC1_CH14) |
| 無名 | 同 | **PC5** (ADC1_CH15) |
| 小指 | 同 | **PB1** (ADC1_CH9) |

**線材**：每顆 FSR 出 2 條細線（訊號 + GND）→ 穿手掌腱繩同路徑 → 前臂接 MCU。建議 Ø 28 AWG 軟線 + 熱縮套管收邊。

---

# 4. 零組件 BOM

總預算範圍 **NT$ 700 – 1,500**（不含借用項與機構 PLA 線材）。

## 4.1 借用項（MakeNTU 組委會供應，須歸還）

| 品項 | Qty | 規格 |
|---|---|---|
| PM32F407 M4 EVB v1.0 | 1 | 主控 |
| PM30225V-0401 KXB EVB | 8（用 5 備 3）| FOC 驅動 |
| B1044-MA14MP125 + MA600 | 8（用 5 備 3）| BLDC + encoder |
| J-Link EDU mini | 1 | SWD 調試（非必要）|

## 4.2 採購清單 — A. 電子類

| # | 品項 | Qty | 規格 | NT$ | 出處 |
|---|---|---|---|---|---|
| 1 | 2.54 mm 跳線帽 | 10 | 標準短路帽 | 30 | 光華 / 蝦皮 |
| 2 | **12V 5A DC PSU** | 1 | 60W barrel 2.1/5.5 mm | 300-500 | 3C 店 |
| 3 | **5-way 12V 分電板** | 1 | terminal block / Wago | 50-150 | 光華 |
| 4 | **0.5 mm pitch 12-pin FFC** | 5+5 | ~15cm，同側+異側各備 | 500 | 專業電子 |
| 5 | 杜邦線公公 | 1 盒 | 20 cm × 40 條 | 50 | 蝦皮 |
| 6 | 有線耳機 3.5 mm | 1 | 手機耳麥 | 100-200 | 便利商店 |
| 7 | 電容麥克風 TRRS | 1 | 手機耳麥含 mic | 100-300 | 同上 |
| 8 | 熱縮套管 | 1 袋 | Ø 2-4 mm | 50 | 光華 |
| 9 | 3M VHB 雙面膠 | 1 卷 | 固定馬達 | 100 | 便利商店 |
| 10 | （選）FSR-402 | 5 | 指尖壓力感測 | 1,250 | SparkFun / 淘寶 |

## 4.3 採購清單 — B. 機構類

| # | 品項 | Qty | 規格 | NT$ |
|---|---|---|---|---|
| 1 | PLA 線材 | 1 卷 | 1.75 mm | 500 |
| 2 | Dyneema 腱繩 | 5 m | Ø 0.8-1.0 mm | 150 |
| 3 | 軸承 608ZZ Ø 8-10 mm | 10 顆 | 小型滑輪座 | 200 |
| 4 | 拉伸彈簧 | 5 | k ≈ 0.5-1 N/mm | 100 |
| 5 | M2 × 5mm 螺絲 | 30 | 不鏽鋼 | 100 |
| 6 | M3 × 8mm 螺絲 | 20 | 固定前臂殼 | 80 |

## 4.4 工具（非消耗）

| # | 品項 | 必要性 |
|---|---|---|
| 1 | 3D 印表機 | 🔴 必需 |
| 2 | 熱風槍（或打火機） | 🟡 收熱縮 |
| 3 | M2 細十字起子 | 🔴 必需 |
| 4 | 精密鑷子 | 🔴 穿腱繩 |
| 5 | 萬用電表 | 🟡 除錯 |
| 6 | 示波器 20 MHz+ | 🟢 驗 PWM |

---

# 5. 機構組裝流程

## 5.1 3D 列印（賽前）

- **STL 來源**：<https://github.com/orcahand/orcahand_description>，`v2/` 目錄
- **簡化建議**：只印 `palm_base` + `finger_*_proximal` + `finger_*_distal`；wrist / abduction 跳過
- **時程**：每指節段 ~2 hr @ PLA 0.2 mm → **5 × 3 × 2 ≈ 30 hr 列印時間**
- **替代**：直接買 **Amazing Hand** (Pollen Robotics, €200)，單腱繩架構就位；改馬達座尺寸即可

## 5.2 前臂 Motor Housing

簡單 ABS/PLA 長方盒 — 內部尺寸 **120 × 80 × 70 mm**，容納 5 × (馬達 + KXB) 直排：

- **背面出線**：12V DC jack · 5× PWM 杜邦 · USB-C 連 PM32F407
- **前面出線**：5 × Ø 2 mm 腱繩出線孔

## 5.3 腱繩穿線 + 張力調整

每指獨立張力調節螺栓（仿 ORCA auto-tensioning 設計）。

::: {.tip}
**組裝 SOP**：① 手指張開到極限 → ② 拉緊腱繩 → ③ 鎖張力螺栓。日常微調只轉這顆螺栓。
:::

---

# 6. 建構順序（MVP-first）

![6 階段 MVP-first 流程 — 綠=已完成，橘=待執行，紫=未來](img/build_flow.png)

## 階段 1 — 純 MCU + 音訊（今天可驗，不需手掌）

- [x] 板上 D4 電源 LED 亮
- [x] CH340 auto-ISP + keystone hello M0
- [ ] 4 顆跳線帽 J88/J90/J93/J94 閉合
- [ ] Keil build vendor I2S_Audio + `apply_vendor_patches.sh` → flash → UART banner
- [ ] 改寫為 I²S full-duplex loopback → 麥克風 → 耳機 → **M2 完成**

## 階段 2 — 單馬達閉環（開箱 1 顆 B1044 + 1 張 KXB）

- [ ] FFC 腳位驗證（目視 + 萬用表連續性，**不通電**）
- [ ] 12V PSU → 單張 KXB，上電驗無煙
- [ ] Flash vendor PM30225V sample V 變體（預設 FOC 參數）
- [ ] PM32F407 PA6 (TIM3_CH1) PWM duty=30% → 馬達轉
- [ ] 示波器量 UVW 三相波形（若有示波器）

## 階段 3 — 5 馬達同步（桌上 5 顆並排）

- [ ] 12V PSU + 分電板 → 5 張 KXB 並聯
- [ ] 5× PWM 同時輸出 duty=0 → 5 顆靜止
- [ ] 逐顆 duty=30% → 都轉；同步 duty=30% → 全轉（< 2 A）

## 階段 4 — ORCA 手掌 + 腱繩

- [ ] 印 ORCA palm + 5 指
- [ ] 組裝、穿腱繩、張力調整
- [ ] 單指測試：手動拉 → 合攏 → 放 → 彈回
- [ ] 馬達接腱繩 → duty=50% 1 sec → 指動 → **M1 完成**

## 階段 5 — 語音控制（M3-M7）

- [ ] 錄 5 詞各 50 段 → DS-CNN 訓練
- [ ] 板上 MFCC + TFLM 推理 → 印 label
- [ ] label → `hand_control_execute()` → 5 路 PWM pattern
- [ ] 端對端：說 "Grasp" → 手合；"Release" → 手開

## 階段 6 — Demo 彩排（M8）

- [ ] LCD 顯示 + 節能計數
- [ ] 20 次彩排
- [ ] 降級方案備妥（硬碼 demo sequence）

---

# 7. 風險管理 + 降級方案

| 風險 | 機率 | 影響 | 降級 |
|---|---|---|---|
| 12V 5A PSU 跳電（5 指同堵轉） | 中 | demo 中斷 | 升級 12V 10A；軟體限制同動馬達數 |
| **FFC 腳位買錯** | 中 | **燒 MA600** | 目視 + 萬用表驗證後再通電 |
| 3D 列印手指斷裂 | 中 | 少一指 | 印雙份；ORCA popping joints 耐摔 |
| 腱繩張力不均 | 高 | 指動作不一致 | 每指獨立調節螺栓 |
| KWS 識別率 < 90% | 中 | demo 卡關 | 降級為 SW1 按下 = 硬碼動作 |
| WM8978 I²C 初始化失敗 | 低 | 無麥克風輸入 | PA1 ADC + 外接 MEMS mic module |
| 馬達 4/10 才到（已過）| 確定 | M1 無法提前 | 已用 keystone M0 替代 |
| Keil AC6 bug 重現 | 低 | USART_Printf 卡 | `patches/apply_vendor_patches.sh` 已修；PR #1 已發 |

---

# 8. 開發工具鏈對照表（已驗）

| 工具 | 版本 | 角色 | 狀態 |
|---|---|---|---|
| Keil MDK | 5.37 + ARMCLANG 6.18 | vendor sample build | ✅ |
| cpackget | 0.4.0 | DFP 安裝 | ✅ |
| Python | 3.13 | host scripting | ✅ |
| keystone-engine | 0.9.2 | M0 Thumb-2 組譯 | ✅ |
| stm32loader | 0.7.1 | Bootloader 客戶端 | ✅（備用）|
| pyserial | 3.5 | DTR/RTS 控制 | ✅ |
| intelhex | — | .hex → .bin | ✅ |
| Pandoc | 3.9.0.2 | MD → HTML | ✅ |
| **Mermaid CLI** (`@mermaid-js/mermaid-cli`) | latest | flowchart → PNG | ✅（本次新裝）|
| **schemdraw** | 0.22 | circuit schematic → PNG | ✅（本次新裝）|
| Microsoft Edge headless | 系統附帶 | HTML → PDF | ✅ |
| gh CLI | — | GitHub PR / issue | ✅ |

---

# 9. 關鍵參考 URL

| 資源 | URL |
|---|---|
| ORCA Hand 官網 | <https://www.orcahand.com/> |
| ORCA Hand 論文 | <https://arxiv.org/abs/2504.04259> |
| ORCA Core Python | <https://github.com/orcahand/orca_core> |
| ORCA Hand URDF / MJCF / STL | <https://github.com/orcahand/orcahand_description> |
| ORCA 模擬 | <https://github.com/orcahand/orca_sim> |
| ETH Zurich SRL | <https://srl.ethz.ch/orcahand> |
| 本案 repo（公開發佈版） | <https://github.com/aericheng/voicemotion> |
| Keil AC6 bug issue | 隊伍內部 issue tracker（分析全文見 docs/05_toolchain/keil_build.md） |
| SunboAZ HK32 fix PR | <https://github.com/SunboAZ/hk32l08x-sdk-2024-12-02-V1.0.4/pull/1> |
| RUKA Hand | <https://ruka-hand.github.io/> |
| AmazingHand (Pollen) | <https://github.com/pollen-robotics/AmazingHand> |
| Mermaid | <https://mermaid.js.org/> |
| schemdraw | <https://schemdraw.readthedocs.io/> |

---

# 10. 下一步行動清單

- [ ] 採購 10 顆跳線帽 + 12V 5A PSU + 5-way 分電板 + FFC × 5 + 耳機 + 麥克風
- [ ] 下載 ORCA Hand v2 STL 開始列印（先印 3 指試水溫）
- [ ] 跑階段 1：4 跳線帽閉合 + Keil build I2S_Audio + flash + UART 驗 banner
- [ ] 跑階段 2 / 3：馬達單張 → 多張驗通
- [ ] 等機構到位後進階段 4：腱繩 + 手指
- [ ] 追 Aaron Huang email 回覆 + SunboAZ PR 狀態

---

# 附錄 A：Diagram 生成方法（版本控制可重現）

**Mermaid 流程圖**（`img/_sources/*.mmd`）：

```bash
npx @mermaid-js/mermaid-cli mmdc \
  -i system_block.mmd -o ../system_block.png \
  -b white -t neutral --width 1600
```

**schemdraw 電路圖**（`img/_sources/fsr_divider.py`）：

```bash
python img/_sources/fsr_divider.py
```

**PDF 重建**：

```bash
PANDOC="pandoc"
"$PANDOC" orca_hand_system_design.md \
  --standalone --css pdf_style.css \
  --embed-resources --toc --toc-depth=3 \
  -o orca_hand_system_design.html

"/c/Program Files (x86)/Microsoft/Edge/Application/msedge.exe" \
  --headless=new --disable-gpu \
  --print-to-pdf=orca_hand_system_design.pdf \
  "file:///.../orca_hand_system_design.html"
```

---

*panjit-voicemotion · MakeNTU 2026 強茂企業獎 · author thc1006 · v3.0 · 2026-04-20*
