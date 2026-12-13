# 可達鴨的股市分析研究（自動盤後資料版）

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

## ETF 專欄（2026-12-13 新增）
- `etf_config.json` — ETF 分類與標的清單（權值股/高股息/主動式/美債債券/市場常聊），增刪標的改這裡。
- `fetch_etf.py` — ETF 抓取程式（標準函式庫），workflow 盤後一併執行。
- `etf.json` — 各分類 ETF 行情、估計規模（單位數x前日淨值）、折溢價、集保戶數。
- `etf_00981a.json` + `etf_00981a_history.json` — 00981A 每日持股快照（逐日累積 250 日）與買賣動向比對。統一投信官網有 bot 防護，主來源為公開鏡像 jason8745/00981A-tracker（MIT，每日抓官方揭露），以證交所 all_etf.txt 交叉驗證；買賣判定以股數變化為主、每單位持股正規化排除申贖同比例增減，屬推估。
- `etf_compare.json` + `etf_compare_cache.json` — 0050（2003-06 起，2025-06-18 一拆四、分割前價格除以 4）與 00679B（2017-01 起）歷史日價快取與轉折/報酬/波動/相關性統計；價格報酬未含配息還原。歷史月份逐月 checkpoint 快取，已結束月份不重抓；單次回補上限由環境變數 ETF_BACKFILL_LIMIT 控制（預設 80）。
- 資料來源：證交所 OpenAPI STOCK_DAY_ALL、櫃買 OpenAPI、證交所 all_etf.txt、集保 OpenData、證交所 STOCK_DAY/STOCK_DAY_AVG、櫃買 tradingStock。

## 法人籌碼排行（2026-12-13 新增）
- 籌碼分頁「法人籌碼排行」：上市一般股票三大法人/外資/投信/自營買超%（淨買超股數÷成交股數）、買超張數、連買/連賣天數、5日/20日累計、融資增減；可切換買超/賣超、法人別、期間、排序與搜尋。這是法人籌碼排行，非具名券商分點資料。
- `chips.json` — 排行資料（前端載入）；`chips_history.json` — 近 60 個交易日逐日法人淨買超與成交量快照（供連買天數/多日累計，前端不載入）。歷史不足時 fetch_data.py 會以 T86 + MI_INDEX 回補近 20 個交易日。

## 0050/0056 成分股籌碼（2026-12-13 新增）
- 底部「成分股」分頁（`#/top10`）：0050、0056、合併去重三種檢視，可切換前10大/全部50檔（預設全部50檔，合併去重為各50檔去重），顯示權重、收盤漲跌、三大法人/外資/投信/自營買賣超張數與買超%、連買/連賣天數、融資增減，可切換當日/5日/20日，並可搜尋與依權重/買超%/連買天數/漲跌幅排序；每列附證交所分點查詢連結（逐檔、需驗證碼、僅當日）。
- `constituents.json` — 0050/0056 全部成分股（代號/名稱/權重/股數）與淨值、規模，來源為元大投信官網每日持股比重頁，fetch_etf.py 解析頁面內嵌 Nuxt payload 取得；抓取或解析失敗時保留舊檔不覆寫。換股生效後名單自動反映。前端取前10大或全部50檔與 chips.json 法人資料合併呈現。
