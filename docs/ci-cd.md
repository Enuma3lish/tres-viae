# 發布 Tres Viae

## 哪些變更會自動發布

推送到 `main` 時，只要有一個變更檔案符合下表，[Release Tres Viae](https://github.com/Enuma3lish/tres-viae/actions/workflows/release.yml) 就會啟動完整測試與部署。同一次推送混合文件和程式碼也會發布。

| 類別 | 觸發路徑 |
| --- | --- |
| 程式與測試 | `src/**`、`tests/**` |
| 部署與自動化 | `deploy/**`、`.github/workflows/**`、`.github/actions/**` |
| 映像與執行環境 | `Dockerfile`、`.dockerignore`、`.gcloudignore`、`.python-version`、`.env.example` |
| 依賴與專案設定 | `pyproject.toml`、`uv.lock` |

只修改 `README.md`、`docs/**` 或其他表外路徑時，GitHub 略過發布流程，不會提交 Cloud Build 或更新 Cloud Run。此時 `main` 最新提交與線上版本的 SHA 可能不同。手動執行 `bash deploy/cloud.sh release` 仍會發布。

新增會影響建置的路徑時，同步更新 [工作流程](../.github/workflows/release.yml) 的 `paths` 和 [部署檢查](../deploy/rollout.py) 的 `RELEASE_PATHS`。`tests/test_rollout.py` 會檢查兩份清單一致。大量搬移檔案時，建議將文件與程式變更分開推送，避免超過 [GitHub 比對變更檔案的限制](https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-syntax#git-diff-comparisons)。

## 從提交追到線上版本

1. 在 GitHub Actions 選擇符合上述路徑的推送紀錄。發布依序排隊，進行中的建置不會因新推送中斷。其他分支、標籤和 PR 不觸發正式發布。
2. GitHub 只讀取版本化設定並向 Cloud Build 提交建置。Cloud Build 在 `asia-east1` 從公開儲存庫抓取該次完整 commit SHA。在[建置紀錄](https://console.cloud.google.com/cloud-build/builds;region=asia-east1?project=tres-viae) 以 `git-<完整 SHA>` 標籤查詢。現行方式依賴公開原始碼，轉為私人儲存庫前須配置授權的原始碼連線。
3. `deploy/release.yaml` 以鎖定的 Python 依賴建立測試環境。Ruff、格式及 pytest 在無網路、唯讀掛載的容器內執行，不載入正式憑證。通過後才建立正式映像並驗證可匯入伺服器和驗證程式。測試不發出 Gemini 請求。
4. 推送映像至專用 Artifact Registry，標籤由提交 SHA 和建置 ID 組成。部署前若遠端 `main` 已前進，會比較建置提交與最新提交。只差文件等表外檔案時繼續部署。若上表的檔案有變更，則跳過舊版部署，由新版接手。可在 Cloud Build 的 `deploy-and-verify` 步驟確認結果。
5. `deploy/rollout.py` 取得 digest，確認執行身分、就緒狀態、驗證工作參數、IAM 驗證及流量。先更新 `tres-viae-evaluate`，再更新 `tres-viae`，只指定 `--image`。部署不執行驗證 Job，不改 Scheduler、試算表、密鑰、模型或資源上限。完成後核對兩者映像與服務流量。

## 權限邊界

- [GitHub OIDC](https://docs.github.com/en/actions/reference/security/oidc) 透過 [Workload Identity Federation](https://docs.cloud.google.com/iam/docs/workload-identity-federation-with-deployment-pipelines) 取得短效授權，沒有服務帳號私鑰。工作流程只取得 `contents: read`、`id-token: write`。第三方 Action 固定到完整提交 SHA。
- 專案的 `tres-viae-github/github-main` 僅信任 GitHub 託管執行器、指定擁有者及儲存庫的數字 ID、`push` 事件、`refs/heads/main` 與 `.github/workflows/release.yml` 的完整路徑。聯合身分只可使用 `tres-viae-ci`，不授予 GitHub 專案管理權。
- `tres-viae-ci` 的自訂角色 `tresViaeSubmit` 用於建立和查詢建置，以及使用服務。只對 `tres-viae-release` 授予 Service Account User。GitHub 可以提交以此身分執行的建置，應將任何可修改 `main` 的使用者視為正式發布者。
- `tres-viae-release` 可寫建置日誌與專用映像儲存庫，讀取 Cloud Run 作業進度。自訂角色 `tresViaeUpdate` 僅綁定既有服務和 Job，允許讀取及更新。可指定的執行身分限於 MCP 和驗證服務帳號。未直接授予讀取 Gemini 密鑰、試算表、變更 IAM 或建立服務的權限。可部署程式的身分仍可透過該程式使用正式執行權限，請審查程式碼、依賴及部署流程的改動。
- 設定檔中的專案編號、儲存庫 ID 和服務帳號名稱用於識別資源。請勿提交金鑰、試算表 ID、憑證檔或 `.env`。

## 成本與回復

Cloud Build 最多排隊 3 分鐘、建置 15 分鐘。GitHub 工作最多 22 分鐘。使用按需建置環境，每次建置只產出一個正式映像。儲存庫的清理規則保留最近三版，其他超過 14 天的 server 映像可被清理。Cloud Run 維持最少 0、最多 1 個執行個體，日常驗證排程不增加。這些限制不能保證每月支出。

更新失敗時，程式嘗試把本次已修改的目標還原為執行前的 digest，並讓建置失敗。遇到逾時、外部取消或無法回復時，人工比對兩者的映像和就緒狀態。GitHub 取消執行不一定會取消已提交的 Cloud Build。需要暫停時先停用 GitHub 工作流程，再確認建置是否仍執行。一般程式回退可在 `main` 提交還原變更。涉及資料表結構變更時，先確認舊映像相容。詳見[雲端設定和維護](google-setup.md)。
