# 🎙️ VoiceMotion 每日錄音指南

> **目標**：5 個關鍵字 × 5 人 × 50 次 + 背景靜音 ≈ **1 750 份 WAV**
> **Deadline**：**2026-04-21**（每人每天約 60–80 份，4 天做完）
> **工具**：互動式錄音 CLI（`training.record` + `record_lib`）為隊內開發，位於團隊 private repo，**未包含在本公開發佈版**；下文保留完整操作規格供對照（檔名慣例、每人份數、環境噪音收集方式等），公開版讀者請參考本文件的規格自行錄製或改寫等效腳本。

---

## TL;DR 三行

```bash
# 1. 安裝依賴（第一天一次即可）
pip install --user sounddevice scipy
sudo apt install libportaudio2      # Linux 才需要

# 2. 走完你被分配的單字（下列 CLI 為團隊私有 repo 工具，未隨本公開版釋出，指令僅供規格參考）
cd <repo-root>
PYTHONPATH=scripts python3 -m training.record \
    --speaker s1 --output data/recordings

# 3. 收工前錄一段 60 秒環境噪音
PYTHONPATH=scripts python3 -m training.record \
    --speaker s1 --output data/recordings --silence --silence-duration 60
```

---

## 1. 錄什麼

### 1.1 5 個關鍵字（皆用**英文**發音，短促有力）

| Index | Word | 中文語意 | 場景 |
|:---:|:---|:---|:---|
| 0 | **GRASP** | 抓取 | 手指合攏 |
| 1 | **RELEASE** | 放開 | 手指張開 |
| 2 | **POINT** | 指向 | 食指獨立伸出 |
| 3 | **STOP** | 停止 | 馬達全停 |
| 4 | **DEMO** | 展示 | 跑預編程動作 |

> 順序**必須**對齊 `src/controller/logic/confidence.h` 的 `KWS_IDX_*`。CLI 內部已寫死，你不用管。

### 1.2 每人錄音量

- **每字 50 次** × 5 字 = **250 段單字 WAV**
- **加錄 60 秒環境噪音**（任何一天收工時錄一次即可，會被自動切成 60 段 silence WAV）

### 1.3 speaker ID 分配

| 成員 | speaker ID |
|:---|:---:|
| 第 1 位 | `s1` |
| 第 2 位 | `s2` |
| 第 3 位 | `s3` |
| 第 4 位 | `s4` |
| 第 5 位 | `s5` |

> 規則：`[a-z0-9_]` 1–20 字，小寫；不要用空格、底線以外的符號、中文、emoji。

---

## 2. 環境準備

### 2.1 硬體

- **任何** USB / 內建麥克風都可以（規格不是瓶頸）
- **安靜的室內**（避免冷氣大風口、街邊、回音走廊）
- 麥克風距離嘴 **15–25 cm**（太近會爆音，太遠 SNR 不夠）

### 2.2 軟體

```bash
# 進到 repo 根目錄（CLAUDE.md 那層）
cd ~/<your-local-path>/makentu-2026-panjit

# 第一天：安裝依賴
pip install --user sounddevice scipy
# Ubuntu / Debian 需要系統套件：
sudo apt install libportaudio2

# 確認 CLI 可執行（此 CLI 為團隊私有 repo 工具，未包含在本公開發佈版，下列為原始指令供規格參考）
PYTHONPATH=scripts python3 -m training.record --help
```

> macOS：第一次跑會跳系統麥克風權限視窗，按 **允許**。
> Windows：建議用 WSL2 或直接 Python 安裝；PortAudio 通常隨 `sounddevice` 自動帶。

---

## 3. 走一遍流程

### 3.1 基本：走完全部 5 字

```bash
# 此 CLI 為團隊私有 repo 工具，未包含在本公開發佈版，下列為原始指令供規格參考
PYTHONPATH=scripts python3 -m training.record \
    --speaker s1 \
    --output data/recordings
```

CLI 會依序帶你走 **GRASP → RELEASE → POINT → STOP → DEMO**，每字 50 次。

**每次 prompt 的操作鍵**：

| 情境 | 鍵 | 行為 |
|---|:---:|---|
| 錄音前 `(space=record, s=skip, q=quit)` | `Enter` 或 `space` | 錄 1 秒 |
| 錄音前 | `s` | 跳過這一 take（下次會再補） |
| 錄音前 | `q` | 離席，不錄任何東西 |
| 錄音後 `keep?` | `Enter` | 保存，前進下一 take |
| 錄音後 | `r` | 重錄這個 take（不寫檔） |
| 錄音後 | `s` | 捨棄，前進下一 take |
| 錄音後 | `q` | 離席，最後這段**不**保存 |

錄完每一段後 CLI 會印 **RMS dBFS** — 理想值 **−25 到 −10 dBFS**。太低（< −40）就靠近麥克風 / 講大聲一點。

### 3.2 一次只錄一字（例如要補錄某字）

```bash
# 此 CLI 為團隊私有 repo 工具，未包含在本公開發佈版，下列為原始指令供規格參考
PYTHONPATH=scripts python3 -m training.record \
    --speaker s1 --output data/recordings --word GRASP
```

### 3.3 環境噪音（silence 類別）

**任何一天收工前**錄一次 60 秒（錄音環境保持靜止，避免說話、打字、吹氣）：

```bash
# 此 CLI 為團隊私有 repo 工具，未包含在本公開發佈版，下列為原始指令供規格參考
PYTHONPATH=scripts python3 -m training.record \
    --speaker s1 --output data/recordings \
    --silence --silence-duration 60
```

CLI 會把 60 秒切成 60 個獨立的 1 秒 WAV，自動接續前次的編號。

> 5 人各錄一次 60 s 就夠 300 段 silence，足以 saturate SILENCE 類別。

### 3.4 Resumable — **隨時可以中離再回來**

CLI 會掃描 `data/recordings/` 看你 `s1_*` 的 WAV 已經有哪些 take，**只補缺的**。所以：
- `Ctrl-C` 出門吃飯 → 回來再跑同一行命令 → 接著錄
- 跑到一半 laptop 當機 → 重開後繼續
- 今天錄一半明天繼續 → 完全沒問題

---

## 4. 錄音品質守則

### 4.1 發音

- **短促清楚**，1 秒內講完（整個 WAV 是 1 秒 window）
- 不要拖音：**“GRASP”** ✅ 不是 “G—R—A—A—A—S—P” ❌
- 開始錄音後 **立即出聲**（避免前 0.5 秒都是靜音、後 0.5 秒才發音，模型會被切半）

### 4.2 變化性（這個很重要！）

模型會學到「你怎麼說這 5 個字」。所以 **故意製造多樣性**：

| 多樣性來源 | 怎麼做 |
|---|---|
| 音量 | 20 段大聲 / 20 段正常 / 10 段小聲（比悄悄話大一點） |
| 語氣 | 有時命令式、有時平靜、有時略快 |
| 位置 | 前 25 段正常距離，後 25 段稍微偏頭 / 偏位 |
| 時間 | 別一次錄完，分 2–3 個時段（疲勞 / 早中晚嗓音不同）|

> **不要**每段錄得一模一樣 — 那樣模型會過擬合你的某種說法，demo 時別人講就不準。

### 4.3 NG / 請重錄（按 `r`）

- 麥克風「啪」一聲（碰到桌面 / 風聲）
- 旁邊有人講話混進來
- 你講到一半卡住 / 咳嗽 / 笑出來
- RMS 太低（< −45 dBFS，基本上錄到靜音）

---

## 5. 每日進度自查

### 5.1 查目前進度

```bash
# 你錄了幾個單字 take
ls data/recordings/s1_*.wav | grep -v silence | wc -l
# 期望值：250（5 字 × 50）

# 分字統計
for w in grasp release point stop demo; do
    echo -n "$w: "
    ls data/recordings/s1_${w}_*.wav 2>/dev/null | wc -l
done
```

### 5.2 每日建議節奏（Day 1–4）

| 天 | 目標 | 預計時間 |
|:---:|---|:---:|
| Day 1 (4/18) | GRASP 50 + RELEASE 50 | 30–40 min |
| Day 2 (4/19) | POINT 50 + STOP 50 | 30–40 min |
| Day 3 (4/20) | DEMO 50 + silence 60 s | 20–30 min |
| Day 4 (4/21) | 補缺 / 整段重錄品質差的 | 20 min |

> 一段 1 秒 + prompt 互動 ≈ 5 秒；50 段 ≈ 4 min 純錄 + 1–2 min 思考切換。一字 **~5 分鐘**即可。

---

## 6. 繳交

所有人錄完後，WAV 檔**絕對不進 git**（repo 的 `.gitignore` + 缺 `*.wav` LFS 規則是雙重保險，但別依賴它）。

**推薦 backend**（擇一，團隊內今日敲定）：
- Google Drive 共用資料夾（最輕鬆，免額外設定）
- Dropbox 共用
- 校內 / 家用 NAS（SMB）
- 任何可 mirror 的方案；**不要** Git-LFS（2026-04-18 已達 10 GB/月配額，5/1 才重置），**不要** Edge Impulse（見 CLAUDE.md feedback memory）。

繳交流程：
1. 每人在自己筆電錄完，`data/recordings/` 就是本機輸出
2. 收工時把整個資料夾同步上共用雲端的 `recordings/<speaker_id>/`
3. 訓練時由主訓練者把各人的資料夾合併到自己本機的 `data/recordings/` 下（名稱已含 speaker 前綴，直接混進一個 flat dir 即可，train.py 從檔名就能分人）

繳交前**自檢一次**：

```bash
# 1. 檢查每字都到 50
for w in grasp release point stop demo; do
    n=$(ls data/recordings/s1_${w}_*.wav 2>/dev/null | wc -l)
    printf "%-10s %d/50\n" "$w" "$n"
done
# 2. 檢查 silence 至少有 40+ 段
ls data/recordings/s1_silence_*.wav 2>/dev/null | wc -l
# 3. 隨機抽 3 段聽聽看有沒有爆音 / 截斷
for i in 03 25 47; do
    echo "GRASP take $i:"
    aplay data/recordings/s1_grasp_${i}.wav 2>/dev/null \
        || afplay data/recordings/s1_grasp_${i}.wav 2>/dev/null
done
```

---

## 7. Troubleshooting

| 症狀 | 解法 |
|---|---|
| `ERROR: missing audio dependency` | `pip install --user sounddevice scipy` + `sudo apt install libportaudio2` |
| `ERROR: invalid speaker id '...'` | 只能 `[a-z0-9_]` 1–20 字，別用中文或 `-` 連字號 |
| `ERROR: --word must be one of ...` | 拼字錯了，只能 GRASP / RELEASE / POINT / STOP / DEMO（大小寫無所謂，CLI 會 upper）|
| `input device: (no default input device)` | 系統沒偵測到麥克風，檢查 OS 聲音設定 / 權限 |
| RMS 永遠 −120 dBFS | 麥克風 mute 或沒接，macOS 沒給權限 |
| CLI 說 take 999 exceeded | 你累到一個 speaker 錄滿 1000 段 silence，該換 `--speaker` 或清掉舊檔了 |
| 錄到一半電腦關機 | 直接重跑同一命令，會從斷點繼續 |

---

## 8. 時程總表

```
週五 4/18 ← 今天開始
週六 4/19
週日 4/20
週一 4/21 ← Deadline（全員完成，丟進共用 repo）
週二 4/22 之後 → 開始 Phase 2 訓練 + Phase 3 TFLite 匯出 + 板上推理驗證
```

> 任何阻塞（環境裝不起來、錄不到音）**當下**在群裡喊一聲，不要等到 4/21 下午才發現。

---

**相關文件**
- CLI 源碼：`training.record` / `record_lib`（隊內開發，位於團隊 private repo，未包含在本公開發佈版；上述章節保留操作規格供公開版讀者參考）
- 提案書：`proposals/proposal_A_VoiceMotion.md` §6
- 類別對齊契約：`src/controller/logic/confidence.h` KWS_IDX_*
- （原始討論在團隊 private repo issue，已關；此文件是落地 SOP）
