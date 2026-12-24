# Tres Viae

透過 MCP 查詢美股、台灣上市與上櫃股票。分析時產生 7、30、90 個日曆日的悲觀、基準、樂觀目標價。個人或小團隊共用一份 Google 試算表。

## `main` 分支保護與自動部署

[GitHub 分支保護規則](https://github.com/Enuma3lish/tres-viae/rules/30410278) 只套用於 `main`，禁止刪除分支及強制推送（force push）改寫歷史。有寫入權限的成員仍可直接執行 `git push origin main`，無須建立 Pull Request 或等待審核。若遠端有新提交，請先整合變更再推送。

**只修改 `README.md` 或 `docs/` 時會略過發布**，不啟動 Cloud Build，也不更新 Cloud Run。若同一次推送包含程式碼、測試、依賴或部署設定變更，[GitHub Actions](https://github.com/Enuma3lish/tres-viae/actions/workflows/release.yml) 會以短效憑證啟動完整流程。

Cloud Build 先檢查程式碼並執行測試。通過後，以同一個映像更新 Cloud Run 上的 MCP 服務及每日驗證 Job。建置期間若有新的文件提交，原本的程式仍會發布。若有更新的程式或部署設定，則由新版接手。詳見[觸發路徑、權限與回復方式](docs/ci-cd.md)。

## 連線至已部署的 Cloud Run

在已設定專用 gcloud 帳號和 `.env` 的電腦上，從專案目錄執行 `bash deploy/cloud.sh proxy`，把本機 MCP 用戶端的 Streamable HTTP URL 設為 `http://127.0.0.1:18080/mcp`。使用完畢按 Ctrl+C。用 `bash deploy/cloud.sh status` 檢查服務和每日驗證結果。

台北時間每日 15:15 驗證到期預測，在各期檢查日評估校準效果，全程不呼叫 Gemini。付費工具每個程序合計限每分鐘 5 次、每小時 20 次。重新查看既有分析可直接使用 `get_analysis_history`。詳見 [IAM、成本與維運](docs/google-setup.md)。

[Google Sheets 結論快取](docs/cache-design.md) 依交易所日期保存。同日重查沿用原分析與時間。7 天信心指數達 75 分，隔日可參考風險與待查條件。達 80 分可延續完整日結論並納入週彙整。週摘要需至少兩個合格日且週末最後一筆有效分析的 30 天分數達 80。月摘要需至少兩個合格週且月底最後一筆有效分析的 90 天分數達 85。達 90 分的結論優先檢驗。換週或換月後首次查詢才彙整。新紀錄的 `AnalysisHistory` J 欄備註會列出分級和適用的週、月摘要。

日結論仍會列出各期分數和相對前次的變化。已使用 A 至 U 欄的試算表無須升級。舊九欄或十五欄試算表請在服務與驗證 Job 均升級後執行一次 `uv run --locked --no-editable --env-file .env tres-viae migrate-calibration`。

正式試算表首頁「分析總覽」的 B2 可選「最新一筆」或指定股票。A8:H18 比較三期價格與信心分數，A20:H30 顯示驗證結果和所選股票的歷史表現。A33:H41 顯示分析時股價、兩個支撐參考價與五項年度獲利比率。A42:H52 分列當時權重、分數變化以及同市場各期最近一次校準狀態。歷史筆數包含同日多版，校準另行去重。首頁只讀取資料，後端不依賴此頁。新建試算表預設只建立六張資料表。

## 本機啟動

安裝 [uv](https://docs.astral.sh/uv/getting-started/installation/) 後，在專案根目錄執行下列指令。專案使用 Python 3.12。若此機已在專案內安裝 uv，可先執行 `export PATH="$PWD/.tools/bin:$PATH"`。

```sh
uv sync --locked --no-editable
uv run --locked --no-editable tres-viae serve
```

將支援 Streamable HTTP 的 MCP 用戶端連至 `http://127.0.0.1:8080/mcp`。本機預設僅綁定 loopback，沒有內建登入。可先用 `get_stock_price` 查 `2330.TW`，不需 Google 憑證。服務只在呼叫相應工具時存取外部來源。

Google 功能的申請範本、試算表權限與部署步驟請看 [Google 設定指南](docs/google-setup.md)。本機用 `.env` 指定試算表、gcloud 登入帳號、專案和密鑰版本，金鑰由 Secret Manager 提供。首次設定可參考 [.env.example](.env.example)，保留已設定好的 `.env`。

```sh
uv run --locked --no-editable --env-file .env tres-viae init-sheets
uv run --locked --no-editable --env-file .env tres-viae check-google
uv run --locked --no-editable --env-file .env tres-viae serve
```

`init-sheets` 只在建立或補齊工作表時需要。`check-google` 會核對資料表表頭和預設性格，並送出一個簡短的 Gemini 生成請求，可能產生少量費用。它不會使用搜尋、傳送自選股或寫入任何資料。若出現 HTTP 402，請檢查 [AI Studio 的預付餘額](https://aistudio.google.com/billing)。

## MCP 工具

| 工具 | 範例參數 | 回傳或寫入內容 |
| --- | --- | --- |
| `get_stock_price` | `{"symbol":"AAPL"}` | 最近可得的正常交易時段價格、時間、幣別與延遲提示 |
| `get_stock_history` | `{"symbol":"2330.TW","period":"1y"}` | 每日 OHLCV、現金股息與拆股。可選 5d、1mo、3mo、6mo、1y、2y |
| `get_company_profile` | `{"symbol":"6488.TWO"}` | 公司摘要、產業、EPS、P/E、P/B、目標價等可用資料 |
| `get_financials` | `{"symbol":"AAPL","years":2}` | 最近 1 到 4 期年度三大報表，列出財報幣別 |
| `get_stock_news` | `{"symbol":"AAPL"}` | Gemini 搜尋近一週新聞及引文，僅供當次展示 |
| `get_macro_analysis` | `{"symbol":"2330.TW"}` | Gemini 搜尋 CPI、PPI、利率和產業影響，僅供當次展示 |
| `analyze_stock` | `{"symbol":"2330.TW","personality":"樂觀"}` | 同日重用，`reused` 表示命中。明確傳入 `force_refresh=true` 重新生成並另存一版，會使用 Gemini 額度 |
| `manage_watchlist` | `{"action":"add","symbol":"0050.TW"}` | 新增、移除或列出共用自選股，動作為 add、remove、list |
| `get_analysis_history` | `{"symbol":"2330.TW","limit":10}` | 最近寫入的分析優先，股票可略，筆數上限 100 |
| `evaluate_predictions` | `{}` 或 `{"symbol":"AAPL"}` | 驗證到期預測，寫入結果並列出略過原因。未指定股票時也檢查各期校準狀態 |

股票代號會轉為大寫。美股類別股使用 `BRK-B` 形式。台股請保留前導零與 `.TW` 或 `.TWO`。財報可能不完整，缺值保留為 null 或空表，別將缺值當成零。日線採 `auto_adjust=False`，當日日線可能尚未收盤。

## 如何解讀預測

- 每次分析都保留三種價格。投資人性格只決定主要參考價。**悲觀**取下緣，**中性**取基準，**樂觀**取上緣。若未指定則讀取共用的 `Settings.default_personality`，初始為中性。沒有個人帳戶或個人化權限。
- 後端從日線計算 20、60 日均價及 20 個交易日報酬。Gemini 讀取結構化的行情、公司資料及最多三期財報摘要，判斷商業模式、營收來源、風險和情境。各期限都必須有正數目標價，且悲觀 ≤ 基準 ≤ 樂觀。
- **信心指數**為基本面證據分數、價格趨勢證據分數、資料完整性三者的加權平均，保留兩位小數。前兩項由 Gemini 各給 0 到 100 分。完整性以公司名稱、產業、至少 60 根日線、損益表、資產負債表、現金流量表六項的可用比例四捨五入至整數。信心分數衡量證據強度，無法解讀為命中機率。
- [分期限校準](docs/confidence-calibration.md) 從各占 1/3 開始，依市場、模型、提示版本與期限獨立累積。每組至少 60 筆並達區段要求才評估候選。候選另需 30 筆新結果與三個成熟區段驗證。每輪最多挪動 5 個百分點，若後續持續惡化就回退。下次生成會核對該股各期限最近最多 10 筆合格結果，同期至少 5 筆才提供誤差與偏差摘要。
- 新分析保存當時報價與時間。支撐參考為分析日之前 20、60 根完整日線最低價。若發生拆併股則從拆併股日重新累積。缺低價或天數不足顯示空值。觸及低點不代表會反彈。
- 獲利能力採年度財報。毛利、營業利益及淨利各除以營收，ROE、ROA 採淨利分別除以期初與期末平均權益、平均資產。以百分點列出相對前期變化，缺資料或分母條件不符時留空。Gemini 在商業分析中解讀數據與限制。
- 以分析當天在交易所的日期起算，台股採台北時間，美股採紐約時間。到期後，取當日或其後第一根可用的日線收盤價。只驗證已過完的當地日期。休市會順延，資料缺漏也可能使日期順延。遇到拆股或幣別不一致會略過，需人工檢查。
- 基準及個人參考價均計算 `100 × |目標價 − 實際收盤價| / 實際收盤價`。另記錄實際收盤價是否位於悲觀至樂觀的閉區間內。

## 資料界線與限制

`Settings` 存共用選項，`Watchlist` 存股票代號與加入時間。`AnalysisHistory` 每次生成一列，包含每股價格、報價時間、支撐參考、獲利摘要、幣別、性格、文字分析、三期預測 JSON、日結論和來源分析 ID。`ConfidenceHistory` 每個期限一列。`PredictionResults` 記錄實際收盤、交易日、誤差、驗證時間與納入狀態。`CalibrationHistory` 保存各組歷次檢查、指標與採用版本。分析與分數採同一次 Sheets 批次寫入。同日切換性格只變更顯示的參考價，原始性格 `original_personality` 仍用於到期驗證。歷史行情按需抓取，沒有報價資料庫。

新聞與總經工具獨立使用 Google Search Grounding，結果不會傳入預測、寫入試算表或排程抓取。僅在能依 [Google 使用條款](https://ai.google.dev/gemini-api/terms#grounding-with-google-search) 向原查詢者原樣展示內容、關聯引文和搜尋建議的用戶端使用這兩個工具。伺服器傳回文字及展示所需的 grounding 欄位，沒有前端，無法保證一般聊天用戶端會正確呈現或避免留存。其餘分析不含即時網搜資料。

[yfinance](https://ranaroussi.github.io/yfinance/) 屬非官方來源，資料可能延遲或不完整。僅供個人研究，公開或團隊使用前請確認行情、財報、驗證價格的保存與分享權利，以及 Gemini 資料處理條款。預測僅供研究。

Sheets 適合小規模使用。快取命中只讀索引及所需紀錄。生成新分析及全面驗證會批次讀取完整分析、分數、結果及校準紀錄，使用量增加時須留意讀取量和執行時間。重跑時依分析 ID 與天數去重。跨程序同時寫入沒有交易鎖，請錯開手動驗證與排程，並避免操作時手動移動自選股列。沒有即時監控、提醒或通知服務。

## 測試與容器

```sh
uv run --locked --no-editable pytest -q
uv run --locked --no-editable ruff check .
uv run --locked --no-editable ruff format --check .
docker build -t tres-viae:local .
docker run --rm -p 127.0.0.1:8080:8080 tres-viae:local
```

離線測試使用模擬資料。每日驗證可在已設定 Google 存取權的本機執行 `uv run --locked --no-editable --env-file .env tres-viae evaluate`。Cloud Run Job 使用同一映像與 `evaluate` 參數，不呼叫 Gemini。
