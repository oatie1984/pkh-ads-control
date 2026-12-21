#!/usr/bin/env python3
"""
Zero-dependency Meta Ads MCP Server (stdio / JSON-RPC 2.0) for pkh-ads-control.

Works out-of-the-box with Python 3.9+ (standard library only) in Antigravity App,
Antigravity CLI, Claude Desktop, Cursor, and any MCP-compatible client.

Environment variables:
  META_ACCESS_TOKEN              Required (falls back to META_ACCESS_TOKEN_V4).
  META_API_VERSION               Optional Graph API version (default: v21.0).
  META_MCP_ALLOW_WRITE           Set to "true" to allow write tools when dry_run=false
                                 (default: "false", read-only safety mode).
  META_MCP_MAX_DAILY_BUDGET_THB  Safety cap in THB for budget updates (default: 2500).
"""
import datetime
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Dict, List, Optional, Tuple

SERVER_NAME = "pkh-meta-ads-mcp"
SERVER_VERSION = "1.0.0"
API_VERSION = os.environ.get("META_API_VERSION", "v21.0").strip() or "v21.0"
GRAPH_BASE = f"https://graph.facebook.com/{API_VERSION}"

PKH_ACCOUNTS: Dict[str, Dict[str, Any]] = {
    "act_1151709904194324": {
        "id": "act_1151709904194324",
        "alias": "sukhumvit23",
        "name": "Naยิง-Putana Korea hair thailand 1",
        "branch": "สาขาสุขุมวิท 23",
        "target_cpa": 48.0,
        "max_daily_budget": 2000.0,
    },
    "act_2140066144053944": {
        "id": "act_2140066144053944",
        "alias": "borom97",
        "name": "Putanaโคตรปังๆ-1",
        "branch": "สาขา ปตท. บรมราชชนนี 97",
        "target_cpa": 35.0,
        "max_daily_budget": 1000.0,
    },
}

ACCOUNT_ALIASES: Dict[str, str] = {
    "sukhumvit23": "act_1151709904194324",
    "sukhumvit": "act_1151709904194324",
    "skv": "act_1151709904194324",
    "borom97": "act_2140066144053944",
    "borom": "act_2140066144053944",
    "ptt": "act_2140066144053944",
}

PLACE_MAP = {
    "215570394976692": "ปตท. บรมราชชนนี 97",
    "448553405173948": "สุขุมวิท 23",
    "111544952257757": "Prasarnmitr Plaza (สุขุมวิท 23)",
    "115095755326289": "สุขุมวิท 23 (BTS อโศก)",
}

SUPPORTED_PROTOCOL_VERSIONS = {"2025-06-18", "2025-03-26", "2024-11-05"}


def _get_token() -> str:
    token = (
        os.environ.get("META_ACCESS_TOKEN", "").strip()
        or os.environ.get("META_ACCESS_TOKEN_V4", "").strip()
    )
    if not token:
        raise RuntimeError(
            "META_ACCESS_TOKEN is not set. Configure META_ACCESS_TOKEN in your MCP server env."
        )
    return token


def _allow_write() -> bool:
    return os.environ.get("META_MCP_ALLOW_WRITE", "false").strip().lower() in {
        "1",
        "true",
        "yes",
    }


def _max_budget_thb() -> float:
    raw = os.environ.get("META_MCP_MAX_DAILY_BUDGET_THB", "2500").strip()
    try:
        return max(100.0, float(raw))
    except ValueError:
        return 2500.0


def _resolve_account_id(account_id: str) -> str:
    val = (account_id or "").strip()
    if not val:
        raise ValueError("account_id is required (e.g. 'sukhumvit23', 'borom97', or 'act_...').")
    low = val.lower()
    if low in ACCOUNT_ALIASES:
        return ACCOUNT_ALIASES[low]
    if val.startswith("act_"):
        return val
    if val.isdigit():
        return f"act_{val}"
    raise ValueError(
        f"Unknown account_id '{account_id}'. Use 'sukhumvit23', 'borom97', or 'act_<numeric_id>'."
    )


def _graph_request(
    method: str,
    path: str,
    params: Optional[Dict[str, Any]] = None,
    form_data: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    token = _get_token()
    clean_path = path.lstrip("/")
    query = ""
    if params:
        encoded = {
            k: (json.dumps(v) if isinstance(v, (dict, list)) else str(v))
            for k, v in params.items()
            if v is not None and v != ""
        }
        if encoded:
            query = "?" + urllib.parse.urlencode(encoded)

    url = f"{GRAPH_BASE}/{clean_path}{query}"
    headers = {"Authorization": f"Bearer {token}"}
    body: Optional[bytes] = None
    if form_data is not None:
        encoded_form = {
            k: (json.dumps(v) if isinstance(v, (dict, list)) else str(v))
            for k, v in form_data.items()
            if v is not None
        }
        body = urllib.parse.urlencode(encoded_form).encode("utf-8")
        headers["Content-Type"] = "application/x-www-form-urlencoded"

    req = urllib.request.Request(url, data=body, headers=headers, method=method.upper())
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raw_err = exc.read().decode("utf-8", errors="ignore")
        try:
            err_obj = json.loads(raw_err).get("error", {})
            msg = err_obj.get("message") or raw_err[:300]
            code = err_obj.get("code", exc.code)
            subcode = err_obj.get("error_subcode")
            detail = f"Meta Graph API error {code}" + (f" (subcode {subcode})" if subcode else "")
            raise RuntimeError(f"{detail}: {msg}") from None
        except RuntimeError:
            raise
        except Exception:
            raise RuntimeError(f"Meta Graph API HTTP {exc.code}: {raw_err[:300]}") from None
    except urllib.error.URLError as exc:
        raise RuntimeError(f"Network error contacting Meta Graph API: {exc.reason}") from None


def _parse_insight(row: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    if not row:
        return {
            "spend": 0.0,
            "impressions": 0,
            "clicks": 0,
            "msgs": 0,
            "cmsg": None,
            "d2": 0,
            "ctr": 0.0,
            "lctr": 0.0,
            "cpm": 0.0,
            "freq": 0.0,
        }
    spend = float(row.get("spend", 0) or 0)
    impressions = int(float(row.get("impressions", 0) or 0))
    clicks = int(float(row.get("clicks", 0) or 0))
    ctr = float(row.get("ctr", 0) or 0)
    lctr = float(row.get("inline_link_click_ctr", 0) or 0)
    cpm = float(row.get("cpm", 0) or 0)
    freq = float(row.get("frequency", 0) or 0)
    msgs = 0
    d2 = 0
    for act in row.get("actions") or []:
        atype = act.get("action_type", "")
        val = int(float(act.get("value", 0) or 0))
        if atype == "onsite_conversion.messaging_conversation_started_7d":
            msgs = val
        elif atype == "onsite_conversion.messaging_user_depth_2_message_send":
            d2 = val
    cmsg = round(spend / msgs, 2) if msgs > 0 else None
    return {
        "spend": round(spend, 2),
        "impressions": impressions,
        "clicks": clicks,
        "msgs": msgs,
        "cmsg": cmsg,
        "d2": d2,
        "ctr": round(ctr, 2),
        "lctr": round(lctr, 2),
        "cpm": round(cpm, 1),
        "freq": round(freq, 2),
    }


def _fmt_geo(targeting: Optional[Dict[str, Any]], camp_name: str = "", branch: str = "") -> Tuple[str, bool]:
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
            name = branch or f"{c0.get('latitude')},{c0.get('longitude')}"
        return f"{name} ({rad} กม.)", False
    places = gl.get("places") or []
    if places:
        p0 = places[0]
        key = str(p0.get("key", ""))
        rad = p0.get("radius") or ("4" if ("ชุด 1" in camp_name or "ชุด 2" in camp_name) else "5")
        label = PLACE_MAP.get(key) or p0.get("name") or branch or key
        return f"{label} ({rad} กม.)", False
    if gl.get("countries") == ["TH"] and not gl.get("cities") and not gl.get("regions"):
        return "ทั้งประเทศ (TH)", True
    cities = [c.get("name", "") for c in (gl.get("cities") or []) if c.get("name")]
    if cities:
        return ", ".join(cities[:3]), False
    regions = [r.get("name", "") for r in (gl.get("regions") or []) if r.get("name")]
    if regions:
        return ", ".join(regions[:3]), False
    countries = gl.get("countries") or []
    if countries:
        return ", ".join(countries), False
    return f"{branch} (ปักหมุดร้าน)" if branch else "-", False


def _build_date_params(
    date_preset: Optional[str] = None,
    since: Optional[str] = None,
    until: Optional[str] = None,
) -> Dict[str, Any]:
    if since and until:
        return {"time_range": {"since": since, "until": until}}
    return {"date_preset": date_preset or "today"}


# ---------------------------------------------------------------------------
# Tool Implementations
# ---------------------------------------------------------------------------


def tool_list_ad_accounts(args: Dict[str, Any]) -> Dict[str, Any]:
    limit = int(args.get("limit", 25))
    me = _graph_request("GET", "me", {"fields": "id,name"})
    res = _graph_request(
        "GET",
        "me/adaccounts",
        {
            "fields": "id,account_id,name,account_status,currency,timezone_name,amount_spent,balance",
            "limit": limit,
        },
    )
    accounts = []
    for row in res.get("data", []):
        aid = row.get("id", "")
        preset = PKH_ACCOUNTS.get(aid)
        accounts.append(
            {
                "id": aid,
                "alias": preset["alias"] if preset else None,
                "branch": preset["branch"] if preset else None,
                "name": row.get("name"),
                "currency": row.get("currency"),
                "timezone": row.get("timezone_name"),
                "account_status": row.get("account_status"),
                "amount_spent": round(float(row.get("amount_spent", 0) or 0) / 100.0, 2),
                "target_cpa": preset["target_cpa"] if preset else None,
                "max_daily_budget": preset["max_daily_budget"] if preset else None,
            }
        )
    return {
        "authenticated_user": me,
        "write_mode_enabled": _allow_write(),
        "max_daily_budget_cap_thb": _max_budget_thb(),
        "accounts": accounts,
    }


def tool_get_account_insights(args: Dict[str, Any]) -> Dict[str, Any]:
    aid = _resolve_account_id(args.get("account_id", ""))
    params = _build_date_params(args.get("date_preset", "today"), args.get("since"), args.get("until"))
    params["fields"] = "spend,impressions,clicks,ctr,inline_link_click_ctr,cpm,frequency,actions"
    acct = _graph_request("GET", aid, {"fields": "id,name,currency,amount_spent"})
    rows = _graph_request("GET", f"{aid}/insights", params).get("data", [])
    kpi = _parse_insight(rows[0] if rows else None)
    preset = PKH_ACCOUNTS.get(aid)
    return {
        "account_id": aid,
        "account_name": acct.get("name"),
        "branch": preset["branch"] if preset else None,
        "currency": acct.get("currency"),
        "target_cpa": preset["target_cpa"] if preset else None,
        "date_filter": _build_date_params(args.get("date_preset", "today"), args.get("since"), args.get("until")),
        "insights": kpi,
    }


def tool_list_campaigns(args: Dict[str, Any]) -> Dict[str, Any]:
    aid = _resolve_account_id(args.get("account_id", ""))
    date_preset = args.get("date_preset", "today")
    status_filter = (args.get("status") or "ALL").upper()
    limit = int(args.get("limit", 50))
    preset = PKH_ACCOUNTS.get(aid, {})
    branch = preset.get("branch", "")
    target_cpa = preset.get("target_cpa")

    camps = _graph_request(
        "GET",
        f"{aid}/campaigns",
        {"fields": "id,name,objective,status,effective_status,daily_budget,lifetime_budget", "limit": limit},
    ).get("data", [])
    adsets_raw = _graph_request(
        "GET",
        f"{aid}/adsets",
        {"fields": "id,name,campaign_id,effective_status,daily_budget,targeting", "limit": 100},
    ).get("data", [])
    adsets_by_camp: Dict[str, List[Dict[str, Any]]] = {}
    for item in adsets_raw:
        adsets_by_camp.setdefault(item.get("campaign_id", ""), []).append(item)

    ins_params = _build_date_params(date_preset, args.get("since"), args.get("until"))
    ins_params.update(
        {
            "level": "campaign",
            "limit": 100,
            "fields": "campaign_id,spend,impressions,clicks,ctr,inline_link_click_ctr,cpm,frequency,actions",
        }
    )
    ins_map = {
        r["campaign_id"]: _parse_insight(r)
        for r in _graph_request("GET", f"{aid}/insights", ins_params).get("data", [])
        if r.get("campaign_id")
    }

    out = []
    for c in camps:
        st = c.get("effective_status", "PAUSED")
        if status_filter != "ALL" and st != status_filter:
            continue
        cid = c["id"]
        adsets = adsets_by_camp.get(cid, [])
        cb = float(c.get("daily_budget") or 0) / 100.0
        if cb == 0 and adsets:
            cb = sum(float(a.get("daily_budget") or 0) / 100.0 for a in adsets if a.get("effective_status") == "ACTIVE")
            if cb == 0:
                cb = sum(float(a.get("daily_budget") or 0) / 100.0 for a in adsets)
        geo_str, is_cw = _fmt_geo(adsets[0].get("targeting") if adsets else None, c.get("name", ""), branch)
        m = ins_map.get(cid, _parse_insight(None))
        flags = []
        if st == "ACTIVE" and is_cw:
            flags.append("ยิงผิดพื้นที่ (ทั้งประเทศ)")
        if st == "ACTIVE" and m["spend"] > 500 and m["lctr"] < 0.75:
            flags.append("แอดเริ่มล้า (Link CTR ต่ำ)")
        if target_cpa and st == "ACTIVE" and m["cmsg"] and m["cmsg"] <= target_cpa * 0.85 and m["msgs"] >= 3:
            flags.append("ตัวทำถูก พร้อมดันงบ")
        out.append(
            {
                "id": cid,
                "name": c.get("name"),
                "objective": c.get("objective"),
                "effective_status": st,
                "daily_budget_thb": round(cb, 2),
                "adset_ids": [a["id"] for a in adsets],
                "geo": geo_str,
                "is_country_wide": is_cw,
                "insights": m,
                "flags": flags,
            }
        )

    out.sort(key=lambda x: (0 if x["effective_status"] == "ACTIVE" else 1, -x["insights"]["spend"]))
    return {"account_id": aid, "branch": branch or None, "count": len(out), "campaigns": out}


def tool_list_adsets(args: Dict[str, Any]) -> Dict[str, Any]:
    aid = _resolve_account_id(args.get("account_id", ""))
    campaign_id = (args.get("campaign_id") or "").strip()
    status_filter = (args.get("status") or "ALL").upper()
    limit = int(args.get("limit", 50))
    path = f"{campaign_id}/adsets" if campaign_id else f"{aid}/adsets"
    rows = _graph_request(
        "GET",
        path,
        {
            "fields": "id,name,campaign_id,status,effective_status,daily_budget,optimization_goal,billing_event,targeting",
            "limit": limit,
        },
    ).get("data", [])

    preset = PKH_ACCOUNTS.get(aid, {})
    branch = preset.get("branch", "")
    adsets = []
    for row in rows:
        st = row.get("effective_status", "PAUSED")
        if status_filter != "ALL" and st != status_filter:
            continue
        targeting = row.get("targeting") or {}
        geo_str, is_cw = _fmt_geo(targeting, row.get("name", ""), branch)
        adsets.append(
            {
                "id": row.get("id"),
                "name": row.get("name"),
                "campaign_id": row.get("campaign_id"),
                "effective_status": st,
                "daily_budget_thb": round(float(row.get("daily_budget") or 0) / 100.0, 2),
                "optimization_goal": row.get("optimization_goal"),
                "geo": geo_str,
                "is_country_wide": is_cw,
                "age_min": targeting.get("age_min"),
                "age_max": targeting.get("age_max"),
                "genders": targeting.get("genders"),
            }
        )
    return {"account_id": aid, "campaign_id": campaign_id or None, "count": len(adsets), "adsets": adsets}


def tool_list_ads(args: Dict[str, Any]) -> Dict[str, Any]:
    aid = _resolve_account_id(args.get("account_id", ""))
    campaign_id = (args.get("campaign_id") or "").strip()
    adset_id = (args.get("adset_id") or "").strip()
    status_filter = (args.get("status") or "ALL").upper()
    date_preset = args.get("date_preset", "last_7d")
    limit = int(args.get("limit", 50))

    if adset_id:
        path = f"{adset_id}/ads"
    elif campaign_id:
        path = f"{campaign_id}/ads"
    else:
        path = f"{aid}/ads"

    ads_raw = _graph_request(
        "GET",
        path,
        {
            "fields": "id,name,campaign_id,adset_id,status,effective_status,creative{id,name,title,body,thumbnail_url}",
            "limit": limit,
        },
    ).get("data", [])

    ins_params = _build_date_params(date_preset, args.get("since"), args.get("until"))
    ins_params.update(
        {
            "level": "ad",
            "limit": 100,
            "fields": "ad_id,spend,impressions,clicks,ctr,inline_link_click_ctr,cpm,frequency,actions",
        }
    )
    ins_map = {
        r["ad_id"]: _parse_insight(r)
        for r in _graph_request("GET", f"{aid}/insights", ins_params).get("data", [])
        if r.get("ad_id")
    }

    out = []
    for ad in ads_raw:
        st = ad.get("effective_status", "PAUSED")
        if status_filter != "ALL" and st != status_filter:
            continue
        ad_id = ad["id"]
        creative = ad.get("creative") or {}
        out.append(
            {
                "id": ad_id,
                "name": ad.get("name"),
                "campaign_id": ad.get("campaign_id"),
                "adset_id": ad.get("adset_id"),
                "effective_status": st,
                "creative": {
                    "id": creative.get("id"),
                    "title": creative.get("title"),
                    "body": (creative.get("body") or "")[:200],
                    "thumbnail_url": creative.get("thumbnail_url"),
                },
                "insights": ins_map.get(ad_id, _parse_insight(None)),
            }
        )
    out.sort(key=lambda x: (0 if x["effective_status"] == "ACTIVE" else 1, -x["insights"]["spend"]))
    return {"account_id": aid, "date_preset": date_preset, "count": len(out), "ads": out}


def tool_get_insights_breakdown(args: Dict[str, Any]) -> Dict[str, Any]:
    aid = _resolve_account_id(args.get("account_id", ""))
    level = args.get("level", "campaign")
    breakdowns = (args.get("breakdowns") or "").strip()
    limit = int(args.get("limit", 100))

    params = _build_date_params(args.get("date_preset", "last_7d"), args.get("since"), args.get("until"))
    fields = ["spend", "impressions", "clicks", "ctr", "inline_link_click_ctr", "cpm", "frequency", "actions"]
    if level == "campaign":
        fields = ["campaign_id", "campaign_name"] + fields
    elif level == "adset":
        fields = ["campaign_name", "adset_id", "adset_name"] + fields
    elif level == "ad":
        fields = ["campaign_name", "adset_name", "ad_id", "ad_name"] + fields

    params["level"] = level
    params["fields"] = ",".join(fields)
    params["limit"] = limit
    if breakdowns:
        params["breakdowns"] = breakdowns

    raw_rows = _graph_request("GET", f"{aid}/insights", params).get("data", [])
    rows = []
    for r in raw_rows:
        entry = {
            k: v
            for k, v in r.items()
            if k
            not in {
                "spend",
                "impressions",
                "clicks",
                "ctr",
                "inline_link_click_ctr",
                "cpm",
                "frequency",
                "actions",
            }
        }
        entry["metrics"] = _parse_insight(r)
        rows.append(entry)
    return {
        "account_id": aid,
        "level": level,
        "breakdowns": breakdowns or None,
        "count": len(rows),
        "rows": rows,
    }


def tool_audit_pkh_accounts(args: Dict[str, Any]) -> Dict[str, Any]:
    bkk_now = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=7)))
    summary = []
    for aid, preset in PKH_ACCOUNTS.items():
        kpis = {}
        for key, dp in [("today", "today"), ("yesterday", "yesterday"), ("d7", "last_7d")]:
            rows = _graph_request(
                "GET",
                f"{aid}/insights",
                {
                    "date_preset": dp,
                    "fields": "spend,impressions,clicks,ctr,inline_link_click_ctr,cpm,frequency,actions",
                },
            ).get("data", [])
            kpis[key] = _parse_insight(rows[0] if rows else None)

        camp_res = tool_list_campaigns({"account_id": aid, "date_preset": "today", "status": "ACTIVE"})
        alerts = []
        if kpis["today"]["cmsg"] and kpis["today"]["cmsg"] > preset["target_cpa"]:
            alerts.append(
                f"CPA วันนี้ ({kpis['today']['cmsg']} บ.) สูงกว่าเป้า ({preset['target_cpa']} บ.)"
            )
        if kpis["today"]["spend"] > preset["max_daily_budget"]:
            alerts.append(
                f"ยอดใช้วันนี้ ({kpis['today']['spend']} บ.) เกินเพดาน ({preset['max_daily_budget']} บ.)"
            )
        for c in camp_res["campaigns"]:
            for fl in c["flags"]:
                alerts.append(f"[{c['name']}] {fl}")

        summary.append(
            {
                "account_id": aid,
                "alias": preset["alias"],
                "branch": preset["branch"],
                "target_cpa_thb": preset["target_cpa"],
                "max_daily_budget_thb": preset["max_daily_budget"],
                "kpis": kpis,
                "active_campaigns_count": camp_res["count"],
                "active_campaigns": camp_res["campaigns"],
                "alerts": alerts,
            }
        )
    return {
        "generated_at_bkk": bkk_now.strftime("%Y-%m-%d %H:%M:%S +07:00"),
        "accounts": summary,
    }


def tool_update_entity_status(args: Dict[str, Any]) -> Dict[str, Any]:
    entity_id = str(args.get("entity_id", "")).strip()
    new_status = str(args.get("status", "")).strip().upper()
    dry_run = bool(args.get("dry_run", True))

    if not entity_id:
        raise ValueError("entity_id is required (campaign, adset, or ad ID).")
    if new_status not in {"ACTIVE", "PAUSED"}:
        raise ValueError("status must be 'ACTIVE' or 'PAUSED'.")
    if not dry_run and not _allow_write():
        raise PermissionError(
            "Write operations are disabled. Set META_MCP_ALLOW_WRITE=true in your MCP config env to execute changes."
        )

    current = _graph_request("GET", entity_id, {"fields": "id,name,status,effective_status"})
    preview = {
        "entity_id": entity_id,
        "name": current.get("name"),
        "current_status": current.get("status"),
        "current_effective_status": current.get("effective_status"),
        "requested_status": new_status,
        "dry_run": dry_run,
    }

    if dry_run:
        preview["message"] = "Dry-run only: no changes applied. Pass dry_run=false (with META_MCP_ALLOW_WRITE=true) to execute."
        return preview

    res = _graph_request("POST", entity_id, form_data={"status": new_status})
    preview["executed"] = True
    preview["api_response"] = res
    return preview


def tool_update_daily_budget(args: Dict[str, Any]) -> Dict[str, Any]:
    entity_id = str(args.get("entity_id", "")).strip()
    budget_thb = float(args.get("daily_budget_thb", 0))
    dry_run = bool(args.get("dry_run", True))

    if not entity_id:
        raise ValueError("entity_id is required (campaign or adset ID).")
    if budget_thb < 40:
        raise ValueError("daily_budget_thb must be at least 40 THB.")

    cap = _max_budget_thb()
    if budget_thb > cap:
        raise ValueError(
            f"Requested daily_budget_thb ({budget_thb:.2f} THB) exceeds safety ceiling ({cap:.2f} THB). "
            "Adjust META_MCP_MAX_DAILY_BUDGET_THB in your MCP config if intentional."
        )
    if not dry_run and not _allow_write():
        raise PermissionError(
            "Write operations are disabled. Set META_MCP_ALLOW_WRITE=true in your MCP config env to execute changes."
        )

    current = _graph_request("GET", entity_id, {"fields": "id,name,status,effective_status,daily_budget"})
    cur_thb = round(float(current.get("daily_budget") or 0) / 100.0, 2)
    minor_units = int(round(budget_thb * 100))

    preview = {
        "entity_id": entity_id,
        "name": current.get("name"),
        "current_daily_budget_thb": cur_thb,
        "requested_daily_budget_thb": round(budget_thb, 2),
        "requested_minor_units": minor_units,
        "safety_cap_thb": cap,
        "dry_run": dry_run,
    }

    if dry_run:
        preview["message"] = "Dry-run only: no changes applied. Pass dry_run=false (with META_MCP_ALLOW_WRITE=true) to execute."
        return preview

    res = _graph_request("POST", entity_id, form_data={"daily_budget": minor_units})
    preview["executed"] = True
    preview["api_response"] = res
    return preview


# ---------------------------------------------------------------------------
# Tool Registry (MCP Schema)
# ---------------------------------------------------------------------------

TOOLS: List[Dict[str, Any]] = [
    {
        "name": "list_ad_accounts",
        "description": "List accessible Meta Ad Accounts along with PKH branch aliases (sukhumvit23, borom97), target CPA, and safety settings.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "limit": {"type": "integer", "description": "Maximum ad accounts to return (default 25).", "default": 25}
            },
        },
    },
    {
        "name": "get_account_insights",
        "description": "Get account-level KPI insights (spend, messaging conversations started, cost/message, depth-2 replies, CTR, Link CTR, CPM, frequency).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "account_id": {
                    "type": "string",
                    "description": "Ad account ID ('act_...') or PKH alias ('sukhumvit23' or 'borom97').",
                },
                "date_preset": {
                    "type": "string",
                    "description": "Meta date_preset: today, yesterday, last_7d, last_14d, last_30d, this_month, last_month.",
                    "default": "today",
                },
                "since": {"type": "string", "description": "Optional start date YYYY-MM-DD (requires until)."},
                "until": {"type": "string", "description": "Optional end date YYYY-MM-DD (requires since)."},
            },
            "required": ["account_id"],
        },
    },
    {
        "name": "list_campaigns",
        "description": "List campaigns for a Meta Ad Account with daily budget, geo targeting summary, KPI insights, and automatic PKH health flags.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "account_id": {"type": "string", "description": "Ad account ID or alias ('sukhumvit23', 'borom97')."},
                "status": {
                    "type": "string",
                    "enum": ["ALL", "ACTIVE", "PAUSED"],
                    "description": "Filter by effective_status (default ALL).",
                    "default": "ALL",
                },
                "date_preset": {"type": "string", "default": "today"},
                "since": {"type": "string", "description": "Optional start date YYYY-MM-DD."},
                "until": {"type": "string", "description": "Optional end date YYYY-MM-DD."},
                "limit": {"type": "integer", "default": 50},
            },
            "required": ["account_id"],
        },
    },
    {
        "name": "list_adsets",
        "description": "List ad sets with daily budget, optimization goal, and geo/age/gender targeting summary.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "account_id": {"type": "string", "description": "Ad account ID or alias ('sukhumvit23', 'borom97')."},
                "campaign_id": {"type": "string", "description": "Optional campaign ID to filter ad sets."},
                "status": {"type": "string", "enum": ["ALL", "ACTIVE", "PAUSED"], "default": "ALL"},
                "limit": {"type": "integer", "default": 50},
            },
            "required": ["account_id"],
        },
    },
    {
        "name": "list_ads",
        "description": "List ads with creative preview (title, body snippet, thumbnail) and performance insights.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "account_id": {"type": "string", "description": "Ad account ID or alias ('sukhumvit23', 'borom97')."},
                "campaign_id": {"type": "string", "description": "Optional campaign ID filter."},
                "adset_id": {"type": "string", "description": "Optional adset ID filter."},
                "status": {"type": "string", "enum": ["ALL", "ACTIVE", "PAUSED"], "default": "ALL"},
                "date_preset": {"type": "string", "default": "last_7d"},
                "since": {"type": "string"},
                "until": {"type": "string"},
                "limit": {"type": "integer", "default": 50},
            },
            "required": ["account_id"],
        },
    },
    {
        "name": "get_insights_breakdown",
        "description": "Run a flexible insights report at account, campaign, adset, or ad level with optional Meta breakdowns (e.g. 'age,gender' or 'publisher_platform,platform_position').",
        "inputSchema": {
            "type": "object",
            "properties": {
                "account_id": {"type": "string", "description": "Ad account ID or alias ('sukhumvit23', 'borom97')."},
                "level": {"type": "string", "enum": ["account", "campaign", "adset", "ad"], "default": "campaign"},
                "date_preset": {"type": "string", "default": "last_7d"},
                "since": {"type": "string"},
                "until": {"type": "string"},
                "breakdowns": {
                    "type": "string",
                    "description": "Optional comma-separated breakdowns: age, gender, publisher_platform, platform_position, region.",
                },
                "limit": {"type": "integer", "default": 100},
            },
            "required": ["account_id"],
        },
    },
    {
        "name": "audit_pkh_accounts",
        "description": "Run a full health audit across both Putana Korea Hair branches (Sukhumvit 23 & Borom 97) for today, yesterday, and last 7 days with CPA/budget/geo alerts.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "update_entity_status",
        "description": "Pause or activate a campaign, adset, or ad. Defaults to dry_run=true. Executing live changes requires dry_run=false AND env META_MCP_ALLOW_WRITE=true.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "entity_id": {"type": "string", "description": "Campaign, AdSet, or Ad ID."},
                "status": {"type": "string", "enum": ["ACTIVE", "PAUSED"]},
                "dry_run": {
                    "type": "boolean",
                    "description": "When true (default), previews the change without modifying Meta Ads.",
                    "default": True,
                },
            },
            "required": ["entity_id", "status"],
        },
    },
    {
        "name": "update_daily_budget",
        "description": "Update daily budget in THB for a campaign or adset with a safety cap (META_MCP_MAX_DAILY_BUDGET_THB). Defaults to dry_run=true; live execution requires dry_run=false AND META_MCP_ALLOW_WRITE=true.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "entity_id": {"type": "string", "description": "Campaign or AdSet ID."},
                "daily_budget_thb": {"type": "number", "description": "New daily budget in Thai Baht (minimum 40 THB)."},
                "dry_run": {
                    "type": "boolean",
                    "description": "When true (default), previews the change without modifying Meta Ads.",
                    "default": True,
                },
            },
            "required": ["entity_id", "daily_budget_thb"],
        },
    },
]

TOOL_HANDLERS = {
    "list_ad_accounts": tool_list_ad_accounts,
    "get_account_insights": tool_get_account_insights,
    "list_campaigns": tool_list_campaigns,
    "list_adsets": tool_list_adsets,
    "list_ads": tool_list_ads,
    "get_insights_breakdown": tool_get_insights_breakdown,
    "audit_pkh_accounts": tool_audit_pkh_accounts,
    "update_entity_status": tool_update_entity_status,
    "update_daily_budget": tool_update_daily_budget,
}


# ---------------------------------------------------------------------------
# MCP JSON-RPC 2.0 Stdio Loop
# ---------------------------------------------------------------------------


def _send(payload: Dict[str, Any]) -> None:
    sys.stdout.write(json.dumps(payload, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def _handle_request(msg: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    req_id = msg.get("id")
    method = msg.get("method", "")
    params = msg.get("params") or {}

    # Notifications have no id and must not receive a response.
    if req_id is None:
        return None

    if method == "initialize":
        client_ver = params.get("protocolVersion", "2025-03-26")
        negotiated = client_ver if client_ver in SUPPORTED_PROTOCOL_VERSIONS else "2025-03-26"
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "protocolVersion": negotiated,
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
            },
        }

    if method == "ping":
        return {"jsonrpc": "2.0", "id": req_id, "result": {}}

    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": TOOLS}}

    if method == "tools/call":
        tool_name = params.get("name", "")
        tool_args = params.get("arguments") or {}
        handler = TOOL_HANDLERS.get(tool_name)
        if not handler:
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32602, "message": f"Unknown tool: {tool_name}"},
            }
        try:
            data = handler(tool_args)
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "content": [{"type": "text", "text": json.dumps(data, ensure_ascii=False, indent=2)}],
                    "isError": False,
                },
            }
        except Exception as exc:
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "content": [{"type": "text", "text": f"Error: {exc}"}],
                    "isError": True,
                },
            }

    return {
        "jsonrpc": "2.0",
        "id": req_id,
        "error": {"code": -32601, "message": f"Method not found: {method}"},
    }


def main() -> None:
    for raw_line in sys.stdin:
        line = raw_line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError as exc:
            _send(
                {
                    "jsonrpc": "2.0",
                    "id": None,
                    "error": {"code": -32700, "message": f"Parse error: {exc}"},
                }
            )
            continue

        if isinstance(msg, dict):
            resp = _handle_request(msg)
            if resp is not None:
                _send(resp)


if __name__ == "__main__":
    main()
