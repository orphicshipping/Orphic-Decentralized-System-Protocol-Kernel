# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from odsp.panel import panel_action, readiness, views
from tests.support import OdspTest


class CharterPanelTest(OdspTest):
    def test_the_panel_cannot_clear_a_hold_retry_or_edit_a_grant(self) -> None:
        for action in ("clear_hold", "retry", "restart", "grant_edit", "clear_fence", "reset"):
            result = panel_action(action)
            self.assertEqual(result["status"], "refused")
            self.assertEqual(result["code"], "panel_action_refused")
            self.assertEqual(result["action"], action)
            self.assertFalse(result["clears_hold"])
            self.assertFalse(result["retries"])
            self.assertFalse(result["authorizes_execution"])
        unknown = panel_action("invented")
        self.assertEqual(unknown["status"], "refused")
        self.assertEqual(unknown["code"], "unknown_panel_action")
        self.assertFalse(unknown["authorizes_execution"])
        ready = readiness()
        self.assertEqual(ready["status"], "inspect")
        self.assertFalse(ready["starts_container"])
        self.assertFalse(ready["creates_checkpoint"])
        self.assertFalse(ready["clears_hold"])
        self.assertFalse(ready["authorizes_operation"])
        document = views(self.world(grants=["capabilities.list"]).store)
        self.assertFalse(document["resolves_reviews"])
        self.assertFalse(document["clears_holds"])
        self.assertFalse(document["retries"])
        self.assertFalse(document["edits_grants"])
