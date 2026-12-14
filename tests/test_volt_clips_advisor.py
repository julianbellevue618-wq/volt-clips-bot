import importlib.util
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / ".github/workflows/volt_clips_advisor.py"
spec = importlib.util.spec_from_file_location("volt_clips_advisor", SCRIPT)
advisor = importlib.util.module_from_spec(spec)
assert spec.loader is not None
spec.loader.exec_module(advisor)


class AdvisorLogicTests(unittest.TestCase):
    def test_game_key_normalizes_known_games_and_hashtag(self):
        self.assertEqual(advisor.game_key("GTA VI clutch #shorts"), "gta vi")
        self.assertEqual(advisor.game_key("Insane Minecraft moment"), "minecraft")
        self.assertEqual(advisor.game_key("#League_Of_Legends highlights"), "league of legends")
        self.assertEqual(advisor.game_key("generic clip"), "other")

    def test_queue_ranking_moves_only_supported_winner_by_at_most_three(self):
        self.assertEqual(advisor.bounded_best_first_order([1, 2, 3, 4, 20, None]), [0, 4, 1, 2, 3, 5])
        self.assertEqual(advisor.bounded_best_first_order([1, 5, 3]), [1, 0, 2])
        self.assertEqual(advisor.bounded_best_first_order([1, None, None]), [0, 1, 2])
        order = advisor.bounded_best_first_order([1, 2, 3, 4, 5, 6, 7, 8, 9])
        self.assertEqual(sorted(order), list(range(9)))
        self.assertLessEqual(abs(order.index(8) - 8), 3)

    def test_competitor_report_is_descriptive_and_empty_feed_safe(self):
        self.assertIn("no public sample", advisor.competitor_findings([])[0])
        findings = advisor.competitor_findings([
            {"title": "Funny Minecraft escape", "views": 1000, "duration_seconds": 36},
            {"title": "Epic GTA moment", "views": 500, "duration_seconds": 55},
        ])
        self.assertTrue(any("median: 750" in line for line in findings))
        self.assertTrue(any("Funny Minecraft escape" in line for line in findings))
        self.assertFalse(any("copy" in line.lower() for line in findings))

    def test_analytics_grouping_uses_weighted_average_and_hides_swipe_causality(self):
        report, stats = advisor.channel_findings([
            {"video": "a", "views": 100, "averageViewPercentage": 80, "averageViewDuration": 20, "subscribersGained": 2},
            {"video": "b", "views": 300, "averageViewPercentage": 60, "averageViewDuration": 15, "subscribersGained": 3},
        ], [
            {"id": "a", "snippet": {"title": "Minecraft short"}},
            {"id": "b", "snippet": {"title": "Minecraft funny"}},
        ])
        self.assertEqual(stats["minecraft"]["avg_view_percentage"], 65.0)
        self.assertEqual(stats["minecraft"]["videos"], 2)
        self.assertTrue(any("Viewed/swiped-away is not exposed" in line for line in report))

    def test_posted_video_labels_come_from_sheet_history(self):
        rows = [
            ["VC-013", "Posted", "Minecraft", "Twitch", "source", "", "", "", "", "", "", "", "https://www.youtube.com/shorts/AbCdEfGh123", "", ""],
            ["VC-014", "Ready", "GTA 6", "Twitch", "source", "", "", "", "", "", "", "", "", "", ""],
        ]
        labels = advisor.posted_video_games(rows)
        self.assertEqual(labels, [{"id": "AbCdEfGh123", "snippet": {"title": "Minecraft"}}])

    def test_queue_priority_requires_repeated_evidence(self):
        sparse = {"minecraft": {"videos": 1, "views": 500, "avg_view_percentage": 90, "subscribers_gained": 4}}
        robust = {"minecraft": {"videos": 2, "views": 250, "avg_view_percentage": 70, "subscribers_gained": 2}}
        self.assertIsNone(advisor.queue_game_priority(sparse, "Minecraft"))
        self.assertGreater(advisor.queue_game_priority(robust, "Minecraft"), 70)


if __name__ == "__main__":
    unittest.main()
