#!/usr/bin/env python3
"""族群分類 + 大戶持股：證交所公司基本資料（產業別）+ 集保股權分散表（週）。

輸出 stocks.json：{code: {industry, big1000_pct, big400_pct, holders, holders_date}}
持股分級 15 = 1,000 張以上，12-14 = 400-1,000 張，17 = 合計。
"""
import csv
import io
import json
import urllib.request
from datetime import datetime, timedelta, timezone

INDUSTRY = {
    "01": "水泥", "02": "食品", "03": "塑膠", "04": "紡織纖維", "05": "電機機械",
    "06": "電器電纜", "08": "玻璃陶瓷", "09": "造紙", "10": "鋼鐵", "11": "橡膠",
    "12": "汽車", "14": "建材營造", "15": "航運", "16": "觀光餐旅", "17": "金融保險",
    "18": "貿易百貨", "19": "綜合", "20": "其他", "21": "化學", "22": "生技醫療",
    "23": "油電燃氣", "24": "半導體", "25": "電腦及週邊", "26": "光電", "27": "通信網路",
    "28": "電子零組件", "29": "電子通路", "30": "資訊服務", "31": "其他電子",
    "32": "文化創意", "33": "農業科技", "34": "電子商務", "35": "綠能環保",
    "36": "數位雲端", "37": "運動休閒", "38": "居家生活", "80": "管理股票", "91": "存託憑證",
}


def get(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read()


def main():
    stocks = {}
    # 上市公司產業別
    try:
        data = json.loads(get("https://openapi.twse.com.tw/v1/opendata/t187ap03_L"))
        for row in data:
            code = row["公司代號"].strip()
            stocks[code] = {"industry": INDUSTRY.get(row["產業別"].strip(), "其他")}
    except Exception as e:  # noqa: BLE001
        print("industry fetch failed:", e)
    # 集保股權分散（每週五資料）
    holders_date = None
    try:
        text = get("https://opendata.tdcc.com.tw/getOD.ashx?id=1-5").decode("utf-8-sig")
        for row in csv.DictReader(io.StringIO(text)):
            code = row["證券代號"].strip()
            level = row["持股分級"].strip()
            pct = float(row["占集保庫存數比例%"] or 0)
            entry = stocks.setdefault(code, {})
            holders_date = row["資料日期"]
            if level == "15":
                entry["big1000_pct"] = pct
                entry["big1000_holders"] = int(row["人數"] or 0)
            elif level in ("12", "13", "14"):
                entry["big400_pct"] = round(entry.get("big400_pct", 0) + pct, 2)
            elif level == "17":
                entry["holders"] = int(row["人數"] or 0)
        for entry in stocks.values():
            if "big1000_pct" in entry:
                entry["big400_pct"] = round(entry.get("big400_pct", 0) + entry["big1000_pct"], 2)
    except Exception as e:  # noqa: BLE001
        print("tdcc fetch failed:", e)
    if not stocks:
        raise SystemExit("no stock metadata fetched")
    tz = timezone(timedelta(hours=8))
    out = {
        "generated_at": datetime.now(tz).strftime("%Y-%m-%d %H:%M:%S UTC+08:00"),
        "holders_date": (f"{holders_date[:4]}-{holders_date[4:6]}-{holders_date[6:]}"
                         if holders_date else None),
        "stocks": stocks,
        "source": "證交所公司基本資料（產業別）；集保結算所股權分散表（每週更新）",
    }
    with open("stocks.json", "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False)
    print(f"stocks={len(stocks)} holders_date={out['holders_date']}")


if __name__ == "__main__":
    main()
