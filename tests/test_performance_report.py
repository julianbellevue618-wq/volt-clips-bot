import datetime as dt
import importlib.util
from pathlib import Path
import unittest

spec = importlib.util.spec_from_file_location('performance_report', Path('.github/workflows/performance_report.py'))
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)

class PerformanceTests(unittest.TestCase):
    def test_analysis_excludes_recent_and_missing_and_sorts(self):
        def row(id):
            return ['VC', 'Posted', 'Game', '', '', '', 'Creator', '', '', '', '', '', 'https://youtube.com/shorts/' + id]
        now = dt.datetime(2026, 12, 13, tzinfo=dt.timezone.utc)
        videos = {'abcdefghijk': {'snippet': {'publishedAt': '2026-12-11T00:00:00Z', 'title': 'A', 'channelId': 'x'}, 'statistics': {'viewCount': '200'}},
                  'zyxwvutsrqp': {'snippet': {'publishedAt': '2026-12-12T23:00:00Z'}, 'statistics': {'viewCount': '1000'}}}
        result = module.analyze([row('abcdefghijk'), row('zyxwvutsrqp'), row('missing1234')], videos, now)
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]['views_per_day'], 100)
        self.assertIsNone(result[0]['likes'])
        self.assertIn('not proof', module.report(result))

    def test_url_validation(self):
        self.assertEqual(module.video_id('https://www.youtube.com/watch?v=abcdefghijk&t=2'), 'abcdefghijk')
        self.assertIsNone(module.video_id('https://youtube.com/shorts/too-short'))
