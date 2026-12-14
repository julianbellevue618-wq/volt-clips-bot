#!/usr/bin/env python3
"""
Volt Clips V2.6 — Monetizable AI-Narrated Clipper + 100% Google-Sheets Campaign Switchboard ($0)
1. GOOGLE SHEETS CAMPAIGN CONTROL ('Paid_Bounties_Tracker' tab):
   - Control EVERYTHING from Google Sheets — never edit GitHub code again!
   - Flip Bot_Status to ACTIVE or OFF, set Required_Caption_Tags (e.g. 'autofeed.ai #ad'),
     paste ANY Watermark_Link + Ending_Promo_Video_Link (Google Drive file link, Drive folder
     link, Dropbox link, or direct URL), and choose Watermark_Position!
2. DAILY SHORTS MODE ('short'):
   - 2.5s '@DailyDoseOfGaming'-style AI Narrator Cold-Open Hook (edge-tts) + OpenCV Facecam Split.
   - Word-accurate faster-whisper Montserrat ExtraBold captions + -14 LUFS audio mastering.
   - Auto-overlays official campaign watermark (PNG/WebP/MOV/MP4) & uncut ending promo video.
3. SUNDAY 8-MINUTE COMPILATION MODE ('compilation') + AUTO-FIRST-COMMENT BOT.
"""

import asyncio
import datetime as dt
import json
import os
import random
import re
import shutil
import subprocess
import time
import urllib.request
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple
from zoneinfo import ZoneInfo

import cv2
import edge_tts
import numpy as np
from faster_whisper import WhisperModel
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload, MediaIoBaseDownload
from PIL import Image, ImageDraw, ImageFont

SPREADSHEET_ID = os.environ.get("SPREADSHEET_ID", "1qyNMw3qQIJvT8rZU4WJte3QDB1oyOPpSZ34vFEUbtvo")
QUEUE_TAB = os.environ.get("QUEUE_TAB", "Clips_Queue")
RADAR_TAB = os.environ.get("RADAR_TAB", "Viral_Radar_Log")
CAMPAIGN_TAB = os.environ.get("CAMPAIGN_TAB", "Paid_Bounties_Tracker")
TARGET_CHANNEL_ID = os.environ.get("TARGET_CHANNEL_ID", "UCHRNZf2z_TCk_Q5R7xiYw6A").strip()
DRIVE_CAMPAIGN_FOLDER_ID = os.environ.get("DRIVE_CAMPAIGN_FOLDER_ID", "1ZZwdIr4FcY0_tpuF0NFlkNVPY6xOriF6").strip()
RUN_MODE = os.environ.get("RUN_MODE", "short").strip().lower()
TIMING_ONLY = os.environ.get("TIMING_ONLY", "false").strip().lower() == "true"

YOUTUBE_PRIVACY = os.environ.get("YOUTUBE_PRIVACY", "public").strip().lower()
if YOUTUBE_PRIVACY not in ("public", "unlisted", "private"):
    YOUTUBE_PRIVACY = "public"

LOCAL_TZ = ZoneInfo("America/Chicago")
WORK_DIR = Path("work_clips")
OUT_DIR = Path("output_clips")
MONTSERRAT_TTF_URL = "https://github.com/JulietaUla/Montserrat/raw/master/fonts/ttf/Montserrat-ExtraBold.ttf"
NARRATOR_VOICE = "en-US-BrianMultilingualNeural"

WORKSPACE_SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive.readonly",
]

PROFANITY_MAP = {
    "fuck": "f***",
    "fucking": "f***ing",
    "fucked": "f***ed",
    "fucker": "f***er",
    "motherfucker": "m***er",
    "shit": "s***",
    "bullshit": "b***s***",
    "bitch": "b****",
    "bitches": "b****es",
    "asshole": "a**hole",
    "nigga": "bro",
    "nigger": "bro",
    "retard": "wild",
    "cunt": "c***",
}

HYPE_WORDS = {
    "WHAT", "NO", "WAY", "BRO", "CRAZY", "INSANE", "DEAD", "WAIT", "LOOK", "OMG",
    "POLICE", "RUN", "STOP", "WTF", "REAL", "MILLION", "GTA", "WIN", "CLUTCH", "HOW",
    "WATCH", "HAPPENED", "SAFE", "SECONDS", "WRONG",
}

HOOK_TEMPLATES = [
    "{creator} thought everything was fine in {game}, until this happened.",
    "Watch how fast {game} caught {creator} completely off guard right here.",
    "Nobody expected this {game} moment to go sideways so fast for {creator}.",
    "Pay close attention to what happens to {creator} in the next few seconds.",
    "{creator} made one tiny mistake in {game}, and instantly regretted it.",
]

DEBATE_COMMENTS = [
    "Be honest — how would you react if this happened to you in {game}? 👇🔥",
    "Rate this {game} moment from 1 to 10 in the comments! 👇⚡",
    "Who is having the funniest {game} streams right now? Drop your pick below 👇🎮",
    "Would you have survived this in {game} or hit reset immediately? 😂👇",
]


def build_creds(refresh_token: str, scopes: List[str]) -> Credentials:
    cid = os.environ.get("GOOGLE_CLIENT_ID", "").strip()
    csec = os.environ.get("GOOGLE_CLIENT_SECRET", "").strip()
    if not (cid and csec and refresh_token):
        raise RuntimeError("Missing Google OAuth credentials in GitHub Secrets.")
    creds = Credentials(
        token=None,
        refresh_token=refresh_token,
        token_uri="https://oauth2.googleapis.com/token",
        client_id=cid,
        client_secret=csec,
        scopes=scopes,
    )
    creds.refresh(Request())
    return creds


def get_verified_youtube_client():
    yt_rtok = os.environ.get("YOUTUBE_REFRESH_TOKEN", "").strip()
    cid = os.environ.get("GOOGLE_CLIENT_ID", "").strip()
    csec = os.environ.get("GOOGLE_CLIENT_SECRET", "").strip()
    if not (yt_rtok and cid and csec):
        raise RuntimeError(
            "SAFETY LOCK: YOUTUBE_REFRESH_TOKEN, GOOGLE_CLIENT_ID, and "
            "GOOGLE_CLIENT_SECRET are required; refusing to upload."
        )
    if not TARGET_CHANNEL_ID:
        raise RuntimeError("SAFETY LOCK: TARGET_CHANNEL_ID is empty; refusing to upload.")

    creds = Credentials(
        token=None,
        refresh_token=yt_rtok,
        token_uri="https://oauth2.googleapis.com/token",
        client_id=cid,
        client_secret=csec,
    )
    creds.refresh(Request())
    yt = build("youtube", "v3", credentials=creds, cache_discovery=False)

    try:
        ch_resp = yt.channels().list(part="snippet", mine=True).execute()
    except Exception as exc:
        raise RuntimeError(
            "SAFETY LOCK: Could not verify the authenticated YouTube channel; refusing to upload."
        ) from exc

    items = ch_resp.get("items") or []
    if len(items) != 1:
        raise RuntimeError(
            f"SAFETY LOCK: Expected exactly one authenticated YouTube channel, found {len(items)}; "
            "refusing to upload until the account is unambiguous."
        )

    actual_id = items[0].get("id", "")
    actual_title = (items[0].get("snippet") or {}).get("title", "Unknown channel")
    print(f"Authenticated YouTube channel: '{actual_title}' ({actual_id})")
    if actual_id != TARGET_CHANNEL_ID:
        raise RuntimeError(
            f"SAFETY LOCK TRIGGERED: Token belongs to '{actual_title}' ({actual_id}), "
            f"not the configured Volt Clips channel ({TARGET_CHANNEL_ID}); refusing to upload."
        )
    return yt


def ensure_montserrat_font() -> Tuple[Path, Path, str]:
    fonts_dir = WORK_DIR / "fonts"
    fonts_dir.mkdir(parents=True, exist_ok=True)
    ttf_path = fonts_dir / "Montserrat-ExtraBold.ttf"
    sys_path = Path("/usr/local/share/fonts/truetype/montserrat/Montserrat-ExtraBold.ttf")
    if sys_path.exists() and sys_path.stat().st_size > 50000:
        shutil.copy2(sys_path, ttf_path)
        return fonts_dir, ttf_path, "Montserrat ExtraBold"
    if not ttf_path.exists():
        req = urllib.request.Request(MONTSERRAT_TTF_URL, headers={"User-Agent": "Mozilla/5.0"})
        ttf_path.write_bytes(urllib.request.urlopen(req, timeout=15).read())
    return fonts_dir, ttf_path, "Montserrat ExtraBold"


def synthesize_tts_file(text: str, mp3_out: Path, rate: str = "+12%") -> float:
    async def _run():
        comm = edge_tts.Communicate(text, voice=NARRATOR_VOICE, rate=rate)
        await comm.save(str(mp3_out))

    asyncio.run(_run())
    proc = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "json", str(mp3_out)],
        capture_output=True, text=True, timeout=10,
    )
    dur = float((json.loads(proc.stdout or "{}").get("format") or {}).get("duration") or 2.6)
    return dur


def probe_media_info(video_path: Path) -> Tuple[float, int, int, bool]:
    cmd = [
        "ffprobe", "-v", "error",
        "-show_entries", "stream=codec_type,width,height,pix_fmt:format=duration",
        "-of", "json", str(video_path),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=15)
    info = json.loads(proc.stdout or "{}")
    streams = info.get("streams") or []
    v_stream = next((s for s in streams if s.get("codec_type") == "video"), {})
    has_audio = any(s.get("codec_type") == "audio" for s in streams)
    w = int(v_stream.get("width") or 1920)
    h = int(v_stream.get("height") or 1080)
    dur = float((info.get("format") or {}).get("duration") or 28.0)
    return dur, w, h, has_audio


def probe_video_pix_fmt(media_path: Path) -> str:
    proc = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=pix_fmt", "-of", "json", str(media_path)],
        capture_output=True, text=True, timeout=10,
    )
    streams = (json.loads(proc.stdout or "{}").get("streams") or [{}])
    return str(streams[0].get("pix_fmt") or "").lower()


def ensure_video_has_audio(video_path: Path) -> None:
    dur, _, _, has_audio = probe_media_info(video_path)
    if has_audio:
        return
    fixed = video_path.with_name(video_path.stem + "_with_aud.mp4")
    subprocess.run(
        [
            "ffmpeg", "-y", "-i", str(video_path),
            "-f", "lavfi", "-i", f"anullsrc=r=48000:cl=stereo:d={max(1.0, dur):.2f}",
            "-c:v", "copy", "-c:a", "aac", "-shortest", str(fixed),
        ],
        capture_output=True, timeout=45,
    )
    if fixed.exists() and fixed.stat().st_size > 50_000:
        shutil.move(str(fixed), str(video_path))


# ==============================================================================
# GOOGLE SHEETS CAMPAIGN CONTROL PANEL + UNIVERSAL LINK / ASSET RESOLVER
# ==============================================================================
def unwrap_sheet_cell_url(raw_cell: str) -> str:
    val = (raw_cell or "").strip()
    m_formula = re.search(r'(?:IMAGE|HYPERLINK)\s*\(\s*"([^"]+)"', val, flags=re.IGNORECASE)
    if m_formula:
        val = m_formula.group(1).strip()
    return val


def parse_asset_reference(raw_ref: str) -> Tuple[str, str]:
    """Classifies any link pasted into Google Sheets as ('folder', id), ('file', id), ('url', url), or ('none', '')."""
    ref = unwrap_sheet_cell_url(raw_ref)
    if not ref:
        return "none", ""
    m_folder = re.search(r"/folders/([A-Za-z0-9_-]{15,})", ref)
    if m_folder:
        return "folder", m_folder.group(1)
    m_file = re.search(r"/file/d/([A-Za-z0-9_-]{15,})", ref)
    if m_file:
        return "file", m_file.group(1)
    if "drive.google.com" in ref or "drive.usercontent.google.com" in ref:
        m_id = re.search(r"[?&]id=([A-Za-z0-9_-]{15,})", ref)
        if m_id:
            return "file", m_id.group(1)
    if re.fullmatch(r"[A-Za-z0-9_-]{20,}", ref):
        return "drive_auto", ref
    if ref.startswith("http://") or ref.startswith("https://"):
        if "dropbox.com/" in ref:
            ref = re.sub(r"([?&])dl=0\b", r"\1dl=1", ref)
            if "dl=1" not in ref:
                ref += ("&dl=1" if "?" in ref else "?dl=1")
        return "url", ref
    return "none", ""


def sniff_and_normalize_ext(file_path: Path, default_ext: str) -> Optional[Path]:
    """Verifies downloaded bytes aren't an HTML login page and sets the true media extension."""
    if not file_path.exists() or file_path.stat().st_size < 256:
        return None
    head = file_path.read_bytes()[:64]
    low_head = head.lstrip().lower()
    if low_head.startswith(b"<!doctype html") or low_head.startswith(b"<html"):
        print("  [Asset Warning]: Link returned an HTML sign-in page! Set Google Drive sharing to 'Anyone with the link' or put it in your own Drive.")
        file_path.unlink(missing_ok=True)
        return None

    ext = default_ext
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        ext = ".png"
    elif head.startswith(b"\xff\xd8\xff"):
        ext = ".jpg"
    elif head.startswith(b"RIFF") and head[8:12] == b"WEBP":
        ext = ".webp"
    elif head.startswith(b"GIF8"):
        ext = ".gif"
    elif head[4:8] == b"ftyp":
        ext = ".mp4"
    elif head.startswith(b"\x1a\x45\xdf\xa3"):
        ext = ".webm"

    if file_path.suffix.lower() != ext.lower():
        renamed = file_path.with_suffix(ext)
        shutil.move(str(file_path), str(renamed))
        return renamed
    return file_path


def download_drive_file_with_fallback(drive_svc, file_id: str, dest_stem: Path, default_ext: str) -> Optional[Path]:
    ext = default_ext
    tmp_dest = dest_stem.with_suffix(ext)
    # 1. Try authenticated Google Drive API first (works for private own files + shared files)
    try:
        meta = drive_svc.files().get(
            fileId=file_id, fields="id,name,mimeType", supportsAllDrives=True
        ).execute()
        orig_ext = Path(meta.get("name") or "").suffix
        if orig_ext:
            ext = orig_ext
            tmp_dest = dest_stem.with_suffix(ext)
        req = drive_svc.files().get_media(fileId=file_id, supportsAllDrives=True)
        with open(tmp_dest, "wb") as fh:
            downloader = MediaIoBaseDownload(fh, req)
            done = False
            while not done:
                _, done = downloader.next_chunk()
        checked = sniff_and_normalize_ext(tmp_dest, ext)
        if checked is not None:
            return checked
    except Exception as exc:
        print(f"  [Drive API fallback to direct public URL for {file_id}]: {exc}")

    # 2. Fallback to public Google Drive direct download URL ('Anyone with the link')
    for pub_url in (
        f"https://drive.usercontent.google.com/download?id={file_id}&export=download&confirm=t",
        f"https://drive.google.com/uc?export=download&id={file_id}",
    ):
        try:
            req = urllib.request.Request(pub_url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=45) as resp:
                tmp_dest.write_bytes(resp.read())
            checked = sniff_and_normalize_ext(tmp_dest, ext)
            if checked is not None:
                return checked
        except Exception:
            continue
    return None


def download_direct_url_asset(url: str, dest_stem: Path, role: str) -> Optional[Path]:
    default_ext = ".png" if role == "watermark" else ".mp4"
    url_path_ext = Path(url.split("?")[0]).suffix.lower()
    if url_path_ext in (".png", ".jpg", ".jpeg", ".webp", ".gif", ".mp4", ".mov", ".webm", ".mkv"):
        default_ext = url_path_ext
    tmp_dest = dest_stem.with_suffix(default_ext)
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=60) as resp:
            tmp_dest.write_bytes(resp.read())
        checked = sniff_and_normalize_ext(tmp_dest, default_ext)
        if checked is not None:
            return checked
    except Exception as exc:
        print(f"  [Direct URL note]: {exc}")

    if role != "watermark":
        # Fallback to yt-dlp for hosted video links
        out_mp4 = dest_stem.with_suffix(".mp4")
        proc = subprocess.run(
            ["yt-dlp", "-f", "best[height<=1920]/best", "--merge-output-format", "mp4", "-o", str(out_mp4), "--force-overwrites", url],
            capture_output=True, text=True, timeout=90,
        )
        if proc.returncode == 0 and out_mp4.exists() and out_mp4.stat().st_size > 20_000:
            return out_mp4
    return None


def pick_file_from_drive_folder(
    drive_svc, folder_id: str, role: str, exclude_id: str = ""
) -> Optional[Tuple[str, str]]:
    try:
        res = drive_svc.files().list(
            q=f"'{folder_id}' in parents and trashed = false",
            fields="files(id, name, mimeType)",
            supportsAllDrives=True,
            includeItemsFromAllDrives=True,
            pageSize=30,
        ).execute()
        files = [
            f for f in (res.get("files") or [])
            if "folder" not in (f.get("mimeType") or "").lower()
            and not (f.get("name") or "").startswith(".")
            and f.get("id") != exclude_id
        ]
    except Exception as exc:
        print(f"  [Drive folder list note]: {exc}")
        return None

    if not files:
        return None

    if role == "watermark":
        # 1st priority: image files or files explicitly named watermark/logo/overlay
        for f in files:
            fn = (f.get("name") or "").lower()
            mm = (f.get("mimeType") or "").lower()
            if mm.startswith("image/") or any(k in fn for k in ("watermark", "logo", "wm", "overlay")):
                return f["id"], f["name"]
        return None

    # role == 'promo': prioritize video files NOT named watermark/wm/overlay
    for f in files:
        fn = (f.get("name") or "").lower()
        mm = (f.get("mimeType") or "").lower()
        is_vid = mm.startswith("video/") or fn.endswith((".mp4", ".mov", ".webm", ".mkv"))
        if is_vid and not any(k in fn for k in ("watermark", "wm", "overlay")):
            return f["id"], f["name"]
    for f in files:
        fn = (f.get("name") or "").lower()
        mm = (f.get("mimeType") or "").lower()
        if mm.startswith("video/") or fn.endswith((".mp4", ".mov", ".webm", ".mkv")):
            return f["id"], f["name"]
    return None


def resolve_campaign_asset(
    drive_svc, raw_ref: str, role: str, camp_dir: Path, exclude_drive_id: str = ""
) -> Tuple[Optional[Path], str]:
    """Resolves a Google Sheets cell (Drive file, Drive folder, Dropbox, or URL) to a local file."""
    kind, target = parse_asset_reference(raw_ref)
    if kind == "none":
        return None, ""

    if kind == "drive_auto":
        try:
            meta = drive_svc.files().get(fileId=target, fields="id,mimeType", supportsAllDrives=True).execute()
            kind = "folder" if meta.get("mimeType") == "application/vnd.google-apps.folder" else "file"
        except Exception:
            kind = "file"

    default_ext = ".png" if role == "watermark" else ".mp4"
    stem = camp_dir / f"sheet_{role}"

    if kind == "folder":
        picked = pick_file_from_drive_folder(drive_svc, target, role, exclude_id=exclude_drive_id)
        if not picked:
            return None, ""
        fid, fname = picked
        path = download_drive_file_with_fallback(drive_svc, fid, stem, Path(fname).suffix or default_ext)
        if path and role == "promo":
            ensure_video_has_audio(path)
        return path, fid

    if kind == "file":
        path = download_drive_file_with_fallback(drive_svc, target, stem, default_ext)
        if path and role == "promo":
            ensure_video_has_audio(path)
        return path, target

    if kind == "url":
        path = download_direct_url_asset(target, stem, role)
        if path and role == "promo":
            ensure_video_has_audio(path)
        return path, ""

    return None, ""


def read_campaigns_from_sheet(sheets_svc) -> Tuple[List[Dict], List[str]]:
    """
    Reads Paid_Bounties_Tracker!A5:J25 from Google Sheets.
    Returns (active_campaigns, deactivated_tag_tokens) so flipping a campaign to OFF immediately
    cleans its old tags out of any already-queued titles too!
    """
    active: List[Dict] = []
    inactive_tokens: List[str] = []
    try:
        res = sheets_svc.spreadsheets().values().get(
            spreadsheetId=SPREADSHEET_ID, range=f"{CAMPAIGN_TAB}!A5:J25",
            valueRenderOption="FORMULA",
        ).execute()
        rows = res.get("values", [])
        for idx, row in enumerate(rows, start=5):
            while len(row) < 10:
                row.append("")
            status = str(row[0]).strip().upper()
            tags_str = str(row[3]).strip()
            if status in ("ACTIVE", "ON", "YES", "TRUE", "1"):
                active.append({
                    "sheet_row": idx,
                    "name": str(row[1]).strip() or "Active Campaign",
                    "target_game": str(row[2]).strip() or "ALL",
                    "caption_tags": tags_str,
                    "watermark_ref": str(row[4]).strip(),
                    "promo_ref": str(row[5]).strip(),
                    "wm_position": str(row[6]).strip().lower() or "top-center",
                    "submit_url": unwrap_sheet_cell_url(str(row[8])),
                })
            elif status in ("OFF", "NO", "FALSE", "PAUSED", "ENDED", "0") and tags_str:
                for tok in tags_str.split():
                    if tok.strip():
                        inactive_tokens.append(tok.strip())
    except Exception as exc:
        print(f"  [Campaign Control tab note]: {exc}")
    return active, inactive_tokens


def find_campaign_for_game(game: str, active_campaigns: List[Dict]) -> Optional[Dict]:
    g_low = (game or "").strip().lower()
    for camp in active_campaigns:
        tg = (camp.get("target_game") or "ALL").strip().lower()
        if tg in ("", "all", "any") or tg in g_low or g_low in tg:
            return camp
    return None


# ==============================================================================
# SOURCE CLIP DOWNLOADER (SUPPORTS TWITCH, KICK, YOUTUBE & GOOGLE DRIVE LINKS!)
# ==============================================================================
def infer_creator_from_url(url: str) -> str:
    m_tw = re.search(r"twitch\.tv/([A-Za-z0-9_]+)", url, flags=re.IGNORECASE)
    if m_tw and m_tw.group(1).lower() not in ("videos", "clip"):
        return f"@{m_tw.group(1)}"
    m_kk = re.search(r"kick\.com/([A-Za-z0-9_]+)", url, flags=re.IGNORECASE)
    if m_kk and m_kk.group(1).lower() not in ("categories", "video"):
        return f"@{m_kk.group(1)}"
    return "@Streamer"


def download_source_clip(
    url: str, start_sec: int, end_sec: int, out_raw: Path, drive_svc=None, max_len: int = 46
) -> bool:
    url = unwrap_sheet_cell_url(url)
    if not url:
        return False

    clip_dur = max(14, min(max_len, end_sec - start_sec if end_sec > start_sec else 32))
    kind, target = parse_asset_reference(url)

    # Support pasting a Google Drive raw MP4 link directly into Clips_Queue!
    if kind == "file" and drive_svc is not None:
        print(f"Downloading source clip from Google Drive file: {target}")
        dl = download_drive_file_with_fallback(drive_svc, target, out_raw.with_suffix(""), ".mp4")
        if dl is None or not dl.exists():
            return False
        if dl != out_raw:
            shutil.move(str(dl), str(out_raw))
        if start_sec > 0 or probe_media_info(out_raw)[0] > max_len + 2:
            trimmed = out_raw.with_name(out_raw.stem + "_trim.mp4")
            subprocess.run(
                ["ffmpeg", "-y", "-ss", str(start_sec), "-t", str(clip_dur), "-i", str(out_raw), "-c", "copy", str(trimmed)],
                capture_output=True, timeout=60,
            )
            if trimmed.exists() and trimmed.stat().st_size > 50_000:
                shutil.move(str(trimmed), str(out_raw))
        ensure_video_has_audio(out_raw)
        return True

    node_bin = shutil.which("node") or "/usr/bin/node"
    js_args = ["--js-runtimes", f"node:{node_bin}"] if os.path.exists(node_bin) else []
    is_direct_clip = ("/clip/" in url) or url.endswith((".m3u8", ".mp4", ".mov")) or ("clips.kick.com" in url)

    if is_direct_clip:
        cmd = [
            "yt-dlp", *js_args,
            "-f", "bestvideo[height<=1080]+bestaudio/best[height<=1080]/best",
            "--merge-output-format", "mp4",
            "-o", str(out_raw),
            "--force-overwrites",
            url,
        ]
    else:
        cmd = [
            "yt-dlp", *js_args,
            "--download-sections", f"*{start_sec}-{start_sec + clip_dur}",
            "--force-keyframes-at-cuts",
            "-f", "bestvideo[height<=1080][ext=mp4]+bestaudio[ext=m4a]/best[height<=1080]/best",
            "--merge-output-format", "mp4",
            "-o", str(out_raw),
            "--force-overwrites",
            url,
        ]

    print(f"Downloading clip: {url}")
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
    if proc.returncode != 0 or not out_raw.exists() or out_raw.stat().st_size < 60_000:
        print(f"  [Download warning]: {proc.stderr[-300:]}")
        return False

    ensure_video_has_audio(out_raw)
    dur, _, _, _ = probe_media_info(out_raw)
    if dur > max_len + 4:
        trimmed = out_raw.with_name(out_raw.stem + "_trim.mp4")
        subprocess.run(
            ["ffmpeg", "-y", "-ss", "0", "-t", str(max_len), "-i", str(out_raw), "-c", "copy", str(trimmed)],
            capture_output=True, timeout=45,
        )
        if trimmed.exists() and trimmed.stat().st_size > 60_000:
            shutil.move(str(trimmed), str(out_raw))
    return True


def detect_corner_facecam(video_path: Path, width: int, height: int) -> Optional[Tuple[int, int, int, int]]:
    if width <= height:
        return None
    cascade_path = cv2.data.haarcascades + "haarcascade_frontalface_default.xml"
    if not os.path.exists(cascade_path):
        return None
    face_cascade = cv2.CascadeClassifier(cascade_path)
    cap = cv2.VideoCapture(str(video_path))
    total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 90)
    corner_hits: List[Tuple[int, int, int, int]] = []

    for idx in np.linspace(5, max(10, total_frames - 10), 5, dtype=int):
        cap.set(cv2.CAP_PROP_POS_FRAMES, int(idx))
        ok, frame = cap.read()
        if not ok or frame is None:
            continue
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        faces = face_cascade.detectMultiScale(gray, scaleFactor=1.15, minNeighbors=5, minSize=(42, 42))
        for (fx, fy, fw, fh) in faces:
            cx = (fx + fw * 0.5) / width
            cy = (fy + fh * 0.5) / height
            rel_size = fw / width
            if 0.04 <= rel_size <= 0.24 and (cx < 0.30 or cx > 0.70) and (cy < 0.42 or cy > 0.58):
                corner_hits.append((fx, fy, fw, fh))
    cap.release()

    if len(corner_hits) < 2:
        return None
    med_x = int(np.median([c[0] for c in corner_hits]))
    med_y = int(np.median([c[1] for c in corner_hits]))
    med_w = int(np.median([c[2] for c in corner_hits]))
    med_h = int(np.median([c[3] for c in corner_hits]))
    crop_h = min(height // 2, max(180, int(med_h * 2.5)))
    crop_w = min(width // 2, int(crop_h * (1080.0 / 600.0)))
    x0 = max(0, min(width - crop_w, med_x + med_w // 2 - crop_w // 2))
    y0 = max(0, min(height - crop_h, med_y + med_h // 2 - crop_h // 2))
    return (x0, y0, crop_w, crop_h)


def sanitize_caption_word(word: str) -> str:
    stripped = word.strip()
    core = re.sub(r"^[^A-Za-z0-9]+|[^A-Za-z0-9]+$", "", stripped).lower()
    if core in PROFANITY_MAP:
        return PROFANITY_MAP[core].upper()
    return stripped.upper()


def format_ass_ts(sec: float) -> str:
    sec = max(0.0, sec)
    h = int(sec // 3600)
    m = int((sec % 3600) // 60)
    s = sec % 60
    return f"{h}:{m:02d}:{s:05.2f}"


def escape_ass_text(txt: str) -> str:
    return txt.replace("\\", "").replace("{", "(").replace("}", ")")


def build_hook_sentence(creator: str, game: str, seed_num: int) -> str:
    clean_creator = re.sub(r"[^A-Za-z0-9 ]", "", creator.lstrip("@")).strip() or "This streamer"
    clean_game = re.sub(r"[^A-Za-z0-9 ]", "", game).strip() or "GTA 6"
    tpl = HOOK_TEMPLATES[seed_num % len(HOOK_TEMPLATES)]
    return tpl.format(creator=clean_creator, game=clean_game)


def log_timing(stage: str, started_at: float) -> None:
    print(f"  [Timing] {stage}: {time.perf_counter() - started_at:.1f}s")


def generate_combined_ass_subtitles(
    video_path: Path,
    ass_path: Path,
    font_family: str,
    hook_text: str,
    hook_dur: float,
    hook_banner: str,
    creator_handle: str,
    total_dur: float,
) -> None:
    wav_path = WORK_DIR / "speech_16k.wav"
    audio_extract_started = time.perf_counter()
    subprocess.run(
        ["ffmpeg", "-y", "-i", str(video_path), "-vn", "-ac", "1", "-ar", "16000", str(wav_path)],
        capture_output=True, timeout=45,
    )
    log_timing("caption audio extraction", audio_extract_started)

    words_timed: List[Tuple[float, float, str]] = []
    hook_words = [w.upper() for w in hook_text.split() if w.strip()]
    if hook_words and hook_dur > 0.5:
        usable = max(0.8, hook_dur - 0.15)
        step = usable / len(hook_words)
        for i, hw in enumerate(hook_words):
            words_timed.append((i * step, (i + 1) * step, hw))

    if wav_path.exists() and wav_path.stat().st_size > 4000:
        whisper_started = time.perf_counter()
        try:
            model = WhisperModel("tiny.en", device="cpu", compute_type="int8")
            segments, _ = model.transcribe(str(wav_path), word_timestamps=True, vad_filter=True)
            for seg in segments:
                for w in (seg.words or []):
                    clean = sanitize_caption_word(w.word)
                    if clean:
                        words_timed.append((float(w.start) + hook_dur, float(w.end) + hook_dur, clean))
        except Exception as exc:
            print(f"  [Whisper note]: {exc}")
        finally:
            log_timing("Whisper model + transcription", whisper_started)

    ass_lines = [
        "[Script Info]",
        "ScriptType: v4.00+",
        "PlayResX: 1080",
        "PlayResY: 1920",
        "WrapStyle: 2",
        "ScaledBorderAndShadow: yes",
        "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, "
        "Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
        "Alignment, MarginL, MarginR, MarginV, Encoding",
        f"Style: CapMain,{font_family},76,&H00FFFFFF,&H0000FFFF,&H00000000,&H90000000,-1,0,0,0,100,100,1,0,1,6.5,3.0,2,70,70,415,1",
        f"Style: TopHook,{font_family},50,&H0000EAFF,&H00FFFFFF,&H00000000,&HB0000000,-1,0,0,0,100,100,1,0,3,16.0,0.0,8,60,60,155,1",
        f"Style: CreditTag,{font_family},34,&H20FFFFFF,&H00FFFFFF,&H00000000,&H80000000,-1,0,0,0,100,100,1,0,1,3.5,1.5,8,60,60,245,1",
        "",
        "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]

    if hook_banner:
        ass_lines.append(
            f"Dialogue: 3,0:00:00.00,{format_ass_ts(min(hook_dur + 2.5, total_dur))},TopHook,,0,0,0,,"
            f"{{\\fad(120,220)}}{escape_ass_text(hook_banner)}"
        )
    if creator_handle:
        ass_lines.append(
            f"Dialogue: 2,0:00:00.00,{format_ass_ts(total_dur)},CreditTag,,0,0,0,,"
            f"Credit: {escape_ass_text(creator_handle)}"
        )

    idx = 0
    while idx < len(words_timed):
        chunk = words_timed[idx: idx + 2]
        if len(chunk) == 2 and (chunk[-1][1] - chunk[0][0]) < 0.42 and (idx + 2) < len(words_timed):
            chunk = words_timed[idx: idx + 3]
        idx += len(chunk)

        c_start = chunk[0][0]
        c_end = max(c_start + 0.20, chunk[-1][1])
        if idx < len(words_timed):
            c_end = min(c_end, words_timed[idx][0])

        is_hook_part = c_start < (hook_dur - 0.05)
        rendered_tokens = []
        for _, _, w_txt in chunk:
            bare = re.sub(r"[^A-Z0-9]", "", w_txt)
            if bare in HYPE_WORDS or "!" in w_txt or "?" in w_txt:
                rendered_tokens.append(f"{{\\c&H0000EAFF&}}{escape_ass_text(w_txt)}{{\\c&H00FFFFFF&}}")
            elif is_hook_part:
                rendered_tokens.append(f"{{\\c&H00FFEA00&}}{escape_ass_text(w_txt)}{{\\c&H00FFFFFF&}}")
            else:
                rendered_tokens.append(escape_ass_text(w_txt))

        pop_fx = "{\\fscx86\\fscy86\\t(0,75,\\fscx104\\fscy104)\\t(75,130,\\fscx100\\fscy100)}"
        ass_lines.append(
            f"Dialogue: 4,{format_ass_ts(c_start)},{format_ass_ts(c_end)},CapMain,,0,0,0,,"
            f"{pop_fx}{' '.join(rendered_tokens)}"
        )

    ass_path.write_text("\n".join(ass_lines), encoding="utf-8")


def build_watermark_filter(
    watermark_path: Path, input_idx: int, base_label: str, out_label: str, wm_position: str
) -> List[str]:
    """
    Auto-adapts to ANY campaign watermark format without distorting proportions:
    - 9:16 full-frame transparent PNG / green-screen / black-screen MP4 template -> 1080x1920 at 0:0
    - Cropped horizontal/square logo PNG/WebP/MOV -> undistorted aspect ratio at chosen position
    """
    wm_is_vid = watermark_path.suffix.lower() in (".mp4", ".mov", ".webm", ".mkv")
    if wm_is_vid:
        _, wm_w, wm_h, _ = probe_media_info(watermark_path)
        pix_fmt = probe_video_pix_fmt(watermark_path)
        has_alpha = "a" in pix_fmt
    else:
        with Image.open(watermark_path) as im:
            wm_w, wm_h = im.size
        has_alpha = True

    key_filter = ""
    if wm_is_vid and not has_alpha:
        cap = cv2.VideoCapture(str(watermark_path))
        ok, frame = cap.read()
        cap.release()
        if ok and frame is not None:
            b, g, r = [int(x) for x in frame[2, 2]]
            if g > 170 and r < 85 and b < 85:
                key_filter = ",colorkey=0x00FF00:0.26:0.10"
            elif r < 16 and g < 16 and b < 16:
                key_filter = ",colorkey=0x000000:0.10:0.08"

    is_fullscreen_template = (wm_h > wm_w * 1.4) and (wm_w >= 640)
    if is_fullscreen_template:
        scale_expr = f"scale=1080:1920{key_filter},format=rgba"
        xy_expr = "0:0"
    else:
        scale_expr = (
            f"scale=-2:165{key_filter},format=rgba"
            if wm_h >= wm_w * 0.75
            else f"scale=340:-2{key_filter},format=rgba"
        )
        pos_map = {
            "top-right": "W-w-36:65",
            "top-left": "36:65",
            "bottom-center": "(W-w)/2:1535",
            "bottom": "(W-w)/2:1535",
            "bottom-right": "W-w-36:1535",
            "top-center": "(W-w)/2:300",
            "center": "(W-w)/2:300",
        }
        xy_expr = pos_map.get(wm_position, "(W-w)/2:300")

    return [
        f"[{input_idx}:v]{scale_expr}[wm]",
        f"[{base_label}][wm]overlay={xy_expr}:shortest=1:format=auto,fps=30,setsar=1,format=yuv420p[{out_label}]",
    ]


def render_monetizable_short(
    raw_mp4: Path,
    final_mp4: Path,
    hook_banner: str,
    creator_handle: str,
    game: str,
    seed_num: int,
    watermark_path: Optional[Path] = None,
    promo_end_path: Optional[Path] = None,
    wm_position: str = "top-center",
) -> bool:
    dur, w, h, _ = probe_media_info(raw_mp4)
    fonts_dir, _, font_family = ensure_montserrat_font()

    hook_sentence = build_hook_sentence(creator_handle, game, seed_num)
    hook_mp3 = WORK_DIR / f"hook_{seed_num}.mp3"
    tts_started = time.perf_counter()
    vo_dur = synthesize_tts_file(hook_sentence, hook_mp3, rate="+13%")
    log_timing("narration synthesis", tts_started)
    hook_dur = round(min(3.6, max(2.1, vo_dur + 0.16)), 2)
    src_slice = round(min(max(0.8, dur * 0.4), hook_dur * 0.55), 2)
    slow_factor = round(hook_dur / max(0.5, src_slice), 2)
    gta_total_dur = dur + hook_dur

    ass_path = WORK_DIR / f"captions_{seed_num}.ass"
    captions_started = time.perf_counter()
    generate_combined_ass_subtitles(
        raw_mp4, ass_path, font_family, hook_sentence, hook_dur, hook_banner, creator_handle, gta_total_dur
    )
    log_timing("caption generation total", captions_started)

    face_box = detect_corner_facecam(raw_mp4, w, h)
    ass_esc = str(ass_path.resolve()).replace("\\", "/").replace(":", "\\:")
    fdir_esc = str(fonts_dir.resolve()).replace("\\", "/").replace(":", "\\:")
    sub_filter = f"subtitles='{ass_esc}':fontsdir='{fdir_esc}'"

    if h > w:
        base_v = "[0:v]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,fps=30,setsar=1"
    elif face_box is not None:
        fx, fy, fw, fh = face_box
        base_v = (
            f"[0:v]split=2[cam_in][game_in];"
            f"[cam_in]crop={fw}:{fh}:{fx}:{fy},scale=1080:600:force_original_aspect_ratio=increase,crop=1080:600,"
            f"drawbox=x=0:y=594:w=1080:h=6:color=0x00EAFF@0.95:t=fill[top];"
            f"[game_in]scale=2348:1320:force_original_aspect_ratio=increase,crop=1080:1320[bot];"
            f"[top][bot]vstack=inputs=2,fps=30,setsar=1"
        )
    else:
        base_v = (
            "[0:v]split=2[bg_in][fg_in];"
            "[bg_in]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,"
            "boxblur=28:4,eq=brightness=-0.22:saturation=1.25[bg];"
            "[fg_in]scale=1580:-2,crop=1080:min(ih\\,1320)[fg];"
            "[bg][fg]overlay=(W-w)/2:(H-h)/2,fps=30,setsar=1"
        )

    input_args = ["-i", str(raw_mp4), "-i", str(hook_mp3)]
    next_in_idx = 2

    vf_parts = [
        f"{base_v},split=2[v_for_hook][v_for_main]",
        f"[v_for_hook]trim=0:{src_slice},setpts={slow_factor}*PTS,scale=1156:2055,crop=1080:1920,"
        f"eq=contrast=1.08:saturation=1.15,trim=0:{hook_dur},setpts=PTS-STARTPTS,fps=30,setsar=1[vhook]",
        "[v_for_main]setpts=PTS-STARTPTS,fps=30,setsar=1[vmain]",
        "[0:a]aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo,asplit=2[a_raw_hook][a_raw_main]",
        f"[a_raw_hook]atrim=0:{hook_dur},asetpts=PTS-STARTPTS,volume=0.14[ahook_bg]",
        f"[1:a]aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo,apad=whole_dur={hook_dur},"
        f"atrim=0:{hook_dur},asetpts=PTS-STARTPTS,volume=1.40[ahook_vo]",
        "[ahook_bg][ahook_vo]amix=inputs=2:duration=first:dropout_transition=0,"
        "aformat=sample_fmts=fltp:channel_layouts=stereo[ahook]",
        "[a_raw_main]loudnorm=I=-14:TP=-1.5:LRA=11,aresample=48000,"
        "aformat=sample_fmts=fltp:channel_layouts=stereo,asetpts=PTS-STARTPTS[amain]",
        "[vhook][ahook][vmain][amain]concat=n=2:v=1:a=1[vcat][agta]",
        f"[vcat]{sub_filter},fps=30,setsar=1[vgta_sub]",
    ]

    cur_v_label = "vgta_sub"
    if watermark_path is not None and watermark_path.exists():
        wm_is_vid = watermark_path.suffix.lower() in (".mp4", ".mov", ".webm", ".mkv")
        if wm_is_vid:
            input_args += ["-stream_loop", "-1", "-t", f"{gta_total_dur + 1.0:.2f}", "-i", str(watermark_path)]
        else:
            input_args += ["-loop", "1", "-t", f"{gta_total_dur + 1.0:.2f}", "-i", str(watermark_path)]
        vf_parts.extend(
            build_watermark_filter(watermark_path, next_in_idx, cur_v_label, "vgta_wm", wm_position)
        )
        cur_v_label = "vgta_wm"
        next_in_idx += 1

    if promo_end_path is not None and promo_end_path.exists():
        input_args += ["-i", str(promo_end_path)]
        vf_parts.append(f"[{cur_v_label}]format=yuv420p,fps=30,setsar=1,setpts=PTS-STARTPTS[vgta_ready]")
        vf_parts.append(
            f"[{next_in_idx}:v]scale=1080:1920:force_original_aspect_ratio=decrease,"
            f"pad=1080:1920:(ow-iw)/2:(oh-ih)/2:black,fps=30,setsar=1,setpts=PTS-STARTPTS,format=yuv420p[vpromo]"
        )
        vf_parts.append(
            f"[{next_in_idx}:a]aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo,asetpts=PTS-STARTPTS[apromo]"
        )
        vf_parts.append("[vgta_ready][agta][vpromo][apromo]concat=n=2:v=1:a=1[vout][aout]")
    else:
        vf_parts.append(f"[{cur_v_label}]format=yuv420p[vout]")
        vf_parts.append("[agta]anull[aout]")

    cmd = [
        "ffmpeg", "-y", *input_args,
        "-filter_complex", ";".join(vf_parts),
        "-map", "[vout]", "-map", "[aout]",
        "-c:v", "libx264", "-preset", "fast", "-crf", "20", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart",
        str(final_mp4),
    ]
    ffmpeg_started = time.perf_counter()
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
    finally:
        log_timing("FFmpeg final render", ffmpeg_started)
    if proc.returncode != 0 or not final_mp4.exists() or final_mp4.stat().st_size < 100_000:
        print(f"  [FFmpeg Short render error]: {proc.stderr[-500:]}")
        return False
    return True


def post_first_debate_comment(yt_svc, video_id: str, game: str) -> None:
    comment_txt = random.choice(DEBATE_COMMENTS).format(game=game or "GTA 6")
    try:
        yt_svc.commentThreads().insert(
            part="snippet",
            body={
                "snippet": {
                    "videoId": video_id,
                    "topLevelComment": {"snippet": {"textOriginal": comment_txt}},
                }
            },
        ).execute()
        print(f"  [Auto-Comment Posted!]: {comment_txt}")
    except Exception as exc:
        print(
            f"  [Auto-Comment skipped — add 'youtube.force-ssl' scope in OAuth Playground to unlock comments]: {exc}"
        )


def draw_countdown_card_png(
    dest_png: Path,
    ttf_path: Path,
    rank_num: int,
    creator: str,
    headline: str,
    size: Tuple[int, int] = (1920, 1080),
) -> None:
    w, h = size
    img = Image.new("RGB", (w, h), (9, 13, 24))
    dr = ImageDraw.Draw(img)
    dr.rectangle([48, 48, w - 48, h - 48], outline=(0, 234, 255), width=8)
    dr.rectangle([68, 68, w - 68, h - 68], outline=(124, 58, 237), width=4)

    try:
        f_big = ImageFont.truetype(str(ttf_path), int(h * 0.22))
        f_med = ImageFont.truetype(str(ttf_path), int(h * 0.062))
        f_sub = ImageFont.truetype(str(ttf_path), int(h * 0.042))
    except Exception:
        f_big = f_med = f_sub = ImageFont.load_default()

    rank_str = f"#{rank_num}" if rank_num > 0 else "VOLT CLIPS ⚡"
    dr.text((w // 2, int(h * 0.34)), rank_str, font=f_big, fill=(250, 204, 21), anchor="mm")
    dr.text((w // 2, int(h * 0.58)), creator.upper()[:28], font=f_med, fill=(0, 234, 255), anchor="mm")
    dr.text((w // 2, int(h * 0.72)), headline[:54].upper(), font=f_sub, fill=(248, 250, 252), anchor="mm")
    img.save(dest_png)


def run_sunday_compilation(sheets, drive, yt_svc) -> None:
    print("=== Building 8+ Minute 16:9 Monetizable Countdown Compilation ===")
    _, ttf_path, _ = ensure_montserrat_font()

    q_res = sheets.spreadsheets().values().get(
        spreadsheetId=SPREADSHEET_ID, range=f"{QUEUE_TAB}!A2:O200"
    ).execute()
    r_res = sheets.spreadsheets().values().get(
        spreadsheetId=SPREADSHEET_ID, range=f"{RADAR_TAB}!A2:I80"
    ).execute()

    candidates: List[Dict] = []
    seen_urls: Set[str] = set()

    for r in q_res.get("values", []):
        while len(r) < 11:
            r.append("")
        u = r[4].strip()
        if u and u not in seen_urls and ("twitch.tv" in u or "kick.com" in u or "drive.google.com" in u):
            seen_urls.add(u)
            candidates.append({
                "game": r[2].strip() or "GTA 6",
                "url": u,
                "creator": r[6].strip() or "@Streamer",
                "start": int(re.sub(r"[^\d]", "", r[7]) or "0"),
                "end": int(re.sub(r"[^\d]", "", r[8]) or "32"),
                "title": re.sub(r"#\S+", "", r[9]).strip() or "Insane GTA 6 Moment",
            })

    for r in r_res.get("values", []):
        while len(r) < 9:
            r.append("")
        u = r[8].strip()
        if u and u not in seen_urls and ("twitch.tv" in u or "kick.com" in u):
            seen_urls.add(u)
            candidates.append({
                "game": r[2].strip() or "GTA 6",
                "url": u,
                "creator": r[5].strip() or "@Streamer",
                "start": 0,
                "end": 32,
                "title": r[7].strip() or "Viral Stream Reaction",
            })

    comp_dir = WORK_DIR / "compilation"
    comp_dir.mkdir(parents=True, exist_ok=True)

    downloaded: List[Tuple[Dict, Path, float]] = []
    total_clip_secs = 0.0
    for idx, cand in enumerate(candidates[:24]):
        raw_p = comp_dir / f"raw_{idx:02d}.mp4"
        if download_source_clip(cand["url"], cand["start"], cand["end"], raw_p, drive_svc=drive, max_len=45):
            cdur, _, _, _ = probe_media_info(raw_p)
            downloaded.append((cand, raw_p, cdur))
            total_clip_secs += (cdur + 4.5)
            if total_clip_secs >= 505.0 and len(downloaded) >= 10:
                break

    if len(downloaded) < 4:
        raise RuntimeError("Not enough downloadable clips available yet for full compilation.")

    segments_list: List[Path] = []
    intro_png = comp_dir / "open_card.png"
    draw_countdown_card_png(intro_png, ttf_path, 0, "TOP GTA 6 VIRAL MOMENTS", "WEEKLY STREAMER COUNTDOWN")
    intro_mp3 = comp_dir / "open_vo.mp3"
    synthesize_tts_file(
        f"Welcome back to Volt Clips! Here are the top {len(downloaded)} craziest GTA 6 streamer moments of the week. "
        "Watch all the way to number one, and comment which reaction made you laugh the hardest!",
        intro_mp3, rate="+10%",
    )
    intro_seg = comp_dir / "seg_000_open.mp4"
    subprocess.run(
        [
            "ffmpeg", "-y", "-loop", "1", "-i", str(intro_png), "-i", str(intro_mp3),
            "-vf", "scale=1920:1080,fps=30,setsar=1,format=yuv420p",
            "-af", "aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo",
            "-c:v", "libx264", "-preset", "fast", "-crf", "21",
            "-c:a", "aac", "-b:a", "192k", "-shortest", str(intro_seg),
        ],
        check=True, capture_output=True, timeout=60,
    )
    segments_list.append(intro_seg)

    total_n = len(downloaded)
    for i, (cand, raw_p, _) in enumerate(downloaded):
        rank = total_n - i
        c_png = comp_dir / f"card_{rank:02d}.png"
        clean_creator = re.sub(r"[^A-Za-z0-9_ ]", "", cand["creator"].lstrip("@")).strip() or "Streamer"
        draw_countdown_card_png(c_png, ttf_path, rank, f"@{clean_creator}", cand["title"])

        c_mp3 = comp_dir / f"vo_{rank:02d}.mp3"
        vo_line = (
            f"Coming in at number {rank}, watch what happened on {clean_creator}'s GTA 6 stream."
            if rank > 1
            else f"And finally at number one, {clean_creator} delivered the wildest GTA 6 moment of the entire week."
        )
        synthesize_tts_file(vo_line, c_mp3, rate="+11%")

        seg_card = comp_dir / f"seg_{i:02d}_a_card.mp4"
        subprocess.run(
            [
                "ffmpeg", "-y", "-loop", "1", "-i", str(c_png), "-i", str(c_mp3),
                "-vf", "scale=1920:1080,fps=30,setsar=1,format=yuv420p",
                "-af", "aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo",
                "-c:v", "libx264", "-preset", "fast", "-crf", "21",
                "-c:a", "aac", "-b:a", "192k", "-shortest", str(seg_card),
            ],
            check=True, capture_output=True, timeout=60,
        )
        segments_list.append(seg_card)

        seg_clip = comp_dir / f"seg_{i:02d}_b_clip.mp4"
        subprocess.run(
            [
                "ffmpeg", "-y", "-i", str(raw_p),
                "-vf", "scale=1920:1080:force_original_aspect_ratio=decrease,"
                       "pad=1920:1080:(ow-iw)/2:(oh-ih)/2:black,fps=30,setsar=1,format=yuv420p",
                "-af", "loudnorm=I=-14:TP=-1.5:LRA=11,aresample=48000,"
                       "aformat=sample_fmts=fltp:channel_layouts=stereo",
                "-c:v", "libx264", "-preset", "fast", "-crf", "21",
                "-c:a", "aac", "-b:a", "192k", str(seg_clip),
            ],
            check=True, capture_output=True, timeout=180,
        )
        segments_list.append(seg_clip)

    cur_total = sum(probe_media_info(p)[0] for p in segments_list)
    if cur_total < 490.0:
        outro_png = comp_dir / "outro_card.png"
        draw_countdown_card_png(outro_png, ttf_path, 0, "SUBSCRIBE TO VOLT CLIPS", "NEW GTA 6 HIGHLIGHTS EVERY DAY!")
        outro_mp3 = comp_dir / "outro_vo.mp3"
        synthesize_tts_file(
            "Thanks for watching this week's GTA 6 viral countdown on Volt Clips! "
            "Make sure to hit subscribe and drop your favorite clip number down in the comments!",
            outro_mp3, rate="+8%",
        )
        outro_seg = comp_dir / "seg_999_outro.mp4"
        subprocess.run(
            [
                "ffmpeg", "-y", "-loop", "1", "-i", str(outro_png), "-i", str(outro_mp3),
                "-vf", "scale=1920:1080,fps=30,setsar=1,format=yuv420p",
                "-af", "aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo",
                "-c:v", "libx264", "-preset", "fast", "-crf", "21",
                "-c:a", "aac", "-b:a", "192k", "-shortest", str(outro_seg),
            ],
            check=True, capture_output=True, timeout=60,
        )
        segments_list.append(outro_seg)
        idx_bonus = 0
        while sum(probe_media_info(p)[0] for p in segments_list) < 492.0 and idx_bonus < len(downloaded):
            segments_list.append(comp_dir / f"seg_{idx_bonus:02d}_b_clip.mp4")
            idx_bonus += 1

    concat_txt = comp_dir / "concat_list.txt"
    concat_txt.write_text("\n".join(f"file '{p.resolve()}'" for p in segments_list) + "\n", encoding="utf-8")
    final_comp = OUT_DIR / "sunday_gta6_compilation.mp4"
    subprocess.run(
        [
            "ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(concat_txt),
            "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2",
            "-movflags", "+faststart", str(final_comp),
        ],
        check=True, capture_output=True, timeout=180,
    )

    comp_dur, _, _, _ = probe_media_info(final_comp)
    print(f"Rendered 16:9 Compilation: {comp_dur / 60.0:.2f} minutes ({final_comp.stat().st_size // 1_000_000} MB)")

    thumb_png = OUT_DIR / "comp_thumb.png"
    draw_countdown_card_png(
        thumb_png, ttf_path, total_n, "CRAZIEST GTA 6 MOMENTS", "STREAMER REACTIONS COUNTDOWN", size=(1280, 720)
    )

    week_str = dt.datetime.now(LOCAL_TZ).strftime("%b %d")
    comp_title = f"Top {total_n} Craziest GTA 6 Streamer Moments of the Week ({week_str}) 🔥"
    creators_credited = ", ".join(sorted({c["creator"] for c, _, _ in downloaded}))
    body = {
        "snippet": {
            "title": comp_title[:98],
            "description": (
                f"{comp_title}\n\n"
                f"Featuring commentary & highlights from: {creators_credited}\n\n"
                "Which clip deserved the #1 spot this week? Let us know in the comments! ⚡\n\n"
                "#gta6 #gaming #twitchclips #gamingmoments #voltclips"
            ),
            "tags": ["GTA 6", "GTA 6 funny moments", "GTA 6 streamer reactions", "gaming compilation", "Volt Clips"],
            "categoryId": "20",
        },
        "status": {"privacyStatus": YOUTUBE_PRIVACY, "selfDeclaredMadeForKids": False},
    }
    media = MediaFileUpload(str(final_comp), mimetype="video/mp4", resumable=True, chunksize=8 * 1024 * 1024)
    req = yt_svc.videos().insert(part="snippet,status", body=body, media_body=media)
    resp = None
    while resp is None:
        _, resp = req.next_chunk()
    vid_id = resp["id"]
    vid_url = f"https://www.youtube.com/watch?v={vid_id}"
    print(f"Uploaded 8+ Min Compilation: {vid_url}")

    try:
        yt_svc.thumbnails().set(
            videoId=vid_id, media_body=MediaFileUpload(str(thumb_png), mimetype="image/png")
        ).execute()
    except Exception as exc:
        print(f"  [Thumbnail note — verify phone in YouTube Studio if skipped]: {exc}")

    post_first_debate_comment(yt_svc, vid_id, "GTA 6")


def format_caption_for_campaign(
    raw_title: str, active_campaign: Optional[Dict], inactive_tokens: List[str]
) -> Tuple[str, Optional[str]]:
    """
    Applies active Google-Sheet campaign tags to Short title + top of description,
    and removes tags from any campaign that was turned OFF in Google Sheets!
    """
    title_work = re.sub(r"\s*#shorts\b", "", raw_title.strip(), flags=re.IGNORECASE).strip()

    active_tag_str = (active_campaign or {}).get("caption_tags", "").strip()
    active_toks_low = {t.lower() for t in active_tag_str.split() if t.strip()}

    # Strip tokens belonging to campaigns switched OFF in Paid_Bounties_Tracker
    for dead_tok in inactive_tokens:
        if dead_tok.lower() not in active_toks_low:
            title_work = re.sub(rf"(?<!\S){re.escape(dead_tok)}(?!\S)", "", title_work, flags=re.IGNORECASE)
    title_work = re.sub(r"\s{2,}", " ", title_work).strip()

    promo_top_line: Optional[str] = None
    if active_tag_str:
        missing_toks = [
            tok for tok in active_tag_str.split()
            if tok.strip() and tok.lower() not in title_work.lower()
        ]
        if missing_toks:
            suffix_add = " " + " ".join(missing_toks)
            max_base = max(30, 89 - len(suffix_add))
            title_work = f"{title_work[:max_base].rstrip()}{suffix_add}"

        # Build clickable top description line if a website domain is present (e.g. autofeed.ai)
        m_domain = re.search(r"\b([a-z0-9-]+\.(?:ai|com|gg|io|co|net|app|tv))\b", active_tag_str, flags=re.IGNORECASE)
        if m_domain:
            dom = m_domain.group(1)
            promo_top_line = f"Check out https://{dom} — {active_tag_str}"
        else:
            promo_top_line = active_tag_str

    final_title = f"{title_work[:90].rstrip()} #shorts"
    return final_title, promo_top_line


def upload_short_to_youtube(
    yt_svc,
    video_path: Path,
    title: str,
    game: str,
    creator: str,
    source_url: str,
    active_campaign: Optional[Dict] = None,
    inactive_tokens: Optional[List[str]] = None,
) -> Tuple[str, str]:
    clean_title, promo_top = format_caption_for_campaign(
        title, active_campaign, inactive_tokens or []
    )
    game_tag = re.sub(r"[^a-zA-Z0-9]", "", game).lower()
    has_ad = "#ad" in clean_title.lower()

    desc_lines = [
        promo_top,
        clean_title,
        "",
        f"🎥 Featured Creator: {creator or 'Gaming Highlight'}",
        f"🎮 Game: {game}",
        f"🔗 Source: {source_url}" if source_url.startswith("http") else "",
        "",
        "Subscribe to Volt Clips for daily narrated gaming highlights & weekly Top 10 countdowns! ⚡",
        "",
        f"#ad #{game_tag} #shorts #gaming #gamingclips #viral #twitchclips" if has_ad
        else f"#shorts #{game_tag} #gaming #gamingclips #viral #twitchclips",
    ]
    body = {
        "snippet": {
            "title": clean_title,
            "description": "\n".join(line for line in desc_lines if line is not None).strip(),
            "tags": [game, f"{game} clips", "gaming shorts", "streamer clips", "volt clips", "shorts"],
            "categoryId": "20",
        },
        "status": {"privacyStatus": YOUTUBE_PRIVACY, "selfDeclaredMadeForKids": False},
    }
    media = MediaFileUpload(str(video_path), mimetype="video/mp4", resumable=True, chunksize=4 * 1024 * 1024)
    req = yt_svc.videos().insert(part="snippet,status", body=body, media_body=media)
    resp = None
    while resp is None:
        _, resp = req.next_chunk()
    vid_id = resp["id"]
    return vid_id, f"https://www.youtube.com/shorts/{vid_id}"


def main() -> None:
    print(f"=== Volt Clips V2.6 Engine (Mode: {RUN_MODE}; timing-only: {TIMING_ONLY}) ===")
    if TIMING_ONLY and RUN_MODE != "short":
        raise RuntimeError("TIMING_ONLY is only safe for short mode; choose 'short' in workflow inputs.")
    WORK_DIR.mkdir(parents=True, exist_ok=True)
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    ws_creds = build_creds(os.environ.get("GOOGLE_REFRESH_TOKEN", "").strip(), WORKSPACE_SCOPES)
    sheets = build("sheets", "v4", credentials=ws_creds, cache_discovery=False)
    drive = build("drive", "v3", credentials=ws_creds, cache_discovery=False)
    yt = None if TIMING_ONLY else get_verified_youtube_client()

    if RUN_MODE == "compilation":
        run_sunday_compilation(sheets, drive, yt)
        return

    active_campaigns, inactive_tokens = read_campaigns_from_sheet(sheets)

    res = sheets.spreadsheets().values().get(
        spreadsheetId=SPREADSHEET_ID, range=f"{QUEUE_TAB}!A2:O500"
    ).execute()
    rows = res.get("values", [])

    ready_candidates: List[Tuple[int, List[str]]] = []
    for idx, r in enumerate(rows, start=2):
        while len(r) < 15:
            r.append("")
        if r[1].strip().lower() == "ready" and (r[4].strip() or r[11].strip()):
            ready_candidates.append((idx, r))

    if not ready_candidates:
        print("No Ready rows in Clips_Queue right now.")
        return

    camp_dir = WORK_DIR / "campaign_assets"
    camp_dir.mkdir(parents=True, exist_ok=True)

    candidate_limit = 1 if TIMING_ONLY else 4
    for sheet_row_num, row in ready_candidates[:candidate_limit]:
        clip_id, _, game, _, src_url, _, creator, start_s, end_s, title, hook, custom_mp4, _, _, _ = row[:15]
        clip_id = clip_id.strip() or f"VC-CUSTOM-{sheet_row_num}"
        game = game.strip() or "GTA 6"
        effective_src = custom_mp4.strip() or src_url.strip()
        creator = creator.strip() or infer_creator_from_url(effective_src)
        title = title.strip() or f"{creator.lstrip('@')} Lost It Playing {game} 😭🔥 #gta6 #shorts"
        hook = hook.strip() or f"{creator.lstrip('@').upper()} IN {game.upper()} ⚡"[:28]

        # Match active campaign from Paid_Bounties_Tracker in Google Sheets!
        camp = find_campaign_for_game(game, active_campaigns)
        wm_path: Optional[Path] = None
        promo_path: Optional[Path] = None
        wm_pos = "top-center"

        if camp is not None:
            print(f"  [Active Campaign Matched]: {camp['name']} (Row {camp['sheet_row']})")
            wm_pos = camp["wm_position"]
            wm_id = ""
            if camp["watermark_ref"]:
                wm_path, wm_id = resolve_campaign_asset(drive, camp["watermark_ref"], "watermark", camp_dir)
                if wm_path is None:
                    msg = "⚠️ Waiting: Paste Watermark file link in Col E (or drop file in linked Drive folder)"
                    print(f"  {msg}")
                    if not TIMING_ONLY:
                        sheets.spreadsheets().values().update(
                            spreadsheetId=SPREADSHEET_ID,
                            range=f"{CAMPAIGN_TAB}!J{camp['sheet_row']}",
                            valueInputOption="USER_ENTERED",
                            body={"values": [[msg]]},
                        ).execute()
                    return
            if camp["promo_ref"]:
                promo_path, _ = resolve_campaign_asset(
                    drive, camp["promo_ref"], "promo", camp_dir, exclude_drive_id=wm_id
                )
                if promo_path is None:
                    msg = "⚠️ Waiting: Paste Ending Promo Video link in Col F (or drop MP4 in linked Drive folder)"
                    print(f"  {msg}")
                    if not TIMING_ONLY:
                        sheets.spreadsheets().values().update(
                            spreadsheetId=SPREADSHEET_ID,
                            range=f"{CAMPAIGN_TAB}!J{camp['sheet_row']}",
                            valueInputOption="USER_ENTERED",
                            body={"values": [[msg]]},
                        ).execute()
                    return

        final_mp4 = OUT_DIR / f"{clip_id}_final.mp4"
        raw_mp4 = WORK_DIR / f"{clip_id}_raw.mp4"
        s_sec = int(re.sub(r"[^\d]", "", start_s) or "0")
        e_sec = int(re.sub(r"[^\d]", "", end_s) or "34")

        download_started = time.perf_counter()
        source_ready = download_source_clip(effective_src, s_sec, e_sec, raw_mp4, drive_svc=drive)
        log_timing("source download", download_started)
        if not source_ready:
            if TIMING_ONLY:
                print("TIMING_ONLY: Source download failed; queue was left unchanged.")
                return
            sheets.spreadsheets().values().update(
                spreadsheetId=SPREADSHEET_ID,
                range=f"{QUEUE_TAB}!B{sheet_row_num}",
                valueInputOption="USER_ENTERED",
                body={"values": [["Skipped_Source"]]},
            ).execute()
            continue

        render_started = time.perf_counter()
        render_ok = render_monetizable_short(
            raw_mp4, final_mp4, hook, creator, game, sheet_row_num,
            watermark_path=wm_path, promo_end_path=promo_path, wm_position=wm_pos,
        )
        log_timing("render total", render_started)
        if not render_ok:
            continue
        if TIMING_ONLY:
            print(f"TIMING_ONLY complete: {final_mp4.name}; no upload or Google Sheets changes made.")
            return

        upload_started = time.perf_counter()
        vid_id, yt_url = upload_short_to_youtube(
            yt, final_mp4, title, game, creator, effective_src,
            active_campaign=camp, inactive_tokens=inactive_tokens,
        )
        log_timing("YouTube upload", upload_started)
        comment_started = time.perf_counter()
        post_first_debate_comment(yt, vid_id, game)
        log_timing("first comment", comment_started)

        now_ct = dt.datetime.now(LOCAL_TZ).strftime("%Y-%m-%d %I:%M %p CT")
        submit_link = (camp or {}).get("submit_url", "")
        sheet_update_started = time.perf_counter()
        sheets.spreadsheets().values().update(
            spreadsheetId=SPREADSHEET_ID,
            range=f"{QUEUE_TAB}!A{sheet_row_num}:B{sheet_row_num}",
            valueInputOption="USER_ENTERED",
            body={"values": [[clip_id, "Posted"]]},
        ).execute()
        sheets.spreadsheets().values().update(
            spreadsheetId=SPREADSHEET_ID,
            range=f"{QUEUE_TAB}!M{sheet_row_num}:O{sheet_row_num}",
            valueInputOption="USER_ENTERED",
            body={"values": [[yt_url, now_ct, submit_link]]},
        ).execute()

        if camp is not None:
            sheets.spreadsheets().values().update(
                spreadsheetId=SPREADSHEET_ID,
                range=f"{CAMPAIGN_TAB}!J{camp['sheet_row']}",
                valueInputOption="USER_ENTERED",
                body={"values": [[f"{yt_url} (Posted {now_ct})"]]},
            ).execute()

        log_timing("Google Sheets status updates", sheet_update_started)
        print(f"SUCCESS! Uploaded AI-Narrated Short {clip_id}: {yt_url}")
        return


if __name__ == "__main__":
    main()
