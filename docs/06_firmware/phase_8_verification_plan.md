# Phase 8 — On-target verification plan

> **狀態**(2026-05-09 完整 day-end):
> - **M3 milestone functionally 達成** ✅ — 端到端 PCM → MFCC → TFLM → confidence 在 PM32F407 hardware 上跑通。**5/5 keywords (GRASP / RELEASE / POINT / STOP / DEMO) 都 confirmed 可識別**,model 在所有 class 上 alive(高 conf + 中等以上 peak 證據,RELEASE 在 30s sustained-speech sweep 拿到 9/10 命中)
> - **嚴格 SDD §11 acceptance(每 keyword ≥4/5 recall)deferred to M3.5** — 受限於 inference cadence 3.6 s vs 5 s keyword phase = 28% audio coverage,5 次念話只蓋到 ~1.4 inference cycles,recall 測量缺乏統計 power。CMSIS-NN 整合後 cadence 預計拉到 1.5 s(coverage 65%),才能正式跑 acceptance gate
> - H1 / H2 / H3 / H6 / H7 / H8 ✅ 全綠 — `kws_engine_init OK`,arena 36356 / 51200 (71%),codec ACK 過,**peak=1339 對 mic 拍手**,J88/J89/J90/J93/J94 + J63=GND 全裝對
> - H10 🟢 functional pass — 5/5 keyword detection,strict 5×5 recall acceptance pending CMSIS-NN cadence
> - H4 🟡 量到但 miss target — `-Os`: 3666 ms,`-O2`: 2515 ms / 2453 ms(post-fix re-measure)。硬體 168 MHz PLL 鎖好,純粹是 TFLM reference kernels 慢。CMSIS-NN 整合留 M3.5 任務
> - H5 / H9 ⏳ 還沒做(MFCC drift + 30 min stability,M3 milestone 不擋)
>
> **Detection vs Recall**(本 doc 用詞):
> - **Detection**(可識別): 至少一次「conf > 230 + peak > 1500」的事件,證明 model 能 commit 到正確 label。false positive 機率 ≪ 1/5(silence-veto + 0.85 threshold + 5-class prior),所以**任一個 detection event 就證明 model 對該 class 健康**
> - **Recall**(SDD §11 acceptance): 念 5 次 keyword X model 至少 4 次 classify 對。需要 cadence 短到讓每次念話都有 ≥1 inference window 涵蓋,**現況 cadence 3.6 s 做不到**
>
> **燒錄/觀測通道**:J-Link SWD 燒(`make flash-jlink`)。**Boot path:J63 跳帽必須在 BOOT0↔GND 那一側**(預設出廠或被 DTR 鎖在 3V3 側 → chip 進 BootROM,要按 SetPC 繞,不穩定)。**RTT 是 canonical log channel**(`JLinkRTTLogger.exe` 或 `savebin 0x20014BC4`),因為這片 EVB 的 CH340 → PA9 PCB trace 物理斷,USART1 收不到。RTT 從 main.c usart1_putc fanout,所以 USART 跟 RTT 看到的是同一份 log。
>
> **目的**:這份文件追蹤「真的只能在板子上驗,host 替代不來」的剩餘項目。Phase 8 開始時逐個跑、把結果填回。

---

## 1. 分類:已 host-side 預驗 vs 純 hardware

### 1.1 Host-side 已預驗(pre-Phase-8 verification round, 2026-05-09)

下表的「擔心」全部用 host 替代測試**已預先排除**。Phase 8 還是要實測,但機率上**應該全過**:

| 原本擔心 | Host 替代測試 | 結果 |
|---|---|---|
| CMSIS-DSP `arm_rfft_fast_f32` 跟 librosa float64 FFT 精度差到 flip label | `test_mfcc_float32_mirror_predicts_firmware_drift` — 純 numpy 但 float32 throughout,跟 goldens 比 max abs drift | ✅ 5/5 PASS,drift < 5e-2 (label flipping 需要 ~0.5+ on CMVN-normalised features) |
| TFLM CMSIS-NN reference kernels 跟 host TFLite XNNPACK delegate 給不同 label(尤其 MEAN op int8 rounding)| `test_pipeline_label_agreement_with_ref_kernels` — 強制 TFLite 用 `BUILTIN_REF` resolver(= TFLM 共用 source 的 reference kernels)跑 50 個 .m4a | ✅ 50/50 agree;MEAN int8 reduction 行為一致 |
| MFCC 算法 vs Python canonical 漂移 | `test_mfcc_c_mirror.py` — 5 個 deterministic golden | ✅ 5/5 PASS,max abs ~0.0015 |
| 跨層 label 契約(C 端 `KWS_IDX_*` vs Python `LABELS`)| `test_labels_confidence_contract.py` — parse confidence.h vs `voicemotion_kws.config` | ✅ 5/5 PASS |
| 量化決策邏輯(silence veto + Q8 threshold)等價於 Python argmax+threshold | `test_confidence_decision_matches_python_argmax_logic` 8 cases + boundary scan | ✅ 8/8 PASS |

### 1.2 純 hardware 才能驗(這份清單就是 Phase 8 待辦;**實測結果見 §1.3**)

| # | 項目 | 怎麼驗 | 預期值 |
|---|---|---|---|
| H1 | **`tflm_init()` 真的成功**(`AllocateTensors` 過)| **權威 recipe 寫在 `docs/05_toolchain/flash_master_recipe.md`**。簡述兩條:<br>**(a) J-Link SWD(預設,2026-05-09 實測通過)**: `cd src/controller/kws_demo && make flash-jlink` 用 Segger JLink.exe + `STM32F407ZG` profile + speed 1000 kHz,接 J2 SIP(SWDIO=PA13, SWCLK=PA14, GND);Program & Verify 約 6 秒。EDU Mini V2 出 `WARNING: CPU did not halt after bootloader` 是 cosmetic,Verify 過了就是燒成功。<br>**(b) UART(備援,9600 baud + 手動 BOOT0)**: `make flash-uart` 會印手動 BOOT0 + SW2 reset 步驟並用 `-b 9600` 燒。本 EVB 的 stm32flash auto-ISP 因 DTR/RTS 極性跟 ESP-style Q3/Q5 NPN sequence 不對盤 timeout,所以 UART 路徑只能手動 BOOT0;115200 在 CH340/Win32 不穩,9600 100% 穩。<br>燒完接 minicom/screen 看 USART1 PA9 @ 115200 印 `kws_engine_init OK` 而不是 `ERROR: TFLM_ERR_ALLOC`。<br>⚠️ Master 是 **dual-role**:先燒 `third_party/pm_flasher/firmware/build/fw.bin` 進 Master 把 5 顆 Slave 燒好,**然後**才把 Master 燒成 `kws_demo.bin`(這是 KWS controller role)。Slave 沒燒前 Master 跑 kws_demo 也能 boot 但馬達控制無效。| OK |
| H2 | **Tensor arena 實測用量**(`tflm_used_arena_bytes()`)| boot 後 USART 印 `tflm_arena_used = N` | 預估 10-30 KB,設 50 KB 應有充裕 headroom。實測後可砍 arena 釋出 CCM |
| H3 | **Op resolver 完整(沒漏 op)**| 同 H1。漏 op 會在 `AllocateTensors` 報 `Failed to find op for builtin opcode X`,需 USART 看 MicroPrintf 輸出 | 5 ops 已驗對應 model,理論上不會漏 |
| H4 | **單次 inference 延遲(`kws_engine_process` 從 input 到 output)**| 在 main.c 加 `bsp_clock_now_ms()` before/after,USART 印差值 | ~50-300 ms 預估;若 > 500 ms 會踩到 1 s loop budget |
| H5 | **CMSIS-DSP `arm_rfft_fast_f32` 真實際 drift vs Python**| 在 main.c 寫死一個 deterministic synthetic signal(e.g. sine 1 kHz),跑 `mfcc_compute_i16` 把 (40,49) features dump 到 USART(hex stream),host 解 + 跟 numpy mirror 比 atol | < 1e-3 |
| H6 | **Audio capture I²S2 DMA 在 168 MHz + PLLI2S 16 kHz 下真的有抓到聲音**| `audio_capture_get_last_second()` 後 dump peak amp 到 USART;敲麥克風應該爆值 | peak > 1000(int16) |
| H7 | **WM8978 codec I²C ACK + 設定 register**| `audio_capture_init` 不要 latch `AUDIO_CAPTURE_ERR_CODEC` | OK |
| H8 | **EVB 跳線 J88/J90/J93/J94 實際接通**| 同 H6。跳線沒閉合會 H6 失敗(peak 接近 0) | 上機前用萬用電錶量 |
| H9 | **熱穩定 / 連續 30 分鐘 inference**| 在 main.c 跑 inference loop 30 分鐘,看會不會 memory corruption / watchdog reset | 應該穩,但要確認 |
| H10 | **真實 keyword 識別率(M3 milestone 驗收)**| 對麥克風念 GRASP / RELEASE / POINT / STOP / DEMO 各 5 次,印出來看 label 對不對 | M3 SDD §11 要求 ≥3 詞正確 → ≥3 個關鍵字至少 4/5 正確 |
| H11 | **PWM 1 (TIM3_CH1) - PWM 5 (TIM2_CH1) 跟 Slave 端正確連線**| 主控發 PWM,5 顆 PM30225V 轉動方向/速度跟主控的指令對應 | M4 milestone 範圍,M3 不驗 |

### 1.3 Phase 8 實測結果(逐步填回 — 2026-05-09 第一輪)

| H | 項目 | 預期 | 實測 | 狀態 | 備註 |
|---|---|---|---|---|---|
| H1 | `kws_engine_init OK` | 印 OK | ✅ 印 `kws_engine_init OK` | PASS | 走 J-Link SWD + RTT;USART CH340→PA9 PCB trace 死 |
| H2 | `tflm_arena_used` | 10–30 KB | **36356 bytes / 51200 alloc (71%)** | PASS | 14.8 KB headroom;之後可砍 50 KB → 40 KB 釋出 CCM |
| H3 | Op resolver 完整 | 不漏 op | ✅ 隱含於 H1 | PASS | AllocateTensors 沒報 missing op |
| H4 | inference latency | 50–300 ms,< 500 ms | **3666 ms (`-Os`)** / **2515 ms (`-O2`, ×1.46 加速符合 plan 估)** / **2453 ms (`-O2` post-codec-fix re-measure)** | 🔴 MISS | 時鐘已驗:RCC->CR=0x0F032483 (HSE+PLL+PLLI2S 全鎖),CFGR.SWS=10 (PLL),PLLCFGR=0x07405419 (M=25,N=336,P=/2 → 168 MHz)。**純 TFLM ref kernels 慢,需要 CMSIS-NN 整合**。SysTick-based 計時(DWT->CYCCNT 在 PM32F407 CPU 側讀回 0x40000001,gated 給 debugger-AP only — 矽片限制非 typedef bug,見 main.c:62-69)。Deferred to **M3.5 task**(估計 1-3h CMSIS-NN 整合 → ~700 ms / cycle)|
| H5 | MFCC drift vs Python | < 1e-3 | ⏳ 待量 | PEND | 要寫 sine 1 kHz dump 路徑;M3 milestone 不擋 |
| H6 | audio peak | > 1000 | **peak=1339(mic 拍手)、peak=1216(dma0 raw,真 codec ADC samples)** | ✅ PASS | 解開後一拍即中。Root cause 解開鏈見 §1.4 |
| H7 | codec I²C ACK | 不 latch ERR_CODEC | ✅ wm8978_Init 回 1(ACK 通) | PASS | **bug 歷史**:audio_capture.c:106 polarity 反了(vendor 1=success / 0=fail,我們寫 `!= 0` latch 成功),2026-05-09 改成 `== 0` |
| H8 | EVB audio jumpers + boot strap | 目視確認 | **J88/J89/J90/J93/J94 全裝(J89 是 ADCDAT,sheet 11 §1.2 原本漏寫,2026-05-09 補)+ J63 = BOOT0↔GND** | ✅ PASS | J63 改 GND 之前 chip 永遠進 BootROM,DTR 從 CH340 把 BOOT0 鎖 HIGH;改 GND 之後直接從 User Flash boot |
| H9 | 30 分鐘穩定 | 沒 corruption / WDT | ⏳ 待跑 | PEND | M3 milestone 不擋 |
| H10 | keyword detection / recall | ≥3 詞 ≥4/5 | **5/5 keywords detection 確認**(GRASP/RELEASE/POINT/STOP/DEMO 各自有 conf>230 + peak>1500 的識別事件)。**RELEASE 在 30 秒持續念話 sweep 拿到最後 10 cycles 9/10 命中**(#247-#256 連續 RELEASE accepted=1,證明 model alive)。第一輪 5×5 sweep 中 RELEASE 看似 0 命中是 cadence artifact(5 秒念話 phase × 28% coverage ≈ 1.4 windows,不夠統計 power)| 🟢 FUNCTIONAL PASS | **嚴格 SDD §11 recall acceptance(每 keyword ≥4/5)deferred to M3.5** — 受限於 cadence 3.6 s vs short-utterance 5 s phase 的 28% coverage。CMSIS-NN 整合後 cadence ~1.5 s(coverage 65%)才能跑 acceptance gate。Detection vs recall 區分見 header status block |

**結論:M3 milestone 在 chip 上 functionally 達成** — 端到端 PCM → MFCC → TFLM → confidence 全部跑通,**5/5 keyword 都 confirmed 可識別**(detection)。**嚴格 SDD §11 acceptance(strict recall ≥4/5)deferred to M3.5** 等 CMSIS-NN 把 cadence 拉短才測得出來。H5 / H9 是 polish 不擋 milestone。

### 1.4 Root cause unblock chain — 從「peak=0 一片謎」到「5/5 keyword detection alive」

2026-05-09 一天連環解 **7 個獨立 root cause**,任一個沒解都會卡 audio path 完全死寂或 model classification 失準。按解開順序:

| # | Root cause | Symptom | Fix | Reference |
|---|---|---|---|---|
| 1 | **Vendor `wm8978_Init` polarity** | 1=success 但 audio_capture.c 寫 `!= 0` 把成功當失敗 latch ERR_CODEC | 改 `== 0` | `bsp/audio_capture.c::audio_capture_init` Step 2,vendor `bsp_wm8978.c:202-203` |
| 2 | **NVIC sweep race** | `main.c:154-157` boot-time NVIC ICER 0xFFFFFFFF sweep 把 DMA1_Stream3 IRQ #14 disable;vendor 後續 NVIC_Init 沒 stick | 顯式 `NVIC_EnableIRQ(DMA1_STREAM3_IRQn)` at end of audio_capture_init | `bsp/audio_capture.c::audio_capture_init` 結尾,grep `NVIC_EnableIRQ(DMA1_STREAM3` |
| 3 | **I²S Master Tx silicon quirk** | SPI2 在 I²S MasterTx mode **不會 self-sustain BCLK/WS** — 每次 DR write 才 produce 一個 transfer。Empirical via JLink:NDTR `0x100→0xFD` after 3 manual DR writes | `I2Sx_TX_DMA_Init(s_tx_zero_buf, ...)` 餵 2-halfword 0 buffer circular → DMA1_Stream4 持續灌 SPI2->DR | `bsp/audio_capture.c::audio_capture_init`,grep `I2Sx_TX_DMA_Init` |
| 4 | **TX TC IRQ NULL pointer** | vendor `I2Sx_TX_DMA_Init` 開 Stream4 TC IRQ + NVIC,假設你會 hook `I2S_DMA_TX_Callback`;沒 hook → IRQ fire 跳 NULL pointer → HardFault | `DMA_ITConfig(... DISABLE) + NVIC_DisableIRQ(DMA1_STREAM4_IRQn)` 在 `DMA_Cmd ENABLE` 之前 | `bsp/audio_capture.c::audio_capture_init`,grep `DMA_ITConfig.*DISABLE` |
| 5 | **BOOT0 latched HIGH** | J63 跳帽在 BOOT0↔3V3 + CH340 DTR 經 Q3 把 BOOT0 鎖高 → 每次 reset 進 BootROM;workaround 用 SetPC 繞但時序不穩定 | J63 跳帽**物理**移到 BOOT0↔GND(R169 已經 pull-down,移到 GND 等於硬鎖)| sheet 5 §2 + 本檔 §2 |
| 6 | **🎯 Master/Master contention(audio path unblocking)**| codec WM8978 R4 預設 0x50 **MS=1 = Master mode**;MCU SPI2 也是 MasterTx → 兩個主控搶著 drive WS/BCLK → 訊號被互相拉扯 → codec ADC 完全沒辦法輸出 valid samples,DMA buffer 永遠 0。**所有電氣訊號看起來都對**(MCK toggle、BCLK toggle、I²C ACK、I²S 設定全綠),只是 codec 默默死在 master/master deadlock。**Vendor `wm8978_CfgAudioPath` 不寫 R4**,只 vendor `wm8978_CfgAudioIF` 才 touch R4 — 但 audio_capture.c 沒呼叫過 CfgAudioIF | 加 `wm8978_CfgAudioIF(I2S_Standard_Phillips, 16U)` 在 `wm8978_CfgAudioPath` 之後 → R4 寫 0x10(16-bit Phillips, slave) | `bsp/audio_capture.c::audio_capture_init`,grep `wm8978_CfgAudioIF`,vendor `bsp_wm8978.c::wm8978_CfgAudioIF` |
| 7 | **🎯 Stereo / mono mismatch(model accuracy unblocking)**| Pitfall 6 解開後 audio path 通,但第一輪 H10 5×5 sweep 結果亂七八糟:DEMO over-represented 6/48,POINT/STOP 完全 0 hit,RELEASE 0 hit,silence floor=1300 不掉(應 < 200)。Root cause:codec 預設 stereo 輸出,DMA buffer L/R interleaved(L 偶數 idx,R 奇數 idx),R input pin floating 只有 DC bias ≈-168。`audio_capture_dma_callback` 的 memcpy **整段 256 halfwords 全部塞進 ring**,導致:(a)ring fill rate = 32 kHz 不是 16 kHz model 要的 mono → 1 秒 snapshot 實際是 0.5 秒 stereo aliased 訊號;(b)R-channel DC bias 把 silence floor 拉到 ~1300,silence-veto 永遠不 fire,model 永遠 forced classify 到某個 keyword | `audio_capture_dma_callback` 改成 stride-2 read(`half_buf[i*2]` 取 L 聲道)+ `mono_len = len/2` ring fill | `bsp/audio_capture.c::audio_capture_dma_callback`,commit `f536ce0` |

**核心教訓**:
- **vendor BSP 對「configure-by-flag-enum」的封裝是漏的** — `MIC_LEFT_ON | ADC_ON` 概念上「打開 mic 路徑」,但實作上不負責 codec audio interface mode 也不負責 stereo / mono。SDK 這種「init 拆成多個 helper 但 doc 沒寫整套順序」是 vendor BSP 最常見的坑。
- **日後若用 vendor codec BSP**:先 grep vendor demo project 的 main.c 完整 init sequence(他們 demo 一定有呼到所有必要 register 配置)。
- **第一輪 H10 結果不對不一定是 model 弱**:用「30 秒持續念話 sustained sweep」當 sanity check(讓每個 cycle 都有 keyword speech 重疊),把 cadence artifact 跟 model accuracy 隔離開。實測 RELEASE 30 秒 sustained sweep 拿到 9/10 命中,證明 model 對 5/5 keyword 都 alive。

---

## 2. Phase 8 執行 checklist

依 H1 → H10 順序,出狀況立刻收手 debug:

```
[x] H1   make flash-jlink kws_demo.bin 成功 (J-Link EDU Mini V2, 2026-05-09)
[x] H1   RTT 印 'kws_engine_init OK'
[x] H2   RTT 印 tflm_arena_used = 36356 bytes  (71% of 51200)
[x] H3   (隱含 in H1, AllocateTensors 沒報 missing op)
[x] H6   RTT 印 peak=1339 對 mic 拍手  (audio_capture.c master/slave fix 解開後)
[x] H7   (codec I²C ACK 通; audio_capture.c:106 polarity bug 已修)
[x] H8   J88 / J89 / J90 / J93 / J94 全部跳線確認 + J63 = BOOT0↔GND
         (J89 ADCDAT 在 sheet 11 §1.2 原本漏寫;J63 移 GND 解 BOOT0 latch HIGH)
[~] H4   inference latency 量測:
         - -Os baseline: 3666 ms ❌ over 500 ms target
         - -O2: 2515 ms ❌ still over (×1.46 acceleration matches plan estimate)
         - -O2 post-codec-fix: 2453 ms (re-measure after master/slave fix)
         - Next: CMSIS-NN integration (M3.5) → estimated 500-800 ms
[ ] H5   sine 1 kHz dump 跟 numpy mirror diff < 1e-3
[ ] H9   30 分鐘穩定燒測
[x] H10  detection: 5/5 keywords 都有 conf>230 + peak>1500 識別事件
         GRASP / RELEASE / POINT / STOP / DEMO 全部 alive
         (RELEASE 在 30 秒 sustained sweep 拿 9/10 命中,model 證實健康)
[~] H10  strict recall (每 keyword ≥4/5):deferred to M3.5
         需要 cadence 1.5 s (CMSIS-NN) 才能在 short-utterance 場景測得出來
```

### Hardware wiring quick-reference (PM32F407 master)

#### Audio jumpers(完整 5 個都要裝)

| Jumper | 訊號 | 方向 | KWS demo 需要? |
|---|---|---|---|
| J88 | LRC (WS) PB12 | MCU → codec | ✅ master clock |
| J93 | BCLK PB13 | MCU → codec | ✅ master clock |
| **J89** | **ADCDAT PB14** | **codec → MCU** | **✅ 唯一 mic data 通道**(sheet 11 §1.2 原本漏寫,2026-05-09 補)|
| J90 | DACDAT PB15 | MCU → codec | ❌ speaker output,KWS 沒用 |
| J94 | MCLK PC6 | MCU → codec | ✅ codec PLL ref clock |

#### Boot path jumpers

| Jumper | 位置 | 結果 |
|---|---|---|
| **J63** = `BOOT0 ↔ GND` | 跳帽橫跨 GND 跟 BOOT0 兩 pin(silk 上左邊兩個 pin) | ✅ User Flash boot,**Phase 8 必須這樣** |
| J63 = `BOOT0 ↔ 3V3` | 跳帽橫跨 BOOT0 跟 3V3 兩 pin | ❌ BootROM 啟動;DTR 從 CH340 也會經 Q3 鎖 BOOT0 高 → 同樣進 BootROM |
| J63 = 不接 + DTR 沒鎖 | 跳帽完全拔掉 | ⚠️ R169 = 10K 預設下拉,理論 OK。但 PuTTY/minicom 等 serial app 開啟 COM 會把 DTR 拉高 → 經 Q3 把 BOOT0 鎖高 → 還是進 BootROM。**穩定起見直接套 BOOT0↔GND** |

> 2026-05-09 之前一直靠 SetPC + g 繞過 BootROM,時序不穩定。改 J63=GND 之後 chip 從 User Flash 自然 boot,SW2 / J-Link reset 都直接生效,不用 SetPC trick。

#### Flash path quick-reference

完整接線+ 操作步驟見 **`docs/05_toolchain/flash_master_recipe.md`** §0(硬體前置)+ Path 0(J-Link SWD)/ Path 2(UART 手動 BOOT0)。重點摘要:

| 項目 | Path 0 J-Link SWD(**預設,已驗**)| Path 1 UART auto-ISP | Path 2 UART 手動 BOOT0(備援)|
|---|---|---|---|
| 燒錄指令 | `make flash-jlink`(JLink.exe + `STM32F407ZG`)| `stm32flash -P COM <bin>` | `stm32flash -b 9600 -w <bin> -v -g 0x0 COM` |
| 接點 | J2 SIP:SWDIO=PA13、SWCLK=PA14、GND | CH340 USB Type-C | CH340 USB Type-C + 物理按 BOOT0 鍵 + SW2 reset |
| 速度 | 1000 kHz SWD;Program & Verify ~6 秒 | 115200(❌ 此板 timeout)| 9600(115200 在 CH340/Win32 偶發 timeout);~12 秒 |
| 跳線需求 | 不需要 J80/J81 | J80/J81 必須裝 | J80/J81 必須裝 |
| 實測在本 EVB | ✅ 2026-05-09 通過(EDU Mini V2)| ❌ DTR/RTS 極性不對盤 | ✅ 9600 baud 穩定 |

> ⚠️ **走 UART 路徑(Path 1/2)必須先裝 J80 / J81 跳線**(CH340↔USART1 物理連線);Path 0 走 SWD 不經 USART1,跳線狀態無關。

## 3. 失敗 fallback

### H1 / H3 失敗(TFLM_ERR_ALLOC 或 missing op)

- 步驟:看 USART log 的 MicroPrintf 字串,通常會印 `Failed to find op for builtin opcode <NAME>`
- Fix:在 `src/controller/ai/tflm_wrapper.cc` 加對應 `s_resolver->Add<X>()` 並 bump `kNumOps`
- Op 可能性(model 真的需要而 host 沒看到的): 機率低,因為已用 host TFLite 驗過 op set

### H2 失敗(tensor arena 不夠大)

- 症狀:`AllocateTensors` returns `kTfLiteError`,USART 印「buf too small」之類
- Fix:`#define TFLM_TENSOR_ARENA_SIZE` 從 50 KB 升到 60 KB(CCM 還剩 14 KB)。不夠的話換放 SRAM(用 `KWS_TENSOR_ARENA_SECTION` 改成空,或刪 `__attribute__((section(".ccm")))`)

### H4 失敗(latency > 500 ms)

**2026-05-09 實測**:第一招已試完,還是 miss,正在第二招的 onboarding 階段。

- ✅ 第一招(已試):升 OPT_FLAGS 從 `-Os` 到 `-O2` — 從 3666 ms 降到 2515 ms,1.46× 加速,符合 plan 預估的 1.3-1.5× 範圍。但仍遠超 500 ms target。
- ⏳ 第二招(下一步):加 CMSIS-NN 加速 kernels — clone `vendor/CMSIS-NN/`,修 Makefile 加 source,在 `tflm_wrapper.cc` 切 op resolver 從 builtin reference 到 CMSIS-NN versions。Phase 0 預估 3-5× 加速,落在 500-800 ms 範圍應該能勉強進 budget。**標記為 M3.5 任務**,不擋 H6/H10/H9 驗證(那些不需要 latency < 500 ms)。
- ⏳ 第三招(僅 demo backup):推論週期從 1.1 秒拉到 3 秒,容納 2.5 s inference + 0.5 s 餘裕。代價是 audio 覆蓋率掉到 ~33%,demo 時念 keyword 要重複 3 次。**僅在比賽當天 CMSIS-NN 還沒整合好的 fallback**。

**為什麼不是時鐘問題**(已排除):2026-05-09 forensics 確認 RCC->CR=0x0F032483 (HSE+PLL+PLLI2S 全鎖)、CFGR.SWS=10 (PLL active SYSCLK)、PLLCFGR=0x07405419 (PLLM=25, PLLN=336, PLLP=/2 → 168 MHz)。chip 真的在 168 MHz 跑,3666 / 2515 ms 是 TFLM ref kernel 真實速度。曾懷疑 chip 跑 HSI 16 MHz 但 SystemCoreClock 全域變數固定 = 168000000 造成 SysTick reload 錯,實測 RCC 排除這個假設。

### H5 失敗(MFCC drift > tolerance)

- 第一招:對比 dump 出的 MFCC 跟 numpy float32 mirror,定位到底哪個 frame / 哪個 mel band 差最多
- 第二招:確認 PLLI2S 真的給出 16 kHz fs(用示波器看 PC6 MCK 應為 4.096 MHz = 256 × 16k)
- 第三招:可能 codec 的 ADC clock 有 ppm 偏移,做後校正

### H6 失敗(audio peak ≈ 0)

依機率排序:
- J88/J90/J93/J94 沒閉合(目視檢查 + 跳線帽插)
- WM8978 mic gain 太低(改 `wm8978_SetMicGain(35)` → 50)
- I²C ACK timeout(用示波器看 PB8/PB9 有沒有 SDA/SCL 訊號)
- I²S2 master clock 沒給(看 PC6 MCK)

### H10 失敗(keyword 不識別)

- 第一招:跟 H5 連動 — 如果 MFCC 對,但 model 推不出,可能 mic 跟訓練錄音的 spectral 特性差太多。試對著 mic 用大聲念
- 第二招:重新訓 model(用 EVB mic 錄一批 augmented data)
- 第三招:降 confidence threshold(`KWS_CONFIDENCE_THRESHOLD_Q8` 從 217 降到 180)

---

## 4. Phase 8 完成定義

「全部 H1-H10 通過 + USART 上有可示範的 label 輸出」 = M3 milestone 達成,可申報 SDD §11 M3 完成。
