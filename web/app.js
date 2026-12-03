"use strict";

const byId = id => document.getElementById(id);
const number = new Intl.NumberFormat("ru-RU", {maximumFractionDigits: 1});
const clock = new Intl.DateTimeFormat("ru-RU", {timeStyle: "medium"});
const dateTime = new Intl.DateTimeFormat("ru-RU", {dateStyle: "short", timeStyle: "medium"});
let lastSnapshot = null;
let disconnected = false;

const checks = {
  "Приём данных": "Проверьте загрузки браузера и обновления Windows в это время.",
  "Отправка данных": "Проверьте отправку файлов, резервное копирование и облачную синхронизацию.",
  "Входящие пакеты": "Сопоставьте рост числа входящих пакетов с видеозвонком, игрой или другими активными соединениями.",
  "Исходящие пакеты": "Проверьте, какие приложения обменивались пакетами, включая VPN, звонки и игры."
};

function assessment(data) {
  const ready = data.adapters.filter(a => a.limits);
  const active = ready.filter(a => a.alert);
  const calibrating = data.adapters.length - ready.length;
  const partial = calibrating ? " Проходят калибровку: " + calibrating + "." : "";
  if (data.error) return ["Измерения недоступны", data.error];
  if (!data.adapters.length) return ["Нет активных адаптеров", "Для оценки нужен работающий сетевой адаптер."];
  if (!ready.length) return ["Идёт калибровка", "Оценка начнётся после " + data.warmup + " интервалов обычной работы адаптера."];
  if (active.length) return ["Обнаружено отклонение", "Порог превышен в последнем измерении: " +
    active.map(a => a.name).join(", ") + ". Показатель и величина превышения приведены в журнале." + partial];
  return ["Сейчас превышений нет", "В последнем измерении показатели адаптеров с готовым профилем в пределах порогов." +
    (data.events.length ? " Ранее зарегистрированные отклонения видны в журнале." : "") + partial];
}

function eventDetails(event) {
  const format = value => event.unit === "Б/с" ? speed(value) : number.format(value) + " " + event.unit;
  const ratio = event.value / event.limit;
  const multiple = ratio < 1.01 ? "< 1,01 ×" : ratio.toLocaleString("ru-RU", {maximumFractionDigits: 2}) + " ×";
  return [dateTime.format(new Date(event.time)), event.adapter, event.metric,
    format(event.value), format(event.limit), multiple, checks[event.metric] || "Сверьте время с журналами приложений."];
}

function saveReport() {
  if (!lastSnapshot) return;
  const data = lastSnapshot;
  const now = new Date();
  const [title, detail] = assessment(data);
  const lines = ["Сетевой трафик этого компьютера", "Отчёт сохранён: " + dateTime.format(now),
    "Последнее измерение: " + (data.updated || "пока нет"), "Интервал измерений: " + data.interval + " с"];
  if (disconnected) lines.push("На момент сохранения связь с монитором прервана.");
  lines.push("", title, detail, "По сетевым счётчикам нельзя подтвердить или исключить кибератаку.",
    "", "Состояние адаптеров", "Адаптер | Приём | Отправка | Пакеты/с (приём / отправка) | Состояние");
  for (const adapter of data.adapters) lines.push(adapterCells(adapter, data.warmup).join(" | "));
  lines.push("", "Журнал отклонений. Сохранено записей: " + data.events.length + ". Вместимость журнала: 100 записей.");
  for (const event of data.events) {
    const [time, name, metric, measured, limit, factor, check] = eventDetails(event);
    lines.push("", time + " — " + name, metric + ": " + measured + ". Порог: " + limit +
      ". Отношение к порогу: " + factor + ".", check);
  }
  lines.push("", "Текущее соединение можно проверить в resmon → Сеть. Время прошедшего события сверяйте с журналами приложений и защиты Windows.");
  const url = URL.createObjectURL(new Blob(["\ufeff" + lines.join("\r\n")], {type: "text/plain;charset=utf-8"}));
  const link = document.createElement("a");
  link.href = url;
  link.download = "Сетевой-отчёт-" + now.toISOString().replace(/[:.]/g, "-") + ".txt";
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 10000);
}

function speed(bytes) {
  if (bytes >= 1048576) return number.format(bytes / 1048576) + " МиБ/с";
  if (bytes >= 1024) return number.format(bytes / 1024) + " КиБ/с";
  return number.format(bytes) + " Б/с";
}

function row(values) {
  const tr = document.createElement("tr");
  for (const value of values) {
    const td = document.createElement("td");
    td.textContent = value;
    tr.append(td);
  }
  return tr;
}

function adapterCells(adapter, warmup) {
  const rates = adapter.rates;
  const state = adapter.limits ? (adapter.alert ? "Превышение порога" : "Наблюдение") :
    "Калибровка " + adapter.samples + " / " + warmup;
  return [adapter.name, rates ? speed(rates[0]) : "—", rates ? speed(rates[1]) : "—",
    rates ? number.format(rates[2]) + " / " + number.format(rates[3]) : "—", state];
}

function render(data) {
  lastSnapshot = data;
  disconnected = false;
  const [title, detail] = assessment(data);
  byId("verdict").textContent = title;
  byId("detail").textContent = detail;
  byId("verdict").closest("section").dataset.alert = String(data.adapters.some(a => a.alert));
  byId("save-report").disabled = false;
  const rows = data.adapters.map(adapter => {
    const tr = row(adapterCells(adapter, data.warmup));
    if (adapter.alert) tr.lastElementChild.className = "alert";
    return tr;
  });
  byId("adapters").replaceChildren(...rows);
  const moment = data.updated ? clock.format(new Date(data.updated)) : "";
  byId("status").textContent = data.error || (rows.length ? "Обновлено в " + moment +
    " · интервал " + data.interval + " с" : "Ожидание активного сетевого адаптера Windows.");
  byId("journal").hidden = !data.events.length;
  byId("empty").hidden = Boolean(data.events.length);
  byId("events").replaceChildren(...data.events.map(event => row(eventDetails(event))));
}

async function refresh() {
  try {
    const response = await fetch("/api/status", {cache: "no-store"});
    if (!response.ok) throw new Error();
    render(await response.json());
  } catch {
    disconnected = true;
    byId("verdict").textContent = "Нет свежих измерений";
    byId("detail").textContent = lastSnapshot ? "Можно сохранить последнее полученное состояние." : "";
    byId("verdict").closest("section").dataset.alert = "false";
    byId("status").textContent = "Нет связи с программой. Проверьте окно запуска. На экране последние полученные данные.";
  } finally {
    window.setTimeout(refresh, 2000);
  }
}
byId("save-report").addEventListener("click", saveReport);
refresh();
