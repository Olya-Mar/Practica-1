# Кейс 2. Восстановление процесса по журналу событий
# Запуск: python discover_process.py
# Файл students.csv должен лежать рядом с программой.

import csv

# Загружаю журнал и группирую события по заявкам.
processes = {}
with open("students.csv", encoding="utf-8-sig", newline="") as file:
    for event in csv.DictReader(file):
        pid = event["ProcessInstanceId"]
        if pid not in processes:
            processes[pid] = []
        event["EventIndex"] = int(event["EventIndex"])
        processes[pid].append(event)

# Упорядочиваю события внутри каждой заявки.
for pid in processes:
    processes[pid].sort(key=lambda event: event["EventIndex"])

# Считаю полные варианты маршрутов, переходы и активности.
variants = {}
transitions = set()
activities = {}

for pid in processes:
    events = processes[pid]
    route = []

    for event in events:
        activity = event["ActivityName"]
        route.append(activity)
        activities[activity] = activities.get(activity, 0) + 1

    # Одинаковые последовательности считаются одним вариантом.
    route = tuple(route)
    variants[route] = variants.get(route, 0) + 1

    # Добавляю пары соседних активностей без повторов.
    for i in range(len(events) - 1):
        source = events[i]["ActivityName"]
        target = events[i + 1]["ActivityName"]
        transitions.add((source, target))

# Сначала сохраняю самый распространённый маршрут.
sorted_variants = sorted(variants.items(), key=lambda item: item[1], reverse=True)

with open("variants.csv", "w", encoding="utf-8-sig", newline="") as file:
    writer = csv.writer(file)
    writer.writerow(["Variant", "Route", "NumberOfCases", "Share"])

    number = 1
    for route, count in sorted_variants:
        writer.writerow(["V" + str(number), " > ".join(route), count,
                         format(count / len(processes), ".3f")])
        number += 1

with open("student_transitions.csv", "w", encoding="utf-8-sig", newline="") as file:
    writer = csv.writer(file)
    writer.writerow(["SourceActivity", "TargetActivity"])
    for source, target in sorted(transitions):
        writer.writerow([source, target])

print("Всего заявок:", len(processes))
print("Всего событий:", sum(len(events) for events in processes.values()))
print("Полных вариантов:", len(variants))
print("Уникальных переходов:", len(transitions))
print("Количество событий по активностям:")
for activity, count in activities.items():
    print(activity, "-", count)
print("Созданы variants.csv и student_transitions.csv")
