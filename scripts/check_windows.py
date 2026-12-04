"""Воспроизведение модельной проверки и автономной оценки IoT-23."""
import csv
import json
import sys
from itertools import groupby
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from detector.monitor import AdapterProfile, WARMUP, METRICS


def score(windows):
    """Преобразовать приращения в счётчики, как на входе рабочего детектора."""
    total = [0] * 4
    model = AdapterProfile(0, total)
    for step, (index, increments, label, calibration) in enumerate(windows, 1):
        total = [x + y for x, y in zip(total, increments)]
        signal = model.observe(step * 2, total)
        yield index, label, calibration, bool(signal), model


def model_check():
    bursts = {33, 34, 39}
    windows = []
    for index in range(1, 43):
        packets = 256 if index in bursts else 4
        windows.append((index, (packets * 1024, 0, packets, 0), int(index in bursts), index <= WARMUP))
    with (ROOT / 'reports/model_windows.csv').open('w', newline='', encoding='utf8') as f:
        writer = csv.writer(f)
        writer.writerow(['window', 'phase', 'expected', 'actual'])
        for index, expected, calibration, actual, _ in score(windows):
            writer.writerow([index, 'calibration' if calibration else 'test', expected, int(actual)])
            if actual != bool(expected):
                raise ValueError(f'Unexpected decision in window {index}')


def iot_check():
    with (ROOT / 'data/iot23_windows.csv').open(encoding='utf8') as f:
        rows = [list(map(int, row)) for row in list(csv.reader(f))[1:]]
    if any(b[0] != a[0] + 1 for a, b in zip(rows, rows[1:])):
        raise ValueError('Missing window')
    start = next(i for i in range(len(rows) - WARMUP + 1)
                 if all(row[-1] == 0 for row in rows[i:i + WARMUP]))
    calibration = rows[start:start + WARMUP]
    test = rows[:start] + rows[start + WARMUP:]
    windows = [(r[0], r[1:5], r[-1], is_cal) for part, is_cal in
               [(calibration, True), (test, False)] for r in part]
    counts = [0] * 4
    positives = []
    for index, label, is_cal, alarm, model in score(windows):
        if is_cal:
            continue
        counts[2 * label + int(alarm)] += 1
        if label:
            ratios = [r / limit for r, limit in zip(model.rates, model.limits)]
            lead = max(range(4), key=ratios.__getitem__)
            positives.append(dict(window=index, metric=METRICS[lead], ratio=ratios[lead], alarm=alarm))
    episodes = [list(group) for _, group in groupby(enumerate(positives), lambda pair: pair[1]['window'] - pair[0])]
    tn, fp, fn, tp = counts
    report = dict(calibration_first=calibration[0][0], calibration_count=WARMUP,
                  tn=tn, fp=fp, fn=fn, tp=tp, recall=tp/(tp+fn), f1=2*tp/(2*tp+fp+fn),
                  episodes=len(episodes), detected_episodes=sum(any(row['alarm'] for _, row in ep) for ep in episodes),
                  limits=model.limits, positive_windows=positives)
    text = json.dumps(report, ensure_ascii=False, indent=2)
    (ROOT / 'reports/iot23_results.json').write_text(text + '\n', encoding='utf8')
    print(text)


if __name__ == '__main__':
    model_check()
    iot_check()
