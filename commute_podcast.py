#!/usr/bin/env python3
"""
每週一 06:00｜「舊讀書筆記 × 本週新聞」3 分鐘通勤語音 Podcast（$0 純雲端）
- 筆記來源：讀取 repo 內 notes/ 資料夾的 Markdown 筆記（未放檔案時自動使用 Han 核心心法卡片庫）
- 新聞碰撞：抓取當週 1-2 則高價值科技／財經／教育新聞
- 語音合成：Edge-TTS 免費台灣女聲（曉臻 zh-TW-HsiaoChenNeural）輸出 MP3
- 手機推送：Gmail SMTP 夾帶 MP3 附件，06:15 開車／騎車直接點開用聽的
"""

from __future__ import annotations

import asyncio
import email.encoders
import email.mime.base
import email.mime.multipart
import email.mime.text
import html
import json
import os
import random
import re
import smtplib
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import quote_plus

import edge_tts
import feedparser
import requests
from dotenv import load_dotenv

TZ_TAIPEI = timezone(timedelta(hours=8))
BASE_DIR = Path(__file__).resolve().parent
NOTES_DIR = BASE_DIR / "notes"
VOICE = "zh-TW-HsiaoChenNeural"

FALLBACK_CARDS = [
    ("馬雞豬資產分類理論", "進場前必先定義資金任務：馬＝自住與安全感（替生活估價、絕不開槓桿）；雞＝長期複利底倉與穩定現金流（跌了照扣絕不殺雞）；豬＝波段價差（進場先寫死停損與停利，絕不套牢後自我安慰把豬改當雞養）。"),
    ("人馬模式（Centaur Workflow）與去 AI 味", "AI 只是放大器，不是替代品。真正拉開差距的是最後一哩路：注入個人真實經驗、反向預演老闆或客戶最可能打槍的 3 個理由，以及把重複性工作封裝成自動化流程買回時間。"),
    ("無限遊戲與隨他們去（Let Them）", "伴侶與育兒溝通的目標不是吵贏這一次，而是讓關係長期健康地繼續下去。把控制他人的焦慮放下（Let Them），把注意力拉回自己能掌控的微儀式與情緒穩定。"),
    ("醫學 3.0 提前部署與碳水循環", "健康不是等生病才補救，而是提前 20 年佈局肌力、心肺與代謝指標（TG/HDL < 2）。依訓練強度動態調整碳水循環，平日低碳、訓練窗口乾淨碳水回補，並死守每日 150g 蛋白質底線。"),
    ("把蛋糕做厚與時間槓桿", "投資與職涯的本質是不跟別人比、只跟昨天的自己比。透過定期定額指數化配置與持續升級本業系統能力把蛋糕做厚，把耗時雜事外包或自動化，接住時間複利掉下來的草莓。"),
]


def load_note_cards() -> list[tuple[str, str]]:
    cards: list[tuple[str, str]] = []
    if NOTES_DIR.exists():
        for md_file in sorted(NOTES_DIR.glob("*.md")):
            try:
                text = md_file.read_text(encoding="utf-8")
                sections = re.split(r"\n(?=#{1,2}\s+)", text)
                for sec in sections:
                    sec = sec.strip()
                    if len(sec) < 80:
                        continue
                    first_line = sec.splitlines()[0].lstrip("#").strip()
                    title = f"{md_file.stem}｜{first_line}"[:60]
                    cards.append((title, sec[:700]))
            except Exception as exc:
                print(f"[WARN] 讀取筆記失敗 ({md_file.name}): {exc}", file=sys.stderr)
    return cards if len(cards) >= 2 else FALLBACK_CARDS


def fetch_weekly_headlines() -> list[str]:
    urls = [
        f"https://news.google.com/rss/search?q={quote_plus('AI 人工智慧 OR 教育科技 OR 台股 美股 when:5d')}&hl=zh-TW&gl=TW&ceid=TW:zh-Hant",
        "https://technews.tw/feed/",
    ]
    headlines: list[str] = []
    for url in urls:
        try:
            resp = requests.get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=10)
            parsed = feedparser.parse(resp.content)
            for e in parsed.entries[:6]:
                t = (e.get("title") or "").strip()
                if t:
                    headlines.append(t)
        except Exception:
            continue
    return headlines[:10]


def generate_podcast_script(cards: list[tuple[str, str]], headlines: list[str], today_str: str) -> dict[str, Any]:
    from google import genai
    from google.genai import types

    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("缺少環境變數 GEMINI_API_KEY")

    client = genai.Client(api_key=api_key)
    prompt = f"""你是 Han 專屬的「晨間通勤 Podcast 製作人」。今天是 {today_str} 週一早上，Han 即將在 06:15 開車或騎車出門通勤，需要一段 **約 3 分鐘（680～820 中文字）**、完全適合「用聽的」繁體中文語音講稿。

請把以下 **2 張舊讀書筆記卡片**，與 **1 則本週真實新聞標題** 做一場有洞見的「跨界碰撞」：

【抽出的 2 張舊卡片】
1. {cards[0][0]}：{cards[0][1]}
2. {cards[1][0]}：{cards[1][1]}

【本週新聞標題候選】
{json.dumps(headlines, ensure_ascii=False)}

講稿撰寫鐵則（給台灣女聲曉臻朗讀用）：
1. 全程自然口語、像聰明老友在車上聊天，**禁止出現星號、井字號、條列編號、網址或括號註解**。
2. 開場 1 句打招呼（「早安 Han，今天是週一通勤充電時間...」），接著直接切入本週這則新聞，再自然帶出兩張舊卡片如何幫我們看穿背後的底層邏輯。
3. 結尾給 Han 一個本週立刻能帶進工作、家庭（太太與 4 歲兒子許願）或投資的具體行動提問，語氣輕鬆俐落。

請嚴格輸出 JSON：
{{
  "episode_title": "吸睛的單集標題（18字內）",
  "selected_cards": ["卡片1名稱", "卡片2名稱"],
  "selected_news": "挑選來碰撞的新聞標題",
  "key_takeaways": ["重點1", "重點2", "重點3"],
  "spoken_script": "完整 680-820 字純口語朗讀稿（無任何 Markdown 符號）"
}}
"""

    last_err: Exception | None = None
    for model_name in ("gemini-3.8-flash", "gemini-3.5-flash-lite"):
        try:
            resp = client.models.generate_content(
                model=model_name,
                contents=prompt,
                config=types.GenerateContentConfig(response_mime_type="application/json", temperature=0.5),
            )
            data = json.loads(resp.text)
            if isinstance(data, dict) and data.get("spoken_script"):
                return data
        except Exception as exc:
            last_err = exc
            print(f"[WARN] 模型 {model_name} 呼叫失敗：{exc}", file=sys.stderr)
            time.sleep(2)
    raise RuntimeError(f"Gemini 呼叫失敗：{last_err}")


async def synthesize_mp3(text: str, out_path: Path) -> None:
    communicate = edge_tts.Communicate(text, voice=VOICE, rate="+5%")
    await communicate.save(str(out_path))


def send_gmail_with_mp3(subject: str, episode: dict[str, Any], mp3_path: Path) -> None:
    gmail_addr = os.environ.get("GMAIL_ADDRESS", "").strip()
    gmail_pass = os.environ.get("GMAIL_APP_PASSWORD", "").strip()
    recipient = os.environ.get("RECIPIENT_EMAIL", "").strip() or gmail_addr
    if not gmail_addr or not gmail_pass:
        raise RuntimeError("缺少 GMAIL_ADDRESS 或 GMAIL_APP_PASSWORD")

    takeaways_html = "".join(
        f'<li style="margin-bottom:6px;font-size:14px;line-height:1.6;color:#1E293B;">{html.escape(t)}</li>'
        for t in episode.get("key_takeaways", [])
    )
    cards_str = " × ".join(episode.get("selected_cards", []))

    html_body = f"""<!DOCTYPE html>
<html lang="zh-Hant">
<head><meta charset="UTF-8" /><meta name="viewport" content="width=device-width, initial-scale=1.0" /></head>
<body style="margin:0;padding:0;background:#F1F5F9;font-family:-apple-system,BlinkMacSystemFont,'PingFang TC','Noto Sans TC',sans-serif;">
  <table width="100%" cellpadding="0" cellspacing="0" border="0" style="background:#F1F5F9;padding:16px 10px;">
    <tr><td align="center"><table width="100%" cellpadding="0" cellspacing="0" border="0" style="max-width:600px;">
      <tr><td style="background:#312E81;color:#FFFFFF;padding:22px 20px;border-radius:14px;">
        <div style="font-size:12px;letter-spacing:1px;color:#C7D2FE;font-weight:600;">MONDAY COMMUTE AUDIO · 曉臻主播</div>
        <h1 style="margin:6px 0 8px 0;font-size:21px;color:#FFFFFF;">🎧 {html.escape(episode.get('episode_title', ''))}</h1>
        <p style="margin:0;font-size:13px;color:#E0E7FF;">直接點下方 MP3 附件即可在開車／騎車時收聽（約 3 分鐘）</p>
      </td></tr>
      <tr><td style="height:14px;"></td></tr>
      <tr><td style="background:#FFFFFF;border:1px solid #E2E8F0;border-radius:14px;padding:18px;">
        <p style="margin:0 0 8px 0;font-size:13px;color:#4F46E5;font-weight:700;">📚 本集碰撞卡片：{html.escape(cards_str)}</p>
        <p style="margin:0 0 14px 0;font-size:13px;color:#64748B;">📰 結合時事：{html.escape(episode.get('selected_news', ''))}</p>
        <h3 style="margin:0 0 8px 0;font-size:15px;color:#0F172A;">💡 3 分鐘核心收穫</h3>
        <ul style="margin:0;padding-left:18px;">{takeaways_html}</ul>
      </td></tr>
      <tr><td style="padding:14px 8px;text-align:center;font-size:11px;color:#94A3B8;">
        由 GitHub Actions × Gemini × Edge-TTS 自動合成｜每週一 06:00 準時送達
      </td></tr>
    </table></td></tr>
  </table>
</body>
</html>
"""

    msg = email.mime.multipart.MIMEMultipart()
    msg["Subject"] = subject
    msg["From"] = f"Han 通勤知識電台 <{gmail_addr}>"
    msg["To"] = recipient
    msg.attach(email.mime.text.MIMEText(html_body, "html", "utf-8"))

    part = email.mime.base.MIMEBase("audio", "mpeg")
    part.set_payload(mp3_path.read_bytes())
    email.encoders.encode_base64(part)
    part.add_header("Content-Disposition", f'attachment; filename="{mp3_path.name}"')
    msg.attach(part)

    with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=30) as server:
        server.login(gmail_addr, gmail_pass)
        server.sendmail(gmail_addr, [recipient], msg.as_string())
    print(f"[OK] 已寄出通勤語音 MP3 至 {recipient}")


def main() -> int:
    load_dotenv()
    today_str = datetime.now(TZ_TAIPEI).strftime("%Y-%m-%d")
    all_cards = load_note_cards()
    picked = random.sample(all_cards, k=min(2, len(all_cards)))
    headlines = fetch_weekly_headlines()

    episode = generate_podcast_script(picked, headlines, today_str)
    mp3_path = BASE_DIR / f"commute_podcast_{today_str}.mp3"
    asyncio.run(synthesize_mp3(episode["spoken_script"], mp3_path))
    print(f"[OK] 已合成語音檔：{mp3_path} ({mp3_path.stat().st_size} bytes)")

    send_gmail_with_mp3(
        f"🎧 週一通勤 3 分鐘｜{episode.get('episode_title', today_str)}",
        episode,
        mp3_path,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
