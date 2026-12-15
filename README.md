# 水產・食品產業情報

每天自動彙整 sources.json 內的網站，產生 `docs/index.html`（生產端/加工端/銷售端/食育培訓分頁、標籤篩選、搜尋、收藏）。

- 手動更新：`python fetch.py`，再開 `docs/index.html`
- 新增網站：`python add_source.py <網址> <名稱> production|processing|sales|edu --tags 水產,食安 --priority`（或直接編輯 sources.json）
- 暫停來源：sources.json 內 `"enabled": false`；FB/X 等抓不到的用 `"type":"link"`
- 標籤規則：tags.json（標題含關鍵字就自動貼標）
- AI 翻譯＋每日重點：設定環境變數 `ANTHROPIC_API_KEY`（GitHub 則放 Secrets）
- 每日自動：`.github/workflows/industry-news.yml`（06:30），需在 repo 設定 Pages → Source 選 GitHub Actions
