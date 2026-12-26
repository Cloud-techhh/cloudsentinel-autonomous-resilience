import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from control_plane.orchestrator import fis


class FisTest(unittest.TestCase):
    def test_guard(self):
        policy = json.loads(fis.DESIGN.read_text())["executionPolicy"]
        with self.assertRaises(RuntimeError):
            fis.validate({}, "x", policy)
        policy["fisExecutionEnabled"] = True
        with self.assertRaises(RuntimeError):
            fis.validate({"id": "x"}, "y", policy)

    def simulate(self, healthy, timeout=False, unsafe=False):
        with tempfile.TemporaryDirectory() as directory, patch.object(fis, "Path", return_value=Path(directory)), \
                patch.object(fis, "preflight", return_value={"a", "b"}), patch.object(fis, "aws") as aws, \
                patch.object(fis, "heartbeat"), patch.object(fis.time, "sleep"), \
                patch.object(fis, "probe", side_effect=[True, healthy, True]), \
                patch.object(fis, "snapshot", side_effect=[({"a"}, {"a"}, 2), ({"a","c"}, {"a","c"}, 2)]):
            aws.side_effect = [{"MetricAlarms":[dict(StateValue="OK", AlarmArn=fis.ALARM,
                MetricName="ServiceUnhealthy", Namespace="CloudSentinel/Dev", Period=10,
                EvaluationPeriods=1, Threshold=1, Statistic="Maximum",
                TreatMissingData="ignore" if unsafe else "breaching",
                ComparisonOperator="GreaterThanOrEqualToThreshold")]}, {"experiment":{"id":"one"}},
                               {"experiment":{"state":{"status":"running"}}},
                               {"experiment":{"state":{"status":"completed" if healthy else "stopping"}}}]
            if unsafe:
                with self.assertRaisesRegex(RuntimeError, "unsafe stop alarm"):
                    fis.run("x", "x")
                self.assertEqual(aws.call_count, 1)
            elif timeout:
                with patch.object(fis.time, "monotonic", side_effect=[0, 0, 61]):
                    with self.assertRaises(TimeoutError):
                        fis.run("x", "x")
                aws.assert_called_with("fis", "stop-experiment", "--id", "one")
            elif healthy:
                fis.run("x", "x")
                result = json.loads((Path(directory)/"fis-x.jsonl").read_text().splitlines()[-1])
                self.assertEqual(result["score"], 100)
            else:
                with self.assertRaisesRegex(RuntimeError, "service failure"):
                    fis.run("x", "x")
                aws.assert_called_with("fis", "stop-experiment", "--id", "one")

    def test_replacement(self):
        self.simulate(True)

    def test_stop(self):
        self.simulate(False)

    def test_timeout_stops(self):
        self.simulate(False, timeout=True)

    def test_missing_data_must_trip(self):
        self.simulate(False, unsafe=True)
