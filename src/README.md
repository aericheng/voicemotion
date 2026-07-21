# src/ — 隊伍程式碼

> 隊伍自寫程式都放這。Vendor sample 在 `vendor/` (gitignored, 從 `vendor/` 解開)，**不要**直接修改 vendor sample，**fork** 出一份到這裡再改。

## 目錄結構

```
src/
├── README.md                ← 本檔
├── controller/               ← PM32F407 主控 firmware (Cortex-M4 @168 MHz)
├── driver/                   ← PM30225V-0401 客製 firmware (Cortex-M0 @64 MHz)
└── ml/                       ← KWS 訓練 pipeline (Docker + TensorFlow)
```

（完整分層見根目錄 [`README.md`](../README.md) 「4. Repo 結構」，或各子目錄自己的 README.md）

## 建議的 driver/ 起手式

```bash
# 1. 從 vendor sample 複製 V 變體 (對應比賽用的 KXB EVB)
cp -r vendor/PM30225_pack/PM30225/PM30225V_0405BH_2R_Sample src/driver/team_driver

# 2. 清掉 build 產物
cd src/driver/team_driver/KEIL_PRJ
rm -rf Objects/ Listings/ JLinkLog.txt keil-build-viewer.* *.uvguix.*

# 3. 主要要改的檔案：
#    APP/H/MC_Parameter_M0.h    ← FOC 參數 (PWM 頻率, PI gains, ramp 等)
#    APP/H/config.h             ← ADC channel 對應 + GPIO 巨集
#    APP/H/function_config.h    ← 演算法 mode 開關
#    BSP_DRV/inc/board.h        ← 板子腳位定義
#    APP/C/user_app_sub.c       ← UserControlMode (你寫的上層控制)

# 4. 如果要加 SPI 讀 MA600 編碼器，把 vendor 的 pm30225_spi.c 加進 project source list
```

## 建議的 controller/ 起手式

```bash
# 從 vendor 範例 Template 複製
cp -r vendor/PM32F407_pack/Projects/Board_PM32F407ZGT6_EVAL_Examples/Template src/controller/team_main

# 主要要改的：
#    src/main.c  ← 你的主程式 (起步建議 LCD + UART 與 PM30225 通訊)
#    inc/main.h
#    Libraries/CMSIS/PM32F4xx/...  (用 vendor 的不要動)
```

## 規範

1. **不要把 build 產物 commit 進 git** — `.gitignore` 已經排除
2. **保留 vendor sample 在 `vendor/` 不動** — 對照組
3. **每個子模組獨立 README** — 說明它怎麼 build / 燒哪顆晶片
4. **共用 header 放 `src/common/`** — 例如自訂的 PM30225 ↔ PM32F407 通訊 protocol struct

## 對應的文件

- PM30225 / PM32F407 的寄存器級細節：見強茂原廠 datasheet 與 user manual（原廠版權物，不隨公開 repo 發佈，向強茂窗口索取）
- Firmware 設計與踩坑：看 [`docs/06_firmware/`](../docs/06_firmware/)（ADR、SDD、vendor BSP 踩坑、驗證計畫）
- Build / 燒錄：看 [`docs/05_toolchain/`](../docs/05_toolchain/)
