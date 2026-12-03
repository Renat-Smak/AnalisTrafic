"""Обучение, калибровка порога и оценка на размеченных сетевых потоках."""

import argparse
import csv
import gzip
import hashlib
import json
import os
import sys
from collections import Counter
from contextlib import ExitStack, contextmanager
from pathlib import Path
from tempfile import mkstemp

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from detector.features import FEATURES, FEATURE_LABELS, parse_features
from detector.model import Detector, calibrate


MODEL_NAME = "Метод ближайших соседей"
BASELINE_NAME = "Максимальное отклонение одного признака"
TARGET_FPR = 0.05


def load_split(path):
    rows = []
    with gzip.open(path, "rt", encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        expected = {*FEATURES, "label", "scenario"}
        if not expected.issubset(reader.fieldnames or ()):
            raise ValueError(f"{path.name}: отсутствуют обязательные столбцы")
        for number, row in enumerate(reader, 2):
            if row["label"] not in ("0", "1") or not row["scenario"]:
                raise ValueError(f"{path.name}, строка {number}: нет метки или сценария")
            try:
                values = parse_features(row)
            except ValueError as exc:
                raise ValueError(f"{path.name}, строка {number}: {exc}") from exc
            rows.append((values, int(row["label"]), row["scenario"]))
    if not rows:
        raise ValueError(f"{path.name}: выборка пуста")
    return rows


def check_splits(splits):
    if any(label for _, label, _ in splits["train"]):
        raise ValueError("В обучающей выборке встречены потоки с меткой атаки")
    seen = set()
    for split_name, rows in splits.items():
        if split_name != "train" and {label for _, label, _ in rows} != {0, 1}:
            raise ValueError(f"{split_name}: для оценки нужны оба класса")
        vectors = {tuple(values[name] for name in FEATURES) for values, _, _ in rows}
        if not seen.isdisjoint(vectors):
            raise ValueError(f"{split_name}: одинаковые векторы попали в разные выборки")
        seen.update(vectors)


def ratio(count, total):
    return count / total if total else 0.0


def class_metrics(tp, fp, fn):
    return {
        "precision": ratio(tp, tp + fp),
        "recall": ratio(tp, tp + fn),
        "f1": ratio(2 * tp, 2 * tp + fp + fn),
        "support": tp + fn,
    }


def evaluate(scored_rows, method, threshold):
    confusion = Counter()
    scenarios = {}
    for label, scenario, scores in scored_rows:
        flagged = scores[method] > threshold
        confusion[label, flagged] += 1
        counts = scenarios.setdefault(scenario, {"name": scenario, "label": label, "total": 0, "flagged": 0})
        if counts["label"] != label:
            raise ValueError(f"Сценарию {scenario} присвоены разные метки")
        counts["total"] += 1
        counts["flagged"] += int(flagged)
    tp, fn = confusion[1, True], confusion[1, False]
    fp, tn = confusion[0, True], confusion[0, False]
    attack = class_metrics(tp, fp, fn)
    normal = class_metrics(tn, fn, fp)
    metrics = {
        "tp": tp, "tn": tn, "fp": fp, "fn": fn,
        "precision": attack["precision"], "recall": attack["recall"], "f1": attack["f1"],
        "fpr": ratio(fp, fp + tn), "accuracy": ratio(tp + tn, sum(confusion.values())),
        "classes": {"normal": normal, "attack": attack},
    }
    for counts in scenarios.values():
        fraction = counts["flagged"] / counts["total"]
        counts["flagged_rate"] = fraction
        counts["recall"] = fraction if counts["label"] == 1 else None
    return metrics, [scenarios[name] for name in sorted(scenarios)]


def score_rows(model, rows):
    return [
        (label, scenario, {"knn": model.predict(values)["score"], "baseline": model.baseline_score(values)})
        for values, label, scenario in rows
    ]


@contextmanager
def staged_output(destination):
    # В Windows новый файл должен наследовать права конечной папки.
    fd, filename = mkstemp(dir=destination.parent, prefix=destination.name + ".", suffix=".tmp")
    os.close(fd)
    path = Path(filename)
    try:
        yield path
    finally:
        path.unlink(missing_ok=True)


def train(data_dir, models_dir, reports_dir):
    files = {name: data_dir / f"{name}.csv.gz" for name in ("train", "validation", "test")}
    splits = {name: load_split(path) for name, path in files.items()}
    check_splits(splits)
    model = Detector.fit(values for values, _, _ in splits["train"])
    validation = score_rows(model, splits["validation"])
    normals = [scores for label, _, scores in validation if label == 0]
    model.threshold = calibrate((scores["knn"] for scores in normals), TARGET_FPR)
    baseline_threshold = calibrate((scores["baseline"] for scores in normals), TARGET_FPR)

    test = score_rows(model, splits["test"])
    test_metrics, test_scenarios = evaluate(test, "knn", model.threshold)
    base_metrics, base_scenarios = evaluate(test, "baseline", baseline_threshold)
    validation_metrics, _ = evaluate(validation, "knn", model.threshold)
    validation_base, _ = evaluate(validation, "baseline", baseline_threshold)
    results = {
        "model_id": "knn", "model_name": MODEL_NAME, "threshold": model.threshold,
        "baseline_name": BASELINE_NAME, "baseline_threshold": baseline_threshold,
        "features": list(FEATURE_LABELS.values()), "k": model.k, "reference_size": len(model.reference),
        "seed": 42, "target_fpr": TARGET_FPR, "calibration_normals": len(normals),
        "counts": {name: len(rows) for name, rows in splits.items()},
        "sha256": {name: hashlib.sha256(path.read_bytes()).hexdigest() for name, path in files.items()},
        "validation": validation_metrics, "validation_baseline": validation_base,
        "test": test_metrics, "baseline": base_metrics, "scenarios": test_scenarios,
    }

    models_dir.mkdir(parents=True, exist_ok=True)
    reports_dir.mkdir(parents=True, exist_ok=True)
    with ExitStack() as stack:
        model_path = stack.enter_context(staged_output(models_dir / "detector.json"))
        result_path = stack.enter_context(staged_output(reports_dir / "results.json"))
        scenario_path = stack.enter_context(staged_output(reports_dir / "by_scenario.csv"))
        model.save(model_path)
        with scenario_path.open("w", encoding="utf-8-sig", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=("model", "name", "label", "total", "flagged", "flagged_rate", "recall"))
            writer.writeheader()
            for name, records in (("knn", test_scenarios), ("baseline", base_scenarios)):
                for counts in records:
                    writer.writerow({"model": name, **counts})
        result_path.write_text(json.dumps(results, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        model_path.replace(models_dir / "detector.json")
        scenario_path.replace(reports_dir / "by_scenario.csv")
        result_path.replace(reports_dir / "results.json")
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, default=ROOT / "data")
    parser.add_argument("--models-dir", type=Path, default=ROOT / "models")
    parser.add_argument("--reports-dir", type=Path, default=ROOT / "reports")
    args = parser.parse_args()
    try:
        results = train(args.data_dir, args.models_dir, args.reports_dir)
    except (OSError, ValueError) as exc:
        parser.exit(1, f"Ошибка обучения: {exc}\n")
    test = results["test"]
    print(f"Контрольных потоков: {results['counts']['test']}")
    print(f"Полнота: {test['recall']:.3f}. F1: {test['f1']:.3f}. Доля ложных тревог: {test['fpr']:.3f}.")


if __name__ == "__main__":
    main()
