"""Подготовить небольшие выборки из архива RT-IoT2022, опубликованного UCI."""

import argparse
import csv
import gzip
import hashlib
import io
import zipfile
from collections import defaultdict
from contextlib import contextmanager
from pathlib import Path


FEATURES = (
    "flow_duration", "fwd_pkts_tot", "bwd_pkts_tot",
    "fwd_pkts_payload.tot", "bwd_pkts_payload.tot", "flow_iat.avg",
)
NORMAL = {"MQTT_Publish", "Thing_Speak", "Wipro_bulb"}
ARCHIVE_SHA256 = "bcaa24d62abbb1215be576d5cf9c02dfcb0bb7c4c2f5a00e03055afaa1ed109e"
DATA_DIR = Path(__file__).resolve().parents[1] / "data"


def read_groups(archive):
    if hashlib.sha256(archive.read_bytes()).hexdigest() != ARCHIVE_SHA256:
        raise ValueError("Контрольная сумма ZIP отличается от указанной для RT-IoT2022.")
    groups = defaultdict(dict)
    with zipfile.ZipFile(archive) as source, source.open("RT_IOT2022") as stream:
        reader = csv.DictReader(io.TextIOWrapper(stream, encoding="utf-8", newline=""))
        for index, row in enumerate(reader):
            values = tuple(row[name] for name in FEATURES)
            key = tuple(float(value) for value in values)
            scenario = row["Attack_type"]
            # Сохраняем одну исходную строку для каждой пары (профиль потока, сценарий).
            groups[key].setdefault(scenario, (index, values, scenario))
    return groups


def evenly_spaced(rows, limit):
    if len(rows) <= limit:
        return rows
    return [rows[i * (len(rows) - 1) // (limit - 1)] for i in range(limit)]


def split_groups(groups):
    splits = {"train": [], "validation": [], "test": []}
    by_scenario = defaultdict(list)
    shared_count = 0
    for occurrences in groups.values():
        if len(occurrences) == 1:
            row = next(iter(occurrences.values()))
            by_scenario[row[2]].append(row)
        else:
            # Один профиль встречается под разными метками. Все его варианты
            # передаём в одну проверочную выборку, не меняя исходные ответы.
            target = "validation" if shared_count % 2 == 0 else "test"
            splits[target].extend(occurrences.values())
            shared_count += 1

    for scenario, rows in by_scenario.items():
        size = len(rows)
        if scenario in NORMAL:
            train_end = size * 3 // 5
            val_end = size * 4 // 5
            splits["train"].extend(evenly_spaced(rows[:train_end], 1500))
            validation = rows[train_end:val_end]
            test = rows[val_end:]
            limit = 450
        else:
            validation = rows[:size // 2]
            test = rows[size // 2:]
            limit = 250
        splits["validation"].extend(evenly_spaced(validation, limit))
        splits["test"].extend(evenly_spaced(test, limit))
    for rows in splits.values():
        rows.sort(key=lambda row: row[0])
    return splits


@contextmanager
def csv_output(path):
    if path.suffix == ".gz":
        with path.open("wb") as file, gzip.GzipFile(
            filename="", mode="wb", fileobj=file, mtime=0
        ) as compressed, io.TextIOWrapper(compressed, encoding="utf-8", newline="") as stream:
            yield csv.writer(stream, lineterminator="\n")
    else:
        with path.open("w", encoding="utf-8", newline="") as stream:
            yield csv.writer(stream, lineterminator="\n")


def write_splits(splits, output):
    output.mkdir(parents=True, exist_ok=True)
    for name, rows in splits.items():
        with csv_output(output / f"{name}.csv.gz") as writer:
            writer.writerow((*FEATURES, "label", "scenario"))
            for _, values, scenario in rows:
                writer.writerow((*values, int(scenario not in NORMAL), scenario))
        print(f"{name}: {len(rows)}")

    examples = {}
    for _, values, scenario in splits["test"]:
        examples.setdefault(scenario, values)
    with csv_output(output / "example.csv") as writer:
        writer.writerow(FEATURES)
        writer.writerows(examples.values())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path, help="Официальный ZIP-файл RT-IoT2022")
    parser.add_argument("--output", type=Path, default=DATA_DIR, help="Папка для выборок")
    args = parser.parse_args()
    try:
        write_splits(split_groups(read_groups(args.archive)), args.output)
    except (OSError, ValueError, zipfile.BadZipFile) as error:
        parser.exit(1, f"Ошибка подготовки данных: {error}\n")


if __name__ == "__main__":
    main()
