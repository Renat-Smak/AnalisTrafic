"""Оценка всплесков нагрузки по собственной истории каждого адаптера."""

import time
from collections import deque
from datetime import datetime
from statistics import median
from threading import Event, Lock, Thread

from .windows_network import read_adapters


INTERVAL = 2
WARMUP = 30
METRICS = ("Приём данных", "Отправка данных", "Входящие пакеты", "Исходящие пакеты")
UNITS = ("Б/с", "Б/с", "пак./с", "пак./с")
MIN_RISE = (32768, 32768, 60, 60)


def upper_limits(samples):
    result = []
    for column, floor in zip(zip(*samples), MIN_RISE):
        middle = median(column)
        mad = median(abs(value - middle) for value in column)
        result.append(middle + max(6 * 1.4826 * mad, 2 * middle, floor))
    return result


class AdapterProfile:
    def __init__(self, now, counters):
        self.reset(now, counters)

    def reset(self, now, counters):
        self.previous = (now, counters)
        self.samples = []
        self.limits = None
        self.rates = None

    def observe(self, now, counters):
        before, old = self.previous
        elapsed = now - before
        if not 0 < elapsed <= 5 * INTERVAL or any(x < y for x, y in zip(counters, old)):
            self.reset(now, counters)
            return None
        self.previous = (now, counters)
        self.rates = [(x - y) / elapsed for x, y in zip(counters, old)]
        if self.limits is None:
            self.samples.append(self.rates)
            if len(self.samples) == WARMUP:
                self.limits = upper_limits(self.samples)
            return None
        i = max(range(4), key=lambda j: self.rates[j] / self.limits[j])
        if self.rates[i] > self.limits[i]:
            return {"metric": METRICS[i], "value": self.rates[i],
                    "limit": self.limits[i], "unit": UNITS[i]}
        return None


class LocalMonitor:
    def __init__(self):
        self.profiles = {}
        self.events = deque(maxlen=100)
        self.state = {"updated": None, "adapters": [], "error": None}
        self.lock = Lock()
        self.stop_event = Event()
        self.thread = Thread(target=self.collect, daemon=True)

    def sample(self, adapters, now, timestamp):
        with self.lock:
            for key in self.profiles.keys() - adapters.keys():
                del self.profiles[key]
            view = []
            for key, (name, counters) in adapters.items():
                profile = self.profiles.get(key)
                signal = None
                if profile is None:
                    self.profiles[key] = profile = AdapterProfile(now, counters)
                else:
                    signal = profile.observe(now, counters)
                if signal:
                    self.events.appendleft({"time": timestamp, "adapter": name, **signal})
                view.append({"name": name, "samples": len(profile.samples), "rates": profile.rates,
                             "limits": profile.limits, "alert": bool(signal)})
            self.state = {"updated": timestamp, "adapters": view, "error": None}

    def collect(self):
        while not self.stop_event.is_set():
            try:
                counters = read_adapters()
                self.sample(counters, time.monotonic(), datetime.now().astimezone().isoformat(timespec="seconds"))
            except OSError as error:
                with self.lock:
                    self.profiles.clear()
                    self.state = {"updated": None, "adapters": [], "error": f"Ошибка чтения счётчиков Windows: {error}"}
            self.stop_event.wait(INTERVAL)

    def snapshot(self):
        with self.lock:
            return {**self.state, "events": list(self.events), "warmup": WARMUP, "interval": INTERVAL}
