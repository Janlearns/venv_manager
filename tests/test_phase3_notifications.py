"""Phase 3 unit tests: Windows Toast XML generation, argument parsing, and action routing."""

from __future__ import annotations

import unittest
import xml.etree.ElementTree as ET

from app.database.models import EnvironmentStatus, VirtualEnvironment
from app.notifications.windows_notification import (
    WindowsNotificationService,
    build_action_args,
    build_inactive_toast_xml,
    parse_action_arguments,
)


class TestPhase3WindowsNotifications(unittest.TestCase):
    def setUp(self) -> None:
        self.sample_env = VirtualEnvironment(
            id="env-1234",
            path=r"D:\Projects\R&D <test>\myproject\venv",
            name="venv",
            python_version="3.11.9",
            disk_usage_bytes=52_428_800,
            status=EnvironmentStatus.INACTIVE,
        )

    def test_toast_xml_is_valid_and_contains_required_actions(self) -> None:
        xml_str = build_inactive_toast_xml(self.sample_env)
        root = ET.fromstring(xml_str)
        self.assertEqual(root.tag, "toast")

        texts = [el.text or "" for el in root.findall(".//binding/text")]
        self.assertIn("Venv sudah tidak dipakai", texts)
        self.assertTrue(any(self.sample_env.path in t for t in texts))

        actions = root.findall(".//actions/action")
        self.assertEqual([a.attrib["content"] for a in actions], ["Hapus", "Biarkan"])
        self.assertEqual(parse_action_arguments(actions[0].attrib["arguments"]), ("delete", "env-1234"))
        # Biarkan is handled by Windows itself and only closes the toast
        self.assertEqual(actions[1].attrib["activationType"], "system")
        self.assertEqual(actions[1].attrib["arguments"], "dismiss")

    def test_action_callbacks_dispatch_correctly(self) -> None:
        called: list[tuple[str, str]] = []
        service = WindowsNotificationService(
            on_review=lambda eid: called.append(("review", eid)),
            on_delete=lambda eid: called.append(("delete", eid)),
            register_aumid=False,
        )

        service.dispatch_action(build_action_args("review", "env-1"))
        service.dispatch_action(build_action_args("delete", "env-2"))

        self.assertEqual(called, [("review", "env-1"), ("delete", "env-2")])

    def test_fallback_used_when_winrt_fails(self) -> None:
        fallback_calls: list[VirtualEnvironment] = []
        service = WindowsNotificationService(
            fallback=fallback_calls.append,
            register_aumid=False,
        )
        # Force WinRT path to return False to test fallback cleanly without popping OS toast during unit tests
        service._show_winrt_toast = lambda _xml: False  # type: ignore[method-assign]

        ok = service.notify_inactive_environment(self.sample_env)
        self.assertTrue(ok)
        self.assertEqual(fallback_calls, [self.sample_env])


if __name__ == "__main__":
    unittest.main()
