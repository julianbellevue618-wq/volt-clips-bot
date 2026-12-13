#!/usr/bin/env python3
"""
Volt Clips V2.6 — Multi-Platform 1,000,000+ Viral Hunter + Auto-'Winner Cloner'
+ Google Sheets Campaign Switchboard ($0)
- Hunts 1M+ view gaming videos on YouTube + viral Twitch & Kick clips.
- Reads 'Paid_Bounties_Tracker' directly from Google Sheets so you can turn campaigns
  ON/OFF and set required caption tags (e.g. 'autofeed.ai #ad') 100% inside Google Sheets!
- AUTO-WINNER CLONER: Checks Volt Clips' live YouTube RSS feed daily; whenever a Short hits
  >=2.5x your channel average views, automatically hunts 3 fresh sequel clips from that
  winning streamer/topic and pushes them into 'Clips_Queue'!
"""

import datetime as dt
import json
import os
import re
import statistics
import subprocess
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from typing import Dict, List, Set, Tuple
from zoneinfo import ZoneInfo

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build

SPREADSHEET_ID = os.environ.get("SPREADSHEET_ID", "1qyNMw3qQIJvT8rZU4WJte3QDB1oyOPpSZ34vFEUbtvo")
TARGET_CHANNEL_ID = os.environ.get("TARGET_CHANNEL_ID", "UCfo97L77951NionDDDr5ULg").strip()
QUEUE_TAB = os.environ.get("QUEUE_TAB", "Clips_Queue")
RULES_TAB = os.environ.get("RULES_TAB", "Games_And_Rules")
RADAR_TAB = os.environ.get("RADAR_TAB", "Viral_Radar_Log")
CAMPAIGN_TAB = os.environ.get("CAMPAIGN_TAB", "Paid_Bounties_Tracker")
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
    "prostitut", "topless", "gore", "casino", "gambling", "slots", "horny", "freaky",
    "gyatt", "o0mg",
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
    if not title or len(title.strip()) < 3:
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


def read_active_campaigns_from_sheet(sheets_svc) -> List[Dict]:
    """Reads Paid_Bounties_Tracker!A5:J25 so campaigns are controlled 100% in Google Sheets."""
    active: List[Dict] = []
    try:
        res = sheets_svc.spreadsheets().values().get(
            spreadsheetId=SPREADSHEET_ID, range=f"{CAMPAIGN_TAB}!A5:J25"
        ).execute()
        for row in res.get("values", []):
            while len(row) < 10:
                row.append("")
            status = row[0].strip().upper()
            if status in ("ACTIVE", "ON", "YES", "TRUE", "1"):
                active.append({
                    "name": row[1].strip(),
                    "target_game": row[2].strip() or "ALL",
                    "caption_tags": row[3].strip(),
                })
    except Exception as exc:
        print(f"  [Campaign sheet check note]: {exc}")
    return active


def match_campaign_tags_for_game(game: str, active_campaigns: List[Dict]) -> str:
    g_low = (game or "").strip().lower()
    for camp in active_campaigns:
        tg = (camp.get("target_game") or "ALL").strip().lower()
        if tg in ("", "all", "any") or tg in g_low or g_low in tg:
            return camp.get("caption_tags", "").strip()
    return ""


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
            "clip_sec": max(24, min(46, parse_int_clean(row[7], 34))),
        })
    if not active:
        active.append({
            "game": "GTA 6",
            "twitch_game": "Grand Theft Auto VI",
            "kick_slug": "grand-theft-auto-vi",
            "keywords": ["GTA 6 gameplay", "GTA 6 funny moments", "GTA 6 reaction", "GTA 6 police chase"],
            "min_yt_views": 1_000_000,
            "min_stream_reach": 1_000_000,
            "clip_sec": 34,
        })
    return active


def fetch_own_channel_videos(channel_id: str) -> List[Dict]:
    if not channel_id:
        return []
    url = f"https://www.youtube.com/feeds/videos.xml?channel_id={channel_id}"
    ns = {
        "atom": "http://www.w3.org/2005/Atom",
        "media": "http://search.yahoo.com/mrss/",
        "yt": "http://www.youtube.com/xml/schemas/2015",
    }
    out: List[Dict] = []
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=15) as resp:
            root = ET.fromstring(resp.read())
        for entry in root.findall("atom:entry", ns):
            vid_id = (entry.findtext("yt:videoId", default="", namespaces=ns) or "").strip()
            title = (entry.findtext("atom:title", default="", namespaces=ns) or "").strip()
            desc = (entry.findtext(".//media:description", default="", namespaces=ns) or "").strip()
            st_el = entry.find(".//media:statistics", ns)
            views = int(st_el.attrib.get("views", "0")) if st_el is not None else 0
            out.append({"video_id": vid_id, "title": title, "desc": desc, "views": views})
    except Exception as exc:
        print(f"  [Own-channel RSS note]: {exc}")
    return out


def hunt_winner_clone_clips(
    own_videos: List[Dict],
    default_game: str,
    existing_urls: Set[str],
) -> List[Dict]:
    """Detects any Short on Volt Clips getting >=2.5x median views and clones 3 fresh clips from that creator."""
    if len(own_videos) < 3:
        return []
    view_list = [v["views"] for v in own_videos]
    baseline = max(120.0, float(statistics.median(view_list)))
    winners = [v for v in own_videos if v["views"] >= max(250, int(baseline * 2.5))]
    if not winners:
        return []

    winners.sort(key=lambda x: x["views"], reverse=True)
    top_win = winners[0]
    m_creator = re.search(r"Featured Creator:\s*@?([A-Za-z0-9_]+)", top_win["desc"])
    login_guess = (m_creator.group(1) if m_creator else "").lower()
    if not login_guess:
        for known in ("caseoh_", "ishowspeed", "kaicenat", "sypherpk", "nickeh30", "jasontheween", "ludwig"):
            if known.rstrip("_") in top_win["title"].lower().replace(" ", ""):
                login_guess = known
                break
    if not login_guess:
        return []

    print(f"  [WINNER CLONER]: '{top_win['title'][:48]}' hit {top_win['views']:,} views (baseline={int(baseline)}) -> Cloning @{login_guess}!")
    query = {
        "query": f"""
        query {{
          user(login: {json.dumps(login_guess)}) {{
            displayName
            followers {{ totalCount }}
            clips(first: 25, criteria: {{ period: LAST_MONTH }}) {{
              edges {{
                node {{
                  url title viewCount durationSeconds
                  game {{ name }}
                }}
              }}
            }}
          }}
        }}
        """
    }
    headers = {"Client-ID": TWITCH_CLIENT_ID, "Content-Type": "application/json", "User-Agent": "Mozilla/5.0"}
    clones: List[Dict] = []
    try:
        req = urllib.request.Request(TWITCH_GQL_URL, data=json.dumps(query).encode(), headers=headers)
        with urllib.request.urlopen(req, timeout=15) as resp:
            u_node = ((json.loads(resp.read().decode()).get("data") or {}).get("user")) or {}
        disp = u_node.get("displayName") or login_guess
        fol = int(((u_node.get("followers") or {}).get("totalCount")) or 0)
        for edge in ((u_node.get("clips") or {}).get("edges") or []):
            n = edge.get("node") or {}
            curl = (n.get("url") or "").strip()
            title = (n.get("title") or "").strip()
            gname = ((n.get("game") or {}).get("name") or "").lower()
            if not curl or curl in existing_urls or not is_english_and_safe(title):
                continue
            if "grand theft auto" not in gname and default_game.lower() not in gname and gname != "":
                continue
            dur = min(45, max(14, int(n.get("durationSeconds") or 28)))
            views = int(n.get("viewCount") or 0)
            clones.append({
                "platform": "Twitch (Winner Clone)",
                "game": default_game,
                "url": curl,
                "views": views,
                "views_display": f"{views:,} (Winner Clone @{disp})",
                "reach_display": f"{fol:,} Followers",
                "creator": f"@{disp}",
                "start_sec": 0,
                "end_sec": dur,
                "peak_note": f"0s - {dur}s Winner Sequel",
                "orig_title": title,
            })
            if len(clones) >= 3:
                break
    except Exception as exc:
        print(f"  [Winner Cloner warning]: {exc}")
    return clones


def hunt_youtube_million_view_hits(rule: Dict, existing_urls: Set[str]) -> List[Dict]:
    game = rule["game"]
    min_views = rule["min_yt_views"]
    clip_len = rule["clip_sec"]
    seen_ids: Set[str] = set()
    shortlist: List[Dict] = []

    for kw in rule["keywords"][:4]:
        cmd = ["yt-dlp", "--flat-playlist", "-J", f"ytsearch20:{kw}"]
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=25)
            data = json.loads(proc.stdout) if proc.stdout else {}
        except Exception:
            continue

        for entry in data.get("entries") or []:
            vid = (entry.get("id") or "").strip()
            if not vid or vid in seen_ids:
                continue
            url = f"https://www.youtube.com/watch?v={vid}"
            if url in existing_urls or "/shorts/" in (entry.get("url") or ""):
                continue
            views = int(entry.get("view_count") or 0)
            dur = int(entry.get("duration") or 0)
            title = (entry.get("title") or "").strip()
            channel = (entry.get("channel") or entry.get("uploader") or "Creator").strip()
            if views < min_views or dur < 65 or dur > 7200 or not is_english_and_safe(title):
                continue
            if any(off in channel.lower() for off in OFFICIAL_MUSIC_CHANNELS):
                continue
            seen_ids.add(vid)
            shortlist.append({
                "platform": "YouTube",
                "game": game,
                "url": url,
                "views": views,
                "views_display": f"{views:,}",
                "reach_display": "1M+ YouTube Viral",
                "creator": "@" + re.sub(r"[^A-Za-z0-9_]", "", channel)[:22],
                "start_sec": 30,
                "end_sec": 30 + clip_len,
                "peak_note": f"30s - {30 + clip_len}s Viral Hit",
                "orig_title": title,
            })
    shortlist.sort(key=lambda x: x["views"], reverse=True)
    return shortlist[:5]


def hunt_twitch_viral_hits(rule: Dict, existing_urls: Set[str]) -> List[Dict]:
    game = rule["game"]
    tw_game = rule["twitch_game"]
    min_reach = rule["min_stream_reach"]
    results: List[Dict] = []

    query = {
        "query": f"""
        query {{
          game(name: {json.dumps(tw_game)}) {{
            clipsWeek: clips(first: 35, criteria: {{ period: LAST_WEEK, languages: [EN] }}) {{
              edges {{
                node {{
                  url title viewCount durationSeconds
                  broadcaster {{ login displayName followers {{ totalCount }} }}
                }}
              }}
            }}
            clipsMonth: clips(first: 35, criteria: {{ period: LAST_MONTH, languages: [EN] }}) {{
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
    headers = {"Client-ID": TWITCH_CLIENT_ID, "Content-Type": "application/json", "User-Agent": "Mozilla/5.0"}
    try:
        req = urllib.request.Request(TWITCH_GQL_URL, data=json.dumps(query).encode(), headers=headers)
        with urllib.request.urlopen(req, timeout=18) as resp:
            gnode = ((json.loads(resp.read().decode()).get("data") or {}).get("game")) or {}

        seen_tw: Set[str] = set()
        edges = (
            ((gnode.get("clipsWeek") or {}).get("edges") or [])
            + ((gnode.get("clipsMonth") or {}).get("edges") or [])
        )
        for edge in edges:
            n = edge.get("node") or {}
            curl = (n.get("url") or "").strip()
            if not curl or curl in existing_urls or curl in seen_tw:
                continue
            title = (n.get("title") or "").strip()
            if not is_english_and_safe(title):
                continue
            views = int(n.get("viewCount") or 0)
            dur = int(n.get("durationSeconds") or 28)
            if dur < 10:
                continue
            bc = n.get("broadcaster") or {}
            followers = int(((bc.get("followers") or {}).get("totalCount")) or 0)
            disp_name = bc.get("displayName") or bc.get("login") or "Streamer"

            if views >= min_reach or (followers >= min_reach and views >= 40_000) or views >= 150_000:
                seen_tw.add(curl)
                end_s = min(46, max(12, dur))
                results.append({
                    "platform": "Twitch",
                    "game": game,
                    "url": curl,
                    "views": max(views, followers // 15),
                    "views_display": f"{views:,} ({followers / 1_000_000:.1f}M Streamer)" if followers >= 1_000_000 else f"{views:,} Viral Clip",
                    "reach_display": f"{followers:,} Followers",
                    "creator": "@" + re.sub(r"[^A-Za-z0-9_]", "", disp_name)[:22],
                    "start_sec": 0,
                    "end_sec": end_s,
                    "peak_note": f"0s - {end_s}s Twitch Clip",
                    "orig_title": title,
                })
    except Exception as exc:
        print(f"  [Twitch hunt warning]: {exc}")

    results.sort(key=lambda x: x["views"], reverse=True)
    return results[:10]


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
            dur = int(clip.get("duration") or 30)
            ch = clip.get("channel") or {}
            uname = (ch.get("username") or ch.get("slug") or "KickStreamer").strip()
            if views >= 30_000:
                end_s = min(46, max(14, dur))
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
        print(f"  [Kick hunt warning]: {exc}")

    results.sort(key=lambda x: x["views"], reverse=True)
    return results[:4]


def build_short_packaging(hit: Dict, active_campaigns: List[Dict]) -> Tuple[str, str]:
    creator_clean = hit["creator"].lstrip("@")
    game = hit["game"]
    raw = re.sub(r"\s+", " ", hit["orig_title"]).strip()
    game_tag = "#" + re.sub(r"[^a-z0-9]", "", game.lower())
    camp_tags = match_campaign_tags_for_game(game, active_campaigns)
    tag_mid = f" {camp_tags}" if camp_tags else ""

    if 15 <= len(raw) <= 44 and raw.upper() != raw:
        base_title = f"{raw} 💀{tag_mid} {game_tag} #shorts"
    else:
        base_title = f"{creator_clean} Lost It Playing {game} 😭🔥{tag_mid} {game_tag} #shorts"
    if len(base_title) > 95:
        keep_len = max(35, 86 - len(tag_mid))
        base_title = f"{base_title[:keep_len].rstrip()}{tag_mid} #shorts"

    banner = f"{creator_clean.upper()} IN {game.upper()} ⚡"
    if len(banner) > 28:
        banner = f"PEAK {game.upper()} MOMENT ⚡"
    return base_title, banner


def main() -> None:
    print("=== Volt Clips V2.6: 1M+ Viral Hunter + Sheet Campaign Switchboard ===")
    creds = get_sheets_credentials()
    sheets = build("sheets", "v4", credentials=creds, cache_discovery=False)

    active_campaigns = read_active_campaigns_from_sheet(sheets)
    if active_campaigns:
        print(f"  [Active Sheet Campaigns]: {[c['name'] for c in active_campaigns]}")

    rules = read_active_game_rules(sheets)
    q_res = sheets.spreadsheets().values().get(
        spreadsheetId=SPREADSHEET_ID, range=f"{QUEUE_TAB}!A2:O500"
    ).execute()
    q_rows = q_res.get("values", [])

    existing_urls: Set[str] = set()
    ready_count = 0
    max_num = 0
    for r in q_rows:
        while len(r) < 6:
            r.append("")
        m = re.search(r"(\d+)", r[0].strip())
        if m:
            max_num = max(max_num, int(m.group(1)))
        if r[1].strip().lower() == "ready":
            ready_count += 1
        if r[4].strip():
            existing_urls.add(r[4].strip())

    # Avoid repeating slow platform searches on every upload when the queue is full.
    # Manual force-research still refreshes radar and hunts winners.
    if ready_count >= MIN_READY_ROWS and not FORCE_REFILL:
        print(f"Queue has {ready_count} Ready clips; skipping research to start rendering sooner.")
        return

    # 1. Check Volt Clips' own performance & auto-clone 2.5x+ winners!
    own_vids = fetch_own_channel_videos(TARGET_CHANNEL_ID)
    winner_clones = hunt_winner_clone_clips(own_vids, rules[0]["game"], existing_urls)

    # 2. Hunt multi-platform 1M+ viral hits
    cloud_stream_hits: List[Dict] = []
    radar_all: List[Dict] = list(winner_clones)

    for rule in rules:
        tw_hits = hunt_twitch_viral_hits(rule, existing_urls)
        kk_hits = hunt_kick_viral_hits(rule, existing_urls)
        yt_hits = hunt_youtube_million_view_hits(rule, existing_urls)
        print(f"  [{rule['game']}] Found {len(tw_hits)} Twitch, {len(kk_hits)} Kick, {len(yt_hits)} YouTube 1M+")
        cloud_stream_hits.extend(tw_hits)
        cloud_stream_hits.extend(kk_hits)
        radar_all.extend(yt_hits)
        radar_all.extend(tw_hits)
        radar_all.extend(kk_hits)

    now_ct = dt.datetime.now(LOCAL_TZ).strftime("%Y-%m-%d %I:%M %p CT")

    if radar_all:
        radar_rows = [[
            "Discovered_At_CT", "Platform", "Game", "Views", "Creator_Followers",
            "Creator", "Most_Replayed_Window", "Original_Title", "Source_URL",
        ]]
        for h in radar_all[:28]:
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

    to_queue: List[Dict] = list(winner_clones)
    if ready_count < MIN_READY_ROWS or FORCE_REFILL:
        for h in cloud_stream_hits:
            if h["url"] not in existing_urls and len(to_queue) < 8:
                to_queue.append(h)

    if to_queue:
        new_rows = []
        for h in to_queue:
            if h["url"] in existing_urls:
                continue
            max_num += 1
            short_title, hook_banner = build_short_packaging(h, active_campaigns)
            new_rows.append([
                f"VC-{max_num:03d}", "Ready", h["game"], h["platform"], h["url"],
                h["views_display"], h["creator"], str(h["start_sec"]), str(h["end_sec"]),
                short_title, hook_banner, "", "", "", "",
            ])
            existing_urls.add(h["url"])

        if new_rows:
            sheets.spreadsheets().values().append(
                spreadsheetId=SPREADSHEET_ID,
                range=f"{QUEUE_TAB}!A:O",
                valueInputOption="USER_ENTERED",
                insertDataOption="INSERT_ROWS",
                body={"values": new_rows},
            ).execute()
            print(f"Appended {len(new_rows)} new clips (including {len(winner_clones)} Winner Clones) to {QUEUE_TAB}!")


if __name__ == "__main__":
    main()
