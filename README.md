# Volt Clips

## Competitor Scout & Channel Coach

A separate weekly GitHub Actions workflow reads public RedArcade video metadata and Volt Clips' own YouTube Analytics, then writes findings to the existing queue spreadsheet:

- `Advisor_Report` — public sample and channel-performance findings.
- `Posting_Plan` — records whether the current posting windows should stay or change; timing is left alone until there is evidence.
- `Advisor_Audit` — append-only queue snapshots and rollback IDs.

The optimizer may only reorder existing `Ready` rows among the first 12 queue entries, and only when topic performance has at least two videos and 200 views. It moves the best-supported item forward by no more than three positions. It never edits clip titles, URLs, campaign details, channel identity, or credentials, and it never uploads. To undo a still-unchanged queue action, manually run **Volt Clips — Competitor Scout & Channel Coach** with its `rollback_action_id` input copied from `Advisor_Audit`.

The YouTube refresh token secret must retain the existing upload authorization and include `https://www.googleapis.com/auth/yt-analytics.readonly`. The workflow also uses the existing `GOOGLE_REFRESH_TOKEN` Sheets authorization. Never put tokens in the repository or chat. Viewed/swiped-away is not available from the report used here; the advisor does not guess why a viewer swiped.

Run the advisor tests with `python -m unittest discover -s tests -v`.
