"""Чтение выгрузки сетевых потоков и формирование результатов для браузера."""

import csv
import io

from .features import FEATURES, parse_features
from .model import Detector


MAX_RECORDS = 2_000
MAX_BYTES = 2 * 1024 * 1024


def read_flows(payload: bytes) -> list:
    if len(payload) > MAX_BYTES:
        raise ValueError("Размер файла превышает 2 МиБ.")
    try:
        source = payload.decode("utf-8-sig")
    except UnicodeDecodeError as error:
        raise ValueError("Сохраните CSV в кодировке UTF-8.") from error
    header_line = source.partition("\n")[0]
    delimiter = ";" if header_line.count(";") > header_line.count(",") else ","
    reader = csv.reader(io.StringIO(source, newline=""), delimiter=delimiter, strict=True)
    records = []
    try:
        columns = [name.strip() for name in next(reader, [])]
        if not columns:
            raise ValueError("Файл пуст. Нужны заголовок и хотя бы один поток.")
        if len(set(columns)) != len(columns):
            raise ValueError("В заголовке повторяются имена столбцов.")
        missing = [name for name in FEATURES if name not in columns]
        if missing:
            raise ValueError("В заголовке отсутствуют столбцы: " + ", ".join(missing))
        for values in reader:
            if not values:
                continue
            line = reader.line_num
            if len(records) >= MAX_RECORDS:
                raise ValueError(f"За один раз можно проверить до {MAX_RECORDS} потоков.")
            if len(values) != len(columns):
                raise ValueError(f"Строка {line}: число полей отличается от заголовка.")
            try:
                features = parse_features(dict(zip(columns, values)))
            except ValueError as error:
                raise ValueError(f"Строка {line}: {error}") from error
            records.append((line, features))
    except csv.Error as error:
        raise ValueError(f"Строка {reader.line_num}: нарушена структура CSV.") from error
    if not records:
        raise ValueError("После заголовка должна быть хотя бы одна запись.")
    return records


def analyze(payload: bytes, detector: Detector) -> dict:
    rows = [
        {"row": line, **detector.predict(features)}
        for line, features in read_flows(payload)
    ]
    return {
        "total": len(rows),
        "anomalies": sum(row["anomaly"] for row in rows),
        "threshold": detector.threshold,
        "rows": rows,
    }
