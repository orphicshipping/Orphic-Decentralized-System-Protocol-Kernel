# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import unittest

from odsp.canonical import canonical_bytes, digest_of
from odsp.instruments import covariance


class CanonicalEncoderTest(unittest.TestCase):
    def test_one_encoder_and_a_stable_vector(self) -> None:
        self.assertIs(covariance.canonical_bytes, canonical_bytes)
        self.assertIs(covariance.digest_of, digest_of)
        payload = {"z": 1, "a": "b"}
        self.assertEqual(canonical_bytes(payload), b'{"a":"b","z":1}')
        self.assertEqual(
            digest_of(payload),
            "sha256:db47b35af23e0e7dca1fef53db7bff6c0d24fc5b8a45a5acc8e560526c1a4094",
        )
