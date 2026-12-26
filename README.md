# PDF 萬能工具箱

使用 tkinter 的本機桌面程式。PDF 處理在本機執行；Word 轉 PDF 需要本機安裝 WPS Office 或 Microsoft Word。

## 功能

| 工具 | 行為 |
|---|---|
| 合併 PDF | 勾選至少兩份 PDF，依調整後的順序合併 |
| 壓縮 PDF | 清理文件資料並壓縮 PDF 物件；輸出不保證比原檔小 |
| 新增浮水印 | 設定文字、大小、顏色、透明度、角度與位置 |
| PDF 轉圖片 | 每頁輸出 PNG、JPEG 或 WebP，可設定縮放與品質 |
| 安全性 | 加密、使用密碼解鎖，或將未加密 PDF 另存 |
| WPS 轉 PDF | 選取 DOC/DOCX，優先使用 WPS，無法啟動時使用 Word |
| PDF 轉文字 | 擷取文字並輸出 UTF-8 TXT 或 DOCX |

## 啟動

在本資料夾開啟 PowerShell，使用 Python 3.11 以上版本：

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe main.py
```

已建立並安裝好依賴的環境，只需執行最後一行。

## 操作

1. 點「新增檔案」，加入 PDF 或 Word 檔案。
2. 選擇工具並設定參數。合併可勾選及調整順序；文字與 Word 轉檔可選擇輸入檔案。
3. 點處理按鈕並選擇輸出位置；取消對話框不會啟動任務。
4. 完成或失敗後，可繼續處理。

壓縮、浮水印、轉圖片及安全性使用清單中的第一份 PDF。處理期間會鎖定檔案與參數操作，完成或失敗後恢復。處理途中關閉視窗時，程式會等待目前任務結束再退出；外部 Office 若卡住，等待也會持續。

圖片輸出位置預設為來源 PDF 所在資料夾，也可選擇其他位置。以 `報告.pdf` 為例：單頁輸出為 `報告.png`；多頁則在選定位置建立 `報告` 子資料夾，輸出 `報告_1.png`、`報告_2.png` 等。JPEG 與 WebP 分別使用 `.jpg` 與 `.webp`。

## 專案結構

| 檔案 | 責任 |
|---|---|
| `main.py` | 既有畫面、參數、對話框與主執行緒更新 |
| `selection.py` | 檔案清單、合併順序與勾選狀態 |
| `tasks.py` | 單一背景任務、進度、成功與錯誤事件、等待退出 |
| `core.py` | PDF、圖片、文字及加解密處理 |
| `office.py` | WPS/Word COM 初始化、轉檔與清理 |
| `tests/` | 功能與狀態回歸測試 |
| `requirements.txt` | 執行依賴 |

`core.word_to_pdf` 保留原有匯入方式，實作移至 `office.py`。

## 測試

```powershell
.\.venv\Scripts\python.exe -B -m unittest discover -s tests -v
```

測試使用暫存文件驗證 PDF 輸出、檔案排序與勾選、背景任務及 Office 清理契約。自動測試中的模擬 Office 不代表本機 Office 實際轉檔已通過。

`dist/` 內既有 EXE 不會隨原始碼修改而自動更新。

## 授權

MIT，詳見 [LICENSE](LICENSE)。


## QA 驗收修正（2026-12-27 正式驗收）

- 以有效 PDF 為輸入；一般處理不默默解除密碼限制，加解密依明示模式與密碼操作。
- 轉圖片先取得來源快照，避免外部修改造成頁面混版；完整渲染再發布，普通寫入故障可回復先前已寫入的頁面。當同一輸出正被另一個任務使用時，以錯誤提示拒絕重疊操作；順序執行仍可覆寫選定輸出。不是跨程序斷電的全檔案原子交易。
- 旋轉頁面的浮水印以實際顯示方向定位，已移除或無法存取的來源會顯示提示，不再因檔案大小標籤造成 GUI 回呼中斷。
- 參數驗證涵蓋格式、非有限數值、無效縮放及密碼方式；Word 的新 COM 實例停用巨集。WPS DOCX、真正二進位 DOC 及桌面轉檔流程已於 SGP 實機驗證；WPS 巨集安全仍需另行驗證。
- 增加 `file_output.py` 共用輸出互斥與單檔原子替換；驗收測試 `tests/test_system_qa.py`。

- Windows 路徑大小寫統一判斷，避免同一來源因路徑表示不同被重複合併。


### 驗收結果

- JRE：63 項已執行檢查通過（含 59 個 unittest、實際 Word 轉檔與有界壓力測試）。
- SGP：59 個 unittest 全部通過；WPS COM 12.1.0.29162 的 DOCX、二進位 DOC 及 GUI DOCX 轉 PDF 三項通過，禁止 Word 替代。
- 既定適用驗收義務 25/25 通過，2026-12-27 正式簽認；這不是對全部可能輸入、長時間壓測、斷電、其他系統帳戶或 EXE 發行包的保證。
- 已驗收的正式程式檔與測試版本保持相同；推送前僅更新此 README 與 CHANGELOG 的驗收紀錄。
