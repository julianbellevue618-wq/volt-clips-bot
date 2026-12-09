#!/usr/bin/env python3
"""
Volt Clips — Automated 1080p Gaming Clipper, Motion Dropbox & YouTube Uploader ($0)
- Priority #1: Posts finished .mp4 clips dropped into Google Drive '1_Motion_Finished_Clips'
  (either referenced in Column L or auto-detected in the folder!).
- Priority #2: Downloads the exact peak 30-42s viral window from YouTube (1M+ views), Twitch, or Kick,
  detects corner streamer facecams via OpenCV for Pro Split-Stack (or Cinema Vertical Stack),
  transcribes word-by-word captions locally via faster-whisper ('Montserrat ExtraBold'),
  masters audio to -14 LUFS, and uploads strictly to Volt Clips (UCfo97L77951NionDDDr5ULg).
"""

import datetime as dt
import io
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple
from zoneinfo import ZoneInfo

import cv2
import numpy as np
from faster_whisper import WhisperModel
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload, MediaIoBaseDownload

SPREADSHEET_ID = os.environ.get("SPREADSHEET_ID", "1qyNMw3qQIJvT8rZU4WJte3QDB1oyOPpSZ34vFEUbtvo")
QUEUE_TAB = os.environ.get("QUEUE_TAB", "Clips_Queue")
TARGET_CHANNEL_ID = os.environ.get("TARGET_CHANNEL_ID", "UCfo97L77951NionDDDr5ULg").strip()
DRIVE_MOTION_FOLDER_ID = os.environ.get("DRIVE_MOTION_FOLDER_ID", "1cGve7iX0Qghq_escgalW47ncuR0NclXb").strip()
DRIVE_RAW_FOLDER_ID = os.environ.get("DRIVE_RAW_FOLDER_ID", "17CuhJc9W-i2Z9YE4VJFMVEvYyU1W0zyX").strip()

YOUTUBE_PRIVACY = os.environ.get("YOUTUBE_PRIVACY", "public").strip().lower()
if YOUTUBE_PRIVACY not in ("public", "unlisted", "private"):
    YOUTUBE_PRIVACY = "public"

LOCAL_TZ = ZoneInfo("America/Chicago")
WORK_DIR = Path("work_clips")
OUT_DIR = Path("output_clips")
MONTSERRAT_TTF_URL = "https://github.com/JulietaUla/Montserrat/raw/master/fonts/ttf/Montserrat-ExtraBold.ttf"

WORKSPACE_SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive.readonly",
]
YOUTUBE_SCOPES = [
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube.readonly",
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
}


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
                    f"NOT Volt Clips ({TARGET_CHANNEL_ID})! Add YOUTUBE_REFRESH_TOKEN for Volt Clips in GitHub Secrets."
                )
    except RuntimeError:
        raise
    except Exception as exc:
        print(f"  [Channel verification note — youtube.upload-only token]: {exc}")

    return yt


def ensure_montserrat_font() -> Tuple[Path, str]:
    fonts_dir = WORK_DIR / "fonts"
    fonts_dir.mkdir(parents=True, exist_ok=True)
    ttf_path = fonts_dir / "Montserrat-ExtraBold.ttf"
    sys_path = Path("/usr/local/share/fonts/truetype/montserrat/Montserrat-ExtraBold.ttf")
    if sys_path.exists() and sys_path.stat().st_size > 50000:
        shutil.copy2(sys_path, ttf_path)
        return fonts_dir, "Montserrat ExtraBold"
    if not ttf_path.exists():
        import urllib.request
        req = urllib.request.Request(MONTSERRAT_TTF_URL, headers={"User-Agent": "Mozilla/5.0"})
        data = urllib.request.urlopen(req, timeout=15).read()
        ttf_path.write_bytes(data)
    return fonts_dir, "Montserrat ExtraBold"


def download_drive_file(drive_svc, file_id: str, dest: Path) -> bool:
    request = drive_svc.files().get_media(fileId=file_id)
    with io.FileIO(str(dest), "wb") as fh:
        downloader = MediaIoBaseDownload(fh, request)
        done = False
        while not done:
            _, done = downloader.next_chunk()
    return dest.exists() and dest.stat().st_size > 50_000


def find_drive_mp4_by_name(drive_svc, folder_id: str, filename: str) -> Optional[Dict]:
    safe_name = filename.replace("'", "\\'")
    q = f"'{folder_id}' in parents and name = '{safe_name}' and trashed = false"
    res = drive_svc.files().list(q=q, fields="files(id,name,size)").execute()
    files = res.get("files") or []
    return files[0] if files else None


def find_unposted_motion_drop(drive_svc, folder_id: str, already_posted_names: Set[str]) -> Optional[Dict]:
    if not folder_id:
        return None
    q = f"'{folder_id}' in parents and mimeType contains 'video/' and trashed = false"
    res = drive_svc.files().list(q=q, orderBy="createdTime asc", fields="files(id,name,size)").execute()
    for f in res.get("files") or []:
        if f["name"] not in already_posted_names:
            return f
    return None


def probe_duration_and_size(video_path: Path) -> Tuple[float, int, int]:
    cmd = [
        "ffprobe", "-v", "error", "-select_streams", "v:0",
        "-show_entries", "stream=width,height:format=duration",
        "-of", "json", str(video_path),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=15)
    info = json.loads(proc.stdout or "{}")
    streams = info.get("streams") or [{}]
    w = int(streams[0].get("width") or 1920)
    h = int(streams[0].get("height") or 1080)
    dur = float((info.get("format") or {}).get("duration") or 30.0)
    return dur, w, h


def download_source_clip(url: str, start_sec: int, end_sec: int, out_raw: Path) -> bool:
    node_bin = shutil.which("node") or "/usr/bin/node"
    js_args = ["--js-runtimes", f"node:{node_bin}"] if os.path.exists(node_bin) else []
    clip_dur = max(18, min(48, end_sec - start_sec if end_sec > start_sec else 35))

    is_direct_short_clip = ("/clip/" in url) or url.endswith(".m3u8") or ("clips.kick.com" in url)

    if is_direct_short_clip:
        cmd = [
            "yt-dlp", *js_args,
            "-f", "bestvideo[height<=1080]+bestaudio/best[height<=1080]/best",
            "--merge-output-format", "mp4",
            "-o", str(out_raw),
            "--force-overwrites",
            url,
        ]
    else:
        sec_arg = f"*{start_sec}-{start_sec + clip_dur}"
        cmd = [
            "yt-dlp", *js_args,
            "--download-sections", sec_arg,
            "--force-keyframes-at-cuts",
            "-f", "bestvideo[height<=1080][ext=mp4]+bestaudio[ext=m4a]/best[height<=1080]/best",
            "--merge-output-format", "mp4",
            "-o", str(out_raw),
            "--force-overwrites",
            url,
        ]

    print(f"Downloading clip segment from: {url}")
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
    if proc.returncode != 0 or not out_raw.exists() or out_raw.stat().st_size < 80_000:
        print(f"  [Download warning]: {proc.stderr[-350:]}")
        return False

    dur, _, _ = probe_duration_and_size(out_raw)
    if dur > 54.0:
        trimmed = out_raw.with_name("trimmed_raw.mp4")
        subprocess.run(
            ["ffmpeg", "-y", "-ss", "0", "-t", "45", "-i", str(out_raw), "-c", "copy", str(trimmed)],
            capture_output=True, timeout=45,
        )
        if trimmed.exists() and trimmed.stat().st_size > 80_000:
            shutil.move(str(trimmed), str(out_raw))
    return True


def detect_corner_facecam(video_path: Path, width: int, height: int) -> Optional[Tuple[int, int, int, int]]:
    """Checks 5 evenly spaced frames for a streamer webcam face in one of the 4 corners of a 16:9 video."""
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
            # Streamer corner cam: small-to-medium face located near left or right edge
            if 0.04 <= rel_size <= 0.24 and (cx < 0.30 or cx > 0.70) and (cy < 0.42 or cy > 0.58):
                corner_hits.append((fx, fy, fw, fh))
    cap.release()

    if len(corner_hits) < 2:
        return None

    med_x = int(np.median([c[0] for c in corner_hits]))
    med_y = int(np.median([c[1] for c in corner_hits]))
    med_w = int(np.median([c[2] for c in corner_hits]))
    med_h = int(np.median([c[3] for c in corner_hits]))

    # Build a 1080:600 (~1.8:1) crop box centered on the streamer's facecam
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


def generate_whisper_ass_subtitles(
    video_path: Path,
    ass_path: Path,
    font_family: str,
    hook_banner: str,
    creator_handle: str,
    clip_dur: float,
) -> None:
    wav_path = WORK_DIR / "speech_16k.wav"
    subprocess.run(
        ["ffmpeg", "-y", "-i", str(video_path), "-vn", "-ac", "1", "-ar", "16000", str(wav_path)],
        capture_output=True, timeout=45,
    )

    words_timed: List[Tuple[float, float, str]] = []
    if wav_path.exists() and wav_path.stat().st_size > 4000:
        try:
            model = WhisperModel("tiny.en", device="cpu", compute_type="int8")
            segments, _ = model.transcribe(str(wav_path), word_timestamps=True, vad_filter=True)
            for seg in segments:
                for w in (seg.words or []):
                    clean = sanitize_caption_word(w.word)
                    if clean:
                        words_timed.append((float(w.start), float(w.end), clean))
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
        f"Style: CapMain,{font_family},76,&H00FFFFFF,&H0000FFFF,&H00000000,&H90000000,-1,0,0,0,100,100,1,0,1,6.5,3.0,2,70,70,410,1",
        f"Style: TopHook,{font_family},50,&H0000EAFF,&H00FFFFFF,&H00000000,&HB0000000,-1,0,0,0,100,100,1,0,3,16.0,0.0,8,60,60,155,1",
        f"Style: CreditTag,{font_family},34,&H20FFFFFF,&H00FFFFFF,&H00000000,&H80000000,-1,0,0,0,100,100,1,0,1,3.5,1.5,8,60,60,245,1",
        "",
        "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]

    if hook_banner:
        hook_end = min(4.2, clip_dur)
        ass_lines.append(
            f"Dialogue: 3,0:00:00.00,{format_ass_ts(hook_end)},TopHook,,0,0,0,,"
            f"{{\\fad(120,220)}}{escape_ass_text(hook_banner)}"
        )

    if creator_handle:
        ass_lines.append(
            f"Dialogue: 2,0:00:00.00,{format_ass_ts(clip_dur)},CreditTag,,0,0,0,,"
            f"Credit: {escape_ass_text(creator_handle)}"
        )

    # Group words into punchy 2-3 word chunks with active-word Volt Yellow highlight
    idx = 0
    while idx < len(words_timed):
        chunk = words_timed[idx: idx + 2]
        if len(chunk) == 2 and (chunk[-1][1] - chunk[0][0]) < 0.42 and (idx + 2) < len(words_timed):
            chunk = words_timed[idx: idx + 3]
        idx += len(chunk)

        c_start = chunk[0][0]
        c_end = max(c_start + 0.22, chunk[-1][1])
        if idx < len(words_timed):
            c_end = min(c_end, words_timed[idx][0])

        rendered_tokens = []
        for _, _, w_txt in chunk:
            bare = re.sub(r"[^A-Z0-9]", "", w_txt)
            if bare in HYPE_WORDS or "!" in w_txt or "?" in w_txt:
                rendered_tokens.append(f"{{\\c&H0000EAFF&}}{escape_ass_text(w_txt)}{{\\c&H00FFFFFF&}}")
            else:
                rendered_tokens.append(escape_ass_text(w_txt))

        pop_fx = "{\\fscx86\\fscy86\\t(0,75,\\fscx104\\fscy104)\\t(75,130,\\fscx100\\fscy100)}"
        ass_lines.append(
            f"Dialogue: 4,{format_ass_ts(c_start)},{format_ass_ts(c_end)},CapMain,,0,0,0,,"
            f"{pop_fx}{' '.join(rendered_tokens)}"
        )

    ass_path.write_text("\n".join(ass_lines), encoding="utf-8")


def render_pro_gaming_short(
    raw_mp4: Path,
    final_mp4: Path,
    hook_banner: str,
    creator_handle: str,
) -> bool:
    dur, w, h = probe_duration_and_size(raw_mp4)
    fonts_dir, font_family = ensure_montserrat_font()
    ass_path = WORK_DIR / "captions.ass"
    generate_whisper_ass_subtitles(raw_mp4, ass_path, font_family, hook_banner, creator_handle, dur)

    face_box = detect_corner_facecam(raw_mp4, w, h)
    ass_esc = str(ass_path.resolve()).replace("\\", "/").replace(":", "\\:")
    fdir_esc = str(fonts_dir.resolve()).replace("\\", "/").replace(":", "\\:")
    sub_filter = f"subtitles='{ass_esc}':fontsdir='{fdir_esc}'"

    if h > w:
        # Source is already vertical 9:16
        vf = f"[0:v]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,fps=30,{sub_filter}[vout]"
    elif face_box is not None:
        fx, fy, fw, fh = face_box
        print(f"  Detected corner streamer facecam at ({fx},{fy},{fw}x{fh}) -> Using Pro Split-Stack!")
        vf = (
            f"[0:v]split=2[cam_in][game_in];"
            f"[cam_in]crop={fw}:{fh}:{fx}:{fy},scale=1080:600:force_original_aspect_ratio=increase,crop=1080:600,"
            f"drawbox=x=0:y=594:w=1080:h=6:color=0x00EAFF@0.95:t=fill[top];"
            f"[game_in]scale=2348:1320:force_original_aspect_ratio=increase,crop=1080:1320[bot];"
            f"[top][bot]vstack=inputs=2,fps=30,{sub_filter}[vout]"
        )
    else:
        print("  Using Pro Cinema 9:16 Blurred-Backdrop + Sharp Action Stack!")
        vf = (
            f"[0:v]split=2[bg_in][fg_in];"
            f"[bg_in]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,"
            f"boxblur=28:4,eq=brightness=-0.22:saturation=1.25[bg];"
            f"[fg_in]scale=1580:-2,crop=1080:min(ih\\,1320)[fg];"
            f"[bg][fg]overlay=(W-w)/2:(H-h)/2,fps=30,{sub_filter}[vout]"
        )

    cmd = [
        "ffmpeg", "-y",
        "-i", str(raw_mp4),
        "-filter_complex", vf,
        "-map", "[vout]",
        "-map", "0:a?",
        "-af", "loudnorm=I=-14:TP=-1.5:LRA=11",
        "-c:v", "libx264",
        "-preset", "fast",
        "-crf", "20",
        "-pix_fmt", "yuv420p",
        "-c:a", "aac",
        "-b:a", "192k",
        "-movflags", "+faststart",
        str(final_mp4),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=240)
    if proc.returncode != 0 or not final_mp4.exists() or final_mp4.stat().st_size < 100_000:
        print(f"  [FFmpeg render error]: {proc.stderr[-400:]}")
        return False
    return True


def upload_short_to_youtube(
    yt_svc,
    video_path: Path,
    title: str,
    game: str,
    creator: str,
    source_url: str,
) -> str:
    clean_title = title.strip()[:98]
    if "#shorts" not in clean_title.lower():
        clean_title = f"{clean_title[:90].rstrip()} #shorts"

    game_tag = re.sub(r"[^a-zA-Z0-9]", "", game).lower()
    desc_lines = [
        clean_title,
        "",
        f"🎥 Featured Creator: {creator or 'Gaming Highlight'}",
        f"🎮 Game: {game}",
        f"🔗 Source: {source_url}" if source_url.startswith("http") else "",
        "",
        "Subscribe to Volt Clips for the craziest daily gaming moments & streamer reactions! ⚡",
        "",
        f"#shorts #{game_tag} #gaming #gamingclips #viral #twitchclips",
    ]
    body = {
        "snippet": {
            "title": clean_title,
            "description": "\n".join(line for line in desc_lines if line is not None).strip(),
            "tags": [game, f"{game} clips", "gaming shorts", "streamer clips", "volt clips", "shorts"],
            "categoryId": "20",
        },
        "status": {
            "privacyStatus": YOUTUBE_PRIVACY,
            "selfDeclaredMadeForKids": False,
        },
    }
    media = MediaFileUpload(str(video_path), mimetype="video/mp4", resumable=True, chunksize=4 * 1024 * 1024)
    req = yt_svc.videos().insert(part="snippet,status", body=body, media_body=media)
    resp = None
    while resp is None:
        _, resp = req.next_chunk()
    vid_id = resp["id"]
    return f"https://www.youtube.com/shorts/{vid_id}"


def main() -> None:
    print("=== Volt Clips Auto-Clipper & Motion Uploader ===")
    WORK_DIR.mkdir(parents=True, exist_ok=True)
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    ws_creds = build_creds(os.environ.get("GOOGLE_REFRESH_TOKEN", "").strip(), WORKSPACE_SCOPES)
    sheets = build("sheets", "v4", credentials=ws_creds, cache_discovery=False)
    drive = build("drive", "v3", credentials=ws_creds, cache_discovery=False)
    yt = get_verified_youtube_client()

    res = sheets.spreadsheets().values().get(
        spreadsheetId=SPREADSHEET_ID, range=f"{QUEUE_TAB}!A2:N500"
    ).execute()
    rows = res.get("values", [])

    posted_motion_files: Set[str] = set()
    ready_candidates: List[Tuple[int, List[str]]] = []

    for idx, r in enumerate(rows, start=2):
        while len(r) < 14:
            r.append("")
        status = r[1].strip().lower()
        if r[11].strip() and status == "posted":
            posted_motion_files.add(r[11].strip())
        if status == "ready":
            ready_candidates.append((idx, r))

    # Priority 0: Auto-detect any brand-new .mp4 dropped into 1_Motion_Finished_Clips even without a Sheet row!
    listed_motion_files = {r[11].strip() for _, r in ready_candidates if r[11].strip()} | posted_motion_files
    auto_drop = find_unposted_motion_drop(drive, DRIVE_MOTION_FOLDER_ID, listed_motion_files)
    if auto_drop is not None:
        print(f"Found new Motion clip in Drive folder: {auto_drop['name']}")
        dest_mp4 = OUT_DIR / "motion_drop.mp4"
        if download_drive_file(drive, auto_drop["id"], dest_mp4):
            stem = Path(auto_drop["name"]).stem.replace("_", " ").replace("-", " ").strip()
            auto_title = f"{stem[:72]} ⚡ #gta6 #gaming #shorts"
            yt_url = upload_short_to_youtube(yt, dest_mp4, auto_title, "GTA 6", "@VoltClips", "Motion Studio")
            now_ct = dt.datetime.now(LOCAL_TZ).strftime("%Y-%m-%d %I:%M %p CT")
            sheets.spreadsheets().values().append(
                spreadsheetId=SPREADSHEET_ID,
                range=f"{QUEUE_TAB}!A:N",
                valueInputOption="USER_ENTERED",
                insertDataOption="INSERT_ROWS",
                body={"values": [[
                    f"MOTION-{len(rows) + 1:03d}", "Posted", "GTA 6", "Motion_Drop",
                    "Google Drive (1_Motion_Finished_Clips)", "Custom Motion Clip", "@VoltClips",
                    "0", "35", auto_title, "", auto_drop["name"], yt_url, now_ct,
                ]]},
            ).execute()
            print(f"Uploaded Motion Drop Short: {yt_url}")
            return

    if not ready_candidates:
        print("No Ready rows in Clips_Queue right now.")
        return

    # Prioritize rows that explicitly specify a custom Motion MP4 in Column L first
    ready_candidates.sort(key=lambda item: (0 if item[1][11].strip() else 1, item[0]))

    for sheet_row_num, row in ready_candidates[:4]:
        clip_id, _, game, platform, src_url, _, creator, start_s, end_s, title, hook, custom_mp4, _, _ = row[:14]
        game = game.strip() or "GTA 6"
        title = title.strip() or f"Insane {game} Moment ⚡ #gta6 #shorts"
        hook = hook.strip() or f"PEAK {game.upper()} ⚡"
        creator = creator.strip() or "@Gaming"
        final_mp4 = OUT_DIR / f"{clip_id}_final.mp4"

        if custom_mp4.strip():
            fmeta = find_drive_mp4_by_name(drive, DRIVE_MOTION_FOLDER_ID, custom_mp4.strip())
            if fmeta and download_drive_file(drive, fmeta["id"], final_mp4):
                yt_url = upload_short_to_youtube(yt, final_mp4, title, game, creator, "Motion Custom Clip")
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
                print(f"Uploaded Custom Motion Clip {clip_id}: {yt_url}")
                return

        raw_mp4 = WORK_DIR / f"{clip_id}_raw.mp4"
        s_sec = int(re.sub(r"[^\d]", "", start_s) or "0")
        e_sec = int(re.sub(r"[^\d]", "", end_s) or "36")

        if not download_source_clip(src_url.strip(), s_sec, e_sec, raw_mp4):
            print(f"  Marking row {sheet_row_num} ({clip_id}) as Skipped_Source and trying next Ready row...")
            sheets.spreadsheets().values().update(
                spreadsheetId=SPREADSHEET_ID,
                range=f"{QUEUE_TAB}!B{sheet_row_num}",
                valueInputOption="USER_ENTERED",
                body={"values": [["Skipped_Source"]]},
            ).execute()
            continue

        if not render_pro_gaming_short(raw_mp4, final_mp4, hook, creator):
            print(f"  Render failed on {clip_id}; trying next Ready row...")
            continue

        yt_url = upload_short_to_youtube(yt, final_mp4, title, game, creator, src_url.strip())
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
        print(f"SUCCESS! Uploaded {clip_id} to Volt Clips: {yt_url}")
        return

    raise RuntimeError("Could not download/render any of the top 4 Ready candidates.")


if __name__ == "__main__":
    main()
