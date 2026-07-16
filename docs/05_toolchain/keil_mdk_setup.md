# Keil MDK 安裝與設定

> **平台：Windows 限定**（Linux/Mac 無法執行 Keil µVision）

---

## 為什麼需要 Keil MDK

| 工作 | 說明 |
|---|---|
| 編譯 PM30225V 韌體 | 開啟 `.uvprojx` 專案，按 Build 產生 `.hex` |
| 燒錄到板子 | 透過 J-Link EDU mini（借用）+ SWD 燒進 Flash |
| 偵錯 | 設斷點、看暫存器、即時監控馬達電流 |
| 寫隊伍程式 | 從 vendor sample 改出自己的控制邏輯 |

PM30225V 的 FOC 核心在封閉的 `PM30225_LIB_V1P4.lib` 內，該 lib 是 **ARMCC 格式**，只能透過 Keil link，**無法用 GCC 替代**。

---

## 下載

| 版本 | 取得方式 |
|---|---|
| **MDK537.EXE（v5.37，建議）** | 向強茂技術窗口索取，或從 [Keil 官網](https://www.keil.com/download/product/) 下載 MDK v5.37 |
| MDK522.EXE（v5.22，備用） | 同上 |

---

## 安裝步驟

1. 執行 `MDK537.EXE`，安裝路徑建議用預設（`C:\Keil_v5\`）
2. 安裝完成後開啟 **Pack Installer**（工具列 → Pack Installer）
3. 安裝兩個 DFP（Device Family Pack）：

```
檔案位置（已在 vendor/ 目錄下）：
  vendor/PM30225_DFP/Metawells.PM30225_DFP.pdsc
  vendor/PM32F407_DFP/Metawells.PM32F4xx_DFP.pdsc
```

在 Pack Installer → File → Import... → 選上述兩個 `.pdsc` 檔案。

---

## 開啟 vendor sample 專案

### PM30225V（馬達驅動）

```
vendor/PM30225_pack/PM30225/PM30225V_0405BH_2R_Sample/KEIL_PRJ/PM30225_Demo.uvprojx
```

### PM32F407（主控 BSP 範例）

任選一個，例如 PWM 輸出：
```
vendor/PM32F407_pack/Projects/Board_PM32F407ZGT6_EVAL_Examples/TIM/TIM_PWMOutput/MDK-ARM/Project.uvprojx
```

---

## MDK-Lite 32 KB 限制

| 項目 | 數字 |
|---|---|
| MDK-Lite code size 上限 | **32 KB** |
| PM30225V sample 目前用量 | ~14 KB |
| 隊伍可用空間 | **~18 KB** |

> 若未來 code 超過 32 KB，選項：
> - 購買 MDK-ARM Professional 授權
> - 改用 [GNU Arm Embedded Toolchain](https://developer.arm.com/downloads/-/gnu-rm)（GCC，免費，但需要自己寫 Makefile，且 `.lib` 無法 link）

---

## 燒錄設定（J-Link EDU mini）

1. Keil → Options for Target → Debug → 選 **J-Link / J-Trace Cortex**
2. Settings → Port: **SWD**，Max Clock: **5 MHz**
3. Flash Download → 確認 device 正確（PM30225 或 PM32F407）
4. 按 **Download**（F8）燒錄

---

## 常見問題

| 問題 | 解法 |
|---|---|
| 找不到 PM30225 / PM32F4xx device | DFP 未安裝，重新 Import pdsc |
| J-Link 連不到板子 | 確認 SWD 4 線（SWDIO/SWDCLK/GND/3V3）接正確，J-Link driver 已裝 |
| Build 出現 `Error: L6200E: Symbol xxx multiply defined` | 專案設定重複 include 了 lib |
| Code size 超過 32 KB | 見上方 MDK-Lite 限制說明 |
| `config.h` 中文亂碼 | 正常現象，該檔是 GBK 編碼，巨集名稱正確，**不要更動編碼** |
