# 台股股市研究（自動盤後資料版）

公開網站：https://chou6666-stock.github.io/taiwan-stock-research/

## 檔案
- `index.html` — 前端頁面，載入 `data.json` 渲染自動盤後數據；載入失敗時顯示既有靜態分析。
- `data.json` — 最新盤後資料（基準日、產生時間、來源、指數/法人/類股/權值股/融資融券）。
- `history.json` — 逐日累積快照（最近 250 個交易日），供連買天數與回測。
- `fetch_data.py` — 抓取程式（Python 標準函式庫），抓證交所/櫃買中心官方公開 API 產生上述 JSON。
- `.github/workflows/update-data.yml` — GitHub Actions：週一至週五台北 18:30、23:00 自動抓資料並 commit，GitHub Pages 自動更新。

## 上傳到 repo（網頁操作注意事項）
1. `index.html`、`data.json`、`history.json`、`fetch_data.py`、`README.md` 上傳到 repo 根目錄（覆寫舊 `index.html`）。
2. workflow 檔路徑必須是 `.github/workflows/update-data.yml`。GitHub 網頁「Upload files」拖放資料夾時，`.github` 這種隱藏資料夾有時不會被帶上；若沒帶上，改用「Add file → Create new file」，檔名欄位直接輸入 `.github/workflows/update-data.yml`（輸入 `/` 會自動建資料夾），再貼上檔案內容 commit。
3. 上傳後到 repo 的 Actions 分頁確認 workflow 出現；可用「Run workflow」手動跑一次驗證。第一次排程執行前，先確認 Settings → Actions → General 的 Workflow permissions 為「Read and write permissions」，否則 bot 無法 push data.json。
4. 注意：用個人存取權杖（PAT）以外的網頁上傳方式建立 workflow 檔不受 PAT 的 workflow scope 限制；若之後改用 git push，PAT 需含 `workflow` 權限。

## 資料來源與限制
- 證交所 OpenAPI（FMTQIK、MI_INDEX、STOCK_DAY_ALL、MI_MARGN）、證交所網站 JSON（BFI82U、T86）、櫃買中心 OpenAPI（tpex_index、tpex_3insti_summary、tpex_mainboard_quotes）。
- 分點籌碼：證交所買賣日報表查詢系統為逐檔查詢且需圖形驗證碼，不自動抓取；以三大法人個股買賣超＋融資融券為自動籌碼訊號，具名分點半自動查證。
- 休市日：抓到的基準日不變、data.json 無實質變更時 workflow 不 commit。
- 本站內容僅供研究參考，非投資建議。個人庫存不放公開頁。
