"""Поиск необычных заявок.
Запуск: python analyze.py students.csv [папка_результата]
"""
import csv
import datetime as dt
import os
import sys
from collections import defaultdict, Counter
from statistics import median

CUT_OFF = dt.datetime.fromisoformat("2026-07-01T00:00:00+03:00")

# Идентификаторы этапов из журнала
CHECK = "/items/1c615d39-e4ec-5d8b-b223-7fa382ba7bf9"
MANAGER = "/items/1c6d6ed5-2495-5b70-a31e-7f8369650b96"
BUDGET = "/items/69bc0ab8-ae83-5bd5-977d-2f95ae3aded4"
LEGAL = "/items/f19a4549-65d5-5ca3-8dd6-157ee362efdd"
BUY = "/items/f1c3ba38-c7dd-5c24-aa7d-984da2f48d7e"
NAMES = {CHECK:"Проверка заявки", MANAGER:"Согласование руководителем",
         BUDGET:"Согласование бюджета", LEGAL:"Проверка договора",
         BUY:"Исполнение заявки"}
ROLES = {CHECK:"specialist", MANAGER:"manager", BUDGET:"finance",
         LEGAL:"legal", BUY:"procurement"}


def working_hours(start, finish):
    """Считает часы по календарю: будни, 09:00-18:00."""
    total = 0
    day = start.date()
    while day <= finish.date():
        if day.weekday() < 5:
            opening = dt.datetime.combine(day, dt.time(9), start.tzinfo)
            closing = dt.datetime.combine(day, dt.time(18), start.tzinfo)
            left = max(start, opening)
            right = min(finish, closing)
            if right > left:
                total += (right - left).total_seconds() / 3600
        day += dt.timedelta(days=1)
    return total


def main(source, output_folder):
    # Читаем журнал и сортируем события каждой заявки по EventIndex
    processes = defaultdict(list)
    with open(source, encoding="utf-8-sig", newline="") as file:
        for event in csv.DictReader(file):
            processes[event["ProcessInstanceId"]].append(event)
    for events in processes.values():
        events.sort(key=lambda event: int(event["EventIndex"]))

    findings = []
    def add(pid, kind, reason):
        findings.append([pid, kind, reason])

    # Проверяем дату, роли и обязательный маршрут каждой заявки
    for pid, events in processes.items():
        after_cutoff = [e for e in events
                        if dt.datetime.fromisoformat(e["Timestamp"]) > CUT_OFF]
        if after_cutoff:
            first = min(dt.datetime.fromisoformat(e["Timestamp"]) for e in after_cutoff)
            add(pid, "Событие за пределами среза",
                f"После среза найдено событий: {len(after_cutoff)}. Первое: {first.isoformat()}.")

        closed = [e for e in events if e["EventType"] == "task_completed"]
        for event in closed:
            expected = ROLES.get(event["ActivityId"])
            if expected and event["Role"] != expected:
                add(pid, "Роль не соответствует этапу",
                    f"Этап «{event['ActivityName']}» закрыт ролью {event['Role']}; "
                    f"ожидается роль {expected}.")

        finished = next((e for e in reversed(events)
                         if e["EventType"] == "process_completed"), None)
        if not finished or finished["Result"] != "fulfilled":
            continue

        route = [e["ActivityId"] for e in closed]
        required = [CHECK, MANAGER, BUDGET]
        if events[0]["RequestType"] == "contract":
            required.append(LEGAL)
        required.append(BUY)

        missing = [step for step in required if step not in route]
        if missing:
            labels = [NAMES[step] for step in missing]
            add(pid, "Нет обязательного этапа",
                "Процесс fulfilled, но отсутствует закрытие этапа: " + ", ".join(labels) + ".")
        else:
            last_steps = [max(i for i, step in enumerate(route) if step == required_step)
                          for required_step in required]
            if last_steps != sorted(last_steps):
                add(pid, "Нарушена последовательность этапов",
                    "Процесс fulfilled, но обязательные этапы закрыты не в ожидаемом порядке.")

    # Считаем длительность заданий; незакрытые измеряем только до среза
    tasks = defaultdict(list)
    for events in processes.values():
        for event in events:
            if event["TaskId"]:
                tasks[event["TaskId"]].append(event)

    durations = []
    for events in tasks.values():
        created = next((e for e in events if e["EventType"] == "task_created"), None)
        closed = next((e for e in events if e["EventType"] == "task_completed"), None)
        if not created:
            continue
        start = dt.datetime.fromisoformat(created["Timestamp"])
        finish = dt.datetime.fromisoformat(closed["Timestamp"]) if closed else CUT_OFF
        if finish < start:
            continue
        durations.append({"pid":created["ProcessInstanceId"],
                          "type":created["RequestType"], "activity":created["ActivityId"],
                          "name":created["ActivityName"], "closed":closed is not None,
                          "calendar":(finish-start).total_seconds()/3600,
                          "work":working_hours(start, finish)})

    # Для каждой пары «тип заявки — этап» находим медиану закрытых заданий
    usual = defaultdict(list)
    for task in durations:
        if task["closed"]:
            usual[(task["type"], task["activity"])].append(task["work"])

    # Отмечаем задания дольше пяти медиан своей группы.
    for task in durations:
        group = (task["type"], task["activity"])
        if not usual[group]:
            continue
        middle = median(usual[group])
        if middle <= 0 or task["work"] <= 5 * middle:
            continue
        kind = "Долгое выполнение" if task["closed"] else "Долгое открытое ожидание"
        add(task["pid"], kind,
            f"Этап «{task['name']}»: {task['work']:.1f} рабочих ч "
            f"({task['calendar']:.1f} календарных ч); порог для {task['type']} "
            f"= {5*middle:.1f} рабочих ч.")

    # Сохраняем результаты в требуемом формате
    os.makedirs(output_folder, exist_ok=True)
    result = os.path.join(output_folder, "anomalies.csv")
    with open(result, "w", encoding="utf-8-sig", newline="") as file:
        writer = csv.writer(file)
        writer.writerow(["ProcessInstanceId", "AnomalyType", "Explanation"])
        writer.writerows(findings)

    counts = Counter(row[1] for row in findings)
    print("Всего процессов:", len(processes))
    print("Строк с отклонениями:", len(findings))
    print("Процессов с флагами:", len(set(row[0] for row in findings)))
    for kind, count in sorted(counts.items()):
        print(kind + ":", count)
    print("Результат:", result)


if __name__ == "__main__":
    if len(sys.argv) not in (2, 3):
        raise SystemExit(__doc__)
    output = sys.argv[2] if len(sys.argv) == 3 else "."
    main(sys.argv[1], output)
