# Кейс 1 ЭЛМА. Запуск: python analyze_case1.py
# Файл students.csv должен лежать рядом с программой.

import csv
from datetime import datetime, timedelta

CUTOFF = datetime.fromisoformat("2026-07-01T00:00:00+03:00")


def work_hours(start, end):
    hours = 0
    day = start.replace(hour=0, minute=0, second=0, microsecond=0)
    while day < end:
        if day.weekday() < 5:
            left = max(start, day.replace(hour=9))
            right = min(end, day.replace(hour=18))
            if right > left:
                hours = hours + (right - left).total_seconds() / 3600
        day = day + timedelta(days=1)
    return hours


def median(values):
    values = sorted(values)
    middle = len(values) // 2
    if len(values) % 2 == 1:
        return values[middle]
    return (values[middle - 1] + values[middle]) / 2


def event_index(event):
    return int(event["EventIndex"])


# Читаю журнал и группирую события по заявкам.
processes = {}
with open("students.csv", encoding="utf-8-sig", newline="") as file:
    for event in csv.DictReader(file):
        event["date"] = datetime.fromisoformat(event["Timestamp"])
        pid = event["ProcessInstanceId"]
        if pid not in processes:
            processes[pid] = []
        processes[pid].append(event)

for pid in processes:
    processes[pid].sort(key=event_index)


tasks = []
open_tasks = []
routes = {}
late_events = {}
for pid in processes:
    before = []
    after = []

    for event in processes[pid]:
        if event["date"] <= CUTOFF:
            before.append(event)
        else:
            after.append(event)

    if after:
        late_events[pid] = after

    created = {}
    completed = {}
    route = []
    finished = False

    for event in before:
        kind = event["EventType"]
        task_id = event["TaskId"]

        if kind == "task_created":
            created[task_id] = event
        elif kind == "task_completed":
            completed[task_id] = event
            route.append(event["ActivityName"])
        elif kind == "process_completed":
            finished = True

    for task_id in created:
        start_event = created[task_id]
        if task_id in completed:
            end_event = completed[task_id]
            calendar = (end_event["date"] - start_event["date"]).total_seconds() / 3600
            working = work_hours(start_event["date"], end_event["date"])
            tasks.append((pid, start_event["ActivityName"], working, calendar))
        else:
            waiting = work_hours(start_event["date"], CUTOFF)
            open_tasks.append((pid, start_event["ActivityName"], waiting))

    if finished:
        routes[pid] = tuple(route)


# Считаю медиану рабочего времени для каждого этапа.
times = {}
for task in tasks:
    name = task[1]
    if name not in times:
        times[name] = []
    times[name].append(task[2])

medians = {}
for name in times:
    medians[name] = median(times[name])


anomalies = []

# Долгие закрытые задания: больше пяти медиан своего этапа.
for pid, name, working, calendar in tasks:
    usual = medians[name]
    if working > 5 * usual:
        explanation = (
            "Этап '" + name + "' занял " + format(working, ".1f") +
            " рабочих ч и " + format(calendar, ".1f") +
            " календарных ч. Медиана: " + format(usual, ".2f") +
            " рабочих ч; порог: " + format(5 * usual, ".2f") + " ч."
        )
        anomalies.append([pid, "Долгое задание", explanation])


# Открытая заявка сама по себе не аномалия.
# Отмечаю только незакрытые задания с ожиданием больше пяти медиан.
for pid, name, waiting in open_tasks:
    usual = medians.get(name, 0)
    if usual > 0 and waiting > 5 * usual:
        explanation = (
            "Задание '" + name + "' не закрыто на дату среза. Ожидание: " +
            format(waiting, ".1f") + " рабочих ч. Медиана: " +
            format(usual, ".2f") + " ч; порог: " +
            format(5 * usual, ".2f") + " ч."
        )
        anomalies.append([pid, "Длительное ожидание", explanation])


# События после 1 июля.
for pid in late_events:
    events = late_events[pid]
    explanation = (
        "После даты среза найдено событий: " + str(len(events)) +
        ". Первое событие: " + events[0]["date"].strftime("%Y-%m-%d %H:%M:%S") +
        ". В описании датасета указано, что таких событий быть не должно."
    )
    anomalies.append([pid, "События после среза", explanation])


# Считаю частоту маршрутов завершённых заявок.
route_counts = {}
for pid in routes:
    route = routes[pid]
    if route not in route_counts:
        route_counts[route] = 0
    route_counts[route] = route_counts[route] + 1

usual_route = ()
usual_count = 0
for route in route_counts:
    if route_counts[route] > usual_count:
        usual_route = route
        usual_count = route_counts[route]

# Редкий маршрут встречается не более пяти раз.
for pid in routes:
    route = routes[pid]
    if route and route_counts[route] <= 5:
        explanation = (
            "Такой маршрут встретился " + str(route_counts[route]) +
            " раз(а): " + " -> ".join(route) +
            ". Самый частый маршрут встретился " + str(usual_count) +
            " раз(а): " + " -> ".join(usual_route) + "."
        )
        anomalies.append([pid, "Редкий маршрут", explanation])


# Записываю таблицу результатов.
with open("anomalies.csv", "w", encoding="utf-8-sig", newline="") as file:
    writer = csv.writer(file)
    writer.writerow(["ProcessInstanceId", "AnomalyType", "Explanation"])
    writer.writerows(anomalies)

print("Всего заявок:", len(processes))
print("Заданий, закрытых к срезу:", len(tasks))
print("Завершённых заявок к срезу:", len(routes))
print("Всего строк с отклонениями:", len(anomalies))
for name in ["Долгое задание", "Длительное ожидание",
             "События после среза", "Редкий маршрут"]:
    count = 0
    for item in anomalies:
        if item[1] == name:
            count = count + 1
    print(name + ":", count)
print("Результат сохранён в anomalies.csv")
