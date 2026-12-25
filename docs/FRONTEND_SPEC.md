---
project: Tres Viae (三種可能，一個決策) — Frontend Web Application
doc_type: Unified Frontend Specification & Development Recommendations (Single Source of Truth, Human & AI Readable)
version: 1.4.4
created_at: 2026-12-24 22:35:19 +08:00
last_updated_at: 2026-12-25 10:46:09 +08:00
revision_category: "[開發規範] + [開發功能] + [開發建議] 前端專屬同步文件管理"
tracking_scope: FRONTEND_ONLY
excluded_scope:
  - Backend Python source (src/, tests/, pyproject.toml)
  - MCP Server / Gemini backend prompts & calibration logic
  - Cloud Run / Cloud Build / deploy/ / Dockerfile / Google Sheets backend
git_branch: FRONTEND_SPEC
git_doc_path: docs/FRONTEND_SPEC.md
single_file_policy: true
stack:
  - React 19
  - TypeScript 5.7 (strict)
  - Vite 6
  - Tailwind CSS 4 (@tailwindcss/vite)
  - Apache ECharts 5.6
  - Lucide React
root_dir: frontend/
dev_url: http://127.0.0.1:5173/
backend_reference: tres-viae-main/tres-viae-main/README.md
---

<!-- [REVISION HEADER TIMESTAMP] -->
> **修正開始時間戳記**：`2026-12-25 10:46:09 +08:00`
> **本次標示類型**：`[開發規範]` 前端專屬追蹤邊界防衝突規則 ＋ `[開發功能]` 現行前端規格 ＋ `[開發建議]` 待辦管理（**單一文件同步管理，不另行散落建立其他 .md 檔**）
> **文件管理、前後端隔離與 Git 提交規範（供團隊協作者與 AI 強制遵守）**：
> 1. **唯一前端追蹤檔案（Single Source of Truth）**：本檔案 `docs/FRONTEND_SPEC.md` 為本專案**前端專屬**之唯一正式文件，同時承載「**Part A：前端開發功能規格**」、「**Part B：前端開發建議與待新增功能**」與「**Part C：前端修訂歷程**」，嚴禁另建分散之前端 `BACKLOG.md`、`TODO.md` 或 `CHANGELOG.md`。
> 2. **嚴格前後端邊界隔離（防止功能追蹤衝突）**：
>    - **【強制納入 IN SCOPE】**：僅追蹤**前端頁面 UI/UX、元件、樣式、RWD、互動流程、圖表呈現與前端業務邏輯（狀態、演算、篩選、資料映射）**之新增、修正與開發建議。
>    - **【明確排除 OUT OF SCOPE】**：**嚴禁將後端開發與修訂寫入本檔案**（包含 Python `src/`、`tests/`、MCP 伺服器內部邏輯、Google Sheets 後端快取、信心校準演算法、Cloud Run / Cloud Build / `deploy/` / `Dockerfile` 等）。後端修訂請維持於後端既有文件獨立管理，切勿修改本檔，避免前後端追蹤紀錄與 Git 合併發生衝突。
>    - **【前後端介面交界原則】**：若後端 API / MCP 回傳格式變更而連帶影響前端，本檔**僅記錄前端對應之型別與顯示調整**，不記錄後端實作細節。
> 3. **頭尾雙重時間戳記強制規範**：每次修改本檔案時，必須同步更新**檔案開頭**與**檔案結尾**之台北時間戳記（`YYYY-MM-DD HH:MM:SS +08:00`），並於 **Part C** 追加時間戳記、類別標記（`[開發功能]` / `[頁面修正]` / `[業務邏輯修正]` / `[開發建議]` / `[開發規範]`）與影響檔案摘要。
> 4. **Git 純文件分支規範**：僅提交前端開發建議而不更動程式碼時，一律於 **`FRONTEND_SPEC`** 分支只更新並提交 **`docs/FRONTEND_SPEC.md`**，嚴禁更動或提交程式碼，亦嚴禁於任何檔案寫入帳號密碼或 Token 等機密資訊。

# Tres Viae（三種可能，一個決策）前端開發規格書與開發建議管理

---

## Part A｜現行系統開發規格（`[開發功能]`）

### 一、產品定位與核心設計原則

1. **產品願景**：提供以「樂觀（Bull）／中性（Base）／悲觀（Bear）」三情境預測為核心的智慧股票分析工作站，整合歷史 K 線、未來扇形目標帶、信心指數、技術指標、五檔盤口、四向資金流向與籌碼成分。
2. **介面範本**：參考 **TradingView Superchart** 深色專業看盤終端風格（滿版多窗格、細線分隔、右側價格軸、即時浮動 OHLC HUD、左右窄工具條與可收合底部面板）。
3. **極簡層級規範**：手機與平板 RWD 版面嚴格遵守 **不超過三層式操作結構（L1 主導覽 → L2 頁內分頁／快選 → L3 直接檢視與互動）**，禁止巢狀雙層 Tab 或過深抽屜。
4. **合規免責聲明（強制保留）**：所有裝置版面頁尾皆須保留低調文字：
   > `本平台僅供投資研究與決策輔助，AI 預測與信心指數不代表實際獲利保證。`

---

### 二、技術棧與開發指令

#### 2.1 依賴套件（`frontend/package.json`）

| 類別 | 套件 | 版本 | 用途 |
| --- | --- | --- | --- |
| 框架 | `react`, `react-dom` | `^19.0.0` | UI 元件與狀態渲染 |
| 型別 | `typescript` | `~5.7.2` | 嚴格型別檢查（`strict: true`） |
| 建置 | `vite`, `@vitejs/plugin-react` | `^6.2.0` / `^4.3.4` | 開發伺服器與打包 |
| 樣式 | `tailwindcss`, `@tailwindcss/vite` | `^4.0.14` | Utility-first 深色終端樣式 |
| 圖表 | `echarts` | `^5.6.0` | K 線、扇形預測帶、RSI/MACD/KD 副圖、資金分布環圖 |
| 圖示 | `lucide-react` | `^0.475.0` | 金融終端線條圖示 |

#### 2.2 常用指令（於 `frontend/` 目錄執行）

```powershell
npm install        # 安裝依賴
npm run dev        # 啟動本機開發伺服器 (預設 127.0.0.1:5173)
npm run build      # 執行 tsc -b 型別檢查 + vite build 正式建置
npm run preview    # 預覽 dist/ 建置結果
```

---

### 三、視覺設計系統（Design Tokens）

定義於 `frontend/src/index.css` 與 `frontend/index.html`：

#### 3.1 背景與表面階層（Dark Mode）

| Token / 用途 | 色碼 | 說明 |
| --- | --- | --- |
| 主畫布 / 窗格間隙 | `#0B0E14` | 滿版底色與 3px 窗格分隔槽 |
| 主窗格表面 | `#131722` | Superchart、工具列、側邊欄、底部抽屜 |
| 次級卡片表面 | `#181C27` | 決策卡片、五檔表、籌碼卡片、新聞卡片 |
| 互動 Hover / 浮層 | `#1E222D` | 按鈕懸停、下拉選單、彈窗背景 |
| 框線與分隔線 | `#2A2E39` | 1px TradingView 風格細框線 |
| 主文字 / 次文字 / 輔助文字 | `#D1D4DC` / `#868993` / `#6A6E7A` | 降低長時間閱讀疲勞之對比度 |

#### 3.2 語意色彩規範

| 語意角色 | 色碼 | 應用場景 |
| --- | --- | --- |
| 樂觀情境（Bull Case） / 委買 / 大戶流入 | `#10B981` | 樂觀路徑線、上層扇形帶、上漲 K 線、委買深度、大戶流入 |
| 中性情境（Base Case） | `#94A3B8` | 中性路徑線、基準假設卡片、堆疊條中段 |
| 悲觀情境（Bear Case） / 委賣 / 大戶流出 | `#EF4444` | 悲觀路徑線、下層扇形帶、下跌 K 線、委賣深度、大戶流出 |
| 散戶流入 / 現價標記 / 技術指標焦點 | `#38BDF8` / `#2962FF` | 散戶流入、右軸現價標籤、DIF/K 線、副圖作用狀態 |
| 散戶流出 / 收藏星號（★） / 支撐線 | `#F59E0B` | 散戶流出、已收藏星號、MA60 / 60D 支撐參考 |
| RSI 曲線 | `#A78BFA` | RSI(14) 副圖折線與淡紫漸層填充 |

#### 3.3 字體與數字對齊

- **無襯線介面字體**：`Inter`, `Noto Sans TC`, `system-ui`
- **金融等寬數字字體**：`.font-num`（`JetBrains Mono` + `font-variant-numeric: tabular-nums`），所有股價、漲跌幅、五檔張數、指標數值、金額皆須套用 `.font-num`。

---

### 四、目錄結構與元件職責地圖

```text
frontend/
├── index.html                           # 載入 Inter / JetBrains Mono / Noto Sans TC 與 Dark class
├── package.json                         # 依賴與 scripts
├── vite.config.ts                       # Vite + React + Tailwind v4 設定 (127.0.0.1:5173)
├── tsconfig.json                        # Strict TypeScript 設定
├── FRONTEND_SPEC.md                     # 唯一單一來源文件：前端開發規格 + 開發建議 + 修訂紀錄
└── src/
    ├── main.tsx                         # React DOM 掛載點
    ├── index.css                        # Tailwind v4 引入、色票變數、.font-num、細捲軸樣式
    ├── App.tsx                          # 全域狀態中樞 + Desktop/Tablet/Mobile 三端版面分派與預覽框
    ├── types/
    │   └── stock.ts                     # 全站 TypeScript 資料模型（OHLCV、情境、五檔、資金、籌碼、提醒）
    ├── data/
    │   └── mockStocks.ts                # 內建模擬資料：2330.TW、NVDA、AAPL、2454.TW + 預設收藏與提醒
    ├── hooks/
    │   └── useResponsiveDevice.ts       # 視窗寬度斷點偵測 + 桌機模擬預覽覆寫 Hook
    ├── utils/
    │   ├── formatters.ts                # 幣別價格格式化 (NT$ / $)、百分比、成交量單位、最小跳動進位
    │   ├── forecastEngine.ts            # 歷史 K 線生成、自訂天期插值、三情境扇形軌跡與均線計算
    │   └── technicalIndicators.ts       # RSI(14)、MACD(12,26,9)、KD(9,3,3) 即時技術指標演算
    └── components/
        ├── TopToolbar.tsx               # 46px 頂部工具列：左側收藏 ★、置中商品搜尋彈窗、區間、指標、快訊、裝置預覽
        ├── LeftToolRail.tsx             # 桌機左側 46px 垂直分析工具條（十字游標、三情境聚焦、圖層、縮放）
        ├── StockScenarioChart.tsx       # 核心 ECharts Superchart（K 線、扇形帶、右軸旗標、動態副圖、即時 HUD）
        ├── AiDecisionPanel.tsx          # AI 決策面板（信心指數圓環、100% 機率堆疊條、三張可點擊情境卡）
        ├── TechnicalOrderBookPanel.tsx  # 技術指標訊號矩陣 + 五檔報價委買賣 % 分析 + 四向資金分布環圖
        ├── ChipsCompositionPanel.tsx    # 個股成分與籌碼分析（五檔/資金快覽、法人5日流向、持股100%、ETF權重、大股東）
        ├── BottomAnalysisTabs.tsx       # 桌機底部可收合抽屜（4 分頁）與平板 embedded 內容容器
        ├── RightSideDock.tsx            # 桌機右側面板（頂部 4 分頁：AI 決策 / 成分籌碼 / 報價 / 快訊）
        ├── RightIconStrip.tsx           # 桌機最右側 44px 圖示導覽條與側欄收合控制
        ├── TabletLayout.tsx             # 平板專屬版面 (768px–1023px)：上滿寬圖表 + 下雙欄平衡卡
        └── MobileLayout.tsx             # 手機專屬版面 (<768px)：頂欄 + 固定底部 4 鍵導覽 + 標的底抽屜
```

---

### 五、全域狀態與核心互動契約

所有跨元件共用狀態集中於 `src/App.tsx`，以單向資料流傳遞至三端 Layout：

| 狀態變數 | 型別 | 預設值 | 連動範圍與互動契約 |
| --- | --- | --- | --- |
| `selectedSymbol` | `string` | `'2330.TW'` | 切換標的時自動重置 `selectedScenario = null`，並同步更新圖表、指標、五檔、資金、籌碼、新聞與提醒表單預設代號 |
| `horizon` | `'1W' \| '1M' \| '1Y' \| 'CUSTOM'` | `'1M'` | 切換預測時間區間；`CUSTOM` 依 `customDays`（7–365 日）即時插值計算目標價、機率與信心分數 |
| `selectedScenario` | `'bull' \| 'base' \| 'bear' \| null` | `null` | 點擊右側情境卡、機率堆疊條、左工具條或圖表圖例皆會切換；非 null 時主圖表高亮對應路徑與扇形帶、淡化其餘兩條，再次點擊恢復全部 |
| `activeSubPane` | `'volume' \| 'rsi' \| 'macd' \| 'kd'` | `'macd'` | 控制主圖表下方副圖內容；可由頂欄、圖表底欄或技術指標卡點擊切換 |
| `showMA` / `showSupport` / `showSubPane` / `showFanBands` | `boolean` | `true/false/true/true` | 控制主圖表疊加圖層顯示 |
| `watchlist` | `string[]` | `['2330.TW', 'NVDA']` | **收藏／自選股單一真相來源**：股票名稱左側 `★`（頂欄、圖表 HUD、搜尋清單、手機頂欄）點擊即增刪，即時同步至底部自選清單、右側報價表、手機自選分頁與分頁數量徽章 |
| `alerts` | `PriceAlert[]` | `INITIAL_ALERTS` | **到價提醒單一真相來源**：頂欄鈴鐺彈窗、右側快訊分頁、底部自選提醒分頁、手機提醒區四處完全雙向同步 |
| `previewOverride` | `'auto' \| 'desktop' \| 'tablet' \| 'mobile'` | `'auto'` | 僅於實際視窗 `≥ 1024px` 時啟用，允許於桌機畫面模擬手機（390px）或平板（834px）實機外框 |

---

### 六、核心資料模型與演算法規格

#### 6.1 核心資料介面（`src/types/stock.ts`）

單一股票完整分析資料為 `StockAnalysisData`，涵蓋以下區塊：
- **基礎報價與估值**：`symbol`, `name`, `englishName`, `exchange` (`'TWSE' | 'NASDAQ'`), `currency` (`'TWD' | 'USD'`), `currentPrice`, `change`, `changePercent`, `dayHigh`, `dayLow`, `volume`, `marketCap`, `peRatio`, `pbRatio`, `epsTtm`, `support20D`, `support60D`。
- **歷史行情**：`history: OhlcvBar[]`（88 根日線，錨定至 `2026-12-24`）。
- **三情境預測**：`horizons: Record<'1W' | '1M' | '1Y', HorizonForecast>`，每期包含 `confidence`（0–100 總分與基本面／價格趨勢／資料完整度三維子分）及 `scenarios.bull / base / bear`（`targetPrice`, `changePercent`, `probability` 總和恆為 100%, `catalyst`, `keyAssumptions`）。
- **五檔報價**：`orderBook: FiveLevelOrderBook`（`bids[5]`, `asks[5]`, `spread`, `innerVolumeRatio`, `outerVolumeRatio`, `volumeUnit`）。
- **四向資金分布**：`capitalFlow: CapitalFlowDistribution`（聚焦四個目標：`largeInflow` 大戶流入、`largeOutflow` 大戶流出、`retailInflow` 散戶流入、`retailOutflow` 散戶流出，附門檻定義與籌碼判讀）。
- **成分與籌碼**：`chipsAndComposition: ChipsAndComposition`（近 5 日三大法人／機構大單淨流、100% 持股結構、2×2 籌碼指標、指數／ETF 成分權重、Top 4 大股東、產業供應鏈標籤）。
- **研究與財報**：`thesisSummary`, `newsSources: NewsSourceItem[]`（含標籤與外部連結）, `companyProfile`（商業模式、營收組成、護城河、風險、多年度財報獲利表）。

#### 6.2 預測插值與扇形軌跡（`src/utils/forecastEngine.ts`）

- **自訂天期插值 `resolveHorizonForecast`**：`7–30D` 線性插值；`31–365D` 採 `sqrt(days)` 波動尺度插值，確保三情境機率總和恆等於 `100`。
- **扇形展開曲線 `buildForecastTrajectory`**：`Base` 平滑漂移，`Bull` / `Bear` 結合 `0.55 * sqrt(t) + 0.45 * t` 展開機率錐。

#### 6.3 技術指標計算規格（`src/utils/technicalIndicators.ts`）

全數由 `stock.history` 實時演算：
- **RSI(14)**：Wilder 平滑平均漲跌幅（0–100），附超買（70）／超賣（30）訊號判讀。
- **MACD(12, 26, 9)**：`DIF = EMA(12) - EMA(26)`、`DEA = EMA(DIF, 9)`、`OSC = DIF - DEA`，判斷黃金／死亡交叉。
- **KD(9, 3, 3)**：台灣標準平滑公式 `K_t = 2/3 * K_{t-1} + 1/3 * RSV_t`、`D_t = 2/3 * D_{t-1} + 1/3 * K_t`，附高檔鈍化（80）／低檔超賣（20）判讀。

#### 6.4 五檔委買賣 % 與四向資金分布（`src/components/TechnicalOrderBookPanel.tsx`）

- **委買／委賣百分比**：`bidPct = Σbids / (Σbids + Σasks) * 100%`、`askPct = 100% - bidPct`，支援「單檔量」與「累計深度」雙模式切換。
- **四向資金分布**：以 ECharts 環形圖呈現「大戶流入／大戶流出／散戶流入／散戶流出」占比與金額，中央顯示大戶淨流，下方對照大戶與散戶淨流差。

---

### 七、主圖表規格（`StockScenarioChart.tsx`）

- **雙窗格座標系（Grid 0 + Grid 1）**：共用同步 X 軸（歷史日線 + 未來預測日）與 `axisPointer.link`。
- **扇形區間帶**：使用兩個 ECharts `custom` 多邊形繪製 `Bull–Base`（翠綠漸層）與 `Base–Bear`（珊瑚紅漸層），強制以 `echarts.graphic.clipPointsByRect` 裁切防止縮放溢出。
- **分界線與右軸旗標**：於今日收盤索引繪製垂直虛線「今日 / 預測起點」；右側 Y 軸透過水平 `markLine` 顯示 TradingView 彩色價格旗標（現價藍底、Bull 綠底、Base 灰底、Bear 紅底）。
- **即時互動 HUD**：監聽 `updateAxisPointer` 即時更新 OHLC、MA20/60 與副圖數值；行動端 `compact={true}` 時改置於畫布上方獨立列避免遮擋 K 線。

---

### 八、三端 RWD 響應式規格（≤ 三層結構）

偵測邏輯位於 `src/hooks/useResponsiveDevice.ts`：

| 裝置模式 | 視窗寬度斷點 | 對應主元件 | 結構層級與佈局策略 |
| --- | --- | --- | --- |
| **桌機（Desktop）** | `≥ 1024px` | `App.tsx` | 滿版 `h-screen` 多窗格：頂欄 46px + 左工具條 46px + 中央 ~70%（主圖表 + 可收合 4 分頁底抽屜）+ 右側 ~30%（4 分頁側欄：AI 決策／成分籌碼／報價／快訊）+ 最右 44px 圖示條 |
| **平板（Tablet）** | `768px – 1023px` | `TabletLayout.tsx` | L1 頂部工具列 → L2 上方滿寬 Superchart（400px）+ 下方雙欄對稱卡片（左：`AI 決策 / 成分籌碼`；右：`五檔資金 / 新聞依據 / 商業財報 / 自選提醒`）→ L3 內容（透傳 `embedded` 與 `stacked`，禁止巢狀 Tab） |
| **手機（Mobile）** | `< 768px` | `MobileLayout.tsx` | L1 固定頂欄（左側 `★`、標的底抽屜觸發鍵、現價、提醒鈴鐺）+ 固定底部 4 鍵導覽（`圖表 / AI 決策 / 盤口資金 / 籌碼資訊`）→ L2 單列區間／膠囊快選 → L3 卡片與圖表（`compact` 與 `stacked` 模式） |

---

### 九、協作與 AI 修改守則（Invariants & Extension Points）

1. **後端串接切點**：目前模擬資料集中於 `src/data/mockStocks.ts`。日後對接 `tres-viae-main` MCP/API 時，只需新增 `src/services/stockApi.ts` 映射為 `StockAnalysisData` 介面即可，所有圖表與三端 UI 無須重寫。
2. **不可破壞之系統不變量（Invariants）**：
   - 修改程式碼後必跑 `npm run build`（含 `tsc -b`）且須零錯誤通過。
   - 所有版面（桌機頂欄、圖表 HUD、搜尋清單、手機頂欄）皆須保留「股票名稱左側 `★` 收藏按鈕」並與 `watchlist` 單向同步。
   - 手機與平板窄容器呼叫 `TechnicalOrderBookPanel` 必傳 `stacked`，呼叫 `BottomAnalysisTabs` 必傳 `embedded`。
   - 手機與平板操作深度嚴格維持 **≤ 3 層**。
   - 語意色（Bull `#10B981` / Base `#94A3B8` / Bear `#EF4444`）與頁尾免責聲明不可變更或移除。
   - **單一文件管理**：禁止新增分散之規格檔或待辦檔，所有「開發功能規格」與「開發建議」均同步更新於本檔案並更新頭尾時間戳記。

---

## Part B｜開發建議與待新增功能管理（`[開發建議]` 同步區）

> 本區塊與 Part A 同步管理於同一份檔案；凡標註為「待新增」者目前**尚未修改前端頁面**，待確認排程後依序開發並移轉記錄至 Part A 與 Part C。

### [待新增 #001] 搜尋列主題／關鍵字檢索：前 10 大交易熱度相關產業與標的

- **提出與紀錄時間**：`2026-12-24 22:31:57 +08:00`
- **屬性標記**：`[開發建議]`（待新增功能，目前未修改頁面）
- **狀態**：`Pending（待排程實作）`
- **需求描述**：
  - 在搜尋列（桌機置中搜尋彈窗 `TopToolbar.tsx`、平板搜尋彈窗、手機標的底抽屜 `MobileLayout.tsx`）輸入產業或大宗商品關鍵字（例如：**「石油」**、**「黃金」**、**「金融」**）時，除了既有的股票代號與公司名稱精確比對外，觸發**相關產業／主題熱度檢索**。
  - 自動回傳與該關鍵字關聯、且**交易熱度排名前 10（Top 10）**的相關子產業分類與代表性高熱度標的（涵蓋台股、美股及對應產業 ETF）。
- **建議實作規格（供日後開發參考）**：
  1. **熱度排序模型**：綜合當日成交額、量比（當日量 / 20 日均量）、日漲跌幅動能與市場關注度計算熱度分，排序取 `#1–#10`。
  2. **呈現欄位**：熱度排名（`#1–#10`）、子產業標籤、標的代號與名稱、即時價格與日漲跌幅、熱度條、左側一鍵收藏星號（`★`）。
  3. **快捷體驗**：搜尋列下方可提供熱門主題快選膠囊（`石油`、`黃金`、`金融`、`AI 半導體`），點擊即可展開該主題 Top 10 清單；點選任一標的直接載入分析畫面或加入收藏。
  4. **建議資料擴充切點**：新增 `src/data/themeHotIndustries.ts` 定義主題關鍵字同義詞表（如 `石油 / 原油 / 能源`、`黃金 / 貴金屬 / 金礦`、`金融 / 銀行 / 金控 / 保險`）與 Top 10 產業熱度清單，並整合至 `TopToolbar.tsx` 與 `MobileLayout.tsx` 搜尋邏輯。

---

## Part C｜同步修訂歷程（Revision Log）

| 時間戳記 (`+08:00`) | 類別標記 | 變更摘要 |
| --- | --- | --- |
| `2026-12-24 21:19:00` | `[開發功能]` | 完成 Tres Viae React + TypeScript + Tailwind + ECharts 初版原型（K 線、三情境扇形帶、AI 決策面板、底部三分頁）。 |
| `2026-12-24 21:25:12` | `[開發功能]` | 參考 TradingView Superchart 升級為滿版多窗格看盤終端（左工具條、右軸彩色價格旗標、即時 OHLC HUD、右圖示導覽條、可收合底部抽屜）。 |
| `2026-12-24 21:53:34` | `[開發功能]` | 新增即時計算之 RSI(14)、MACD(12,26,9)、KD(9,3,3) 技術指標副圖與右側「成分籌碼」分析面板。 |
| `2026-12-24 22:07:19` | `[開發功能]` | 移除五力分析，改為「五檔報價（委買／委賣 % 分析與單檔／累計深度）」並新增「四向資金分布（大戶流入／大戶流出／散戶流入／散戶流出）」。 |
| `2026-12-24 22:16:24` | `[開發功能]` | 完成手機（`<768px`）與平板（`768–1023px`）雙裝置 RWD 專屬版面，嚴格遵守 ≤ 3 層操作架構，並提供桌機內建裝置預覽切換。 |
| `2026-12-24 22:29:26` | `[開發功能]` | 於桌機頂欄、圖表 HUD、搜尋清單與手機頂欄之股票名稱左側新增收藏按鈕（`★`），並全面同步至自選股與收藏清單。 |
| `2026-12-24 22:31:57` | `[開發建議]` | 紀錄待新增功能 #001：搜尋列輸入「石油／黃金／金融」等關鍵字列出前 10 大交易熱度相關產業與標的（頁面暫不修改）。 |
| `2026-12-24 22:38:44` | `[開發功能]`＋`[開發建議]` | 整併開發規格書與開發建議至唯一檔案 `frontend/FRONTEND_SPEC.md`、移除分散之 `BACKLOG.md`，並建立頭尾時間戳記與同步文件管理機制。 |
| `2026-12-24 23:06:09` | `[開發建議]` | 建立 Git 純文件分支 `FRONTEND_SPEC`，將本規格與開發建議同步至 `docs/FRONTEND_SPEC.md` 以供開發者審閱（不動任何程式碼）。 |
| `2026-12-25 10:34:20` | `[開發建議]` | 取得 `Enuma3lish/tres-viae` 寫入權限後，基於最新 `main` 重建純文件分支 `FRONTEND_SPEC` 並直接推送 `docs/FRONTEND_SPEC.md` 至開發者倉庫。 |
| `2026-12-25 10:46:09` | `[開發規範]` | 明訂本文件為「**僅限前端（FRONTEND_ONLY）**」專屬追蹤文件，明確排除後端開發與修訂（`src/`、`tests/`、MCP、deploy/、後端快取與校準），建立前後端邊界隔離規範以杜絕追蹤衝突。 |

---

<!-- [REVISION FOOTER TIMESTAMP] -->
> **修正結尾時間戳記**：`2026-12-25 10:46:09 +08:00`
> **本版文件屬性**：`[開發規範]` 前端專屬防衝突邊界 ＋ `[開發功能]` 現行系統前端完整規格 ＋ `[開發建議]` 待新增功能 #001
> **追蹤範圍聲明**：本檔案 `docs/FRONTEND_SPEC.md` **僅追蹤前端頁面與前端業務邏輯修訂，嚴禁寫入後端修訂紀錄**（後端請獨立維護於既有後端文件），以避免前後端功能追蹤衝突。
> **單一來源確認**：本檔案為目前唯一有效之前端開發與建議文件（本機 `frontend/FRONTEND_SPEC.md` 與 Git 分支 `FRONTEND_SPEC` 之 `docs/FRONTEND_SPEC.md` 同步一致），未另行散落其他待辦或規格檔案。後續協作與 AI 讀取／更新時請一律於本檔案同步維護，並更新開頭與結尾時間戳記。
