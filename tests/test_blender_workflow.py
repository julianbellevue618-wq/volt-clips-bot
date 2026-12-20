"""Static safety checks; a real Blender run is still needed to validate rendering."""
import ast
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class BlenderWorkflowTests(unittest.TestCase):
    def test_blender_script_compiles_and_contains_armature_animation(self):
        path = ROOT / 'ruletown/blender_rig_test.py'
        text = path.read_text()
        tree = ast.parse(text, filename=str(path))
        compile(tree, str(path), 'exec')
        self.assertIn("modifier = obj.modifiers.new('Armature', 'ARMATURE')", text)
        self.assertIn("pose.keyframe_insert(data_path='rotation_euler'", text)
        self.assertIn("scene.cycles.device = 'CPU'", text)
        self.assertIn('scene.frame_start, scene.frame_end = 1, 24', text)

    def test_workflow_is_manual_public_only_and_has_no_publish_access(self):
        text = (ROOT / '.github/workflows/ruletown-blender-test.yml').read_text()
        self.assertIn('workflow_dispatch:', text)
        self.assertIn('github.event.repository.private == false', text)
        self.assertIn('runs-on: ubuntu-24.04', text)
        self.assertIn('timeout-minutes: 30', text)
        self.assertNotIn('\n  schedule:', text)
        self.assertNotIn('${{ secrets.', text)
        self.assertNotIn('ruletown/bot.py', text)
        self.assertNotIn('youtube', text.lower().replace('youtube access', ''))
        self.assertIn('retention-days: 1', text)


if __name__ == '__main__':
    unittest.main()
