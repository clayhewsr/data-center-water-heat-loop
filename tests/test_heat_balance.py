"""Regression checks of the dashboard snapshot without starting Streamlit."""
import importlib.util
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch


# The production function only needs session state. A test stub keeps these
# deterministic checks independent of the Streamlit UI/runtime.
def load_dashboard():
    path = Path(__file__).resolve().parents[1] / "dashboard.py"
    spec = importlib.util.spec_from_file_location("dashboard_under_test", path)
    module = importlib.util.module_from_spec(spec)
    with patch.dict("sys.modules", {
        "streamlit": SimpleNamespace(),
        "streamlit_autorefresh": SimpleNamespace(st_autorefresh=lambda **kw: None),
    }):
        spec.loader.exec_module(module)
    return module


dashboard = load_dashboard()


class HeatBalanceTests(unittest.TestCase):
    def reading(self, **overrides):
        state = SimpleNamespace(
            **(dashboard.CONTROL_DEFAULTS | overrides),
            tank_level_state=85.0,
            thermal_storage_state=78.0,
        )
        with patch.object(dashboard.st, "session_state", state, create=True):
            with patch.object(dashboard.random, "uniform", return_value=0.0):
                reading = dashboard.build_reading()
        return reading, state.thermal_storage_state

    def test_default_recovery_unchanged(self):
        reading, _ = self.reading()
        self.assertEqual(reading["recovered_heat_kw"], 864)
        self.assertAlmostEqual(reading["temperature_rise_c"], 10.2)

    def test_pump_failure_limits_recovery_and_storage_charge(self):
        normal, normal_storage = self.reading()
        failed, failed_storage = self.reading(fault_pump_failure=True)
        # Independent check using the physical conversion from US gpm.
        capacity = failed["water_flow_gpm"] * 3.785411784 / 60 * 4.185 * failed["temperature_rise_c"]
        self.assertLessEqual(failed["recovered_heat_kw"], capacity)
        self.assertLess(failed["recovered_heat_kw"], normal["recovered_heat_kw"])
        self.assertLess(failed_storage, normal_storage)

    def test_zero_flow_or_zero_temperature_rise_cannot_transport_heat(self):
        self.assertEqual(dashboard.heat_transport_capacity_kw(0.0, 10.0), 0.0)
        self.assertEqual(dashboard.heat_transport_capacity_kw(100.0, 0.0), 0.0)

    def test_all_mode_and_load_corners_respect_bound(self):
        for load in (0, 50, 100):
            for demand in (0, 50, 100):
                for mode in ("Auto", "Low", "Normal", "High"):
                    for failure in (False, True):
                        for overtemp in (False, True):
                            with self.subTest(load=load, demand=demand, mode=mode,
                                              failure=failure, overtemp=overtemp):
                                reading, _ = self.reading(
                                    compute_load=load, cooling_demand=demand,
                                    pump_mode=mode, fault_pump_failure=failure,
                                    fault_high_return_temp=overtemp,
                                )
                                d_t = reading["return_temp_c"] - reading["supply_temp_c"]
                                self.assertAlmostEqual(reading["temperature_rise_c"], d_t)
                                capacity = reading["water_flow_gpm"] * 3.785411784 / 60 * 4.185 * max(0, d_t)
                                self.assertGreaterEqual(reading["recovered_heat_kw"], 0)
                                self.assertLessEqual(reading["recovered_heat_kw"], capacity + 1e-8)


if __name__ == "__main__":
    unittest.main()
