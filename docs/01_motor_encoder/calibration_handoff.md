# 馬達校正交接 — 給隊友的協作文件

> **目的**:把廠規格、預期量測值、和我們(主控板 firmware 端)需要回傳的數字整理成一份。
> **接收人**:正在用 PM30225V × 5 顆做「電流 + 位姿校正」的隊友。
> **狀態**:廠規格已從 vendor 7z 拉出,等校正實測值對齊。

---

## 1. 一段話 TL;DR

我們(主控板那邊)需要從你校正完之後拿到 5 個數字,寫進 firmware 才能做後續閉迴路位置控制 + 過電流保護:

| 我們要的 | 用途 |
|---|---|
| **每顆馬達 1 A 對應的 ibus ADC raw count** | 主控板從 telemetry 收到的 ibus 換算成安培數 |
| **stall 時實測 ibus**(堵轉電流) | 設過電流警戒線(目前廠數據是 1.8 A,實測校正) |
| **每顆馬達的 `THETA_OFFSET` 值**(vendor 流程,5 個整數) | FOC 起步的編碼器電氣相位偏移,**寫進 slave firmware 的 source code**,每顆馬達各自重新編譯燒錄;沒校會起步抖動 / 失步 |
| **每顆 finger 機構展開零點對應的 MA600 raw count**(5 個 0–32768) | hand_control 閉迴路控制要的「finger 完全展開 = 角度 X」基準 |
| **MA600 SPI 讀出的角度遞增方向**(收掌 = 角度 ↑/↓) | 確認 firmware 馬達轉向不接反 |
| **finger 物理行程 vs 角度的線性方程** | 主控板閉迴路位置控制要的對應表 |

詳細請見下面各節。

> ⚠️ **THETA_OFFSET ≠ finger 機構零點**。前者是 vendor sample firmware 內建的「電氣相位校正」(MA600 raw vs 馬達轉子實際電氣角度的固定偏移),vendor PDF + slave_firmware_mod_recipe.md 都已詳細記錄怎麼跑;後者是「finger 機構展開時編碼器讀什麼」,屬於我們應用層自己的 reference。**兩個都要校,流程不同**(§3.2A vs §3.2B)。

---

## 2. 廠規格已知資料(這些不用重量)

### 2.1 B1044 馬達電氣特性

> 來源:`強茂.7z 內 / B1044-MA14MP125-12.0-0084外形圖与特性曲線.txt`(extract 自 7z 內的廠 PDF)

| 工作點 | 速度 (rpm) | 電流 (A) | 力矩 (mN·m) |
|---|---|---|---|
| 空載 | 306.4 | 0.10 | 0 |
| **額定** | **214.6** | **0.61** | **110** |
| 堵轉 | 0 | **1.8** | 367 |

| 機械 | 數值 |
|---|---|
| 額定電壓 | 12 V |
| 減速比 | 1 : 125 |
| 齒輪箱額定力矩 | 300 mN·m |
| 齒輪箱瞬間力矩 | 400 mN·m |
| 連接器 | MOLEX 52745-1297(12 pin: U/U/V/V/W/W/VDD/GND/SCK/MOSI/MISO/CSN) |
| 馬達總長 | 約 54 mm(10.4 馬達 + 43.6 齒輪箱) |

### 2.2 PM30225V FOC 預設參數(vendor sample 已設好)

> 來源:`強茂.7z 內 / PM30225V-0401/.../PM30225V_0405BH_2R_Sample/APP/H/MC_Parameter_M0.h`

| Parameter | 值 | 意義 |
|---|---|---|
| `DISP_MAX_DUTY_PARA` | **84.64 %** | vendor 預設 PWM duty 上限 |
| `DISP_MAX_CURR_PARA` | **5.00 A** | display 滿格電流(per-unit 5 A 對應 32768 raw) |
| `ALM_OCP_LEVEL_PARA` | 26213(raw) | over-current 警報觸發 ADC 值 |
| `ALM_OCP_TIMES_PARA` | 5 | OCP 防彈跳次數 |
| `OBMODE` | `BEMFOB` | sensorless 反電動勢觀測器(不是 SMO) |
| `RAMP_MODE` | `ADAPTIVE_RAMP` | 自適應升速 |

### 2.3 ibus ADC channel(V variant — KXB EVB)

> 來源:`PM30225V_0405BH_2R_Sample/APP/H/config.h`

```c
#define ADC_ISHUNT_CHANNEL   (ADC_CHANNEL_OPA0)   // 母線平均電流(我們 telemetry 讀的就是這個)
#define ADC0_BUS_VOL_MSK     (ADC_CHANNEL_10)     // 母線電壓
#define ADC0_VSP_CHANNEL     (ADC_CHANNEL_4)      // VSP 類比輸入
```

> ⚠️ **V variant 與 Q variant 的 ADC channel 不同**(Q 變體把 OPA0 / OPA1 的 A/B 相互換)。
> 你燒的是 V_Sample 還是 Q_Example?如果是 Q_Example 又移植到 KXB,要先確認 config.h 沒被改錯。

### 2.4 ibus 換算公式(廠 vendor 的 per-unit 定義)

> 來源:`PM30225V_0405BH_2R_Sample/APP/H/user_app_sub.h`

```c
#define P_POWER_IBUS_PU   (5)   // A — VDD/Rshunt/IGAIN 算出的 5 A 滿格
#define P_POWER_VBUS_PU   (55)  // V
```

**公式**:`amps = ibus_raw × 5.0 / 32768`

| 期望情境 | 換算 |
|---|---|
| 1 A | ibus_raw ≈ 6553 |
| 0.61 A(額定)| ibus_raw ≈ 4000 |
| 1.8 A(堵轉)| ibus_raw ≈ 11800 |

⚠️ **這是廠出貨設定值。實際每顆馬達 + 每張 PM30225V 的 ADC offset 可能差幾十到幾百 raw。要你校正才知道實際 scaling。**

### 2.5 MA600 編碼器規格

> 來源:`強茂.7z 內 / MA600GQ.txt`(extract 自 MPS 原廠 datasheet)

| 項目 | 值 |
|---|---|
| 解析度 | 12-bit ~ 15-bit 可配置 |
| 工廠 INL | < 0.6° |
| 用戶 32-pt LUT 校正後 INL | **< 0.1°** |
| 頻寬 | 12 kHz @ 12.5-bit |
| 介面 | SPI(角度+配置)、SSI、ABZ(1-4096 PPR)、UVW、PWM、Multi-turn |
| 電源 | 3.3 V |
| 安裝 | End-of-shaft / Side-shaft 都支援 |
| 零點 | 寫 NVM 永久存(可設 32-pt 修正表) |

**最常用讀法**(SPI):
```
MOSI: 0x0000  (空 read)
MISO: 16-bit angle (其中高 12 bit 是角度,低 4 bit 是 status)
angle_deg = (raw >> 4) × 360.0 / 4096
```

---

## 3. 你校正時應該量的(checklist)

### 3.1 電流校正(每顆馬達一份,共 5 份)

最少做這 4 個工作點,記錄 ibus ADC raw count:

| 條件 | 預期 raw | 你量的 raw | 安培表讀數 |
|---|---|---|---|
| 馬達不通電(zero offset)| ≈ 0 | __ | __ |
| 12 V 空載 | ≈ 655 | __ | __ |
| 12 V + 機構正常負載(實際)| 約 4000±? | __ | __ |
| 12 V + 完全堵轉 | ≈ 11800 | __ | __ |

⚠️ **堵轉測試別超過 10 秒**,否則馬達會燒。看到 raw 飆超過 13000 就立刻切電源。

### 3.2A `THETA_OFFSET` — 電氣相位校正(vendor 流程,每顆馬達一個整數)

> **權威來源**:vendor `DEMO1-電壓控制模式.pdf` p.4–7 + `DEMO2-速度控制模式.pdf` p.4–7(兩個 PDF 校正流程一字不差),解壓後在原始 zip 內。詳細實作方式 + 沒 J-Link 怎麼讀出 offset 值見 `docs/06_firmware/slave_firmware_mod_recipe.md` Mod #2。

#### 為什麼必要

每顆 MA600 磁性編碼器跟轉子磁鐵的相對裝配角度都有少量誤差。沒校 FOC 起步會抖動 / 失步 / 高速失準。**速度迴路(DEMO2)對 offset 比電壓迴路(DEMO1)更敏感**,PID 會把 angle error 放大成 oscillation。

#### 流程(每顆都做一次)

1. 在 vendor sample `APP/H/user_app_sub.h` 改:
   ```diff
   -#define P_MOTOR_THETA_CALIBR_EN  (0)
   +#define P_MOTOR_THETA_CALIBR_EN  (1)
   ```
2. Build + 透過 Master 燒進該 Slave + 進 debug mode + 點 D 按鈕 + Run
3. 校正模式跑完(`eFSM` 顯示 `0x06 E_FSM_SYS_CALIBR`),從 `gS_Motor.mS_Ctr.unTheta_offset` 讀 offset 整數值
   - vendor 範例值:DEMO1 = `15659`、DEMO2 = `17518`(**你的 5 顆會是不同 5 個值**)
   - 沒 J-Link 怎麼讀:詳見 `slave_firmware_mod_recipe.md` Mod #2 的 RTT / USART 替代路徑
4. 把該值填進 `APP/H/app_sub.h::THETA_OFFSET`,把 `P_MOTOR_THETA_CALIBR_EN` 改回 `0`
5. **重新編譯一份 slave firmware**(這顆馬達專屬),再透過 Master 燒回去
6. 重複 5 次,得到 **5 份不同的 slave.bin**(只有 `THETA_OFFSET` 一行差別)

#### 輸出格式 — 給我們(Master 端)的部分

主控板**不需要**這 5 個值(它們已經寫死在各 slave firmware 裡)。只要記:

| 馬達 ID | THETA_OFFSET 寫進 slave bin |
|---|---|
| Thumb (M0)  | __ |
| Index (M1)  | __ |
| Middle (M2) | __ |
| Ring (M3)   | __ |
| Pinky (M4)  | __ |

紀錄目的:Slave 燒錯版本 / 馬達搬位置時可以追蹤。

---

### 3.2B Finger 機構零點 + 方向(我們應用層的 reference)

#### 為什麼必要

THETA_OFFSET 校的是「MA600 vs 馬達轉子電氣相位」 — 這是 motor-internal,FOC 自己用的。
**機構零點**是「finger 完全展開時 MA600 SPI 讀回多少 raw」 — 這是 application-level,主控板閉迴路位置控制要拿來算 finger 應該轉到哪。

(MA600 也可以校 chip-level NVM 零點,但跟 vendor sample 不衝突 — vendor 用 raw 角度差再加 THETA_OFFSET 算電氣相位,絕對零點偏一點不影響 FOC,只影響我們應用層。)

#### 步驟

1. **THETA_OFFSET 校好之後**,馬達能正常運轉
2. 把 finger 機構手動扳到「**完全展開**」位置(食指等於伸直)
3. 主控板 SPI 讀 MA600 角度,記下 raw count(0–4095 for 12-bit)
4. 慢慢轉到「**完全收攏**」位置,再讀一次
5. 轉動 1 圈以上看 raw 是不是 monotonic(沒跳變)— 確認 finger 行程跟 MA600 角度線性

#### 方向確認

收攏方向 → MA600 角度該**遞增**(0° → 30° → 60° → ...)。如果遞減,有兩條路:
- 改 firmware 端 `finger_motion.c` 的 sign(我們程式裡處理)
- 改 MA600 chip 的 `DIRECTION` register(SPI 寫 NVM)
- 推薦前者,改硬體 chip 配置不可逆。

#### 輸出格式 — 主控板真正要的

| 馬達 ID | 完全展開時 raw | 完全收攏時 raw | 方向(收掌 = ↑ / ↓)| 中間是否線性 |
|---|---|---|---|---|
| Thumb (M0)  | __ | __ | __ | __ |
| Index (M1)  | __ | __ | __ | __ |
| Middle (M2) | __ | __ | __ | __ |
| Ring (M3)   | __ | __ | __ | __ |
| Pinky (M4)  | __ | __ | __ | __ |

### 3.3 finger 物理行程 ↔ 馬達角度 線性方程

腱繩傳動,每顆馬達轉幾圈才能讓 finger 從完全展開到完全收攏?

```
finger_pos_pct = a × motor_angle_deg + b
```

請量:
- **a = (?)** %/° (斜率)
- **b = (?)** %  (offset,通常等於 0,因為零點已經對在「完全展開 = 0%」)

或更直觀地給我:
- **完全展開** → MA600 read = ___° (應該是零點 = 0°)
- **完全收攏** → MA600 read = ___°
- 中間是線性嗎?還是有 dead zone?

---

## 4. 我們(主控板)會用這些數字做什麼

| 你給的數字 | 我們在 firmware 怎麼用 |
|---|---|
| 1 A 對應的 ibus_raw | 主控板把 telemetry 6-byte frame 內的 ibus 換算成安培數,顯示在 LCD 上 |
| stall 實測電流 | `src/controller/logic/hand_control.h` 加入 `HAND_OCP_RAW_THRESHOLD`,主控板偵測到任一馬達超過此值就立刻送 PWM=0 |
| MA600 零點 | 寫進 NVM 後,主控板不需要每次開機都校,直接 SPI 讀就拿到絕對位置 |
| MA600 方向 | 確認後 firmware `finger_motion.c` 的閉迴路控制方向不會搞反 |
| finger ↔ 角度方程 | `finger_motion_sample_duty()` 後續加閉迴路版本,用 PI 控制器把當前位置開到目標位置 |

---

## 5. 不需要量的(廠資料夠精確)

- 馬達電壓常數 / 力矩常數(廠規格表已給)
- 齒輪箱減速比 1:125(機械固定)
- MA600 解析度 / 頻寬(配置即可)
- PM30225V 的三相 BEMF channel(`config.h` 已寫死)
- FOC 控制環 PI 增益(`MC_Parameter_M0.h` 已調好,別改)

---

## 6. 安全提醒

1. **堵轉測試 ≤ 10 秒**:超過會燒空心杯線圈。看到 ibus raw > 13000 立刻切電源。
2. **PM30225 OCP 7 A**:廠 IC 內建,但堵轉 1.8 A 遠低於這個值,**不會自動斷電**。
3. **電源穩定**:如果用實驗室電源,把電流上限設 2.5 A 當第二層保險。
4. **5 顆都同一規格**:不要混用不同批次 — 校正數據對不上。

---

## 7. 引用來源(都在 7z 裡 + 本 repo `docs/`)

- B1044 規格 → `B1044-MA14MP125-12.0-0084外形圖与特性曲線.pdf`(7z 內,本 repo `docs/01_motor_encoder/B1044_motor.md` 有提取)
- MA600 → `MA600GQ.pdf`(7z 內,本 repo `docs/01_motor_encoder/MA600_encoder.md` 有提取)
- PM30225V FOC params → `PM30225V_0405BH_2R_Sample/APP/H/MC_Parameter_M0.h`(7z)
- ADC channel 配置 → `PM30225V_0405BH_2R_Sample/APP/H/config.h`(7z)
- ibus per-unit 換算 → `PM30225V_0405BH_2R_Sample/APP/H/user_app_sub.h`(7z)

---

> 校正完後請把 §3.1 / §3.2 的表填好回傳;**或**直接 push 一個 PR 到 `docs/01_motor_encoder/` 加一份 `calibration_results.md`,把實測值放進去。
