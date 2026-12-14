#!/usr/bin/env python3
"""Volt Clips advisor: public competitor patterns + first-party channel analytics.

The advisor never uploads videos, changes channel identity/credentials, or edits titles,
source URLs, campaign settings, or non-Ready queue rows. Queue reordering is confidence-
gated, limited to three positions among the first twelve Ready items, and is snapshotted
in Advisor_Audit before writes. Set ROLLBACK_ACTION_ID to undo a still-unmodified action.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import subprocess
import sys
import uuid
from collections import defaultdict
from statistics import median
from typing import Any
from zoneinfo import ZoneInfo

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build

SHEET_ID = os.environ.get("SPREADSHEET_ID", "1qyNMw3qQIJvT8rZU4WJte3QDB1oyOPpSZ34vFEUbtvo")
TARGET_CHANNEL_ID = os.environ.get("TARGET_CHANNEL_ID", "UCHRNZf2z_TCk_Q5R7xiYw6A").strip()
QUEUE_TAB = os.environ.get("QUEUE_TAB", "Clips_Queue")
SCOUT_CHANNEL = os.environ.get("SCOUT_CHANNEL", "https://www.youtube.com/@RedArcade")
SCOUT_VIDEO_LIMIT = max(5, min(40, int(os.environ.get("SCOUT_VIDEO_LIMIT", "20"))))
AUDIT_TAB = "Advisor_Audit"
REPORT_TAB = "Advisor_Report"
PLAN_TAB = "Posting_Plan"
CT = ZoneInfo("America/Chicago")
SHEETS_SCOPES = ["https://www.googleapis.com/auth/spreadsheets"]
YT_READ_SCOPES = [
    # Retain the existing upload grant used by the clipper plus the user-approved read-only
    # Analytics grant. Titles/topic labels are read from the existing queue log, not Data API.
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/yt-analytics.readonly",
]


def oauth_credentials(refresh_token: str, scopes: list[str]) -> Credentials:
    client_id = os.environ.get("GOOGLE_CLIENT_ID", "").strip()
    client_secret = os.environ.get("GOOGLE_CLIENT_SECRET", "").strip()
    if not (refresh_token and client_id and client_secret):
        raise RuntimeError("Required OAuth secrets are missing; no advisor changes were made.")
    creds = Credentials(
        token=None, refresh_token=refresh_token,
        token_uri="https://oauth2.googleapis.com/token",
        client_id=client_id, client_secret=client_secret, scopes=scopes,
    )
    creds.refresh(Request())
    return creds


def ensure_tabs(sheets: Any) -> None:
    info = sheets.spreadsheets().get(spreadsheetId=SHEET_ID).execute()
    existing = {s["properties"]["title"] for s in info.get("sheets", [])}
    missing = [n for n in (AUDIT_TAB, REPORT_TAB, PLAN_TAB) if n not in existing]
    if missing:
        sheets.spreadsheets().batchUpdate(
            spreadsheetId=SHEET_ID,
            body={"requests": [{"addSheet": {"properties": {"title": n}}} for n in missing]},
        ).execute()
    headers = {
        AUDIT_TAB: ["Action_ID", "Record_Type", "Queue_Row", "Timestamp_CT", "Before_or_Note", "After"],
        REPORT_TAB: ["Run time (CT)", "Type", "Finding"],
        PLAN_TAB: ["Updated (CT)", "Daily cadence", "Preferred slot", "Reason / next step"],
    }
    for name, row in headers.items():
        if not sheet_values(sheets, f"{name}!A1:F1"):
            sheets.spreadsheets().values().update(
                spreadsheetId=SHEET_ID, range=f"{name}!A1", valueInputOption="RAW",
                body={"values": [row]},
            ).execute()


def sheet_values(sheets: Any, range_name: str) -> list[list[str]]:
    return sheets.spreadsheets().values().get(
        spreadsheetId=SHEET_ID, range=range_name
    ).execute().get("values", [])


def append_rows(sheets: Any, range_name: str, rows: list[list[Any]]) -> None:
    if rows:
        sheets.spreadsheets().values().append(
            spreadsheetId=SHEET_ID, range=range_name,
            valueInputOption="RAW", insertDataOption="INSERT_ROWS",
            body={"values": rows},
        ).execute()


def public_competitor_snapshot() -> tuple[list[dict[str, Any]], str]:
    """Collect public titles, upload dates, lengths and view counts via yt-dlp; no content copied."""
    command = ["yt-dlp", "--flat-playlist", "--dump-single-json", "--playlist-end",
               str(SCOUT_VIDEO_LIMIT), f"{SCOUT_CHANNEL.rstrip('/')}/videos"]
    try:
        proc = subprocess.run(command, capture_output=True, text=True, timeout=180, check=True)
        payload = json.loads(proc.stdout)
        entries = payload.get("entries") or []
        videos = []
        for item in entries[:SCOUT_VIDEO_LIMIT]:
            title = re.sub(r"\s+", " ", (item.get("title") or "")).strip()
            if not title:
                continue
            videos.append({
                "title": title[:200], "views": int(item.get("view_count") or 0),
                "duration_seconds": int(item.get("duration") or 0),
                "upload_date": str(item.get("upload_date") or ""),
                "video_id": str(item.get("id") or ""),
            })
        if not videos:
            return [], "No public video entries returned by yt-dlp."
        return videos, ""
    except Exception as exc:
        # Keep the error concise and never print environment data.
        return [], f"Public channel scan unavailable ({type(exc).__name__}: {str(exc)[:220]})."


def competitor_findings(videos: list[dict[str, Any]]) -> list[str]:
    if not videos:
        return ["Competitor Scout: no public sample was available; no competitor-based queue changes made."]
    shorts = [v for v in videos if 1 <= v["duration_seconds"] <= 180]
    views = [v["views"] for v in videos if v["views"] > 0]
    findings = [f"Competitor Scout sampled {len(videos)} public uploads ({len(shorts)} at 1–180 seconds)."]
    durations = [v["duration_seconds"] for v in videos if v["duration_seconds"] > 0]
    if durations:
        findings.append(f"Observed median duration: {median(durations):.0f} seconds across {len(durations)} entries with duration data.")
    dated = []
    for video in videos:
        try:
            dated.append(dt.datetime.strptime(video.get("upload_date", ""), "%Y%m%d").date())
        except (ValueError, TypeError):
            continue
    distinct_dates = sorted(set(dated))
    if len(distinct_dates) >= 2:
        gaps = [(b - a).days for a, b in zip(distinct_dates, distinct_dates[1:])]
        findings.append(f"Observed median gap between sampled upload dates: {median(gaps):.1f} days ({len(distinct_dates)} distinct dates). This is sample cadence, not a recommendation by itself.")
    else:
        findings.append("Upload-date data was insufficient to estimate posting cadence.")
    if views:
        # Report descriptive public data, not a claim that format caused performance.
        observed_median = median(views)
        findings.append(f"Observed public view-count median: {observed_median:,.0f} across {len(views)} entries with view counts.")
        strongest = sorted((v for v in videos if v["views"] > 0), key=lambda v: v["views"], reverse=True)[:3]
        for v in strongest:
            findings.append(f"High-view topic/title pattern to test independently ({v['views']:,} views): {v['title'][:140]}")
    else:
        findings.append("Public view counts were not available in the sampled feed; no performance ranking inferred.")
    return findings


def fetch_channel_analytics(yt: Any, analytics: Any, start: dt.date, end: dt.date) -> tuple[list[dict[str, Any]], dict[str, str]]:
    channel = yt.channels().list(part="snippet", mine=True, maxResults=5).execute().get("items", [])
    if len(channel) != 1 or channel[0].get("id") != TARGET_CHANNEL_ID:
        actual = [(c.get("snippet", {}).get("title", "?"), c.get("id", "?")) for c in channel]
        raise RuntimeError(f"SAFETY LOCK: authenticated channel mismatch/ambiguity; expected {TARGET_CHANNEL_ID}; found {actual}.")
    report = analytics.reports().query(
        ids="channel==MINE", startDate=start.isoformat(), endDate=end.isoformat(),
        metrics="views,estimatedMinutesWatched,averageViewDuration,averageViewPercentage,subscribersGained,likes",
        dimensions="video", sort="-views", maxResults=200,
    ).execute()
    headers = [h.get("name", "") for h in report.get("columnHeaders", [])]
    rows = []
    for values in report.get("rows", []):
        row = dict(zip(headers, values))
        rows.append({k: row.get(k) for k in headers})
    return rows, {"channel_id": channel[0]["id"], "channel_title": channel[0].get("snippet", {}).get("title", "")}


def game_key(text: str) -> str:
    # Normalize only for grouping. No title is rewritten.
    text = (text or "").lower()
    for known in ("gta 6", "gta vi", "gta 5", "gta v", "minecraft", "fortnite", "roblox", "call of duty", "valorant", "apex legends", "rocket league"):
        if known in text:
            return known
    hashtags = re.findall(r"#([a-z0-9_]{3,})", text)
    return hashtags[0].replace("_", " ") if hashtags else "other"


def channel_findings(rows: list[dict[str, Any]], videos: list[dict[str, Any]]) -> tuple[list[str], dict[str, dict[str, float]]]:
    titles_by_id = {v.get("id", ""): v.get("snippet", {}).get("title", "") for v in videos}
    groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        vid = str(row.get("video") or "")
        views = int(row.get("views") or 0)
        title = titles_by_id.get(vid, "")
        if views > 0 and title:
            groups[game_key(title)].append(row)
    stats: dict[str, dict[str, float]] = {}
    for key, items in groups.items():
        total_views = sum(int(x.get("views") or 0) for x in items)
        stats[key] = {
            "videos": float(len(items)), "views": float(total_views),
            "avg_view_percentage": sum(float(x.get("averageViewPercentage") or 0) * int(x.get("views") or 0) for x in items) / max(1, total_views),
            "avg_view_duration_seconds": sum(float(x.get("averageViewDuration") or 0) * int(x.get("views") or 0) for x in items) / max(1, total_views),
            "subscribers_gained": float(sum(int(x.get("subscribersGained") or 0) for x in items)),
        }
    findings = [f"Channel Coach analyzed {len(rows)} video rows from the trailing 90-day report." ]
    eligible = [(k, s) for k, s in stats.items() if s["videos"] >= 2 and s["views"] >= 200]
    eligible.sort(key=lambda pair: (pair[1]["avg_view_percentage"], pair[1]["subscribers_gained"] / max(1, pair[1]["views"])), reverse=True)
    if eligible:
        for key, s in eligible[:3]:
            findings.append(f"{key}: {int(s['videos'])} videos, {int(s['views']):,} views, {s['avg_view_percentage']:.1f}% avg viewed, {int(s['subscribers_gained'])} subscribers gained (descriptive; not causal).")
    else:
        findings.append("Not enough repeat performance data by topic for a confident queue preference; collect more results before changing queue order.")
    findings.append("Viewed/swiped-away is not exposed by this report; no individual swipe reason is inferred.")
    return findings, stats


def posted_video_games(queue_rows: list[list[str]]) -> list[dict[str, str]]:
    """Build video-ID -> game labels from the queue's own Posted history (column M URL)."""
    found = []
    for row in queue_rows:
        padded = row[:15] + [""] * max(0, 15 - len(row))
        if padded[1].strip().lower() != "posted":
            continue
        match = re.search(r"(?:shorts/|youtu\.be/|watch\?v=)([A-Za-z0-9_-]{11})", padded[12])
        if match:
            found.append({"id": match.group(1), "snippet": {"title": padded[2]}})
    return found


def queue_game_priority(stats: dict[str, dict[str, float]], game: str) -> float | None:
    key = game_key(game)
    s = stats.get(key)
    if not s or s["videos"] < 2 or s["views"] < 200:
        return None
    # A modest view-retention blend; this is used only to rank existing Ready rows.
    return s["avg_view_percentage"] + min(20.0, 100.0 * s["subscribers_gained"] / max(1.0, s["views"]))


def bounded_best_first_order(scores: list[float | None], max_move: int = 3) -> list[int]:
    """Stable row-index permutation; best known item advances at most max_move slots."""
    order = list(range(len(scores)))
    known = [(score, idx) for idx, score in enumerate(scores) if score is not None]
    if len(known) < 2:
        return order
    _, winner = max(known, key=lambda pair: (pair[0], -pair[1]))
    destination = max(0, winner - max_move)
    if destination < winner:
        selected = order.pop(winner)
        order.insert(destination, selected)
    return order


def rollback_action(sheets: Any, action_id: str) -> None:
    audit = sheet_values(sheets, f"{AUDIT_TAB}!A2:F5000")
    matches = [r for r in audit if len(r) >= 6 and r[0] == action_id and r[1] == "QUEUE_ROW"]
    if not matches:
        raise RuntimeError(f"No rollback snapshots found for action {action_id}.")
    updates = []
    for row in matches:
        row_number = int(row[2])
        before, after = json.loads(row[4]), json.loads(row[5])
        current_rows = sheet_values(sheets, f"{QUEUE_TAB}!A{row_number}:O{row_number}")
        current = current_rows[0] if current_rows else []
        current += [""] * (15 - len(current))
        if current[:15] != after[:15]:
            raise RuntimeError(f"Rollback stopped: queue row {row_number} changed since action; no rows restored.")
        updates.append({"range": f"{QUEUE_TAB}!A{row_number}:O{row_number}", "values": [before[:15]]})
    sheets.spreadsheets().values().batchUpdate(
        spreadsheetId=SHEET_ID, body={"valueInputOption": "RAW", "data": updates}
    ).execute()
    append_rows(sheets, f"{AUDIT_TAB}!A:F", [[action_id, "ROLLBACK", "", dt.datetime.now(CT).isoformat(), "Restored all verified queue snapshots", ""]])
    print(f"Rolled back queue action {action_id} ({len(updates)} rows).")


def main() -> None:
    sheets_creds = oauth_credentials(os.environ.get("GOOGLE_REFRESH_TOKEN", "").strip(), SHEETS_SCOPES)
    sheets = build("sheets", "v4", credentials=sheets_creds, cache_discovery=False)
    ensure_tabs(sheets)

    rollback_id = os.environ.get("ROLLBACK_ACTION_ID", "").strip()
    if rollback_id:
        rollback_action(sheets, rollback_id)
        return

    # Competitor collection is public; it does not read or copy media.
    competitor, scout_error = public_competitor_snapshot()
    findings = competitor_findings(competitor)
    if scout_error:
        findings.append(scout_error)

    queue_rows = sheet_values(sheets, f"{QUEUE_TAB}!A2:O500")
    analytics_rows: list[dict[str, Any]] = []
    channel_meta = {"channel_id": TARGET_CHANNEL_ID, "channel_title": ""}
    stats: dict[str, dict[str, float]] = {}
    try:
        yt_creds = oauth_credentials(os.environ.get("YOUTUBE_REFRESH_TOKEN", "").strip(), YT_READ_SCOPES)
        yt = build("youtube", "v3", credentials=yt_creds, cache_discovery=False)
        analytics = build("youtubeAnalytics", "v2", credentials=yt_creds, cache_discovery=False)
        end = dt.datetime.now(dt.timezone.utc).date() - dt.timedelta(days=2)  # allow reporting latency
        analytics_rows, channel_meta = fetch_channel_analytics(yt, analytics, end - dt.timedelta(days=89), end)
        posted_labels = posted_video_games(queue_rows)
        coach_lines, stats = channel_findings(analytics_rows, posted_labels)
        findings.extend(coach_lines)
    except Exception as exc:
        error_line = f"Channel Coach unavailable; no analytics-driven queue change ({type(exc).__name__}: {str(exc)[:240]})."
        findings.append(error_line)
        print(error_line)

    now = dt.datetime.now(CT).isoformat(timespec="seconds")

    # Preserve the existing two scheduled daily slots. Current Analytics API reports do not
    # provide reliable publish-hour attribution, so change the plan only when evidence exists.
    append_rows(sheets, f"{PLAN_TAB}!A:D", [[
        now, "Keep existing two daily windows", "No change",
        "YouTube Analytics report lacks publish-hour attribution; keep the current schedule and gather data rather than guessing.",
    ]])

    ready = []
    for sheet_row, row in enumerate(queue_rows, start=2):
        r = row[:15] + [""] * max(0, 15 - len(row))
        if r[1].strip().lower() == "ready" and (r[4].strip() or r[11].strip()):
            ready.append((sheet_row, r))
    sample = ready[:12]
    priority_scores = [queue_game_priority(stats, row[2]) for _, row in sample]
    action_id = ""
    desired_rows = bounded_best_first_order(priority_scores, max_move=3)
    if len(sample) >= 2 and sum(score is not None for score in priority_scores) >= 2 and desired_rows != list(range(len(sample))):
        changed_slots = [i for i, old_index in enumerate(desired_rows) if old_index != i]
        action_id = "advisor-" + uuid.uuid4().hex[:12]
        audit_rows = []
        for i in changed_slots:
            row_num = sample[i][0]
            before = sample[i][1]
            after = sample[desired_rows[i]][1]
            audit_rows.append([action_id, "QUEUE_ROW", str(row_num), now, json.dumps(before, ensure_ascii=False), json.dumps(after, ensure_ascii=False)])
        # Write rollback snapshots first; a failed subsequent write is recoverable/no-op.
        append_rows(sheets, f"{AUDIT_TAB}!A:F", audit_rows)
        updates = [{"range": f"{QUEUE_TAB}!A{sample[i][0]}:O{sample[i][0]}", "values": [sample[desired_rows[i]][1]]} for i in changed_slots]
        sheets.spreadsheets().values().batchUpdate(spreadsheetId=SHEET_ID, body={"valueInputOption": "RAW", "data": updates}).execute()
        findings.append(f"Queue optimizer moved the best-supported topic forward by at most three positions. Rollback ID: {action_id}.")
    if not action_id:
        append_rows(sheets, f"{AUDIT_TAB}!A:F", [["advisor-" + uuid.uuid4().hex[:12], "NO_CHANGE", "", now, "Insufficient comparable topic evidence or no better queue ordering; queue unchanged.", ""]])
        findings.append("Queue optimizer made no change: confidence threshold was not met or the strongest supported topic was already first.")

    # Report final action after all mutations. No queue metadata, credentials, identity or
    # publishing settings are edited by this program.
    if action_id:
        append_rows(sheets, f"{AUDIT_TAB}!A:F", [[action_id, "APPLIED", "", now, f"Ready-only bounded reorder; {len(changed_slots)} rows. Rollback using ROLLBACK_ACTION_ID.", ""]])
        findings.append(f"Queue optimizer reordered Ready rows; rollback ID: {action_id}.")
    findings.append("Posting plan: retained the current two daily windows because available Analytics data does not show reliable publish-hour attribution.")
    report_rows = [["Run time (CT)", "Type", "Finding"]] + [[now, "finding", line] for line in findings]
    # Replace the prior report snapshot so it stays readable; audit and plan remain append-only.
    sheets.spreadsheets().values().clear(spreadsheetId=SHEET_ID, range=f"{REPORT_TAB}!A1:C500").execute()
    sheets.spreadsheets().values().update(
        spreadsheetId=SHEET_ID, range=f"{REPORT_TAB}!A1", valueInputOption="RAW",
        body={"values": report_rows},
    ).execute()
    print(f"Advisor finished for {channel_meta.get('channel_title', 'configured channel')}. Findings: {len(findings)}; queue action: {action_id or 'none'}.")


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print(f"Advisor stopped safely: {type(error).__name__}: {error}", file=sys.stderr)
        raise
