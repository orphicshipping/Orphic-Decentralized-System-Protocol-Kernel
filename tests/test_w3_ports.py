# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
import struct
from pathlib import Path

from odsp.metrology_contract import case
from odsp.net_geomatics.common import example_raster
from odsp.net_geomatics.earth_observation import evi, example_index, named_index, radiometry, savi
from odsp.net_geomatics.radiometry import brightness_temperature, optical_depth, planck, transmission
from odsp.ply_points import PlyRejected, load_ply_bytes
from odsp.rs_operations import PIN_REVISION, RsRefusal, load_contract_result, validate_pin, validate_request
from tests.support import OdspTest

_ROOT = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "pilot"


class W3PortTest(OdspTest):
    def test_planck_and_brightness_temperature_match_the_pilot_reference(self) -> None:
        emitted = planck({"wavelength_um": 10.0, "temperature_k": 300.0})
        self.assertAlmostEqual(emitted["spectral_radiance_w_m2_sr_um"], 9.924033330070701, delta=2e-12)
        inverse = brightness_temperature(
            {"wavelength_um": 10.0, "spectral_radiance_w_m2_sr_um": emitted["spectral_radiance_w_m2_sr_um"]}
        )
        self.assertAlmostEqual(inverse["brightness_temperature_k"], 300.0, delta=1e-9)
        self.assertTrue(any("not land surface temperature" in item for item in inverse["limitations"]))
        self.assertAlmostEqual(transmission({"optical_depth": math_ln2(), "air_mass": 2.0})["transmittance"], 0.25, delta=1e-12)
        self.assertAlmostEqual(optical_depth({"transmittance": 0.5, "air_mass": 2.0})["optical_depth"], 0.34657359027997264, delta=1e-12)

    def test_named_band_indices_and_thermal_scale(self) -> None:
        index = example_index()
        self.assertEqual(index["valid_cell_count"], 3)
        self.assertAlmostEqual(index["raster"]["values"][0][0], 0.6, delta=1e-12)
        nir = example_raster([[0.5]], "reflectance")
        red = example_raster([[0.1]], "reflectance")
        blue = example_raster([[0.05]], "reflectance")
        self.assertEqual(named_index("ndvi", nir, red)["index"], "ndvi")
        self.assertEqual(named_index("ndwi", red, nir)["bands"]["a"], "green")
        self.assertAlmostEqual(savi(nir, red, 0.5)["raster"]["values"][0][0], 1.5 * 0.4 / 1.1, delta=1e-12)
        self.assertEqual(evi(nir, red, blue)["index"], "evi")
        thermal = radiometry(
            {
                "raster": example_raster([[1000, None]], "digital_number"),
                "scale": 0.1,
                "offset": 200.0,
                "output_unit": "K",
                "coefficient_source": "operator-supplied brightness scale",
            }
        )
        self.assertEqual(thermal["raster"]["values"], [[300.0, None]])

    def test_metrology_examples_and_rs_contract_vector(self) -> None:
        for name in ("sampled-plane.v1.json", "freight-envelope.v1.json", "visible-lean.v1.json"):
            checked = case((_ROOT / "metrology" / name).read_bytes())
            self.assertEqual(checked["schema"], "ciw.metrology-case.v1")
            self.assertIn(checked["profile"], name)
        pin = json.loads((_ROOT / "spatial" / "rs-provider-pin.json").read_text())
        self.assertEqual(validate_pin(pin)["revision"], PIN_REVISION)
        result = load_contract_result((_ROOT / "rs" / "contract-result.json").read_bytes())
        self.assertEqual(result["crs"], "EPSG:32617")
        self.assertEqual(result["valid_count"], 13)
        self.assertAlmostEqual(result["mean"], 0.46153846153846145, delta=1e-15)
        self.assertFalse(result["executed_worker"])
        with self.assertRaises(RsRefusal) as caught:
            validate_request(
                "rs.index.ndvi.v1",
                {"request": {"entity": {"kind": "person", "id": "a"}, "room": "PAYLOAD", "window": [0, 0, 2, 2], "quality": "none"}},
            )
        self.assertEqual(caught.exception.code, "person_yield")

    def test_binary_ply_matches_the_ascii_points(self) -> None:
        header = (
            b"ply\nformat binary_little_endian 1.0\nelement vertex 2\n"
            b"property float x\nproperty float y\nproperty float z\nend_header\n"
        )
        raw = header + struct.pack("<ffffff", 0.0, 0.0, 0.0, 2.0, 0.0, 0.0)
        self.assertEqual(load_ply_bytes(raw), [[0.0, 0.0, 0.0], [2.0, 0.0, 0.0]])
        refused = b"ply\nformat binary_little_endian 1.0\nelement vertex 1\nproperty list uchar int x\nend_header\n"
        with self.assertRaises(PlyRejected):
            load_ply_bytes(refused)


def math_ln2() -> float:
    import math

    return math.log(4) / 2
