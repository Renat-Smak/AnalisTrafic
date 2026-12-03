import json
import tempfile
import unittest
from pathlib import Path

from detector.features import FEATURES, parse_features
from detector.model import Detector, calibrate
from scripts.train import check_splits, evaluate


def flow(count):
    return dict(zip(FEATURES, (0.25, count, 3, 10 * count, 10, 2500)))


class ModelTests(unittest.TestCase):
    def test_strict_threshold_limits_false_alarms_including_ties(self):
        scores = [0] * 19 + [1]
        self.assertEqual(calibrate(scores), 0)
        self.assertEqual(calibrate([1] * 19 + [2] * 2), 2)
        self.assertEqual(calibrate([0, 1, 2]), 2)

    def test_only_declared_features_affect_score(self):
        model = Detector.fit([flow(i) for i in range(1, 11)], k=2)
        normal = flow(4)
        self.assertEqual(model.predict(normal), model.predict({**normal, "label": 1, "scenario": "test"}))
        changed = {**normal, "flow_duration": 1e5}
        self.assertGreater(model.predict(changed)["score"], model.predict(normal)["score"])
        self.assertIn("Длительность", model.predict(changed)["reason"])

    def test_input_rejects_bad_fields(self):
        for field, value in [("flow_duration", "nan"), ("flow_iat.avg", "inf"),
                             ("fwd_pkts_tot", 1.5), ("bwd_pkts_tot", -1), ("fwd_pkts_tot", True)]:
            with self.subTest(field=field, value=value), self.assertRaisesRegex(ValueError, field):
                parse_features({**flow(5), field: value})
        with self.assertRaises(ValueError):
            parse_features({})

    def test_reload_preserves_decision_and_rejects_corruption(self):
        model = Detector.fit([flow(i) for i in range(10)], k=3)
        model.threshold = model.predict(flow(4))["score"]
        self.assertFalse(model.predict(flow(4))["anomaly"])
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "model.json"
            model.save(path)
            self.assertEqual(Detector.load(path).predict(flow(50)), model.predict(flow(50)))
            data = json.loads(path.read_text(encoding="utf-8"))
            data["scales"][0] = 0
            path.write_text(json.dumps(data), encoding="utf-8")
            with self.assertRaises(ValueError):
                Detector.load(path)

    def test_overlapping_split_rejected(self):
        rows = [(flow(2), 0, "normal")]
        validation = [(flow(2), 0, "normal"), (flow(4), 1, "other")]
        with self.assertRaisesRegex(ValueError, "одинаковые векторы"):
            check_splits({"train": rows, "validation": validation})

    def test_confusion_matrix_orientation(self):
        rows = [(0, "normal", {"knn": 0}), (0, "normal", {"knn": 3}),
                (1, "event", {"knn": 3}), (1, "event", {"knn": 1}), (1, "event", {"knn": 0})]
        metrics, scenarios = evaluate(rows, "knn", 1)
        self.assertEqual([metrics[key] for key in ("tp", "tn", "fp", "fn")], [1, 1, 1, 2])
        self.assertAlmostEqual(metrics["recall"], 1 / 3)
        self.assertIsNone(scenarios[1]["recall"])
        self.assertEqual(scenarios[1]["flagged_rate"], 0.5)
