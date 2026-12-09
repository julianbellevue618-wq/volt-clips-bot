#!/usr/bin/env python3
"""
Volt Clips V2 — Monetizable AI-Narrated Clipper, Auto-First-Comment & 8-Min Compilation Engine ($0)
1. DAILY SHORTS MODE ('short'):
   - Adds a 2.5-second '@DailyDoseOfGaming'-style AI Narrator Cold-Open Hook (edge-tts) over a
     zoomed slow-mo teaser so every Short qualifies as transformative commentary for monetization!
   - Auto-detects corner streamer facecams via OpenCV for Pro Split-Stack (or Cinema 9:16 Stack).
   - Burns word-accurate faster-whisper Montserrat ExtraBold captions + -14 LUFS audio mastering.
2. SUNDAY 8-MINUTE COMPILATION MODE ('compilation'):
   - Builds an 8+ minute (>=495s) 16:9 1080p Top Countdown Video with narrated #N graphic cards
     + custom 1280x720 thumbnail to unlock 4,000 Watch Hours & $4-$10/1k mid-roll ad payouts!
3. AUTO-FIRST-COMMENT BOT:
   - Automatically posts a high-reply debate question in the comments right after upload!
"""

import asyncio
import datetime as dt
import io
import json
import os
import random
import re
import shutil
import subprocess
import sys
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
TARGET_CHANNEL_ID = os.environ.get("TARGET_CHANNEL_ID", "UCfo97L77951NionDDDr5ULg").strip()
DRIVE_CAMPAIGN_FOLDER_ID = os.environ.get("DRIVE_CAMPAIGN_FOLDER_ID", "1ZZwdIr4FcY0_tpuF0NFlkNVPY6xOriF6").strip()
DRIVE_MOTION_FOLDER_ID = os.environ.get("DRIVE_MOTION_FOLDER_ID", "").strip()
RUN_MODE = os.environ.get("RUN_MODE", "short").strip().lower()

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
    yt_rtok = os.environ.get("YOUTUBE_REFRESH_TOKEN", "").strip() or os.environ.get("GOOGLE_REFRESH_TOKEN", "").strip()
    cid = os.environ.get("GOOGLE_CLIENT_ID", "").strip()
    csec = os.environ.get("GOOGLE_CLIENT_SECRET", "").strip()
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
        items = ch_resp.get("items") or []
        if items:
            actual_id = items[0]["id"]
            actual_title = items[0]["snippet"]["title"]
            print(f"Authenticated YouTube channel: '{actual_title}' ({actual_id})")
            if TARGET_CHANNEL_ID and actual_id != TARGET_CHANNEL_ID:
                raise RuntimeError(
                    f"SAFETY LOCK TRIGGERED: Token belongs to '{actual_title}' ({actual_id}), "
                    f"NOT Volt Clips ({TARGET_CHANNEL_ID})!"
                )
    except RuntimeError:
        raise
    except Exception as exc:
        print(f"  [Channel check note]: {exc}")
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
        import urllib.request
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
        "-show_entries", "stream=codec_type,width,height:format=duration",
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


def download_source_clip(url: str, start_sec: int, end_sec: int, out_raw: Path, max_len: int = 46) -> bool:
    node_bin = shutil.which("node") or "/usr/bin/node"
    js_args = ["--js-runtimes", f"node:{node_bin}"] if os.path.exists(node_bin) else []
    clip_dur = max(14, min(max_len, end_sec - start_sec if end_sec > start_sec else 32))
    is_direct_clip = ("/clip/" in url) or url.endswith(".m3u8") or ("clips.kick.com" in url)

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
    subprocess.run(
        ["ffmpeg", "-y", "-i", str(video_path), "-vn", "-ac", "1", "-ar", "16000", str(wav_path)],
        capture_output=True, timeout=45,
    )

    words_timed: List[Tuple[float, float, str]] = []
    # 1. Evenly timed captions for the 2.5s AI Narrator Cold-Open Hook (0 -> hook_dur)
    hook_words = [w.upper() for w in hook_text.split() if w.strip()]
    if hook_words and hook_dur > 0.5:
        usable = max(0.8, hook_dur - 0.15)
        step = usable / len(hook_words)
        for i, hw in enumerate(hook_words):
            words_timed.append((i * step, (i + 1) * step, hw))

    # 2. Millisecond-accurate Whisper captions for the streamer clip (offset by +hook_dur!)
    if wav_path.exists() and wav_path.stat().st_size > 4000:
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


def download_drive_item(drive_svc, file_id: str, dest: Path) -> None:
    req = drive_svc.files().get_media(fileId=file_id)
    with open(dest, "wb") as fh:
        downloader = MediaIoBaseDownload(fh, req)
        done = False
        while not done:
            _, done = downloader.next_chunk()


def fetch_campaign_assets_from_drive(drive_svc) -> Tuple[Optional[Path], Optional[Path]]:
    """Checks 4_AutoFeed_Campaign_Assets in Google Drive for official watermark + ending promo video."""
    if not DRIVE_CAMPAIGN_FOLDER_ID:
        return None, None
    try:
        res = drive_svc.files().list(
            q=f"'{DRIVE_CAMPAIGN_FOLDER_ID}' in parents and trashed = false",
            fields="files(id, name, mimeType)",
            pageSize=25,
        ).execute()
        files = res.get("files") or []
    except Exception as exc:
        print(f"  [Campaign folder check note]: {exc}")
        return None, None

    if not files:
        return None, None

    camp_dir = WORK_DIR / "campaign_assets"
    camp_dir.mkdir(parents=True, exist_ok=True)
    wm_file = None
    promo_file = None

    for f in files:
        fname = (f.get("name") or "").lower()
        mime = (f.get("mimeType") or "").lower()
        if "folder" in mime or fname.startswith("."):
            continue
        if mime.startswith("image/") or any(k in fname for k in ("watermark", "logo", "wm", "overlay")):
            if wm_file is None:
                wm_file = f
        elif mime.startswith("video/") or fname.endswith((".mp4", ".mov", ".webm", ".mkv")):
            if promo_file is None:
                promo_file = f

    wm_path: Optional[Path] = None
    promo_path: Optional[Path] = None
    if wm_file:
        ext = Path(wm_file["name"]).suffix or ".png"
        wm_path = camp_dir / f"official_watermark{ext}"
        download_drive_item(drive_svc, wm_file["id"], wm_path)
        print(f"  [Campaign Asset Loaded]: Official Watermark '{wm_file['name']}'")
    if promo_file:
        ext = Path(promo_file["name"]).suffix or ".mp4"
        promo_path = camp_dir / f"official_promo_end{ext}"
        download_drive_item(drive_svc, promo_file["id"], promo_path)
        ensure_video_has_audio(promo_path)
        print(f"  [Campaign Asset Loaded]: Official Ending Promo '{promo_file['name']}'")
    return wm_path, promo_path


def render_monetizable_short(
    raw_mp4: Path,
    final_mp4: Path,
    hook_banner: str,
    creator_handle: str,
    game: str,
    seed_num: int,
    watermark_path: Optional[Path] = None,
    promo_end_path: Optional[Path] = None,
) -> bool:
    dur, w, h, _ = probe_media_info(raw_mp4)
    fonts_dir, _, font_family = ensure_montserrat_font()

    # 1. Generate 2.5s @DailyDoseOfGaming AI Narrator Cold-Open Hook
    hook_sentence = build_hook_sentence(creator_handle, game, seed_num)
    hook_mp3 = WORK_DIR / f"hook_{seed_num}.mp3"
    vo_dur = synthesize_tts_file(hook_sentence, hook_mp3, rate="+13%")
    hook_dur = round(min(3.6, max(2.1, vo_dur + 0.16)), 2)
    src_slice = round(min(max(0.8, dur * 0.4), hook_dur * 0.55), 2)
    slow_factor = round(hook_dur / max(0.5, src_slice), 2)
    gta_total_dur = dur + hook_dur

    # 2. Generate combined Narrator + Whisper ASS subtitles for the GTA 6 portion
    ass_path = WORK_DIR / f"captions_{seed_num}.ass"
    generate_combined_ass_subtitles(
        raw_mp4, ass_path, font_family, hook_sentence, hook_dur, hook_banner, creator_handle, gta_total_dur
    )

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
        vf_parts.append(f"[{next_in_idx}:v]scale=320:-1,format=rgba[wm]")
        vf_parts.append(f"[{cur_v_label}][wm]overlay=(W-w)/2:295:shortest=1:format=auto,fps=30,setsar=1,format=yuv420p[vgta_wm]")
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
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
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


def run_sunday_compilation(sheets, yt_svc) -> None:
    print("=== Building 8+ Minute 16:9 Monetizable Countdown Compilation ===")
    _, ttf_path, _ = ensure_montserrat_font()

    q_res = sheets.spreadsheets().values().get(
        spreadsheetId=SPREADSHEET_ID, range=f"{QUEUE_TAB}!A2:N200"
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
        if u and u not in seen_urls and ("twitch.tv" in u or "kick.com" in u):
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
        if download_source_clip(cand["url"], cand["start"], cand["end"], raw_p, max_len=45):
            cdur, _, _, _ = probe_media_info(raw_p)
            downloaded.append((cand, raw_p, cdur))
            total_clip_secs += (cdur + 4.5)
            # Stop once we comfortably clear 8 minutes 20 seconds (500s) for YouTube mid-roll ads!
            if total_clip_secs >= 505.0 and len(downloaded) >= 10:
                break

    if len(downloaded) < 4:
        raise RuntimeError("Not enough downloadable clips available yet for full compilation.")

    segments_list: List[Path] = []
    # 1. Opening 10s Host Intro Segment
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

    # 2. Countdown Cards + Normalized 1920x1080 Clips (#N down to #1)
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

    # Ensure total compilation duration is strictly >= 490s (8m 10s+) for mid-roll monetization!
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
        # Replay bonus top moments if still shy of 490s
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


def upload_short_to_youtube(
    yt_svc,
    video_path: Path,
    title: str,
    game: str,
    creator: str,
    source_url: str,
    campaign_active: bool = False,
) -> Tuple[str, str]:
    clean_title = title.strip()
    is_autofeed = campaign_active or ("autofeed.ai" in clean_title.lower())
    if is_autofeed:
        # Ensure mandatory 'autofeed.ai' and '#ad' appear clearly in the Short title/caption!
        base_no_tags = re.sub(r"\s*#shorts\b", "", clean_title, flags=re.IGNORECASE).strip()
        if "autofeed.ai" not in base_no_tags.lower():
            base_no_tags = f"{base_no_tags[:64].rstrip()} autofeed.ai"
        if "#ad" not in base_no_tags.lower():
            base_no_tags = f"{base_no_tags[:78].rstrip()} #ad"
        clean_title = f"{base_no_tags[:90].rstrip()} #shorts"
    else:
        clean_title = clean_title[:98]
        if "#shorts" not in clean_title.lower():
            clean_title = f"{clean_title[:90].rstrip()} #shorts"

    game_tag = re.sub(r"[^a-zA-Z0-9]", "", game).lower()
    promo_top = "Check out https://autofeed.ai — autofeed.ai #ad" if is_autofeed else None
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
        f"#ad #{game_tag} #shorts #gaming #gamingclips #viral #twitchclips" if is_autofeed
        else f"#shorts #{game_tag} #gaming #gamingclips #viral #twitchclips",
    ]
    body = {
        "snippet": {
            "title": clean_title,
            "description": "\n".join(line for line in desc_lines if line is not None).strip(),
            "tags": [game, f"{game} clips", "autofeed", "gaming shorts", "streamer clips", "volt clips", "shorts"],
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
    print(f"=== Volt Clips V2 Engine (Mode: {RUN_MODE}) ===")
    WORK_DIR.mkdir(parents=True, exist_ok=True)
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    ws_creds = build_creds(os.environ.get("GOOGLE_REFRESH_TOKEN", "").strip(), WORKSPACE_SCOPES)
    sheets = build("sheets", "v4", credentials=ws_creds, cache_discovery=False)
    drive = build("drive", "v3", credentials=ws_creds, cache_discovery=False)
    yt = get_verified_youtube_client()

    if RUN_MODE == "compilation":
        run_sunday_compilation(sheets, yt)
        return

    wm_path, promo_end_path = fetch_campaign_assets_from_drive(drive)
    campaign_active = (wm_path is not None) or (promo_end_path is not None)

    res = sheets.spreadsheets().values().get(
        spreadsheetId=SPREADSHEET_ID, range=f"{QUEUE_TAB}!A2:N500"
    ).execute()
    rows = res.get("values", [])

    ready_candidates: List[Tuple[int, List[str]]] = []
    for idx, r in enumerate(rows, start=2):
        while len(r) < 14:
            r.append("")
        if r[1].strip().lower() == "ready":
            ready_candidates.append((idx, r))

    if not ready_candidates:
        print("No Ready rows in Clips_Queue right now.")
        return

    for sheet_row_num, row in ready_candidates[:4]:
        clip_id, _, game, _, src_url, _, creator, start_s, end_s, title, hook, _, _, _ = row[:14]
        game = game.strip() or "GTA 6"
        title = title.strip() or f"Insane {game} Moment ⚡ autofeed.ai #ad #gta6 #shorts"
        hook = hook.strip() or f"PEAK {game.upper()} ⚡"
        creator = creator.strip() or "@Gaming"
        final_mp4 = OUT_DIR / f"{clip_id}_final.mp4"
        raw_mp4 = WORK_DIR / f"{clip_id}_raw.mp4"

        s_sec = int(re.sub(r"[^\d]", "", start_s) or "0")
        e_sec = int(re.sub(r"[^\d]", "", end_s) or "34")

        if not download_source_clip(src_url.strip(), s_sec, e_sec, raw_mp4):
            sheets.spreadsheets().values().update(
                spreadsheetId=SPREADSHEET_ID,
                range=f"{QUEUE_TAB}!B{sheet_row_num}",
                valueInputOption="USER_ENTERED",
                body={"values": [["Skipped_Source"]]},
            ).execute()
            continue

        if not render_monetizable_short(
            raw_mp4, final_mp4, hook, creator, game, sheet_row_num,
            watermark_path=wm_path, promo_end_path=promo_end_path,
        ):
            continue

        vid_id, yt_url = upload_short_to_youtube(
            yt, final_mp4, title, game, creator, src_url.strip(), campaign_active=campaign_active
        )
        post_first_debate_comment(yt, vid_id, game)

        now_ct = dt.datetime.now(LOCAL_TZ).strftime("%Y-%m-%d %I:%M %p CT")
        sheets.spreadsheets().values().update(
            spreadsheetId=SPREADSHEET_ID,
            range=f"{QUEUE_TAB}!B{sheet_row_num}",
            valueInputOption="USER_ENTERED",
            body={"values": [["Posted"]]},
        ).execute()
        sheets.spreadsheets().values().update(
            spreadsheetId=SPREADSHEET_ID,
            range=f"{QUEUE_TAB}!M{sheet_row_num}:N{sheet_row_num}",
            valueInputOption="USER_ENTERED",
            body={"values": [[yt_url, now_ct]]},
        ).execute()
        print(f"SUCCESS! Uploaded AI-Narrated Short {clip_id}: {yt_url}")
        return

    raise RuntimeError("Could not download/render any of the top 4 Ready candidates.")


if __name__ == "__main__":
    main()
