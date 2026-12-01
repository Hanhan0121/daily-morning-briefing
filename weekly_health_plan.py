#!/usr/bin/env python3
"""
每週日 20:00｜下週「醫學 3.0 體能＋碳水循環＋天氣」排程信（$0 純雲端）
- 氣象資料：Open-Meteo 免費公開 API（免金鑰）
- 計畫生成：Google AI Studio 免費層（gemini-3.8-flash / gemini-3.5-flash-lite）
- 手機推送：Gmail SMTP（共用既有 Secrets）
"""

from __future__ import annotations

import email.mime.multipart
import email.mime.text
import html
import json
import os
import smtplib
import sys
import time
from datetime import datetime, timedelta, timezone
from typing import Any

import requests
from dotenv import load_dotenv

TZ_TAIPEI = timezone(timedelta(hours=8))

LOCATIONS = {
    "林口／雙北生活圈": (25.077, 121.388),
    "觀音山（負重訓練）": (25.136, 121.426),
    "合歡山（高山百岳）": (24.142, 121.272),
}

WMO_DESC = {
    0: "晴朗", 1: "大致晴朗", 2: "多雲時晴", 3: "陰天",
    45: "有霧", 48: "濃霧", 51: "毛毛雨", 53: "小雨", 55: "陣雨",
    61: "小雨", 63: "中雨", 65: "大雨", 80: "短暫陣雨", 81: "陣雨", 82: "強陣雨",
    95: "雷陣雨", 96: "雷雨", 99: "強雷雨",
}


def fetch_weather_summary() -> dict[str, list[dict[str, Any]]]:
    result: dict[str, list[dict[str, Any]]] = {}
    for name, (lat, lon) in LOCATIONS.items():
        url = (
            "https://api.open-meteo.com/v1/forecast"
            f"?latitude={lat}&longitude={lon}"
            "&daily=weathercode,temperature_2m_max,temperature_2m_min,precipitation_probability_max"
            "&timezone=Asia%2FTaipei&forecast_days=8"
        )
        try:
            resp = requests.get(url, timeout=12)
            resp.raise_for_status()
            daily = resp.json().get("daily", {})
            dates = daily.get("time", [])
            codes = daily.get("weathercode", [])
            tmax = daily.get("temperature_2m_max", [])
            tmin = daily.get("temperature_2m_min", [])
            rain = daily.get("precipitation_probability_max", [])
            days = []
            # 跳過今天（週日），取未來 7 天（週一～下週日）
            for i in range(1, min(len(dates), 8)):
                days.append({
                    "date": dates[i],
                    "weather": WMO_DESC.get(codes[i], f"代碼{codes[i]}"),
                    "temp": f"{round(tmin[i])}–{round(tmax[i])}°C",
                    "rain_prob": f"{rain[i] if rain[i] is not None else 0}%",
                })
            result[name] = days
        except Exception as exc:
            print(f"[WARN] 天氣抓取失敗 ({name}): {exc}", file=sys.stderr)
            result[name] = []
    return result


def generate_plan_with_gemini(weather: dict[str, list[dict[str, Any]]], week_label: str) -> dict[str, Any]:
    from google import genai
    from google.genai import types

    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("缺少環境變數 GEMINI_API_KEY")

    client = genai.Client(api_key=api_key)
    prompt = f"""你是 Han 的專屬「醫學 3.0 體能與碳水循環」策略教練。請根據以下下週 7 天（{week_label}）的真實天氣預報，產出下週的體能訓練、碳水循環與裝備行動表。

Han 的真實生活與健康規範（務必嚴格貼合）：
- 核心目標：醫學 3.0 提前部署、維持 TG/HDL < 2、控制膽固醇債務、每日死守 150g 蛋白質底線。
- 飲水與睡眠：05:45 起床喝 200cc 溫水；上班於 08:00、10:00、13:00、15:00 各喝 700cc 水（16:00 後斷水防下班通勤塞車尿急）；22:30 入睡。
- 固定運動節奏：
  - 週一 17:00–18:00：固定打桌球（屬於訓練日）。
  - 平日 12:00–13:30：可安排中午深蹲訓練＋營養用餐＋午睡修復（建議挑週三、週五，湊足每週至少 3 次不可取消的專屬運動）。
  - 週末（週六或週日）：依降雨機率挑選較乾爽的一天安排負重登山訓練（觀音山優先；若天氣極佳可提合歡山參考），並提醒保留另一半天給家庭（「你放假，我顧娃」＋陪 4 歲兒子許願）。
- 碳水循環規則（依當日訓練強度判定，而非死背星期幾）：
  - 非訓練日：低碳高蛋白（穩血糖、控 TG/HDL）。
  - 訓練日（桌球日／深蹲日／負重登山日前夕與當日）：低脂乾淨碳水＋高蛋白回補肌肝醣。

下週真實天氣預報（JSON）：
{json.dumps(weather, ensure_ascii=False)}

請嚴格輸出 JSON（台灣繁體中文、精煉零廢話）：
{{
  "week_label": "{week_label}",
  "headline": "一句話總結下週天氣與訓練策略（例如哪天最適合爬山、哪幾天要注意下雨）",
  "calendar_locks": [
    "今晚請在行事曆鎖死的 3 個不可取消運動時段（含具體星期與時間）"
  ],
  "daily_schedule": [
    {{
      "day": "週一 (MM/DD)",
      "weather_brief": "林口天氣與降雨率",
      "carb_mode": "訓練高碳回補日 或 低碳高蛋白日",
      "training": "當日訓練內容或主動恢復建議",
      "nutrition_tip": "具體飲食重點（含 150g 蛋白質與碳水時機）"
    }}
  ],
  "weekend_hiking": {{
    "recommended_day": "建議週六或週日（或雨天改室內替代方案）",
    "guanyinshan_status": "觀音山天氣判讀",
    "hehuanshan_status": "合歡山天氣判讀",
    "gear_checklist": ["水量建議", "紅牛鹽錠防抽筋", "衣著或雨具建議"]
  }},
  "family_reminder": "一句話提醒本週家庭微儀式（你放假我顧娃、家庭披薩之夜、陪許願放電）"
}}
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
            if isinstance(data, dict) and data.get("daily_schedule"):
                return data
        except Exception as exc:
            last_err = exc
            print(f"[WARN] 模型 {model_name} 呼叫失敗：{exc}", file=sys.stderr)
            time.sleep(2)
    raise RuntimeError(f"Gemini 呼叫失敗：{last_err}")


def render_html(plan: dict[str, Any]) -> str:
    week_label = html.escape(plan.get("week_label", ""))
    headline = html.escape(plan.get("headline", ""))
    locks_html = "".join(
        f'<li style="margin-bottom:6px;font-size:14px;color:#0F172A;">✅ {html.escape(x)}</li>'
        for x in plan.get("calendar_locks", [])
    )

    rows_html = []
    for d in plan.get("daily_schedule", []):
        is_high = "高碳" in d.get("carb_mode", "") or "訓練" in d.get("carb_mode", "")
        badge_bg = "#FEF3C7" if is_high else "#E0F2FE"
        badge_fg = "#B45309" if is_high else "#0369A1"
        rows_html.append(f"""
        <tr>
          <td style="padding:12px 10px;border-top:1px solid #E2E8F0;vertical-align:top;width:28%;">
            <div style="font-size:14px;font-weight:800;color:#0F172A;">{html.escape(d.get('day', ''))}</div>
            <div style="font-size:11px;color:#64748B;margin-top:2px;">{html.escape(d.get('weather_brief', ''))}</div>
            <span style="display:inline-block;margin-top:6px;font-size:11px;font-weight:700;color:{badge_fg};background:{badge_bg};padding:2px 7px;border-radius:999px;">{html.escape(d.get('carb_mode', ''))}</span>
          </td>
          <td style="padding:12px 10px;border-top:1px solid #E2E8F0;vertical-align:top;font-size:13px;line-height:1.55;color:#1E293B;">
            <div><strong>運動：</strong>{html.escape(d.get('training', ''))}</div>
            <div style="margin-top:4px;color:#475569;"><strong>飲食：</strong>{html.escape(d.get('nutrition_tip', ''))}</div>
          </td>
        </tr>
        """)

    hike = plan.get("weekend_hiking", {})
    gear_html = "".join(
        f'<li style="margin-bottom:4px;font-size:13px;color:#334155;">🎒 {html.escape(g)}</li>'
        for g in hike.get("gear_checklist", [])
    )

    return f"""<!DOCTYPE html>
<html lang="zh-Hant">
<head><meta charset="UTF-8" /><meta name="viewport" content="width=device-width, initial-scale=1.0" /></head>
<body style="margin:0;padding:0;background:#F1F5F9;font-family:-apple-system,BlinkMacSystemFont,'PingFang TC','Noto Sans TC',sans-serif;">
  <table width="100%" cellpadding="0" cellspacing="0" border="0" style="background:#F1F5F9;padding:16px 10px;">
    <tr><td align="center"><table width="100%" cellpadding="0" cellspacing="0" border="0" style="max-width:600px;">
      <tr><td style="background:#064E3B;color:#FFFFFF;padding:22px 20px;border-radius:14px;">
        <div style="font-size:12px;letter-spacing:1px;color:#A7F3D0;font-weight:600;">MEDICINE 3.0 WEEKLY PLAN</div>
        <h1 style="margin:6px 0 8px 0;font-size:21px;color:#FFFFFF;">💪 下週體能與碳水循環計畫｜{week_label}</h1>
        <p style="margin:0;font-size:13px;line-height:1.5;color:#D1FAE5;">{headline}</p>
      </td></tr>
      <tr><td style="height:14px;"></td></tr>

      <tr><td style="background:#FFFFFF;border:1px solid #E2E8F0;border-radius:14px;padding:16px 18px;margin-bottom:14px;">
        <h3 style="margin:0 0 8px 0;font-size:15px;color:#0F172A;">📅 今晚先鎖死 3 個不可取消時段</h3>
        <ul style="margin:0;padding-left:18px;">{locks_html}</ul>
      </td></tr>
      <tr><td style="height:14px;"></td></tr>

      <tr><td style="background:#FFFFFF;border:1px solid #E2E8F0;border-radius:14px;padding:16px 18px;">
        <h3 style="margin:0 0 10px 0;font-size:15px;color:#0F172A;">🥗 7 日運動 × 碳水循環表（每日 150g 蛋白質底線）</h3>
        <table width="100%" cellpadding="0" cellspacing="0" border="0">{''.join(rows_html)}</table>
      </td></tr>
      <tr><td style="height:14px;"></td></tr>

      <tr><td style="background:#FFFFFF;border:1px solid #E2E8F0;border-radius:14px;padding:16px 18px;">
        <h3 style="margin:0 0 8px 0;font-size:15px;color:#0F172A;">⛰️ 週末負重登山天氣與裝備</h3>
        <p style="margin:0 0 6px 0;font-size:13px;color:#1E293B;"><strong>推薦時段：</strong>{html.escape(hike.get('recommended_day', ''))}</p>
        <p style="margin:0 0 6px 0;font-size:13px;color:#334155;"><strong>觀音山：</strong>{html.escape(hike.get('guanyinshan_status', ''))}</p>
        <p style="margin:0 0 10px 0;font-size:13px;color:#334155;"><strong>合歡山：</strong>{html.escape(hike.get('hehuanshan_status', ''))}</p>
        <ul style="margin:0;padding-left:18px;">{gear_html}</ul>
      </td></tr>
      <tr><td style="height:14px;"></td></tr>

      <tr><td style="background:#FFFBEB;border:1px solid #FDE68A;border-radius:14px;padding:14px 18px;font-size:13px;line-height:1.6;color:#92400E;">
        <strong>👨‍👩‍👧 家庭微儀式提醒：</strong>{html.escape(plan.get('family_reminder', ''))}
      </td></tr>
      <tr><td style="padding:14px 8px;text-align:center;font-size:11px;color:#94A3B8;">
        由 GitHub Actions × Open-Meteo × Gemini 免費層自動產出｜每週日 20:00 準時送達
      </td></tr>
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
    msg["From"] = f"Han 醫學3.0體能教練 <{gmail_addr}>"
    msg["To"] = recipient
    msg.attach(email.mime.text.MIMEText(html_body, "html", "utf-8"))

    with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=20) as server:
        server.login(gmail_addr, gmail_pass)
        server.sendmail(gmail_addr, [recipient], msg.as_string())
    print(f"[OK] 已寄出下週體能計畫至 {recipient}")


def main() -> int:
    load_dotenv()
    now = datetime.now(TZ_TAIPEI)
    mon = now + timedelta(days=1)
    sun = now + timedelta(days=7)
    week_label = f"{mon.strftime('%m/%d')} – {sun.strftime('%m/%d')}"

    weather = fetch_weather_summary()
    plan = generate_plan_with_gemini(weather, week_label)
    html_body = render_html(plan)
    send_gmail(f"💪 下週醫學 3.0 體能與碳水循環計畫（{week_label}）", html_body)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
