#!/usr/bin/env python3
"""
Standalone zero-dependency updater for GitHub Actions (runs every 2 hours).
Updates LIVE_DATA, LIVE_AD_AUDIT metrics, and timestamps directly inside index.html
while preserving all embedded base64 assets.
"""
import datetime
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

BASE = "https://graph.facebook.com/v21.0"
INDEX_HTML = Path("index.html")
ACCOUNTS = [
    {"id": "act_1151709904194324", "name": "Naยิง-Putana Korea hair thailand 1", "branch": "สาขาสุขุมวิท 23", "target_cpa": 48.0, "max_daily_budget": 2000.0},
    {"id": "act_2140066144053944", "name": "Putanaโคตรปังๆ-1", "branch": "สาขา ปตท. บรมราชชนนี 97", "target_cpa": 35.0, "max_daily_budget": 1000.0},
]
PLACE_MAP = {
    "215570394976692": "ปตท. บรมราชชนนี 97",
    "448553405173948": "สุขุมวิท 23",
    "111544952257757": "Prasarnmitr Plaza (สุขุมวิท 23)",
    "115095755326289": "สุขุมวิท 23 (BTS อโศก)",
}
THAI_MONTHS = ["", "ม.ค.", "ก.พ.", "มี.ค.", "เม.ย.", "พ.ค.", "มิ.ย.", "ก.ค.", "ส.ค.", "ก.ย.", "ต.ค.", "พ.ย.", "ธ.ค."]


def api_get(token: str, path: str, params=None):
    qs = urllib.parse.urlencode(params or {})
    url = f"{BASE}/{path}" + (f"?{qs}" if qs else "")
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}"}, method="GET")
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode("utf-8"))


def parse_insight(row):
    if not row:
        return {"spend": 0.0, "msgs": 0, "cmsg": None, "ctr": 0.0, "lctr": 0.0, "cpm": 0.0, "freq": 0.0, "d2": 0}
    spend = float(row.get("spend", 0) or 0)
    ctr = float(row.get("ctr", 0) or 0)
    cpm = float(row.get("cpm", 0) or 0)
    freq = float(row.get("frequency", 0) or 0)
    lctr = float(row.get("inline_link_click_ctr", 0) or 0)
    msgs, d2 = 0, 0
    for a in row.get("actions", []) or []:
        t = a.get("action_type", "")
        v = int(float(a.get("value", 0) or 0))
        if t == "onsite_conversion.messaging_conversation_started_7d":
            msgs = v
        elif t == "onsite_conversion.messaging_user_depth_2_message_send":
            d2 = v
    cmsg = round(spend / msgs, 2) if msgs > 0 else None
    return {
        "spend": round(spend, 2), "msgs": msgs, "cmsg": cmsg,
        "ctr": round(ctr, 2), "lctr": round(lctr, 2),
        "cpm": round(cpm, 1), "freq": round(freq, 2), "d2": d2,
    }


def fmt_geo(targeting, camp_name, branch):
    if not targeting:
        return "-", False
    gl = targeting.get("geo_locations") or {}
    cl = gl.get("custom_locations") or []
    if cl:
        c0 = cl[0]
        rad = c0.get("radius", "")
        lat = str(c0.get("latitude", ""))
        name = c0.get("name") or c0.get("address_string") or ""
        if "13.78" in lat or "13.76" in lat or "บรม" in name or "Borom" in name:
            name = "ปตท. บรมราชชนนี 97"
        elif "13.73" in lat or "13.74" in lat or "Sukhumvit" in name or "สุขุมวิท" in name:
            name = "สุขุมวิท 23"
        elif not name:
            name = branch
        return f"{name} ({rad} กม.)", False
    places = gl.get("places") or []
    if places:
        p0 = places[0]
        key = str(p0.get("key", ""))
        rad = p0.get("radius") or ("4" if ("ชุด 1" in camp_name or "ชุด 2" in camp_name or "20/11/69" in camp_name) else "5")
        label = PLACE_MAP.get(key) or p0.get("name") or branch
        return f"{label} ({rad} กม.)", False
    if gl.get("countries") == ["TH"] and not gl.get("cities") and not gl.get("regions"):
        return "ทั้งประเทศ (TH)", True
    cities = [c.get("name", "") for c in (gl.get("cities") or [])]
    if cities:
        return ", ".join(cities[:2]), False
    return f"{branch} (ปักหมุดร้าน)", False


def main():
    token = os.environ.get("META_ACCESS_TOKEN", "").strip()
    if not token:
        print("META_ACCESS_TOKEN secret is not configured in GitHub Actions; skipping.")
        return

    bkk_now = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=7)))
    out_accounts = []
    ad_map = {}

    for acc in ACCOUNTS:
        aid = acc["id"]
        acct_info = api_get(token, aid, {"fields": "name,amount_spent,currency"})
        all_time_spent = round(float(acct_info.get("amount_spent", 0) or 0) / 100.0, 2)

        kpis = {}
        for k, preset in [("today", "today"), ("d7", "last_7d"), ("d30", "last_30d")]:
            ins = api_get(token, f"{aid}/insights", {
                "date_preset": preset,
                "fields": "spend,ctr,inline_link_click_ctr,cpm,frequency,actions",
            }).get("data", [])
            kpis[k] = parse_insight(ins[0] if ins else None)

        camps = api_get(token, f"{aid}/campaigns", {
            "fields": "id,name,objective,effective_status,daily_budget", "limit": 50
        }).get("data", [])
        adsets_raw = api_get(token, f"{aid}/adsets", {
            "fields": "id,name,campaign_id,effective_status,daily_budget,targeting", "limit": 100
        }).get("data", [])
        adsets_by_camp = {}
        for as_item in adsets_raw:
            adsets_by_camp.setdefault(as_item.get("campaign_id"), []).append(as_item)

        ins_today = {r["campaign_id"]: parse_insight(r) for r in api_get(token, f"{aid}/insights", {
            "level": "campaign", "date_preset": "today", "limit": 100,
            "fields": "campaign_id,spend,ctr,inline_link_click_ctr,cpm,frequency,actions",
        }).get("data", [])}
        ins_yest = {r["campaign_id"]: parse_insight(r) for r in api_get(token, f"{aid}/insights", {
            "level": "campaign", "date_preset": "yesterday", "limit": 100,
            "fields": "campaign_id,spend,ctr,inline_link_click_ctr,cpm,frequency,actions",
        }).get("data", [])}
        ins_d7 = {r["campaign_id"]: parse_insight(r) for r in api_get(token, f"{aid}/insights", {
            "level": "campaign", "date_preset": "last_7d", "limit": 100,
            "fields": "campaign_id,spend,ctr,inline_link_click_ctr,cpm,frequency,actions",
        }).get("data", [])}

        camp_list = []
        for c in camps:
            cid = c["id"]
            st = c.get("effective_status", "PAUSED")
            t_m = ins_today.get(cid, parse_insight(None))
            y_m = ins_yest.get(cid, parse_insight(None))
            d7_m = ins_d7.get(cid, parse_insight(None))
            if st != "ACTIVE" and t_m["spend"] == 0 and y_m["spend"] == 0 and d7_m["spend"] == 0:
                continue
            adsets = adsets_by_camp.get(cid, [])
            adset_id = adsets[0]["id"] if adsets else cid
            cb = float(c.get("daily_budget") or 0) / 100.0
            if cb == 0 and adsets:
                cb = sum(float(a.get("daily_budget") or 0) / 100.0 for a in adsets if a.get("effective_status") == "ACTIVE")
                if cb == 0:
                    cb = sum(float(a.get("daily_budget") or 0) / 100.0 for a in adsets)
            geo_str, is_cw = fmt_geo(adsets[0].get("targeting") if adsets else None, c["name"], acc["branch"])
            flags = []
            if st == "ACTIVE" and is_cw:
                flags.append("ยิงผิดพื้นที่ (ทั่วประเทศ)")
            if st == "ACTIVE" and t_m["spend"] > 500 and t_m["lctr"] < 0.75:
                flags.append("แอดเริ่มล้า (Link CTR ต่ำ)")
            if st == "ACTIVE" and t_m["cmsg"] and t_m["cmsg"] <= acc["target_cpa"] * 0.85 and t_m["msgs"] >= 3:
                flags.append("ตัวทำถูก พร้อมดันงบ")
            if st != "ACTIVE" and d7_m["msgs"] >= 20 and d7_m["cmsg"] and d7_m["cmsg"] <= acc["target_cpa"] * 0.75:
                flags.append("ตัวทำถูกที่ถูกปิดอยู่")
            camp_list.append({
                "id": cid, "adset_id": adset_id, "name": c["name"],
                "objective": c.get("objective", "OUTCOME_ENGAGEMENT"),
                "status": "ACTIVE" if st == "ACTIVE" else "PAUSED",
                "daily_budget": round(cb, 2), "geo": geo_str, "is_country_wide": is_cw,
                "today": t_m, "yesterday": y_m,
                "d7": {k: d7_m[k] for k in ["spend", "msgs", "cmsg", "freq", "lctr"]},
                "flags": flags,
            })

        camp_list.sort(key=lambda x: (0 if x["status"] == "ACTIVE" else 1, -x["today"]["spend"], -x["yesterday"]["spend"], -x["d7"]["spend"]))
        out_accounts.append({
            "id": aid, "name": acct_info.get("name", acc["name"]), "branch": acc["branch"],
            "target_cpa": acc["target_cpa"], "max_daily_budget": acc["max_daily_budget"],
            "all_time_spent": all_time_spent, "kpis": kpis, "campaigns": camp_list[:12],
        })

        ad_today = {r["ad_id"]: parse_insight(r) for r in api_get(token, f"{aid}/insights", {
            "level": "ad", "date_preset": "today", "limit": 100,
            "fields": "ad_id,spend,ctr,inline_link_click_ctr,cpm,frequency,actions",
        }).get("data", [])}
        ad_yest = {r["ad_id"]: parse_insight(r) for r in api_get(token, f"{aid}/insights", {
            "level": "ad", "date_preset": "yesterday", "limit": 100,
            "fields": "ad_id,spend,ctr,inline_link_click_ctr,cpm,frequency,actions",
        }).get("data", [])}
        ad_d7 = {r["ad_id"]: parse_insight(r) for r in api_get(token, f"{aid}/insights", {
            "level": "ad", "date_preset": "last_7d", "limit": 100,
            "fields": "ad_id,spend,ctr,inline_link_click_ctr,cpm,frequency,actions",
        }).get("data", [])}
        for ad_id in set(ad_today) | set(ad_yest) | set(ad_d7):
            ad_map[ad_id] = {
                "today": ad_today.get(ad_id, parse_insight(None)),
                "yesterday": ad_yest.get(ad_id, parse_insight(None)),
                "d7": ad_d7.get(ad_id, parse_insight(None)),
            }

    live_payload = {"generated_at": bkk_now.strftime("%Y-%m-%dT%H:%M:%S+07:00"), "accounts": out_accounts}
    day_short = f"{bkk_now.day} {THAI_MONTHS[bkk_now.month]}"
    yest = bkk_now - datetime.timedelta(days=1)
    yest_short = f"{yest.day} {THAI_MONTHS[yest.month]}"
    ts_header = f"อัปเดตล่าสุด {bkk_now.day} {THAI_MONTHS[bkk_now.month]} {bkk_now.year} • {bkk_now.strftime('%H:%M')} น. (อัปเดตอัตโนมัติทุก 2 ชม.)"

    html = INDEX_HTML.read_text(encoding="utf-8")
    html = re.sub(r'อัปเดตล่าสุด [^<]+</p>', ts_header + '</p>', html, count=1)
    html = re.sub(r'วันนี้ \(\d+ [^)]+\)', f'วันนี้ ({day_short})', html)
    live_compact = json.dumps(live_payload, ensure_ascii=False, separators=(",", ":"))
    html, n_live = re.subn(r'const LIVE_DATA = \{.*?\};', lambda m: f'const LIVE_DATA = {live_compact};', html, count=1)
    assert n_live == 1, "LIVE_DATA not found in index.html"

    def fmt_ad(aid):
        a = ad_map.get(aid)
        if not a:
            return ""
        t, y, d7 = a["today"], a["yesterday"], a["d7"]
        parts = []
        if t["spend"] > 0 or t["msgs"] > 0:
            tcpa = f"{t['cmsg']:.2f} บ." if t["cmsg"] is not None else "0 แชท"
            parts.append(f"วันนี้({day_short}): {t['spend']:.0f}บ./{t['msgs']}แชท ({tcpa})")
        if y["spend"] > 0 or y["msgs"] > 0:
            ycpa = f"{y['cmsg']:.2f} บ." if y["cmsg"] is not None else "0 แชท"
            parts.append(f"เมื่อวาน({yest_short}): {y['spend']:.0f}บ./{y['msgs']}แชท ({ycpa})")
        if d7["msgs"] > 0 and d7["cmsg"] is not None:
            parts.append(f"7วัน: {d7['cmsg']:.2f}บ.({d7['msgs']}แชท)")
        return " • ".join(parts)

    for item_id, aid in [("skv-1", "52564049022451"), ("skv-2", "52564049022851"), ("skv-3", "52563901789051"), ("skv-4", "52563265797851")]:
        m = fmt_ad(aid)
        if m:
            pattern = rf'(id:\s*"{re.escape(item_id)}".*?metrics:\s*")[^"]*(")'
            html, _ = re.subn(pattern, lambda match: match.group(1) + m.replace('"', '\\"') + match.group(2), html, count=1, flags=re.S)

    INDEX_HTML.write_text(html, encoding="utf-8")
    print(f"Updated index.html successfully at {bkk_now.strftime('%Y-%m-%d %H:%M:%S +07')}")


if __name__ == "__main__":
    main()
