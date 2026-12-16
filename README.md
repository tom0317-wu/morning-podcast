# 通勤晨報 (morning-podcast)

平日早上的雙主持新聞 Podcast。稿子由 Claude 每天清晨寫好推到 `episodes/`，GitHub Actions 用 Google Cloud Text-to-Speech（台灣腔 cmn-TW 聲音）轉成 MP3（存檔在 Release），再把 RSS 和最近 14 集 MP3 部署到 GitHub Pages。

訂閱網址：`https://tom0317-wu.github.io/morning-podcast/feed.xml`

## 運作流程

1. `episodes/YYYY-MM-DD.md` 推上 main。
2. `Publish episode` workflow：把還沒有 Release 的稿子轉成 MP3 → 建立 Release `ep-YYYY-MM-DD` → 更新 `episodes/index.json`。
3. 同一個 workflow 產生 feed.xml，連同封面和最近 14 集 MP3 部署到 GitHub Pages（MP3 直接由 Pages 提供，不經過 Release 的轉址，Podcast App 才能穩定播放）。

## 一次性設定

- Google Cloud：建立專案、設定帳單帳戶、啟用 **Cloud Text-to-Speech API**，再建立只限這個 API 使用的 API 金鑰。
- Settings → Secrets and variables → Actions：新增 `GOOGLE_TTS_API_KEY`（上一步的金鑰）。
- Settings → Pages：Source 選 **GitHub Actions**。
- 想先試聽聲音：Actions → Voice samples → Run workflow，跑完下載 artifact（會列出 Google 所有台灣腔聲音，`voices.txt` 有名稱和性別）。

### 換語音服務

`config.json` 的 `tts_provider` 選 `google` 或 `azure`。Google 的聲音在 `google.voices`，Azure 的在 `voices`（要 `AZURE_SPEECH_KEY`、`AZURE_SPEECH_REGION`）。

用量：一集約 1.8 萬字元（Google 計費會算 SSML 標記），一個月約 40 萬，在 WaveNet／Standard 聲音每月的免費額度內。

## 稿子格式

```
---
title: 12/1（二）通勤晨報
summary: 一句話摘要，會顯示在 App 的節目說明
---
Peggy：……
Johnny：……（停頓）……
```

- 只有 `Peggy：` / `Johnny：` 開頭的行會被念出來；標題、來源清單等其他行會被略過，可以放在檔案最後。
- `（停頓）` 會變成 0.6 秒停頓。
- 聲音與語速在 `config.json` 設定（Google 的語速是 `google.speaking_rate`，1.05 約等於原本的 +5%）。

## 內容規則

- 結構：開場 2 分鐘（日期、今日 2～3 件大事）→ 台灣與國際新聞 12 分鐘（5～6 則）→ 財經 10 分鐘（美股、費半、台積電 ADR、台指期夜盤、新台幣、油價；重點放在國際變化對台灣市場、匯率、產業的影響）→ 專題 15 分鐘（1～2 則：背景、已確認事實、各方說法、可能影響、還不確定的部分）→ 結尾 1 分鐘回顧。
- 長度：約 12,000～12,500 字（目前語速約每分鐘 305 字，40 分鐘約需 12,000 字）。
- 追蹤主題：半導體、AI、能源、股市分析。
- 每則口頭講出處（例如「據中央社報導」「據經濟日報引述路透」）；轉述要講清楚是轉述。
- 沒證實的不當事實講；傳聞直接說是傳聞；不給買賣建議、不預測漲跌。
- 台灣用語與台灣譯名（輝達、黃仁勳、影片、品質、網路）；數字寫成好念的形式。
- 資料截止時間：清晨 5:30。
- 週一開場多 1 分鐘整理週末大事。
