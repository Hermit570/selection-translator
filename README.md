# 選取翻譯

在任何 Windows 程式中反白文字，按下快速鍵，就會在游標旁的小視窗看到翻譯。選取多行時，整段文字會一起翻譯。

翻譯引擎可選 **Google 翻譯**（不需金鑰）或 **Claude**（需要 API 金鑰）。

## 安裝

需要 Windows 10／11 與 Python 3.10 以上。在 PowerShell 中進入本資料夾後執行：

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
```

電腦上沒有 Python、但有 [uv](https://docs.astral.sh/uv/) 時：

```powershell
uv venv --python 3.13 .venv
uv pip install --python .venv\Scripts\python.exe -r requirements.txt
```

`.venv`、`.python` 與 `.uv-cache` 是本機檔案，已列入 `.gitignore`。`.venv` 若是以 `.python` 內的 Python 建立，請勿刪除 `.python`；`.uv-cache` 可以刪除。

## 執行

雙擊 `start.cmd`，或在本資料夾執行：

```powershell
.venv\Scripts\python -m selection_translator
```

會出現設定視窗，可以將它最小化。**關閉設定視窗會結束程式。** 程式不會自動開機啟動。

## 使用

1. 反白文字（可跨多行）。
2. 按 **Ctrl+Alt+T**，然後放開按鍵。
3. 在彈出視窗閱讀譯文。可以切換引擎、重新翻譯或複製譯文，按 **Esc** 關閉。

在設定視窗可以修改引擎、目標語言、快速鍵與 Claude 模型，按「套用並儲存」後生效。設定存在本資料夾的 `settings.json`，不含金鑰。

| 設定 | 預設值 |
| --- | --- |
| 翻譯引擎 | Google 翻譯 |
| 目標語言 | 繁體中文（zh-TW），來源語言自動偵測 |
| 快速鍵 | Ctrl+Alt+T |
| Claude 模型 | `claude-opus-5-6` |

快速鍵範例：`Ctrl+Alt+T`、`Ctrl+Shift+F9`、`F8`。若組合已被其他程式占用，設定視窗會顯示訊息，並繼續使用原本的快速鍵。

## 設定 Claude 金鑰

在 [Claude Console](https://platform.claude.com/) 建立 API 金鑰，再設定環境變數 `ANTHROPIC_API_KEY`。

只在目前的 PowerShell 視窗有效（輸入時不會顯示金鑰，也不會留在指令記錄中）：

```powershell
$s = Read-Host "API key" -AsSecureString
$env:ANTHROPIC_API_KEY = [Net.NetworkCredential]::new("", $s).Password
.venv\Scripts\python -m selection_translator
```

若要長期使用，請在 Windows 搜尋「編輯您帳戶的環境變數」，新增 `ANTHROPIC_API_KEY`，再重新啟動本程式。

- 程式不會將金鑰寫入檔案或記錄。沒有金鑰時會顯示說明，Google 翻譯仍可使用。
- Claude 依用量計費。想要更快、更便宜，可以把模型改成 `claude-sonnet-5-6` 或 `claude-haiku-5-5`。
- `claude-opus-5-6` 要求資料保留 30 天；採用零資料保留（ZDR）的組織請改用其他模型。
- 模型因安全機制拒絕時，會由 API 自動改用 Anthropic 建議的備援模型（beta 功能；Haiku 不支援）。

## 換行的處理

- 只因版面寬度而斷開的行會接成一句；中文與日文之間不加空格，韓文與西文會加空格。
- 行尾連字號斷開的單字會接回，例如 `inter-` + `national` → `international`；`well-known`、`COVID-19` 這類連字號會保留。
- 空行分隔的段落、清單項目、表格列與很短的行會保留。
- 過長的文字會在段落或句子邊界分段翻譯，再依序接回。

## 限制

- **Google 翻譯使用非官方介面**（`clients5.google.com`），沒有服務保證，可能變更、失效或限制次數（HTTP 429）。需要穩定服務時請用 Claude，或自行改接付費的 Google Cloud Translation API。
- **隱私**：選取的文字會傳送給所選的翻譯服務；使用 Google 時，文字會放在 HTTPS 請求的網址參數中。請勿翻譯機密內容。程式本身不記錄文字內容。
- **剪貼簿**：程式會模擬「複製」，再還原原本的剪貼簿。文字、HTML、RTF、圖片與檔案清單可以還原；程式私有的格式與 OLE 即時物件（例如 Office 的內嵌連結、虛擬檔案）無法還原。若其他程式在這段時間更新了剪貼簿，會保留較新的內容。
- 若開啟了 Windows 剪貼簿歷程記錄（Win+V）或雲端同步，選取的文字可能會留在其中。
- 目標程式若超過 1.5 秒才完成複製，會顯示「沒有偵測到選取的文字」，而剪貼簿稍後可能會被該程式改寫。
- 以系統管理員身分執行的程式、禁止複製的文件，以及圖片中的文字無法擷取。
- 有些編輯器在沒有選取時會複製整行，這時會翻譯該行。
- 在終端機視窗中會改送 Ctrl+Insert，避免 Ctrl+C 中斷執行中的程式。
- 換行是依行寬推測，詩、地址或程式碼可能被接成同一行。

## 測試

```powershell
.venv\Scripts\python -m unittest discover -s tests -t .
```

測試不連線到網路，也不會動到你的剪貼簿（真實剪貼簿測試在獨立的 window station 中執行）。UI 測試期間可能會短暫出現小視窗。
