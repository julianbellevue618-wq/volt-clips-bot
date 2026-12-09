#!/usr/bin/env python3
"""
Volt Clips — Multi-Platform 1,000,000+ View Gaming Viral Hunter ($0, Keyless)
- Hunts 1M+ view gaming videos on YouTube (with exact 'Most Replayed' crowd heatmap peaks),
  plus viral VODs & streamer clips on Twitch (GQL) and Kick (v2 API).
- Reads active games & view thresholds from 'Games_And_Rules' tab in Google Sheets.
- Logs fresh multi-platform hits into 'Viral_Radar_Log' and auto-refills 'Clips_Queue'
  with non-duplicate, family/YouTube-safe English hits whenever Ready rows drop low.
"""

import datetime as dt
import json
import os
import re
import shutil
import subprocess
import time
import urllib.parse
import urllib.request
from typing import Dict, List, Optional, Set, Tuple
from zoneinfo import ZoneInfo

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build

SPREADSHEET_ID = os.environ.get("SPREADSHEET_ID", "1qyNMw3qQIJvT8rZU4WJte3QDB1oyOPpSZ34vFEUbtvo")
QUEUE_TAB = os.environ.get("QUEUE_TAB", "Clips_Queue")
RULES_TAB = os.environ.get("RULES_TAB", "Games_And_Rules")
RADAR_TAB = os.environ.get("RADAR_TAB", "Viral_Radar_Log")
MIN_READY_ROWS = int(os.environ.get("MIN_READY_ROWS", "8"))
FORCE_REFILL = os.environ.get("FORCE_REFILL", "false").strip().lower() == "true"
LOCAL_TZ = ZoneInfo("America/Chicago")

SHEETS_SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive.readonly",
]

TWITCH_GQL_URL = "https://gql.twitch.tv/gql"
TWITCH_CLIENT_ID = "kimne78kx3ncx6brgo4mv6wki5h1ko"

UNSAFE_WORDS = (
    "strip", "nude", "naked", "nsfw", "18+", "21+", "onlyfans", "porn", "sex",
    "prostitut", "topless", "gore", "casino", "gambling", "slots",
)
OFFICIAL_MUSIC_CHANNELS = (
    "rockstar games", "playstation", "xbox", "nintendo", "vevo",
)


def get_sheets_credentials() -> Credentials:
    cid = os.environ.get("GOOGLE_CLIENT_ID", "").strip()
    csec = os.environ.get("GOOGLE_CLIENT_SECRET", "").strip()
    rtok = os.environ.get("GOOGLE_REFRESH_TOKEN", "").strip()
    if not (cid and csec and rtok):
        raise RuntimeError("Missing GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET, or GOOGLE_REFRESH_TOKEN.")
    creds = Credentials(
        token=None,
        refresh_token=rtok,
        token_uri="https://oauth2.googleapis.com/token",
        client_id=cid,
        client_secret=csec,
        scopes=SHEETS_SCOPES,
    )
    creds.refresh(Request())
    return creds


def is_english_and_safe(title: str) -> bool:
    if not title or len(title.strip()) < 4:
        return False
    low = title.lower()
    if any(w in low for w in UNSAFE_WORDS):
        return False
    letters = [ch for ch in title if ch.isalpha()]
    if not letters:
        return True
    ascii_letters = sum(1 for ch in letters if ord(ch) < 128)
    return (ascii_letters / len(letters)) >= 0.85


def parse_int_clean(val: str, default: int = 1_000_000) -> int:
    digits = re.sub(r"[^\d]", "", str(val or ""))
    return int(digits) if digits else default


def read_active_game_rules(sheets_svc) -> List[Dict]:
    res = sheets_svc.spreadsheets().values().get(
        spreadsheetId=SPREADSHEET_ID, range=f"{RULES_TAB}!A2:I30"
    ).execute()
    rows = res.get("values", [])
    active: List[Dict] = []
    for row in rows:
        while len(row) < 8:
            row.append("")
        if row[0].strip().upper() not in ("YES", "TRUE", "1", "ON"):
            continue
        game_name = row[1].strip() or "GTA 6"
        twitch_name = row[2].strip() or "Grand Theft Auto VI"
        kick_slug = row[3].strip() or "grand-theft-auto-vi"
        kw_raw = row[4].strip() or f"{game_name} gameplay, {game_name} funny moments, {game_name} reaction"
        keywords = [k.strip() for k in kw_raw.split(",") if k.strip()]
        active.append({
            "game": game_name,
            "twitch_game": twitch_name,
            "kick_slug": kick_slug,
            "keywords": keywords,
            "min_yt_views": parse_int_clean(row[5], 1_000_000),
            "min_stream_reach": parse_int_clean(row[6], 1_000_000),
            "clip_sec": max(24, min(48, parse_int_clean(row[7], 36))),
        })
    if not active:
        active.append({
            "game": "GTA 6",
            "twitch_game": "Grand Theft Auto VI",
            "kick_slug": "grand-theft-auto-vi",
            "keywords": [
                "GTA 6 gameplay moments",
                "GTA 6 funny moments",
                "GTA 6 reaction",
                "GTA 6 police chase",
                "GTA 6 secrets",
            ],
            "min_yt_views": 1_000_000,
            "min_stream_reach": 1_000_000,
            "clip_sec": 36,
        })
    return active


def get_node_js_arg() -> List[str]:
    node_bin = shutil.which("node") or "/usr/bin/node"
    if os.path.exists(node_bin):
        return ["--js-runtimes", f"node:{node_bin}"]
    return []


def hunt_youtube_million_view_hits(rule: Dict, existing_urls: Set[str]) -> List[Dict]:
    game = rule["game"]
    min_views = rule["min_yt_views"]
    clip_len = rule["clip_sec"]
    seen_ids: Set[str] = set()
    shortlist: List[Dict] = []

    for kw in rule["keywords"][:5]:
        cmd = ["yt-dlp", "--flat-playlist", "-J", f"ytsearch22:{kw}"]
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=28)
            data = json.loads(proc.stdout) if proc.stdout else {}
        except Exception as exc:
            print(f"  [YouTube search warning for '{kw}']: {exc}")
            continue

        for entry in data.get("entries") or []:
            vid = (entry.get("id") or "").strip()
            if not vid or vid in seen_ids:
                continue
            url = f"https://www.youtube.com/watch?v={vid}"
            raw_url = entry.get("url") or ""
            if url in existing_urls or "/shorts/" in raw_url:
                continue
            views = int(entry.get("view_count") or 0)
            dur = int(entry.get("duration") or 0)
            title = (entry.get("title") or "").strip()
            channel = (entry.get("channel") or entry.get("uploader") or "Creator").strip()
            if views < min_views or dur < 65 or dur > 7200:
                continue
            if not is_english_and_safe(title):
                continue
            if any(off in channel.lower() for off in OFFICIAL_MUSIC_CHANNELS):
                continue
            seen_ids.add(vid)
            shortlist.append({
                "id": vid,
                "url": url,
                "title": title,
                "creator": "@" + re.sub(r"[^A-Za-z0-9_]", "", channel)[:22],
                "views": views,
                "duration": dur,
            })

    shortlist.sort(key=lambda x: x["views"], reverse=True)
    verified: List[Dict] = []
    js_args = get_node_js_arg()

    for item in shortlist[:8]:
        try:
            cmd = ["yt-dlp", *js_args, "-J", "--no-playlist", item["url"]]
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=28)
            if proc.returncode != 0 or not proc.stdout:
                continue
            meta = json.loads(proc.stdout)
            if int(meta.get("age_limit") or 0) > 0:
                continue
            dur = int(meta.get("duration") or item["duration"])
            hm = meta.get("heatmap") or []
            valid_bins = [
                b for b in hm
                if b.get("start_time", 0) >= 8 and b.get("end_time", 0) <= max(20, dur - 12)
            ]
            if valid_bins:
                peak_bin = max(valid_bins, key=lambda b: b.get("value", 0.0))
                peak_sec = int(peak_bin.get("start_time", 20))
            else:
                peak_sec = min(60, max(12, dur // 4))
            start_s = max(0, peak_sec - 6)
            end_s = min(dur, start_s + clip_len)
            sub_count = meta.get("channel_follower_count") or 0
            sub_label = f"{sub_count:,} Subs" if sub_count else "1M+ Viral Hit"
            verified.append({
                "platform": "YouTube",
                "game": game,
                "url": item["url"],
                "views": int(meta.get("view_count") or item["views"]),
                "views_display": f"{int(meta.get('view_count') or item['views']):,}",
                "reach_display": sub_label,
                "creator": item["creator"],
                "start_sec": start_s,
                "end_sec": end_s,
                "peak_note": f"{start_s}s - {end_s}s (Peak {peak_sec}s)",
                "orig_title": item["title"],
            })
            if len(verified) >= 5:
                break
        except Exception as exc:
            print(f"  [YouTube metadata skip {item['id']}]: {exc}")

    return verified


def hunt_twitch_viral_hits(rule: Dict, existing_urls: Set[str]) -> List[Dict]:
    game = rule["game"]
    tw_game = rule["twitch_game"]
    min_reach = rule["min_stream_reach"]
    results: List[Dict] = []

    query = {
        "query": f"""
        query {{
          game(name: {json.dumps(tw_game)}) {{
            videos(first: 15, sort: VIEWS, languages: ["en"]) {{
              edges {{
                node {{
                  id title viewCount lengthSeconds
                  owner {{ login displayName followers {{ totalCount }} }}
                }}
              }}
            }}
            clipsMonth: clips(first: 25, criteria: {{ period: LAST_MONTH, languages: [EN] }}) {{
              edges {{
                node {{
                  url title viewCount durationSeconds
                  broadcaster {{ login displayName followers {{ totalCount }} }}
                }}
              }}
            }}
            clipsAll: clips(first: 25, criteria: {{ period: ALL_TIME, languages: [EN] }}) {{
              edges {{
                node {{
                  url title viewCount durationSeconds
                  broadcaster {{ login displayName followers {{ totalCount }} }}
                }}
              }}
            }}
          }}
        }}
        """
    }
    headers = {
        "Client-ID": TWITCH_CLIENT_ID,
        "Content-Type": "application/json",
        "User-Agent": "Mozilla/5.0",
    }
    try:
        req = urllib.request.Request(TWITCH_GQL_URL, data=json.dumps(query).encode(), headers=headers)
        with urllib.request.urlopen(req, timeout=18) as resp:
            payload = json.loads(resp.read().decode())
        gnode = ((payload.get("data") or {}).get("game")) or {}

        seen_tw: Set[str] = set()
        clip_edges = (
            ((gnode.get("clipsMonth") or {}).get("edges") or [])
            + ((gnode.get("clipsAll") or {}).get("edges") or [])
        )
        for edge in clip_edges:
            n = edge.get("node") or {}
            curl = (n.get("url") or "").strip()
            if not curl or curl in existing_urls or curl in seen_tw:
                continue
            title = (n.get("title") or "").strip()
            if not is_english_and_safe(title):
                continue
            views = int(n.get("viewCount") or 0)
            dur = int(n.get("durationSeconds") or 30)
            bc = n.get("broadcaster") or {}
            followers = int(((bc.get("followers") or {}).get("totalCount")) or 0)
            disp_name = bc.get("displayName") or bc.get("login") or "Streamer"

            # Keep if clip views >= min_reach OR (1M+ mega-streamer AND >= 50k clip views) OR top >= 250k viral clip
            if views >= min_reach or (followers >= min_reach and views >= 50_000) or views >= 250_000:
                seen_tw.add(curl)
                end_s = min(48, max(15, dur))
                results.append({
                    "platform": "Twitch",
                    "game": game,
                    "url": curl,
                    "views": max(views, followers // 10),
                    "views_display": f"{views:,} ({followers / 1_000_000:.1f}M Streamer)" if followers >= 1_000_000 else f"{views:,} Viral Clip",
                    "reach_display": f"{followers:,} Followers",
                    "creator": "@" + re.sub(r"[^A-Za-z0-9_]", "", disp_name)[:22],
                    "start_sec": 0,
                    "end_sec": end_s,
                    "peak_note": f"0s - {end_s}s Twitch Clip",
                    "orig_title": title,
                })

        for edge in ((gnode.get("videos") or {}).get("edges") or [])[:6]:
            n = edge.get("node") or {}
            vid_id = str(n.get("id") or "").strip()
            vurl = f"https://www.twitch.tv/videos/{vid_id}"
            if not vid_id or vurl in existing_urls or vurl in seen_tw:
                continue
            title = (n.get("title") or "").strip()
            if not is_english_and_safe(title):
                continue
            views = int(n.get("viewCount") or 0)
            length_s = int(n.get("lengthSeconds") or 0)
            owner = n.get("owner") or {}
            followers = int(((owner.get("followers") or {}).get("totalCount")) or 0)
            disp_name = owner.get("displayName") or owner.get("login") or "Streamer"
            if (views >= min_reach or (followers >= min_reach and views >= 350_000)) and length_s >= 300:
                seen_tw.add(vurl)
                mid = min(max(600, length_s // 3), max(600, length_s - 120))
                results.append({
                    "platform": "Twitch VOD",
                    "game": game,
                    "url": vurl,
                    "views": views,
                    "views_display": f"{views:,} VOD ({followers / 1_000_000:.1f}M Streamer)",
                    "reach_display": f"{followers:,} Followers",
                    "creator": "@" + re.sub(r"[^A-Za-z0-9_]", "", disp_name)[:22],
                    "start_sec": mid,
                    "end_sec": mid + rule["clip_sec"],
                    "peak_note": f"{mid}s - {mid + rule['clip_sec']}s Stream Highlight",
                    "orig_title": title,
                })
    except Exception as exc:
        print(f"  [Twitch hunt warning for '{tw_game}']: {exc}")

    results.sort(key=lambda x: x["views"], reverse=True)
    return results[:6]


def hunt_kick_viral_hits(rule: Dict, existing_urls: Set[str]) -> List[Dict]:
    game = rule["game"]
    slug = rule["kick_slug"]
    results: List[Dict] = []
    url = f"https://kick.com/api/v2/categories/{urllib.parse.quote(slug)}/clips?cursor=0&sort=view&time=all"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0", "Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = json.loads(resp.read().decode())
        for clip in (data.get("clips") or []):
            m3u8 = (clip.get("clip_url") or clip.get("video_url") or "").strip()
            if not m3u8 or m3u8 in existing_urls:
                continue
            title = (clip.get("title") or "").strip()
            if not is_english_and_safe(title):
                continue
            views = int(clip.get("views") or clip.get("view_count") or 0)
            dur = int(clip.get("duration") or 32)
            ch = clip.get("channel") or {}
            uname = (ch.get("username") or ch.get("slug") or "KickStreamer").strip()
            if views >= 1_000_000 or views >= 35_000:
                end_s = min(48, max(15, dur))
                results.append({
                    "platform": "Kick",
                    "game": game,
                    "url": m3u8,
                    "views": views,
                    "views_display": f"{views:,} Kick Viral Clip",
                    "reach_display": "Top Kick Category Clip",
                    "creator": "@" + re.sub(r"[^A-Za-z0-9_]", "", uname)[:22],
                    "start_sec": 0,
                    "end_sec": end_s,
                    "peak_note": f"0s - {end_s}s Kick Clip",
                    "orig_title": title,
                })
    except Exception as exc:
        print(f"  [Kick hunt warning for '{slug}']: {exc}")

    results.sort(key=lambda x: x["views"], reverse=True)
    return results[:3]


def build_short_packaging(hit: Dict) -> Tuple[str, str]:
    creator_clean = hit["creator"].lstrip("@")
    game = hit["game"]
    raw = re.sub(r"\s+", " ", hit["orig_title"]).strip()
    game_tag = "#" + re.sub(r"[^a-z0-9]", "", game.lower())

    if len(raw) >= 14 and len(raw) <= 58 and raw.upper() != raw:
        base_title = f"{raw} 💀 {game_tag} #shorts"
    else:
        base_title = f"{creator_clean}'s Craziest {game} Moment Yet 🔥 {game_tag} #shorts"
    if len(base_title) > 95:
        base_title = base_title[:86].rstrip() + " #shorts"

    banner = f"{creator_clean.upper()} IN {game.upper()} ⚡"
    if len(banner) > 28:
        banner = f"PEAK {game.upper()} MOMENT ⚡"
    return base_title, banner


def main() -> None:
    print("=== Volt Clips Multi-Platform 1M+ Viral Hunter ===")
    creds = get_sheets_credentials()
    sheets = build("sheets", "v4", credentials=creds, cache_discovery=False)

    rules = read_active_game_rules(sheets)
    print(f"Active games configured: {[r['game'] for r in rules]}")

    q_res = sheets.spreadsheets().values().get(
        spreadsheetId=SPREADSHEET_ID, range=f"{QUEUE_TAB}!A2:N500"
    ).execute()
    q_rows = q_res.get("values", [])

    existing_urls: Set[str] = set()
    ready_count = 0
    max_num = 0
    for r in q_rows:
        while len(r) < 6:
            r.append("")
        cid = r[0].strip()
        m = re.search(r"(\d+)", cid)
        if m:
            max_num = max(max_num, int(m.group(1)))
        if r[1].strip().lower() == "ready":
            ready_count += 1
        if r[4].strip():
            existing_urls.add(r[4].strip())

    all_discovered: List[Dict] = []
    for rule in rules:
        print(f"Hunting 1M+ hits for {rule['game']} across YouTube, Twitch & Kick...")
        yt_hits = hunt_youtube_million_view_hits(rule, existing_urls)
        tw_hits = hunt_twitch_viral_hits(rule, existing_urls)
        kk_hits = hunt_kick_viral_hits(rule, existing_urls)
        print(f"  Found: {len(yt_hits)} YouTube 1M+, {len(tw_hits)} Twitch, {len(kk_hits)} Kick")

        # Interleave platforms so channel gets a balanced mix of YouTube 1M+ & Live Streamer Clips
        buckets = [yt_hits, tw_hits, kk_hits]
        while any(buckets):
            for b in buckets:
                if b:
                    all_discovered.append(b.pop(0))

    now_ct = dt.datetime.now(LOCAL_TZ).strftime("%Y-%m-%d %I:%M %p CT")

    if all_discovered:
        radar_rows = [[
            "Discovered_At_CT", "Platform", "Game", "Views", "Creator_Followers",
            "Creator", "Most_Replayed_Window", "Original_Title", "Source_URL",
        ]]
        for h in all_discovered[:25]:
            radar_rows.append([
                now_ct, h["platform"], h["game"], h["views_display"], h["reach_display"],
                h["creator"], h["peak_note"], h["orig_title"], h["url"],
            ])
        sheets.spreadsheets().values().clear(
            spreadsheetId=SPREADSHEET_ID, range=f"{RADAR_TAB}!A1:I100"
        ).execute()
        sheets.spreadsheets().values().update(
            spreadsheetId=SPREADSHEET_ID,
            range=f"{RADAR_TAB}!A1",
            valueInputOption="USER_ENTERED",
            body={"values": radar_rows},
        ).execute()
        print(f"Updated {RADAR_TAB} with {len(radar_rows) - 1} viral hits.")

    if ready_count < MIN_READY_ROWS or FORCE_REFILL:
        to_add = [h for h in all_discovered if h["url"] not in existing_urls and h["platform"] != "Twitch VOD"][:8]
        if len(to_add) < 4:
            to_add = [h for h in all_discovered if h["url"] not in existing_urls][:8]
        new_rows = []
        for h in to_add:
            max_num += 1
            short_title, hook_banner = build_short_packaging(h)
            new_rows.append([
                f"VC-{max_num:03d}",
                "Ready",
                h["game"],
                h["platform"],
                h["url"],
                h["views_display"],
                h["creator"],
                str(h["start_sec"]),
                str(h["end_sec"]),
                short_title,
                hook_banner,
                "",
                "",
                "",
            ])
            existing_urls.add(h["url"])

        if new_rows:
            sheets.spreadsheets().values().append(
                spreadsheetId=SPREADSHEET_ID,
                range=f"{QUEUE_TAB}!A:N",
                valueInputOption="USER_ENTERED",
                insertDataOption="INSERT_ROWS",
                body={"values": new_rows},
            ).execute()
            print(f"Appended {len(new_rows)} fresh Ready clips into {QUEUE_TAB}!")
    else:
        print(f"Queue already healthy with {ready_count} Ready clips (threshold={MIN_READY_ROWS}).")


if __name__ == "__main__":
    main()
