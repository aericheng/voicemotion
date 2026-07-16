# Pre-flight checklist — full system bring-up

Master (PM32F407) + 5× slave (PM30225V) + audio + 5 條 PWM 接線一起跑之前必跑這個。
順序很重要 — 跳步驟會燒板或假成功（debug 半小時找不到原因）。

---

## ① Master EVB 硬體準備（不上電）

| 項目 | 檢查 |
|---|---|
| **J63 跳帽** | 接到 BOOT0↔GND 那兩 pin。沒接會卡 BootROM、user firmware 不執行（症狀：USART silent、PC 卡 0x1FFF0000 區） |
| **J88 / J89 / J93 / J94** | 4 顆 audio jumper 全短。漏 J89 → ADCDAT 不通、mic peak=0；漏 J94 → codec MCLK 沒進、ADC 不啟動 |
| **J19 mic** | 必須 **2-pole TRS**（2 個黑環）。TRRS（3 個黑環）的 mic signal 在 Sleeve、被 J19 短路到地 → peak=0 |
| **J80 / J81** | 跳帽裝。USART1 PA9/PA10 經 CH340。**不裝燒不到 USART log**（J-Link RTT 還能用） |
| **SW2 reset 鈕** | 確認彈回正常（卡住 = chip 永遠 reset） |
| **J-Link 接 J2 SWD** | SWDIO/SWCLK/GND/VTref 4 條對 silk。VTref 接 3V3（J-Link 自己 sense，不要灌 5V） |

## ② Slave 5 顆硬體準備（不上電）

| 項目 | 檢查 |
|---|---|
| **5 顆 P1 Pin5 (VIN)** | 並聯到同一個 12V 電源、共 GND 到 P1 Pin4 |
| **5 顆 PWM 輸入線** | 從 master 5 個 pin（**PA0 / PA6 / PA7 / PB0 / PB1**）拉到各自 slave 的 PWM capture pin（看隊友 wiring doc 或板 silk） |
| **5 顆 GND 共地** | 跟 master USB GND 同一個參考點。**slave 12V 電源負極 + master USB 負極 + 5 條 PWM 線的 GND** 必須是同一網路 |
| **馬達 12-pin Molex** | 各自接到 5 顆 slave 的 motor connector，方向不要插反（FFC 有 silk 對位） |

## ③ 上電順序（**這個順序很重要**）

1. **5 顆 slave 先上 12V**（VIN）
   - 等約 **2 秒**
   - 視覺確認：每顆轉子輕微震一下後安靜（d 軸對齊校正完成、進 RUN）
   - 如果某顆沒震 → 該顆校正失敗、可能是 slave 沒燒進去或 motor 沒接好
2. **master 上 USB 5V**
   - LED PC3 開始閃（heartbeat）
   - 約 1 秒後 USART/RTT 會印 `M3 KWS demo + M4 motor glue` 之類字樣
3. **講話測試之前** — 5 指應該都 **限制狀態**（slave 收到 master 的 0% PWM → SOFTSTOP → 手指自由）

## ④ J-Link RTT 開（debug 用）

```bash
# 另一個 terminal（不影響燒錄）
"/c/Program Files/SEGGER/JLink_V942/JLinkRTTViewer.exe"
# 或命令列
"/c/Program Files/SEGGER/JLink_V942/JLinkRTTLogger.exe" -Device STM32F407ZG -If SWD -Speed 1000 -RTTChannel 0 rtt.log
```

連上之後會看到 `[RTT] alive, pre-init` → `[RTT] NVIC cleared` → `[RTT] bsp_clock_init done` → `[RTT] audio_capture_init returned` → `[RTT] pwm_motor_init done`。

任何一條沒出現就是該模組 init 卡住，從那條往回查。

## ⑤ Demo 測試 happy path

| 動作 | 預期 USART/RTT | 預期手指 |
|---|---|---|
| 不講話 | `#N label=5 conf=X accepted=0` 持續 | 5 指自由（PWM=0 SOFTSTOP）|
| 講「GRASP」 | `#N label=0 conf=≥217 accepted=1` + `-> plan loaded (5 fingers)` | 5 指彎到 ~78% 位置、保持不放 |
| 講「RELEASE」 | `#N label=1 ... accepted=1` + `-> plan loaded` | 5 指展開到 ~22% 位置、保持不放 |
| 講「POINT」 | `#N label=2 ... accepted=1` + `-> plan loaded` | 食指展開、其他 4 指彎曲 |
| 講「STOP」 | `#N label=3 ... accepted=1` + `-> plan loaded` | 5 指軟下來（slave SOFTSTOP）|

## ⑥ 視覺 debug — 三類常見問題

### 方向反了（GRASP 變 RELEASE 或反之）
編 `src/controller/logic/finger_motion.c:97-105` 把 CLOSE/OPEN 兩條 case 順序對調 →
重 build/燒 master only。

### 5 指 home 不齊
編 `src/controller/logic/finger_motion.c:76-82` 的 `home_offset_pct[5]` table。
- 該指比別人彎少 → ADD 正值（+5 / +10）
- 該指比別人彎多 → SUBTRACT 負值（-5 / -10）
- 1% PWM ≈ 馬達軸 ~2°，1:125 減速後 ≈ 手指端 ~0.016°，視覺偏移通常需 ±2..±10
重 build/燒 master only，slave 不動。

### 講話沒反應
1. RTT 看 `peak=` — 該數字 < 200 表示 mic 訊號太弱（檢查 J19 mic / J88-94 jumper / mic gain）
2. RTT 看 `label=` — 永遠 5 (SILENCE) 表示模型沒識別（mic OK 但 model retrain 結果未燒進）
3. RTT 看 `accepted=` — 永遠 0 表示 confidence threshold 沒過（`confidence.c` accept_threshold_q8）

---

## 緊急斷電

```
1. 拔 master USB（停止 PWM 命令）
2. 拔 slave 12V
3. 馬達會慣性轉一下後停下
```

順序倒過來（先拔 slave 12V）會讓 master 繼續發 PWM 給斷電的 slave，UART 線可能被 slave 反向漏電 latch up。**先拔 master 比較安全**。
