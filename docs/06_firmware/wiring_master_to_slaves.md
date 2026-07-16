# 5路馬達控制系統接線腳位 (Pin Mapping)

本文件定義 PM32F407 Master 主控板與 5 塊 PM30225V Slave 驅動板之間的硬體連接。

## 1. Master (PM32F407) 到 Slaves 訊號線

Master 透過 PWM 發送轉速/扭矩指令，並透過 UART 接收 Slaves 回傳的即時資訊。

| 功能 | Master 腳位 (PM32F407) | Slave 序號 | Slave 腳位 (PM30225V) | 說明 |
| :--- | :--- | :---: | :--- | :--- |
| **PWM 1** | PA6 (TIM3_CH1) | **Slave 1** | PWM_IN | 控制馬達 1 轉速 |
| **UART 1 RX** | PA3 (USART2_RX) | **Slave 1** | TX (UART_OUT) | 接收馬達 1 數據 |
| **PWM 2** | PA7 (TIM3_CH2) | **Slave 2** | PWM_IN | 控制馬達 2 轉速 |
| **UART 2 RX** | PB11 (USART3_RX) | **Slave 2** | TX (UART_OUT) | 接收馬達 2 數據 |
| **PWM 3** | PB0 (TIM3_CH3) | **Slave 3** | PWM_IN | 控制馬達 3 轉速 |
| **UART 3 RX** | PC11 (UART4_RX) | **Slave 3** | TX (UART_OUT) | 接收馬達 3 數據 |
| **PWM 4** | PB1 (TIM3_CH4) | **Slave 4** | PWM_IN | 控制馬達 4 轉速 |
| **UART 4 RX** | PD2 (UART5_RX) | **Slave 4** | TX (UART_OUT) | 接收馬達 4 數據 |
| **PWM 5** | PA0 (TIM2_CH1) | **Slave 5** | PWM_IN | 控制馬達 5 轉速 |
| **UART 5 RX** | PC7 (USART6_RX) | **Slave 5** | TX (UART_OUT) | 接收馬達 5 數據 |

## 2. Master 到 PC 監控線 (Debug)

| Master 腳位 (PM32F407) | 功能 | PC 端連接方式 | 說明 |
| :--- | :--- | :--- | :--- |
| **PA9 (TX)** | PC_Monitor | USB 轉 UART 模組 RX | 輸出 5 路馬達匯總數據 |
| **PA10 (RX)** | PC_Command | USB 轉 UART 模組 TX | (預留) 發送總控指令 |
| **GND** | 共同接地 | USB 轉 UART 模組 GND | **必須連接** |

## 3. 電源接線 (Power Support)

*   **Slave 供電：** 每一塊 PM30225V 需連接 12V-24V 直流電 (依馬達規格)。
*   **Master 供電：** 5V (可由第一塊 Slave 的 5V 輸出或 USB 提供)。
*   **共同接地 (GND)：** **非常重要！** Master 的 GND 必須與所有 5 塊 Slave 的 GND 連通，否則訊號會產生嚴重雜訊導致控制失效。

## 4. 燒錄線接線 (pm32f407-hk32-swd-flasher)

使用 Master 燒錄 Slave 時的接線 (Bit-bang SWD)：

| Master 腳位 | Slave 腳位 | 說明 |
| :--- | :--- | :--- |
| **PC0** | SWDIO | SWD 數據線 |
| **PC2** | SWCLK | SWD 時鐘線 |
| **GND** | GND | 參考地 |
| **5V** | VIN | 給目標板供電 |
