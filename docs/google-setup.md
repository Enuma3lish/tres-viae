# Tres Viae 的 Google 權限與部署

這份指南適用於個人或小團隊共用一份試算表。只使用行情、公司資料及財報時，不需要進行下列設定。下列雲端指令可能建立計費資源，請先選定專案與帳務。程式啟動不會自動建立 Google 資源。

## 1. 可以直接轉給管理員的申請內容

> 我需要在一個指定的 Google Cloud 專案開發 Tres Viae。請確認我的 Workspace 帳號可使用 Google Cloud Platform、Google AI Studio、Drive 和 Google Sheets。請允許我將指定的 Tres Viae 試算表以「編輯者」分享給專用服務帳號 `tres-viae@PROJECT_ID.iam.gserviceaccount.com`。若政策限制分享，請協助確認合規的存取方式。
>
> 請由 Cloud 管理員提供既有專案或建立標準專案，啟用 Google Sheets API、Gemini Developer API 並協助在 AI Studio 建立受限金鑰。需要部署時再啟用 Cloud Run、Cloud Scheduler、Secret Manager、Cloud Build、Artifact Registry 與必要的 IAM 服務。金鑰請放入 Secret Manager。此設計僅需一份檔案的編輯權限，無需全網域委派、讀取其他使用者的雲端硬碟或下載服務帳號私鑰。

使用個人 Google 帳號可直接從下一節開始。使用受管帳號時，管理員可在 [管理控制台的其他 Google 服務](https://admin.google.com/ac/appslist/additional) 檢查 AI Studio 與 Google Cloud Platform。開通 Workspace 的 Gemini 聊天功能與建立 Gemini API 金鑰是分開的流程。詳見 [Google 的 Workspace 設定與疑難排解](https://ai.google.dev/gemini-api/docs/workspace)。

## 2. 先啟用兩個 API

在 [Google Cloud Console](https://console.cloud.google.com/) 選定支援服務帳號的標準專案。到「API 和服務 → 程式庫」啟用 API。若權限不足，可請專案管理員代為啟用。參考 [Workspace API 啟用說明](https://developers.google.com/workspace/guides/enable-apis)。

| 用途 | 在哪裡操作 | 程式如何取得權限 |
| --- | --- | --- |
| 放自選股和分析結果 | [Google Sheets API](https://console.cloud.google.com/apis/library/sheets.googleapis.com) | Cloud Run 服務帳號、試算表編輯者權限及 ADC |
| 分析、新聞和總經 | [Generative Language API](https://console.cloud.google.com/apis/library/generativelanguage.googleapis.com) 和 [Google AI Studio API Keys](https://aistudio.google.com/apikey) | 將同一個專案匯入 AI Studio，建立限用 Gemini API 的金鑰，設定 `GEMINI_API_KEY` |

Google Search 是 Gemini 的[內建工具](https://ai.google.dev/gemini-api/docs/google-search)，此專案沒有使用 Custom Search JSON API。請確認模型、地區、配額及[費用](https://ai.google.dev/gemini-api/docs/pricing)。如果無法建立金鑰，請參考 [AI Studio 建立金鑰所需的 IAM 權限](https://ai.google.dev/gemini-api/docs/api-key#project-permission)。AI Studio 管理的金鑰身分不需要編輯試算表。

## 3. 分享單一試算表

1. 進入 [IAM 與管理 → 服務帳號](https://console.cloud.google.com/iam-admin/serviceaccounts)，在同一專案建立 `tres-viae`。不需要授予專案 Editor。記下完整的服務帳號電子郵件。
2. 由你在 [Google Sheets](https://sheets.new) 建立空白試算表 `Tres Viae`，保留預設空白分頁即可。若分頁名稱不是 `Sheet1`、`工作表1` 或 `工作表 1`，請先將空白分頁改名為 `Settings`。點選「共用」，將上一步的電子郵件加入為「編輯者」。一般存取權維持「受限制」。若無法分享，請詢問 Workspace 管理員。參考 [Google 的 Sheets 服務帳號範例](https://codelabs.developers.google.com/codelabs/cloud-run/local-testing-cloud-run-google-sheets-adk-agent)。
3. 從 `https://docs.google.com/spreadsheets/d/FILE_ID/edit#gid=0` 複製 `FILE_ID` 填入 `SPREADSHEET_ID`。使用檔案 ID 直接呼叫 Sheets API，因此省去 Drive API、OAuth 用戶端及網域委派。專案使用 [spreadsheets scope](https://developers.google.com/workspace/sheets/api/scopes)，可讀寫該身分有權編輯的試算表，請僅分享此檔給專用帳號。
4. 執行一次 `init-sheets` 建立六個資料工作表及欄位。可用下節的本機方式，或用第 5 節的 Cloud Run Job。執行多次會保留既有資料，若欄名不符會停止。若試算表只有一個空白的預設分頁，會將它改名為 `Settings`。其他分頁原樣保留。

### 本機使用專案專屬的 gcloud 帳號

已設定的環境可直接執行下方的檢查和啟動指令。新環境先完成第 4 節的密鑰設定。使用 `gcloud auth login` 登入開發帳號，專案啟用 `iamcredentials.googleapis.com`。只在執行身分 `tres-viae@PROJECT_ID.iam.gserviceaccount.com` 上將 `roles/iam.serviceAccountTokenCreator` 授予該開發帳號。這個權限允許開發者[模擬服務帳號](https://docs.cloud.google.com/iam/docs/service-account-impersonation)，請只授予信任的使用者。

在已忽略的 `.env` 設定 `TRES_VIAE_GCLOUD_ACCOUNT`、`TRES_VIAE_PROJECT_ID`、`GEMINI_SECRET_VERSION` 及 `SPREADSHEET_ID`。可加上 `CLOUDSDK_ACTIVE_CONFIG_NAME=tres-viae` 使用既有的同名 gcloud 設定。程式會明確指定帳號及專案，取得短效授權並以服務帳號存取試算表。首次使用 Gemini 時才讀取 `tres-viae-gemini` 的指定版本，並在程序內快取。輪替後需更新版本並重新啟動。若存取失敗，程式會停止該次呼叫，避免錯用其他帳號的金鑰。

```sh
uv run --locked --no-editable --env-file .env tres-viae init-sheets
uv run --locked --no-editable --env-file .env tres-viae check-google
uv run --locked --no-editable --env-file .env tres-viae serve
```

本機 `.env` 可依 [範例](../.env.example) 設定。請勿將金鑰貼到對話、試算表、儲存庫或 Docker 映像。Cloud Run 保持 `TRES_VIAE_GCLOUD_ACCOUNT` 未設定，透過 [ADC](https://docs.cloud.google.com/run/docs/securing/service-identity) 使用附加的服務帳號，並由 Secret Manager 注入 `GEMINI_API_KEY`。兩種方式都不需要服務帳號 JSON 私鑰。

驗證連線時會發出一次簡短的生成請求。若回傳 HTTP 402，即使已連結 Cloud Billing，也請在 [AI Studio](https://aistudio.google.com/billing) 查看對應的[預付額度](https://ai.google.dev/gemini-api/docs/billing#prepay)。列出模型成功只代表金鑰可用，仍需驗證生成請求。

## 4. 連到已部署的私有服務

本專案已在 `asia-east1` 部署服務 `tres-viae`，路徑為 `/mcp`。從專案根目錄啟動 [gcloud 驗證代理](https://docs.cloud.google.com/run/docs/authenticating/developers)。

```sh
bash deploy/cloud.sh proxy
```

保留該終端機，將本機 MCP 用戶端的 Streamable HTTP URL 設為 `http://127.0.0.1:18080/mcp`。列出工具應有 10 個。用 `manage_watchlist` 的 `list` 動作測試存取 Sheets，不會寫入資料或使用 Gemini。用完按 Ctrl+C 關閉代理。代理替本機請求帶入登入身分，請只在信任的電腦上短時間使用，勿轉發連接埠或建立公開隧道。

`deploy/cloud.sh` 讀取本機 `.env` 的專案和帳號，並核對 gcloud 的 `tres-viae` 設定檔。所有操作使用該設定檔，不更改其他專案的預設登入。若檢查失敗，先核對 `gcloud config configurations describe tres-viae` 與 `.env`。請勿把 token 或密鑰寫進 MCP 設定。

支援 Google ID token 的程式也能直接連線。執行 `bash deploy/cloud.sh status`，在輸出的服務網址 `status.url` 末尾加上 `/mcp`。Cloud Run 在公開網路位址接收 HTTPS，先執行 IAM 授權。服務沒有額外 invoker 綁定，指定的專案擁有者透過繼承權限呼叫。未授權的呼叫者無法列出工具。託管式聊天服務無法使用你電腦上的 loopback。只接受互動式 OAuth 的用戶端還需要獨立的登入整合。

### 誰可以做什麼

| 身分 | 權限範圍 |
| --- | --- |
| 專案擁有者 | 維護雲端資源、呼叫全部工具、本機模擬 MCP 的執行身分 |
| `tres-viae` | MCP 執行身分，單一試算表的編輯者、單一密鑰的 Secret Accessor |
| `tres-viae-evaluator` | 驗證 Job，僅分享同一份試算表的編輯權，不提供 Gemini 密鑰 |
| `tres-viae-scheduler` | 只在 `tres-viae-evaluate` Job 上有 `roles/run.invoker`，無試算表和密鑰權限 |
| `tres-viae-build` | 讀取建置專用 bucket、寫入專用映像儲存庫、寫入 Cloud Logging |

所有服務帳號位於同一專案。預設 Compute Engine 服務帳號沒有專案 Editor。試算表編輯權涵蓋整份檔案。此版本以服務為授權單位，所有 MCP 呼叫者共用自選股和分析資料，均可操作付費和寫入工具。若要開放唯讀使用者，應先建立工具層權限。審查權限時同時檢查專案與服務的繼承角色，避免授予 `allUsers` 或 `allAuthenticatedUsers`。

## 5. 每日驗證與成本

[Cloud Scheduler](https://console.cloud.google.com/cloudscheduler?project=tres-viae) 的 `tres-viae-daily` 每天台北時間 15:15 以 OAuth 呼叫 [Cloud Run Jobs API](https://docs.cloud.google.com/run/docs/execute/jobs-on-schedule)。[驗證 Job](https://console.cloud.google.com/run/jobs/details/asia-east1/tres-viae-evaluate/executions?project=tres-viae) 讀取歷史、按股票合併查詢，再按分析 ID 和期限檢查重複。當日尚未過完的交易所日期不納入。首次執行建立六組校準紀錄，此後按台北時間每週一、每月首日、每季首日分別檢查 7、30、90 天組別。無到期項目也能進行校準。Job 設定 `GEMINI_MODEL` 用於區分資料版本，無密鑰且不呼叫 Gemini。

```sh
bash deploy/cloud.sh status
```

Scheduler 回應成功只表示 Job 已受理。請另外確認執行紀錄的成功數為 1，並在 Job 日誌查 `Evaluated`、`skipped` 與 `Calibration reviews`。若需補跑，等前次執行結束後在 Scheduler 按「立即執行」。要暫停每日驗證，可在同頁暫停該工作。暫停不會停止已開始的執行。

| 項目 | 設定及限制 |
| --- | --- |
| MCP | 0 到 1 個執行個體，每個 1 vCPU、1 GiB、同時處理 1 個請求，逾時 300 秒。啟用 CPU 節流，停用啟動加速 |
| 驗證 | 每天一次，Scheduler 不重試。每次 Job 只有 1 個工作，1 vCPU、1 GiB，每次嘗試逾時 300 秒，失敗最多重試 1 次 |
| Gemini | 分析、新聞、總經共用同一程序的滑動視窗，每 60 秒 5 次、每小時 20 次。含失敗，SDK 不自動重試。分析最多 8192 個輸出 token，搜尋最多 4096 個 |
| 儲存 | 建置來源 `source/` 滿 7 天進入刪除流程。專用儲存庫保留最新 3 版 `server`，舊版滿 14 天才清理 |

這些設定控制運算規模和呼叫頻率。冷啟動會重設計數，其他程序、直接呼叫 Gemini 和搜尋工具的內部查詢不共用此計數。[Cloud Run 執行個體上限](https://docs.cloud.google.com/run/docs/configuring/max-instances)也可能短暫超出。保留現有 [Gemini 額度](https://aistudio.google.com/spend)，未另設每月支出上限。詳見[快取設計](cache-design.md)。

## 6. 發布後續版本

推送到 GitHub 的 `main` 且包含程式、測試、依賴或部署設定變更時，會觸發[自動發布](ci-cd.md)。只修改 `README.md` 或 `docs/` 會略過建置及部署。成功發布後，MCP 和驗證 Job 會使用同一個映像 digest。自動部署只更新映像，保留正式環境的參數。建置和運算可能計費。例行查詢狀態請用 `status`。

下列手動發布指令供變更執行設定或緊急維護使用。請先等自動發布結束並確認本機工作目錄符合要部署的版本，因為手動指令會從本機上傳原始碼。密鑰輪替時先確認新版本已啟用，再修改 `.env` 的 `GEMINI_SECRET_VERSION` 並手動發布。

```sh
bash deploy/cloud.sh release
bash deploy/cloud.sh status
```

兩個部署依序進行。若中途失敗，核對兩者的映像 digest，修正問題後再發布。回復時可在 [Cloud Run 服務](https://console.cloud.google.com/run/detail/asia-east1/tres-viae/revisions?project=tres-viae) 將流量移回上一個相容版本，並將 Job 改回該版本對應的映像。保留舊密鑰版本直到驗證完成。

舊試算表先部署相容的 MCP 和驗證 Job，再執行 `uv run --locked --no-editable --env-file .env tres-viae migrate-calibration`。升級會檢查擴充區域完全空白，補齊 AnalysisHistory 至 U 欄、ConfidenceHistory 至 S 欄、PredictionResults 至 N 欄，並建立 CalibrationHistory。原始欄位不動。正式試算表已完成升級。請勿切回僅能處理舊表頭的映像。詳見[校準規則與驗收](confidence-calibration.md)。

### 重建資源時參考

以下只用於重建同名專案的基礎資源。先完成前述 Sheets 設定，啟用 Cloud Run、Cloud Scheduler、Secret Manager、Cloud Build、Artifact Registry、IAM 與 IAM Service Account Credentials API，在 Secret Manager 建立 `tres-viae-gemini`。將試算表以編輯者分享給 MCP 和驗證身分。先檢查專案與登入帳號。

```sh
export CLOUDSDK_ACTIVE_CONFIG_NAME=tres-viae
gcloud config list --format='value(core.account,core.project)'
project=tres-viae
region=asia-east1
domain="$project.iam.gserviceaccount.com"
number=$(gcloud projects describe "$project" --format='value(projectNumber)')
bucket="gs://$project-$number-build"
for suffix in build evaluator scheduler; do
  gcloud iam service-accounts create "tres-viae-$suffix" --project="$project"
done
gcloud secrets add-iam-policy-binding tres-viae-gemini --project="$project" \
  --member="serviceAccount:tres-viae@$domain" --role=roles/secretmanager.secretAccessor
gcloud artifacts repositories create tres-viae --project="$project" \
  --repository-format=docker --location="$region"
gcloud storage buckets create "$bucket" --project="$project" --location="$region" \
  --uniform-bucket-level-access --public-access-prevention
builder="serviceAccount:tres-viae-build@$domain"
gcloud artifacts repositories add-iam-policy-binding tres-viae --location="$region" \
  --member="$builder" --role=roles/artifactregistry.writer
gcloud storage buckets add-iam-policy-binding "$bucket" \
  --member="$builder" --role=roles/storage.objectViewer
gcloud projects add-iam-policy-binding "$project" \
  --member="$builder" --role=roles/logging.logWriter
gcloud storage buckets update "$bucket" --lifecycle-file=deploy/source-lifecycle.json
gcloud artifacts repositories set-cleanup-policies tres-viae --location="$region" \
  --policy=deploy/images.json --no-dry-run
```

依[自訂建置身分](https://docs.cloud.google.com/build/docs/securing-builds/configure-user-specified-service-accounts)設定 Cloud Logging。清理政策限定新建的專用儲存庫，詳見[清理規則](https://docs.cloud.google.com/artifact-registry/docs/repositories/cleanup-policy)。執行 `bash deploy/cloud.sh release` 建立服務與 Job，然後建立排程一次。

```sh
scheduler="tres-viae-scheduler@$domain"
gcloud run jobs add-iam-policy-binding tres-viae-evaluate --region="$region" \
  --member="serviceAccount:$scheduler" --role=roles/run.invoker
gcloud scheduler jobs create http tres-viae-daily --location="$region" \
  --schedule="15 15 * * *" --time-zone=Asia/Taipei --http-method=POST \
  --oauth-service-account-email="$scheduler" --max-retry-attempts=0 --attempt-deadline=60s \
  --oauth-token-scope=https://www.googleapis.com/auth/cloud-platform \
  --uri="https://run.googleapis.com/v2/projects/$project/locations/$region/jobs/tres-viae-evaluate:run"
```
