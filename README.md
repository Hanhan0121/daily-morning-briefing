# ☀️ Daily Morning Briefing（\$0 純雲端手機版）

每天台北時間 **早上 08:00** 由 **GitHub Actions** 自動執行，就算 Mac 關機或休眠，手機 Gmail 照樣準時收到圖文並茂的 5 則繁體中文晨間摘要。

## 🚀 3 分鐘雲端啟用步驟（全程 \$0，不需綁信用卡）

1. **取得 2 個免費金鑰**：
   - [Google AI Studio API Key](https://aistudio.google.com/apikey)（維持 Free Tier，不要綁定帳單）
   - [Gmail 16 位應用程式密碼](https://myaccount.google.com/apppasswords)（新增名稱 `DailyBriefing`）
2. **推送到你的私人 GitHub Repo**（本機已完成 `git init` 與初次 `commit`）：
   ```bash
   cd /Users/yaohanhsu/Downloads/daily-morning-briefing
   git remote add origin https://github.com/<你的GitHub帳號>/daily-morning-briefing.git
   git push -u origin main
   ```
3. **在 GitHub Repo → Settings → Secrets and variables → Actions 新增 3 個 Secrets**：
   - `GEMINI_API_KEY`
   - `GMAIL_ADDRESS`（`hanhan0121@gmail.com`）
   - `GMAIL_APP_PASSWORD`（16 位應用程式密碼）
4. 到 **Actions → Daily Morning Briefing → Run workflow** 按一次手動測試即可！
