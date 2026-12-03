"""Детектор ближайших соседей, обучаемый на обычном трафике."""

import heapq
import json
import math
import random
import statistics
from dataclasses import asdict, dataclass
from operator import itemgetter
from pathlib import Path

from .features import FEATURES, FEATURE_LABELS, parse_features


def log_features(row):
    values = parse_features(row)
    return [math.log1p(values[name]) for name in FEATURES]


def standardize(vector, centers, scales):
    return [(v - c) / s for v, c, s in zip(vector, centers, scales)]


def calibrate(normal_scores, false_alarm_rate=0.05):
    """Доля оценок строго выше порога не превышает заданной доли ложных тревог."""
    if not 0 < false_alarm_rate < 1:
        raise ValueError("Допустимая доля ложных тревог должна лежать между 0 и 1")
    ordered = sorted(normal_scores)
    if not ordered:
        raise ValueError("Для калибровки нужны обычные потоки")
    allowed_alarms = math.floor(len(ordered) * false_alarm_rate)
    return ordered[len(ordered) - allowed_alarms - 1]


def finite_number(value):
    return type(value) in (float, int) and math.isfinite(value)


def valid_vector(value):
    return isinstance(value, list) and len(value) == len(FEATURES) and all(
        finite_number(x) for x in value
    )


@dataclass
class Detector:
    centers: list
    scales: list
    reference: list
    k: int
    threshold: float

    @classmethod
    def fit(cls, normal_rows, *, k=5, reference_size=512, seed=42):
        vectors = [log_features(row) for row in normal_rows]
        if not 1 <= k <= min(len(vectors), reference_size):
            raise ValueError("Для выбранного числа соседей недостаточно обучающих потоков")
        columns = list(zip(*vectors))
        centers = [statistics.fmean(col) for col in columns]
        scales = [statistics.pstdev(col) or 1.0 for col in columns]
        sample = random.Random(seed).sample(vectors, min(reference_size, len(vectors)))
        reference = [standardize(vector, centers, scales) for vector in sample]
        return cls(centers, scales, reference, k, 0.0)

    def transform(self, row):
        return standardize(log_features(row), self.centers, self.scales)

    def baseline_score(self, row):
        """Наибольшее отклонение одного признака от среднего в единицах СКО."""
        return max(map(abs, self.transform(row)))

    def predict(self, row):
        point = self.transform(row)
        distances = ((math.dist(point, ref), ref) for ref in self.reference)
        neighbors = heapq.nsmallest(self.k, distances, key=itemgetter(0))
        # Квадрат оценки раскладывается в сумму вкладов отдельных признаков.
        score = math.sqrt(sum(d * d for d, _ in neighbors) / self.k)
        if score == 0:
            reason = "Все признаки совпадают с ближайшими эталонными потоками"
        else:
            differences = [
                sum((point[i] - ref[i]) ** 2 for _, ref in neighbors)
                for i in range(len(FEATURES))
            ]
            index = max(range(len(FEATURES)), key=differences.__getitem__)
            reason = f"Наибольший вклад в расстояние — «{FEATURE_LABELS[FEATURES[index]]}»"
        return {
            "score": score,
            "threshold": self.threshold,
            "anomaly": score > self.threshold,
            "reason": reason,
        }

    def save(self, path):
        data = {"version": 1, "features": list(FEATURES), **asdict(self)}
        Path(path).write_text(json.dumps(data, allow_nan=False, indent=2) + "\n", encoding="utf-8")

    @classmethod
    def load(cls, path):
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        if not isinstance(data, dict) or data.get("version") != 1 or data.get("features") != list(FEATURES):
            raise ValueError("Несовместимая версия модели или набор признаков")
        if not valid_vector(data.get("centers")) or not valid_vector(data.get("scales")):
            raise ValueError("Некорректные параметры масштабирования модели")
        if any(s <= 0 for s in data["scales"]):
            raise ValueError("Масштаб каждого признака должен быть положительным")
        reference, k, threshold = data.get("reference"), data.get("k"), data.get("threshold")
        if not isinstance(reference, list) or not all(valid_vector(row) for row in reference):
            raise ValueError("Некорректные эталонные потоки")
        if type(k) is not int or not 1 <= k <= len(reference):
            raise ValueError("Некорректное число соседей в модели")
        if not finite_number(threshold) or threshold < 0:
            raise ValueError("Некорректный порог тревоги в модели")
        return cls(data["centers"], data["scales"], reference, k, threshold)
