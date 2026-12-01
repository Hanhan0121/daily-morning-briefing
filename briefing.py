#!/usr/bin/env python3
"""
零收費純雲端「繁體中文晨間摘要」自動化腳本
- 新聞來源：免費公開 RSS（涵蓋 AI、教育科技、台灣教育政策、科技產業、投資財經）
- 摘要引擎：Google AI Studio 免費層（gemini-2.5-flash，不需綁定信用卡）
- 配圖來源：自動擷取新聞原圖 og:image（無圖時使用免費高畫質分類備援圖）
- 手機推送：Gmail SMTP（使用 Google 應用程式密碼，免費寄送手機版 HTML 電子報）
"""

from __future__ import annotations

import argparse
import concurrent.futures
import email.mime.multipart
import email.mime.text
import html
import json
import os
import re
import smtplib
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import quote_plus, urljoin

import feedparser
import requests
from bs4 import BeautifulSoup
from dotenv import load_dotenv

TZ_TAIPEI = timezone(timedelta(hours=8))
BASE_DIR = Path(__file__).resolve().parent
HISTORY_PATH = BASE_DIR / "history.json"
ARCHIVE_DIR = BASE_DIR / "archive"

USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

RSS_FEEDS: dict[str, list[tuple[str, str]]] = {
    "AI／生成式 AI": [
        ("Google AI Blog", "https://blog.google/technology/ai/rss/"),
        ("OpenAI News", "https://openai.com/news/rss.xml"),
        ("TechCrunch AI", "https://techcrunch.com/category/artificial-intelligence/feed/"),
        ("Google News AI", "https://news.google.com/rss/search?q=generative+AI+OR+OpenAI+OR+Gemini+OR+Anthropic+when:2d&hl=en-US&gl=US&ceid=US:en"),
    ],
    "教育科技／數位教學": [
        ("EdSurge", "https://www.edsurge.com/articles_rss"),
        ("Google for Education", "https://blog.google/outreach-initiatives/education/rss/"),
        ("Google News EdTech", "https://news.google.com/rss/search?q=EdTech+OR+%22AI+in+education%22+OR+%22digital+learning%22+when:7d&hl=en-US&gl=US&ceid=US:en"),
    ],
    "台灣教育政策與校園趨勢": [
        ("Google News 台灣教育", f"https://news.google.com/rss/search?q={quote_plus('教育部 OR 台灣 教育政策 OR 校園 AI 數位學習 when:7d')}&hl=zh-TW&gl=TW&ceid=TW:zh-Hant"),
        ("Google News 108課綱與校園", f"https://news.google.com/rss/search?q={quote_plus('中小學 AI 教學 OR 翻轉教育 OR 親子天下 教育 when:7d')}&hl=zh-TW&gl=TW&ceid=TW:zh-Hant"),
    ],
    "科技產業重要消息": [
        ("科技新報 TechNews", "https://technews.tw/feed/"),
        ("The Verge Tech", "https://www.theverge.com/rss/index.xml"),
        ("Google News 台灣科技半導體", f"https://news.google.com/rss/search?q={quote_plus('台積電 OR 半導體 OR AI伺服器 OR 科技產業 when:2d')}&hl=zh-TW&gl=TW&ceid=TW:zh-Hant"),
    ],
    "投資／財經市場": [
        ("Google News 台股美股財經", f"https://news.google.com/rss/search?q={quote_plus('台股 OR 美股 OR ETF OR 聯準會 OR 關稅 when:2d')}&hl=zh-TW&gl=TW&ceid=TW:zh-Hant"),
        ("CNBC Markets", "https://search.cnbc.com/rs/search/combinedcms/view.xml?partnerId=wrss01&id=10000664"),
    ],
}

FALLBACK_IMAGES: dict[str, str] = {
    "AI／生成式 AI": "https://images.unsplash.com/photo-1677442136019-21780ecad995?auto=format&fit=crop&w=960&q=80",
    "教育科技／數位教學": "https://images.unsplash.com/photo-1501504905252-473c47e087f8?auto=format&fit=crop&w=960&q=80",
    "台灣教育政策與校園趨勢": "https://images.unsplash.com/photo-1503676260728-1c00da094a0b?auto=format&fit=crop&w=960&q=80",
    "科技產業重要消息": "https://images.unsplash.com/photo-1518770660439-4636190af475?auto=format&fit=crop&w=960&q=80",
    "投資／財經市場": "https://images.unsplash.com/photo-1611974789855-9c2a0a7236a3?auto=format&fit=crop&w=960&q=80",
}

CATEGORY_COLORS: dict[str, tuple[str, str]] = {
    "AI／生成式 AI": ("#4F46E5", "#EEF2FF"),
    "教育科技／數位教學": ("#0D9488", "#F0FDFA"),
    "台灣教育政策與校園趨勢": ("#D97706", "#FFFBEB"),
    "科技產業重要消息": ("#0284C7", "#F0F9FF"),
    "投資／財經市場": ("#DC2626", "#FEF2F2"),
}


def load_history() -> list[dict[str, str]]:
    if not HISTORY_PATH.exists():
        return []
    try:
        data = json.loads(HISTORY_PATH.read_text(encoding="utf-8"))
        cutoff = (datetime.now(TZ_TAIPEI) - timedelta(days=14)).strftime("%Y-%m-%d")
        return [item for item in data.get("sent", []) if item.get("date", "") >= cutoff]
    except Exception:
        return []


def save_history(existing: list[dict[str, str]], new_items: list[dict[str, Any]], today_str: str) -> None:
    updated = list(existing)
    for item in new_items:
        updated.append({"date": today_str, "title": item.get("title", ""), "url": item.get("source_url", "")})
    cutoff = (datetime.now(TZ_TAIPEI) - timedelta(days=14)).strftime("%Y-%m-%d")
    updated = [x for x in updated if x.get("date", "") >= cutoff]
    HISTORY_PATH.write_text(json.dumps({"sent": updated}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def parse_entry_datetime(entry: Any) -> datetime | None:
    for key in ("published_parsed", "updated_parsed"):
        ts = entry.get(key)
        if ts:
            try:
                return datetime(*ts[:6], tzinfo=timezone.utc).astimezone(TZ_TAIPEI)
            except Exception:
                continue
    return None


def extract_rss_image(entry: Any) -> str | None:
    media = entry.get("media_content") or entry.get("media_thumbnail") or []
    for m in media:
        url = m.get("url")
        if url and url.startswith("http"):
            return url
    for enc in entry.get("enclosures", []):
        href = enc.get("href") or enc.get("url")
        if href and href.startswith("http") and "image" in (enc.get("type") or "image"):
            return href
    summary = entry.get("summary", "")
    match = re.search(r'<img[^>]+src=["\'](https?://[^"\']+)["\']', summary)
    return match.group(1) if match else None


def fetch_single_feed(category: str, source_name: str, url: str) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    try:
        resp = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=12)
        resp.raise_for_status()
        parsed = feedparser.parse(resp.content)
        now = datetime.now(TZ_TAIPEI)
        for entry in parsed.entries[:12]:
            title = re.sub(r"\s+", " ", (entry.get("title") or "")).strip()
            link = (entry.get("link") or "").strip()
            if not title or not link:
                continue
            dt = parse_entry_datetime(entry)
            age_hours = (now - dt).total_seconds() / 3600 if dt else 999
            if age_hours > 24 * 10:
                continue
            raw_summary = BeautifulSoup(entry.get("summary") or "", "html.parser").get_text(" ", strip=True)
            items.append(
                {
                    "category": category,
                    "source": source_name,
                    "title": title,
                    "url": link,
                    "published_date": dt.strftime("%Y-%m-%d %H:%M") if dt else "近期",
                    "within_24h": age_hours <= 30,
                    "snippet": raw_summary[:280],
                    "rss_image": extract_rss_image(entry),
                }
            )
    except Exception as exc:
        print(f"[WARN] RSS 抓取失敗 ({source_name}): {exc}", file=sys.stderr)
    return items


def collect_news(history: list[dict[str, str]]) -> list[dict[str, Any]]:
    seen_urls = {h.get("url", "") for h in history}
    seen_titles = {h.get("title", "").lower() for h in history}
    tasks = [(c, s, u) for c, feeds in RSS_FEEDS.items() for s, u in feeds]

    all_items: list[dict[str, Any]] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        for fut in concurrent.futures.as_completed([pool.submit(fetch_single_feed, c, s, u) for c, s, u in tasks]):
            all_items.extend(fut.result())

    deduped: list[dict[str, Any]] = []
    local_urls: set[str] = set()
    for item in all_items:
        if item["url"] in seen_urls or item["url"] in local_urls or item["title"].lower() in seen_titles:
            continue
        local_urls.add(item["url"])
        deduped.append(item)

    by_cat: dict[str, list[dict[str, Any]]] = {}
    for item in deduped:
        by_cat.setdefault(item["category"], []).append(item)

    curated_pool: list[dict[str, Any]] = []
    for cat_items in by_cat.values():
        fresh = sorted([x for x in cat_items if x["within_24h"]], key=lambda x: x["published_date"], reverse=True)
        older = sorted([x for x in cat_items if not x["within_24h"]], key=lambda x: x["published_date"], reverse=True)
        curated_pool.extend((fresh + older)[:10])
    return curated_pool


def fetch_og_image(url: str, fallback_rss_image: str | None, category: str) -> str:
    if fallback_rss_image and fallback_rss_image.startswith("http"):
        return fallback_rss_image
    try:
        resp = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=8, allow_redirects=True)
        if resp.ok and "text/html" in resp.headers.get("content-type", ""):
            soup = BeautifulSoup(resp.text[:80000], "html.parser")
            for prop in ("og:image", "twitter:image", "twitter:image:src"):
                tag = soup.find("meta", attrs={"property": prop}) or soup.find("meta", attrs={"name": prop})
                if tag and tag.get("content"):
                    img_url = urljoin(resp.url, tag["content"].strip())
                    if img_url.startswith("http") and "googleusercontent.com/s2/favicons" not in img_url:
                        return img_url
    except Exception:
        pass
    return FALLBACK_IMAGES.get(category, FALLBACK_IMAGES["科技產業重要消息"])


def generate_briefing_with_gemini(candidates: list[dict[str, Any]], today_str: str) -> dict[str, Any]:
    from google import genai
    from google.genai import types

    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("缺少環境變數 GEMINI_API_KEY（請至 Google AI Studio 免費申請）")

    client = genai.Client(api_key=api_key)
    compact_candidates = [
        {
            "id": idx,
            "category": c["category"],
            "source": c["source"],
            "title": c["title"],
            "published_date": c["published_date"],
            "within_24h": c["within_24h"],
            "url": c["url"],
            "snippet": c["snippet"],
        }
        for idx, c in enumerate(candidates)
    ]

    prompt = f"""你是 Han 的專屬晨間情報分析師。今天是台北時間 {today_str}。
請從以下候選新聞清單中，精選 **5 則**最值得關注且來源可靠的消息，產出繁體中文晨間摘要。

選題與排序規則：
1. 優先涵蓋五個領域：「AI／生成式 AI」、「教育科技／數位教學」、「台灣教育政策與校園趨勢」、「科技產業重要消息」、「投資／財經市場」。
2. 兼顧「工作上能直接應用」、「重大新聞與趨勢」、「新工具／新功能」；依重要性由高到低排序（rank 1 到 5）。
3. 五個領域盡量均衡，若某領域今天真的沒有重要進展則不必硬湊，可由其他高價值領域遞補。
4. 優先挑選 `within_24h: true` 的新聞；若某則來自較近期（超過 24 小時），請在 `freshness_note` 明確說明。
5. 嚴禁捏造不存在的網址或數據，每則必須對應候選清單中的 `candidate_id` 與真實 `source_url`。
6. 語氣精煉直接、專家視角、零空話，一律使用台灣繁體中文。

最後針對 Han 的四大核心身份給出今日具體落地行動（各 1-2 句）：
- family：4 歲兒子「許願」（就讀瑞恩帝兒）的爸爸 & 伴侶神隊友
- health：醫學 3.0 健康體能（碳水循環、150g 蛋白質底線、每週 3 次訓練與負重登山）
- finance：財商與資產（馬＝自住安全感、雞＝長期複利底倉／現金流、豬＝波段價差嚴守停損，絕不混帳）
- work_ai：工作與 AI 協作（人馬模式、去 AI 味、把重複工作自動化）

請嚴格輸出 JSON：
{{
  "date_label": "{today_str}",
  "freshness_banner": "一句話說明今日 5 則新聞的時效分布",
  "stories": [
    {{
      "rank": 1,
      "candidate_id": 0,
      "category": "五大領域名稱之一",
      "title": "清楚有力的繁體中文標題",
      "news_date": "YYYY-MM-DD",
      "is_within_24h": true,
      "freshness_note": "時效說明",
      "summary": "2-3 句重點摘要",
      "why_it_matters": "1-2 句為何值得關注",
      "practical_impact": "1-2 句實際應用或可能影響",
      "source_name": "來源名稱",
      "source_url": "候選清單中的原始連結"
    }}
  ],
  "portfolio_life": {{
    "family": "具體行動",
    "health": "具體行動",
    "finance": "具體行動",
    "work_ai": "具體行動"
  }}
}}

候選新聞清單（JSON）：
{json.dumps(compact_candidates, ensure_ascii=False)}
"""

    last_err: Exception | None = None
        for model_name in ("gemini-3.8-flash", "gemini-3.5-flash-lite"):
        try:
            resp = client.models.generate_content(
                model=model_name,
                contents=prompt,
                config=types.GenerateContentConfig(response_mime_type="application/json", temperature=0.3),
            )
            data = json.loads(resp.text)
            if isinstance(data, dict) and data.get("stories"):
                return data
        except Exception as exc:
            last_err = exc
            print(f"[WARN] 模型 {model_name} 呼叫失敗：{exc}", file=sys.stderr)
            time.sleep(2)
    raise RuntimeError(f"Gemini 免費層模型皆呼叫失敗：{last_err}")


def enrich_images(briefing: dict[str, Any], candidates: list[dict[str, Any]]) -> None:
    cand_map = {idx: c for idx, c in enumerate(candidates)}

    def resolve_one(story: dict[str, Any]) -> None:
        cid = story.get("candidate_id")
        cand = cand_map.get(cid) if isinstance(cid, int) else None
        url = story.get("source_url") or (cand["url"] if cand else "")
        rss_img = cand.get("rss_image") if cand else None
        story["image_url"] = fetch_og_image(url, rss_img, story.get("category", ""))

    with concurrent.futures.ThreadPoolExecutor(max_workers=5) as pool:
        list(pool.map(resolve_one, briefing.get("stories", [])))


def render_html_email(briefing: dict[str, Any]) -> str:
    date_label = html.escape(briefing.get("date_label", ""))
    banner = html.escape(briefing.get("freshness_banner", ""))
    stories_html = []

    for story in briefing.get("stories", []):
        cat = story.get("category", "精選情報")
        accent, bg_tint = CATEGORY_COLORS.get(cat, ("#334155", "#F1F5F9"))
        rank = story.get("rank", "")
        title = html.escape(story.get("title", ""))
        news_date = html.escape(story.get("news_date", ""))
        fresh_note = html.escape(story.get("freshness_note", ""))
        summary = html.escape(story.get("summary", ""))
        why = html.escape(story.get("why_it_matters", ""))
        impact = html.escape(story.get("practical_impact", ""))
        src_name = html.escape(story.get("source_name", "查看來源"))
        src_url = html.escape(story.get("source_url", "#"))
        img_url = html.escape(story.get("image_url", FALLBACK_IMAGES["科技產業重要消息"]))

        badge_color = "#059669" if story.get("is_within_24h") else "#B45309"
        badge_bg = "#ECFDF5" if story.get("is_within_24h") else "#FFFBEB"

        stories_html.append(f"""
        <table width="100%" cellpadding="0" cellspacing="0" border="0" style="background:#FFFFFF;border:1px solid #E2E8F0;border-radius:14px;overflow:hidden;margin-bottom:18px;">
          <tr><td style="padding:0;"><img src="{img_url}" alt="{title}" width="600" style="display:block;width:100%;max-height:220px;object-fit:cover;border:0;" /></td></tr>
          <tr>
            <td style="padding:16px 18px 18px 18px;">
              <div style="margin-bottom:8px;">
                <span style="display:inline-block;font-size:12px;font-weight:700;color:{accent};background:{bg_tint};padding:3px 9px;border-radius:999px;margin-right:6px;">#{rank} {html.escape(cat)}</span>
                <span style="display:inline-block;font-size:11px;font-weight:600;color:{badge_color};background:{badge_bg};padding:3px 8px;border-radius:999px;">📅 {news_date}</span>
              </div>
              <h2 style="margin:0 0 8px 0;font-size:18px;line-height:1.4;color:#0F172A;font-weight:800;"><a href="{src_url}" style="color:#0F172A;text-decoration:none;">{title}</a></h2>
              <p style="margin:0 0 12px 0;font-size:12px;color:#64748B;">時效說明：{fresh_note}</p>
              <p style="margin:0 0 10px 0;font-size:14px;line-height:1.65;color:#1E293B;"><strong>重點摘要：</strong>{summary}</p>
              <p style="margin:0 0 10px 0;font-size:14px;line-height:1.65;color:#1E293B;"><strong>為何值得關注：</strong>{why}</p>
              <p style="margin:0 0 14px 0;font-size:14px;line-height:1.65;color:#1E293B;"><strong>實際應用／影響：</strong>{impact}</p>
              <a href="{src_url}" style="display:inline-block;font-size:13px;font-weight:600;color:#FFFFFF;background:#0F172A;padding:8px 14px;border-radius:8px;text-decoration:none;">閱讀來源：{src_name} →</a>
            </td>
          </tr>
        </table>
        """)

    pl = briefing.get("portfolio_life", {})
    portfolio_rows = [
        ("👨‍👩‍👧 許願爸爸 & 伴侶", pl.get("family", "")),
        ("💪 醫學 3.0 體能", pl.get("health", "")),
        ("💰 財商資產（馬雞豬）", pl.get("finance", "")),
        ("🚀 工作與 AI 協作", pl.get("work_ai", "")),
    ]
    pl_html = "".join(
        f'<tr><td style="padding:10px 12px;border-top:1px solid #E2E8F0;font-size:13px;font-weight:700;color:#0F172A;width:32%;vertical-align:top;">{label}</td>'
        f'<td style="padding:10px 12px;border-top:1px solid #E2E8F0;font-size:13px;line-height:1.6;color:#334155;">{html.escape(text)}</td></tr>'
        for label, text in portfolio_rows
    )

    return f"""<!DOCTYPE html>
<html lang="zh-Hant">
<head><meta charset="UTF-8" /><meta name="viewport" content="width=device-width, initial-scale=1.0" /><title>晨間情報摘要｜{date_label}</title></head>
<body style="margin:0;padding:0;background:#F1F5F9;font-family:-apple-system,BlinkMacSystemFont,'PingFang TC','Noto Sans TC','Microsoft JhengHei',sans-serif;">
  <table width="100%" cellpadding="0" cellspacing="0" border="0" style="background:#F1F5F9;padding:16px 10px;">
    <tr><td align="center"><table width="100%" cellpadding="0" cellspacing="0" border="0" style="max-width:600px;">
      <tr><td style="background:#0F172A;color:#FFFFFF;padding:22px 20px;border-radius:14px;">
        <div style="font-size:12px;letter-spacing:1px;color:#94A3B8;font-weight:600;">DAILY MORNING BRIEFING</div>
        <h1 style="margin:6px 0 8px 0;font-size:22px;line-height:1.3;color:#FFFFFF;">☀️ 晨間情報摘要｜{date_label}</h1>
        <p style="margin:0;font-size:13px;line-height:1.5;color:#CBD5E1;">{banner}</p>
      </td></tr>
      <tr><td style="height:14px;"></td></tr>
      <tr><td>{''.join(stories_html)}</td></tr>
      <tr><td style="background:#FFFFFF;border:1px solid #E2E8F0;border-radius:14px;padding:16px 18px;">
        <h3 style="margin:0 0 10px 0;font-size:16px;color:#0F172A;">🎯 今日四大身份落地行動</h3>
        <table width="100%" cellpadding="0" cellspacing="0" border="0">{pl_html}</table>
      </td></tr>
      <tr><td style="padding:16px 8px;text-align:center;font-size:11px;color:#94A3B8;">由 GitHub Actions × Gemini 免費層自動產出｜台北時間每日 08:00 準時送達</td></tr>
    </table></td></tr>
  </table>
</body>
</html>
"""


def send_gmail(subject: str, html_body: str) -> None:
    gmail_addr = os.environ.get("GMAIL_ADDRESS", "").strip()
    gmail_pass = os.environ.get("GMAIL_APP_PASSWORD", "").strip()
    recipient = os.environ.get("RECIPIENT_EMAIL", "").strip() or gmail_addr
    if not gmail_addr or not gmail_pass:
        raise RuntimeError("缺少 GMAIL_ADDRESS 或 GMAIL_APP_PASSWORD")

    msg = email.mime.multipart.MIMEMultipart("alternative")
    msg["Subject"] = subject
    msg["From"] = f"Han 晨間情報 <{gmail_addr}>"
    msg["To"] = recipient
    msg.attach(email.mime.text.MIMEText(html_body, "html", "utf-8"))

    with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=20) as server:
        server.login(gmail_addr, gmail_pass)
        server.sendmail(gmail_addr, [recipient], msg.as_string())
    print(f"[OK] 已成功寄出晨間摘要至 {recipient}")


def main() -> int:
    load_dotenv()
    parser = argparse.ArgumentParser(description="零收費純雲端晨間摘要生成器")
    parser.add_argument("--dry-run", action="store_true", help="僅產出本地預覽檔，不寄信")
    args = parser.parse_args()

    today_str = datetime.now(TZ_TAIPEI).strftime("%Y-%m-%d")
    history = load_history()
    candidates = collect_news(history)
    if not candidates:
        print("[ERROR] 未能抓取到任何候選新聞", file=sys.stderr)
        return 1

    briefing = generate_briefing_with_gemini(candidates, today_str)
    enrich_images(briefing, candidates)
    html_body = render_html_email(briefing)

    ARCHIVE_DIR.mkdir(parents=True, exist_ok=True)
    (ARCHIVE_DIR / f"{today_str}.html").write_text(html_body, encoding="utf-8")

    if args.dry_run:
        return 0

    send_gmail(f"☀️ 晨間情報摘要｜{today_str}（5 則精選）", html_body)
    save_history(history, briefing.get("stories", []), today_str)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
