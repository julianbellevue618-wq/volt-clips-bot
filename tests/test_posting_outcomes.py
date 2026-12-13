"""Tests for honest posting outcomes without external services or media dependencies."""
import ast
import unittest
from pathlib import Path
from unittest.mock import MagicMock

SOURCE = Path('.github/workflows/clipper_bot.py').read_text()


def load_functions(*names):
    tree = ast.parse(SOURCE)
    functions = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name in names]
    # Annotations need not be evaluated for these isolated tests.
    module = ast.Module(body=[ast.ImportFrom(module='__future__', names=[ast.alias(name='annotations')], level=0), *functions], type_ignores=[])
    namespace = {'SPREADSHEET_ID': 'sheet-id', 'CAMPAIGN_TAB': 'Campaigns'}
    exec(compile(ast.fix_missing_locations(module), '<clipper>', 'exec'), namespace)
    return namespace


class OutcomeTests(unittest.TestCase):
    def test_blocked_campaign_writes_status_and_fails(self):
        ns = load_functions('report_blocked_campaign')
        sheets = MagicMock()
        with self.assertRaisesRegex(RuntimeError, 'AutoFeed.*Waiting'):
            ns['report_blocked_campaign'](sheets, {'sheet_row': 5, 'name': 'AutoFeed'}, 'Waiting for watermark')
        sheets.spreadsheets().values().update.assert_called_once_with(
            spreadsheetId='sheet-id', range='Campaigns!J5', valueInputOption='USER_ENTERED',
            body={'values': [['Waiting for watermark']]},
        )
        sheets.spreadsheets().values().update().execute.assert_called_once()

    def test_main_has_no_silent_no_post_path(self):
        tree = ast.parse(SOURCE)
        main = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == 'main')
        # The only returns should be the compilation dispatch and a successful short upload.
        returns = [n for n in ast.walk(main) if isinstance(n, ast.Return)]
        self.assertEqual(len(returns), 2)
        self.assertIsInstance(main.body[-1], ast.Raise)


if __name__ == '__main__':
    unittest.main()
