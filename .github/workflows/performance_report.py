#!/usr/bin/env python3
"""Read-only performance report for queue-linked uploads; never changes publishing code."""
import datetime as dt
import json
import os
import re
import statistics
from pathlib import Path


def video_id(url):
    match = re.search(r'(?:youtu\.be/|youtube\.com/(?:shorts/|watch\?v=))([\w-]{11})(?:[?&#/]|$)', str(url))
    return match.group(1) if match else None


def analyze(rows, videos, now=None):
    now = now or dt.datetime.now(dt.timezone.utc)
    result = []
    for row in rows:
        if len(row) < 13 or str(row[1]).strip().lower() != 'posted':
            continue
        vid = video_id(row[12])
        video = videos.get(vid)
        if not video:
            continue
        snippet, stats = video.get('snippet', {}), video.get('statistics', {})
        try:
            published = dt.datetime.fromisoformat(snippet['publishedAt'].replace('Z', '+00:00'))
            age_hours = (now - published).total_seconds() / 3600
            if age_hours < 24:
                continue
            views = int(stats.get('viewCount', 0))
            result.append({'id': vid, 'game': row[2], 'creator': row[6],
                           'title': snippet.get('title', ''), 'age_hours': round(age_hours, 1),
                           'views': views, 'views_per_day': round(views * 24 / age_hours, 2),
                           'likes': int(stats['likeCount']) if 'likeCount' in stats else None,
                           'comments': int(stats['commentCount']) if 'commentCount' in stats else None})
        except (KeyError, ValueError, TypeError):
            continue
    return sorted(result, key=lambda item: item['views_per_day'], reverse=True)


def report(items):
    lines = ['# Volt Clips performance review', '',
             'Read-only report for queue-linked videos at least 24 hours old. Views/day is a rough lifetime average, not a causal measure. Private or unavailable videos may be absent.', '']
    if not items:
        return '\n'.join(lines + ['Not enough accessible, eligible posts to assess yet.', ''])
    baseline = statistics.median(x['views_per_day'] for x in items)
    lines += [f"Eligible videos: {len(items)}; median lifetime views/day: {baseline:.2f}.", '',
              '| Video | Game | Creator | Age (hours) | Views | Views/day | Likes | Comments |',
              '| --- | --- | --- | ---: | ---: | ---: | ---: | ---: |']
    for x in items:
        clean = lambda v: str(v).replace('|', '\\|').replace('\n', ' ')
        lines.append(f"| [{clean(x['title'])}](https://www.youtube.com/watch?v={x['id']}) | {clean(x['game'])} | {clean(x['creator'])} | {x['age_hours']} | {x['views']} | {x['views_per_day']} | {x['likes'] if x['likes'] is not None else '—'} | {x['comments'] if x['comments'] is not None else '—'} |")
    lines += ['', '## Review guidance',
              '- Compare top and bottom posts at similar ages; views per day alone can favor recent spikes or older viral posts.',
              '- Check retention, traffic sources, audience geography, and copyright in YouTube Studio before changing strategy.',
              '- Treat differences as hypotheses, not proof. No settings or code are changed automatically.',
              '- Propose any improvements through a reviewed pull request; this report does not generate PRs.', '']
    return '\n'.join(lines)


def main():
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from googleapiclient.discovery import build
    client = os.environ['GOOGLE_CLIENT_ID']
    secret = os.environ['GOOGLE_CLIENT_SECRET']
    def credentials(token):
        c = Credentials(None, refresh_token=token, token_uri='https://oauth2.googleapis.com/token', client_id=client, client_secret=secret)
        c.refresh(Request())
        return c
    sheets = build('sheets', 'v4', credentials=credentials(os.environ['GOOGLE_REFRESH_TOKEN']), cache_discovery=False)
    yt = build('youtube', 'v3', credentials=credentials(os.environ.get('YOUTUBE_REFRESH_TOKEN') or os.environ['GOOGLE_REFRESH_TOKEN']), cache_discovery=False)
    channel = yt.channels().list(part='id', mine=True).execute().get('items', [])
    target = os.environ['TARGET_CHANNEL_ID']
    if len(channel) != 1 or channel[0]['id'] != target:
        raise RuntimeError('YouTube token does not resolve to the expected channel; refusing to analyze.')
    rows = sheets.spreadsheets().values().get(spreadsheetId=os.environ['SPREADSHEET_ID'], range='Clips_Queue!A2:O500').execute().get('values', [])
    ids = list(dict.fromkeys(v for row in rows if len(row) > 12 and str(row[1]).strip().lower() == 'posted' if (v := video_id(row[12]))))
    videos = {}
    for offset in range(0, len(ids), 50):
        data = yt.videos().list(part='snippet,statistics', id=','.join(ids[offset:offset+50])).execute()
        for video in data.get('items', []):
            if video.get('snippet', {}).get('channelId') == target:
                videos[video['id']] = video
    Path('performance-report.md').write_text(report(analyze(rows, videos)), encoding='utf-8')
    print(f'Performance report created for {len(videos)} accessible queue-linked videos.')


if __name__ == '__main__':
    main()
