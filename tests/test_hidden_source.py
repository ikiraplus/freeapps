import unittest
import sync_apps as s


class HiddenSourceTests(unittest.TestCase):
    def test_hidden_apps_are_removed_and_restored_when_unhidden(self):
        def app(name, index, **extra):
            return {
                "id": f"TEST-{index}",
                "name": name,
                "bundleId": f"com.example.app{index}",
                "version": "1.0",
                "ipaUrl": f"https://example.com/app{index}.ipa",
                "size": 1000,
                **extra,
            }

        start = app(s.START_APP_NAME, 1)
        visible = app("Visible", 2, hidden=False)
        hidden = app("Hidden", 3, hidden=True)
        source = {"apps": [start, visible, hidden]}
        old_source, _ = s.build_source_from_regram(
            {"apps": [start, visible, dict(hidden, hidden=False)]},
            today="2026-12-04",
        )
        result, report = s.build_source_from_regram(source, old_source, today="2026-12-04")
        self.assertEqual([a["name"] for a in result["apps"]], [s.START_APP_NAME, "Visible"])
        self.assertEqual(report["skipped_hidden"], ["Hidden"])
        self.assertIn("Hidden", report["removed_apps"])
        restored, _ = s.build_source_from_regram(
            {"apps": [start, visible, dict(hidden, hidden=False)]},
            result,
            today="2026-12-04",
        )
        self.assertEqual([a["name"] for a in restored["apps"]], [s.START_APP_NAME, "Visible", "Hidden"])


if __name__ == "__main__":
    unittest.main()
