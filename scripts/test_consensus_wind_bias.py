#!/usr/bin/env python3
from __future__ import annotations

import math
import unittest
from unittest.mock import patch

import consensus_wind_bias as cwb


import build_historical_model_skill as historical
import model_verification as mv


class ConsensusWindBiasTests(unittest.TestCase):
    def test_manual_hold_excludes_direction_only_even_after_reports_return(self):
        forecast = {"wind_direction_deg": 180.0, "wind_speed_ms": 5.0}
        metar = {"wind_direction_deg": 90.0, "wind_speed_ms": 5.0}
        synop = {"wind_direction_deg": 90.0, "wind_speed_ms": 5.0}
        for valid_time, held in (
            ("2026-11-26T07:00:00Z", False),
            ("2026-11-26T08:00:00Z", False),
            ("2026-11-26T09:00:00+01:00", False),
            ("2026-11-26T08:00:01Z", True),
            ("2026-11-26T09:00:00Z", True),
            ("2026-12-03T08:00:00Z", True),
        ):
            for m, s in ((metar, None), (None, synop), (metar, synop)):
                with self.subTest(valid_time=valid_time, metar=bool(m), synop=bool(s)):
                    f = dict(forecast, valid_time=valid_time)
                    self.assertEqual(mv.wind_direction_is_held(valid_time), held)
                    self.assertEqual(
                        mv.component_scores(f, m, s)["wind"], 100.0 if held else 50.0
                    )
                    acc = cwb._new_accumulator()
                    cwb._consume(acc, f, m, s)
                    self.assertEqual(acc["speed_errors"], [0.0])
                    self.assertEqual(acc["direction_errors"], [] if held else [90.0])
                    self.assertEqual(historical.direction_observation(m, s, valid_time)[3], not held)
                    direction_only = {"valid_time": valid_time, "wind_direction_deg": 180.0}
                    self.assertEqual("wind" in mv.component_scores(direction_only, m, s), not held)

    def test_manual_hold_can_be_explicitly_revoked(self):
        with patch.object(mv, "WIND_DIRECTION_HOLD_AFTER_UTC", None):
            self.assertFalse(mv.wind_direction_is_held("2026-12-03T08:00:00Z"))
            self.assertIsNone(mv.wind_direction_hold_after_utc())

    def test_signed_direction_wraparound(self):
        self.assertAlmostEqual(cwb.signed_circular_error_deg(5.0, 355.0), 10.0)
        self.assertAlmostEqual(cwb.signed_circular_error_deg(355.0, 5.0), -10.0)

    def test_circular_bias_uses_signed_shortest_errors(self):
        self.assertAlmostEqual(cwb.circular_bias_deg([10.0, -10.0]), 0.0, places=9)
        self.assertAlmostEqual(cwb.circular_bias_deg([20.0, 20.0, -10.0]), 10.1, places=1)

    def test_speed_reference_keeps_synop_priority(self):
        m = {"wind_speed_ms": 3.0}
        s = {"wind_speed_ms": 5.0}
        ref = cwb.wind_reference(m, s)
        self.assertEqual(ref["speed_obs_ms"], 5.0)
        self.assertEqual(ref["speed_source"], "SYNOP")

    def test_direction_reference_prefers_regular_metar_reference(self):
        m = {
            "wind_direction_reference_deg": 270.0,
            "wind_direction_reference_speed_ms": 4.0,
            "wind_direction_reference_source": "METAR_SINGLE",
            "wind_direction_deg": 250.0,
            "wind_speed_ms": 4.0,
        }
        s = {"wind_direction_deg": 230.0, "wind_speed_ms": 6.0}
        ref = cwb.wind_reference(m, s)
        self.assertEqual(ref["direction_obs_deg"], 270.0)
        self.assertEqual(ref["direction_source"], "METAR_SINGLE")
        self.assertTrue(ref["direction_reliable"])

    def test_weak_single_metar_direction_is_excluded(self):
        m = {
            "wind_direction_reference_deg": 90.0,
            "wind_direction_reference_speed_ms": 1.0,
            "wind_direction_reference_source": "METAR_SINGLE",
        }
        ref = cwb.wind_reference(m, None)
        self.assertFalse(ref["direction_reliable"])

    def test_three_metar_circular_mean_remains_reliable_in_weak_wind(self):
        m = {
            "wind_direction_reference_deg": 2.0,
            "wind_direction_reference_speed_ms": 1.0,
            "wind_direction_reference_source": "METAR_3_CIRCULAR_MEAN",
        }
        ref = cwb.wind_reference(m, None)
        self.assertTrue(ref["direction_reliable"])

    def test_summary_reports_bias_and_mae(self):
        acc = cwb._new_accumulator()
        acc["speed_errors"].extend([1.0, -0.5, 1.5])
        acc["direction_errors"].extend([10.0, -5.0, 15.0])
        out = cwb._summary(acc)
        self.assertEqual(out["wind_speed"]["n"], 3)
        self.assertAlmostEqual(out["wind_speed"]["bias_ms"], 0.667, places=3)
        self.assertAlmostEqual(out["wind_speed"]["mae_ms"], 1.0, places=3)
        self.assertEqual(out["wind_direction"]["n"], 3)
        self.assertTrue(math.isfinite(out["wind_direction"]["circular_bias_deg"]))
        self.assertAlmostEqual(out["wind_direction"]["circular_mae_deg"], 10.0, places=2)


if __name__ == "__main__":
    unittest.main()
