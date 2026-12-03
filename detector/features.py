"""Числовые признаки одного двунаправленного потока."""

import math
from collections.abc import Mapping


FEATURE_LABELS = {
    "flow_duration": "Длительность потока, с",
    "fwd_pkts_tot": "Число прямых пакетов",
    "bwd_pkts_tot": "Число обратных пакетов",
    "fwd_pkts_payload.tot": "Полезная нагрузка прямых пакетов, байт",
    "bwd_pkts_payload.tot": "Полезная нагрузка обратных пакетов, байт",
    "flow_iat.avg": "Средний интервал между пакетами, мкс",
}
FEATURES = tuple(FEATURE_LABELS)
COUNTERS = {"fwd_pkts_tot", "bwd_pkts_tot", "fwd_pkts_payload.tot", "bwd_pkts_payload.tot"}


def parse_features(row: Mapping) -> dict[str, float]:
    """Проверяет как CSV-строку, так и объект из JSON; игнорирует служебные поля."""
    if not isinstance(row, Mapping):
        raise ValueError("Ожидается запись с именованными полями")
    values = {}
    for name in FEATURES:
        raw = row.get(name)
        if raw is None or raw == "":
            raise ValueError(f"Отсутствует значение поля {name}")
        if isinstance(raw, bool):
            raise ValueError(f"Поле {name} должно содержать число")
        try:
            value = float(raw)
        except (TypeError, ValueError, OverflowError):
            raise ValueError(f"Поле {name} должно содержать число") from None
        if not math.isfinite(value) or value < 0:
            raise ValueError(f"В поле {name} требуется конечное неотрицательное число")
        if name in COUNTERS and not value.is_integer():
            raise ValueError(f"В поле {name} требуется целое число")
        values[name] = value
    return values
