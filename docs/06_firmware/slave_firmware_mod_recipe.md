# Slave Firmware Modification Recipe

> **Base：vendor `PM30225_DEMO2 - speed mode.zip`**（**不是** DEMO1 voltage mode）。
> 兩個差異：
> - DEMO2 跑 **PID 速度閉迴路**（用 MA600 encoder feedback），靈巧手抓物時負載增加 PID 自動補償，比 DEMO1 開迴路電壓控制穩
> - DEMO2 命令變數 `vsp_spd_cmd = 0–4095`（12-bit ADC raw）→ 轉速 0–100%；DEMO1 是 `Vqcmd = 0–16000` → 輸出電壓
>
> Source 差異不只一個 `#define`：DEMO2 比 DEMO1 多一個 `foc_config.h`，且 `app_state.c / app_sub.c / FW_interface.c / MC_Parameter_M0.h` 都不同。**用 DEMO2 zip 當起點，不是改 DEMO1**。
>
> Vendor 出廠 DEMO2 跑得了 ✅，但**對 VoiceMotion 整合來說不夠用**。本 recipe 列出三項必要修改 + 兩項可選優化，**從 vendor 解壓到 5 顆 Slave 都燒好**的完整路徑。
>
> 適用前提：
> - Master 已先燒 `fw.bin`（programmer mode），詳見 `third_party/pm_flasher/README.md` 跟 `docs/05_toolchain/flash_master_recipe.md`
> - 5 顆 Slave 都用 Master 走 bit-bang SWD（PC0=SWDIO / PC2=SWCLK / GND）燒錄
> - 沒人有 J-Link 也行，**全程靠 Master + stm32flash + 隊伍流程**

---

## 必須修改三件事

### Mod #1 — VSP 電壓範圍調成 3.3V（vendor 預設 5V，跟 Master 不匹配）

**為什麼必要**：vendor `user_app_sub.h:50-52`：
```c
#define P_VSP_STOP   (0.2)   //V
#define P_VSP_START  (0.5)   //V
#define P_VSP_MAX    (4.5)   //V    ← 這個是全速門檻
```
Master PWM duty 0–100% 經 RC 濾波後 → DC 電壓 0–3.3V（Master VDD 上限）。但 vendor 預期 0.5V→4.5V map 到「最低速→全速」。意思是 **Master 拉到 100% PWM 也只能 produce ~3.3V，落在 (3.3-0.5)/(4.5-0.5) = 70% 全速門檻**，馬達永遠到不了 vendor 規畫的 max RPM。

**修法**：在 `APP/H/user_app_sub.h` 把 `P_VSP_MAX` 改成 `(3.0)`（留一點 headroom 給 Master 不要拉到剛好滿）：

```diff
-#define P_VSP_MAX    (4.5)   //V
+#define P_VSP_MAX    (3.0)   //V  // adjusted for Master 3.3V PWM-RC output
```

`P_VSP_FACTOR_PARA` 是基於這三個值算出來的（vendor 說 "Modification is prohibited"），改 `P_VSP_MAX` 後它會自動跟著變。

---

### Mod #2 — 編碼器 offset 校正（每顆馬達獨立）

**為什麼必要**：每顆 MA600 磁性編碼器跟磁鐵的相對角度都有~少量誤差，**沒校正會讓 FOC 起步抖動 / 失步 / 高速失準**。**速度迴路（DEMO2）對 offset 偏差比電壓迴路（DEMO1）更敏感**，PID 會把 angle error 放大成 oscillation。Vendor `app_sub.h:12`（DEMO2 版）：
```c
#define THETA_OFFSET   17518   // hardcoded for ONE specific motor (DEMO2 預設)
```
（DEMO1 版的 vendor 值是 `15659`，差異反映兩個範例馬達不同。**你的 5 顆 B1044 編碼器 offset 不是這兩個值之一**。）

**校正流程**（每顆都要做一次，per `DEMO2-速度控制模式.pdf` p.4–7，跟 DEMO1 的校正流程一字不差）：

1. 接 Master + 1 顆 Slave + 1 顆 B1044 馬達（FFC 連接器）
2. 在 vendor sample 改 `user_app_sub.h:19`：
   ```diff
   -#define P_MOTOR_THETA_CALIBR_EN     (0)
   +#define P_MOTOR_THETA_CALIBR_EN     (1)
   ```
3. Build → 透過 Master 燒進該 Slave（Stage A 流程）
4. **這裡是麻煩點**：vendor 原本用 Keil debug + J-Link 讀 `gS_Motor.mS_Ctr.unTheta_offset`，但你們沒 J-Link。三條替代路：

   **路徑 A — 加 RTT 印 offset**（最簡單）：
   - Vendor sample 已經有 `P_DEBUG_RTT_EN = 1` 啟用 SEGGER RTT
   - 加一行在 `Theta_Calibr()` 校正完成的地方：
     ```c
     // in Foc_Control.c or wherever Theta_Calibr() finishes
     SEGGER_RTT_printf(0, "THETA_OFFSET = %u\n", gS_Motor.mS_Ctr.unTheta_offset);
     ```
   - 燒進 Slave，跑 SEGGER RTT viewer（**需要 J-Link 才能看 RTT**）— 這條不行
   
   **路徑 B — 加 USART1_TX 印 offset**（用 Master CH340 看）：
   - 結合 Mod #3 的 USART1_TX，校正完印一行 ASCII：
     ```c
     // calibration mode: print offset over UART
     printf("THETA_OFFSET=%u\n", gS_Motor.mS_Ctr.unTheta_offset);
     ```
   - 把 Slave 的 USART1_TX (PA0/AF1) 拉到 Master 的 USART2_RX (PA3) 或任一 telemetry RX，**透過 Master 轉發到 PC** 看到值
   - **但**校正模式跟 USART1_TX 都需要 PA0 — vendor 預設 PA0 是 VSP 類比入。校正模式不需要 VSP（馬達被命令做特定動作），所以 PA0 暫時改成 USART1_TX **僅在校正模式生效**沒問題
   - 校正完讀到 offset，寫回 `app_sub.h`，`P_MOTOR_THETA_CALIBR_EN = 0`，**重新編譯一份 slave.bin（這個 motor 專屬）**，再燒回去
   - **重複 5 次**，得到 5 份不同的 slave.bin（差別只在 `THETA_OFFSET` 一行）
   
   **路徑 C — 接受 default offset**（最快但精度差）：
   - 不校正，5 顆都燒同一份 slave.bin（vendor `THETA_OFFSET = 15659`）
   - 抓電機就會抖、起步不順、高速可能失步
   - **只在 demo 時間真的不夠時做**

5. （路徑 B 完整流程）校正完每顆馬達 → 5 份 slave_motor_N.bin → 5 顆 Slave 各別燒專屬 binary

**省事建議**：先走路徑 C 燒 5 顆驗整套 KWS pipeline 通到馬達轉，再回頭做路徑 B 校正提升 demo 穩定度。

---

### Mod #3 — 加 USART1_TX 遙測（Slave → Master）

**為什麼必要**：`docs/06_firmware/wiring_master_to_slaves.md` 規畫 5 路 UART RX 從 Slave 接到 Master。Master 才能看到 Slave 的轉速 / 電流 / alarm code，沒這條鏈 telemetry 表是空的、Master 只能盲送 PWM。

**衝突**：vendor 預設把 Slave PA0 重配為 ADC AIN5（VSP 類比輸入）。USART1_TX **也是 PA0/AF1**。一個物理 pin 只能做一件事。

**解法**：把 VSP 改用 **PA1 = AIN6**（也是 ADC channel），把 PA0 釋放給 USART1_TX。

#### 改動清單（5 個檔）

##### a. `APP/H/user_app_sub.h` — control mode 維持 VSP，加 telemetry flag

```diff
+#define P_TELEMETRY_TX_EN           (1)  // enable Slave→Master USART1 telemetry
 #define P_CONTROL_MODE              P_CONTROL_VSP
```

##### b. `APP/H/config.h` — VSP ADC channel 從 AIN5 改 AIN6

```diff
-#define VSP_CH_BUFFER  ADC_Channel_5
+#define VSP_CH_BUFFER  ADC_Channel_6
```
（實際 macro 名要看 vendor 怎麼命的，可能是 `IU_CH_BUFFER` 之類，**注意 V 變體跟 Q 變體 ADC channel 排列順序不同，看 `BSP_DRV/inc/config.h` 內容**）

##### c. `BSP_DRV/inc/board.h` — PA0 改 AF1, PA1 改 ADC analog

```diff
-#define VSP_GPIO_INIT()    GPIO_Init(GPIOA, GPIO_Pin_0, GPIO_Mode_AN)  // PA0 analog
+#define VSP_GPIO_INIT()    GPIO_Init(GPIOA, GPIO_Pin_1, GPIO_Mode_AN)  // PA1 analog
+#define USART1_TX_GPIO_INIT() do { \
+    GPIO_PinAFConfig(GPIOA, GPIO_PinSource0, GPIO_AF_USART1); \
+    GPIO_Init(GPIOA, GPIO_Pin_0, GPIO_Mode_AF); \
+} while (0)
```

##### d. 加 `APP/C/uart_telemetry.c`（新檔）

5 個欄位的固定格式 packet，跟 Master 的 `logic/telemetry_packet.c` 對齊（Phase 5 已經 import）：

```c
// uart_telemetry.c — Slave → Master one-way telemetry over USART1_TX
#include "user_app_sub.h"

#if (P_TELEMETRY_TX_EN)
void uart_telemetry_init(void) {
    // RCC clock + GPIO AF (board.h macro) + USART1 BRR + TE bit
    // Use 115200 8N1 to match Master's USART2/3/4/5/6 RX side
    USART1_TX_GPIO_INIT();
    RCC_APB2PeriphClockCmd(RCC_APB2Periph_USART1, ENABLE);
    USART_Init_Simple(USART1, 115200);   // wrap StdPeriph helper
    USART_Cmd(USART1, ENABLE);
}

void uart_telemetry_tx_packet(STR_Motor_Def *tS_M) {
    // 8-byte packet matching logic/telemetry_packet.c contract:
    //   [0]   = 0xAA  (sync)
    //   [1]   = eFSM (motor state — 0x04=RUN, 0x06=CALIBR, etc.)
    //   [2-3] = wDispSpdInfoRPM    (int16, 實測回授 RPM — DEMO2 telemetry)
    //   [4-5] = wDispSpdCmdRPM     (int16, 命令 RPM)
    //   [6]   = nPhaseCurrPU >> 8  (簡化的相電流 hi-byte，供 alarm 判斷)
    //   [7]   = checksum (xor [0..6])
    //
    // DEMO2 暴露的物理量（在 gS_Motor.mS_PU.* 結構內）：
    //   wDispSpdCmdRPM    int    命令 RPM
    //   wDispSpdInfoRPM   int    實測回授 RPM (encoder feedback)
    //   wDispMaxSpdRPM    int    額定 max RPM (= 7350 in vendor)
    //   nPhaseCurrPU      short  相電流 per-unit
    //   nPhaseVoltPU      short  相電壓 per-unit
    //   fSpdPU            float  speed per-unit (encoder)
    //   fDispMaxCurr      float  4.5 A 額定
    //   fDispMaxVbus      float  39.6 V 額定
    //   eFSM              uchar  狀態機（見 gS_Motor.eFSM）
    uint8_t pkt[8] = {0xAA};
    pkt[1] = tS_M->eFSM;
    pkt[2] = (uint8_t)(tS_M->mS_PU.wDispSpdInfoRPM & 0xFF);
    pkt[3] = (uint8_t)((tS_M->mS_PU.wDispSpdInfoRPM >> 8) & 0xFF);
    pkt[4] = (uint8_t)(tS_M->mS_PU.wDispSpdCmdRPM & 0xFF);
    pkt[5] = (uint8_t)((tS_M->mS_PU.wDispSpdCmdRPM >> 8) & 0xFF);
    pkt[6] = (uint8_t)((tS_M->mS_PU.nPhaseCurrPU >> 8) & 0xFF);
    uint8_t cks = 0;
    for (int i = 0; i < 7; i++) cks ^= pkt[i];
    pkt[7] = cks;
    for (int i = 0; i < 8; i++) {
        while (!(USART1->SR & USART_SR_TXE)) { }
        USART1->DR = pkt[i];
    }
}
#endif
```

##### e. `USER/main.c` — 主迴圈 hook

```diff
+    #if (P_TELEMETRY_TX_EN)
+    uart_telemetry_init();
+    #endif
     while (1)
     {
         IWDG_ReloadCounter();
         TaskScheduler();
+        #if (P_TELEMETRY_TX_EN)
+        // 100 Hz telemetry tick (TaskScheduler runs every 1 ms typically)
+        static uint8_t tick = 0;
+        if (++tick >= 10) { tick = 0; uart_telemetry_tx_packet(&gS_Motor); }
+        #endif
     }
```

#### 驗證

5 顆 Slave 都這樣改 + 燒完後，Master 端 USART2/3/4/5/6 應該每 10 ms 看到一個 8-byte packet from 對應 Slave。`logic/telemetry_packet.c` 解 packet 給 LCD / 上位機。

---

## 可選優化

### Opt #1 — 改用 P_LOOP_SPD（speed PID）vs 純 voltage open-loop

Vendor 預設已是 `P_LOOP_MODE = P_LOOP_SPD`（PID 速度回授）。如果想改純電壓開迴路（簡單但精度差，不推薦），改成 `P_LOOP_CURRENT`。**保持預設即可**。

### Opt #2 — RTT debug 在 demo 時關掉

`P_DEBUG_RTT_EN = 1` 預設啟用 SEGGER RTT，正常 demo 用不到，留著浪費 ~2 KB Flash + RAM。Demo 前改 `=0` 重編。

---

## 整套燒錄流程（搭配 `docs/05_toolchain/flash_master_recipe.md` 的 Master 燒錄路徑）

對 5 顆 Slave 跑這個迴圈：

```
For motor index = 1..5:
    1. 在 vendor sample 改 app_sub.h 的 THETA_OFFSET 為這顆馬達的校正值
       （第一次跑時 THETA_OFFSET 用 vendor default 15659，跑校正流程取真值再回填）
    2. cd vendor_sample/KEIL_PRJ && [Keil 編譯] 或對等的 GCC build → slave_motor_N.bin
    3. cp slave_motor_N.bin code_hexNbin/slave.bin
    4. wsl bash tools/gen_target_blob.sh code_hexNbin/slave.bin
    5. python tools/build.py → firmware/build/fw.bin (programmer with this slave's binary embedded)
    6. stm32flash.exe -b 9600 -w firmware/build/fw.bin -v -g 0x0 COMx (Master)
       (BOOT0 sequence: hold U1 + press SW2 + release SW2 + release U1)
    7. 把 Master 的 PC0 / PC2 / GND 拉到 motor N 的 Slave
    8. 給 Slave 12V 電源
    9. 按 Master 的 SW2 reset → bit-bang SWD 把 slave.bin 燒進該 Slave
   10. 拔 SWD 線，移到 motor N+1 的 Slave，回 Step 7（不換 Master firmware，繼續燒同一份）
       ⚠ 但這只有「5 顆都用同一份 slave.bin」才行；如果 5 顆要不同 binary（有校正），每換一顆都要回 Step 1
```

最後燒 master.bin（Stage B）：
```
stm32flash.exe -b 9600 -w master.bin -v -g 0x0 COMx
```

---

## 風險評估

| 風險 | 機率 | 影響 | 緩解 |
|---|---|---|---|
| 跳過校正 demo 時馬達抖 / 失步 | 中 | demo 不順 | 路徑 B 校正（每顆 ~10 min） |
| ADC channel 改 AIN5 → AIN6 改錯 macro | 中 | VSP 永遠 0，馬達不轉 | 看 BSP_DRV/inc/config.h 確認 V 變體 vs Q 變體 |
| USART1_TX 跟 VSP 同 PA0 衝突沒徹底切 | 高 | telemetry 一發、馬達一慢，相互干擾 | 嚴格走 Mod #3 步驟 a–c 的 GPIO 重配 |
| `tools/gen_target_blob.sh` 已收進 `third_party/pm_flasher/` | 低 | — | 已驗 vendored 2026-05-09，見 `third_party/pm_flasher/VENDORED.md` |
| 5 顆 Slave 燒不同 binary 工程量大 | 高 | 校正路徑 B 要重編 5 次 | 先用同一份（路徑 C）跑 demo 通，事後校正 |

---

## TODO 給隊友

- [ ] 確認 `tools/gen_target_blob.sh` 跟 `tools/build.py` 已存在且驗過
- [ ] 確認 vendor sample 編出的 .bin 大小 ≤ Master fw.bin 內預留的 slave payload 區
- [ ] 確認 `BSP_DRV/inc/config.h` 內 V 變體（KXB EVB 用的）的 ADC channel 真實 macro 名
- [ ] 確認 `logic/telemetry_packet.c`（Phase 5 import）的 packet format 跟 Mod #3 d. 的 8-byte 設計對齊
- [ ] 跑路徑 C 一輪驗整套 pipeline，再決定要不要做路徑 B
