# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from odsp.calibration_status import calibration_status
from tests.support import OdspTest


class PhysicalTest(OdspTest):
    def test_calibration_is_applicable_only_inside_the_declared_interval(self) -> None:
        run = {
            "metadata": {
                "rci_source": {
                    "sensors": [
                        {
                            "name": "gauge",
                            "measurement": {
                                "calibration": {
                                    "calibration_id": "cal-1",
                                    "valid_from": "2026-01-01T00:00:00Z",
                                    "valid_until": "2026-06-01T00:00:00Z",
                                },
                                "records": [
                                    {"schema": "measurement-record.v1", "observed_at": "2026-02-01T00:00:00Z"}
                                ],
                            },
                        }
                    ]
                }
            }
        }
        status = calibration_status(run, "2026-03-01T00:00:00Z")
        self.assertTrue(status[0]["acquisition"]["applicable_at_acquisition"])
        self.assertTrue(status[0]["serving"]["current_applicability"])
        later = calibration_status(run, "2026-07-01T00:00:00Z")
        self.assertTrue(later[0]["serving"]["expired"])
        self.assertFalse(later[0]["serving"]["current_applicability"])
        self.assertEqual(calibration_status({"metadata": {}}), [])
