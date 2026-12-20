import argparse
import csv
import io
import os
import re
import zipfile
from collections import Counter, defaultdict
from datetime import datetime


def rows(path):
    schema_path = os.path.join(os.path.dirname(path), "db_structure", os.path.basename(path))
    with open(schema_path, encoding="utf-8-sig", newline="") as sf:
        header = next(csv.reader(sf, delimiter=";"))
    with open(path, encoding="utf-8-sig", newline="") as f:
        yield from csv.DictReader(f, fieldnames=header, delimiter=";")


def as_dt(value):
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).replace(tzinfo=None)
    except ValueError:
        return None


def write_csv(path, header, data):
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow(header)
        w.writerows(data)


def main():
    ap = argparse.ArgumentParser(description="Анализ продуктовых гипотез по дампу сервиса")
    ap.add_argument("db_dir", nargs="?", default="db", help="путь к распакованной папке db")
    ap.add_argument("--out", default="case3_results", help="префикс выходных CSV")
    ap.add_argument("--max-log-archives", type=int, default=20, help="равномерная выборка архивов логов; 0 означает все")
    a = ap.parse_args()
    root = a.db_dir

    users = set()
    trial_used = set()
    for r in rows(os.path.join(root, "users.csv")):
        uid = r.get("id", "")
        if not uid:
            continue
        users.add(uid)
        if r.get("trial_used_at"):
            trial_used.add(uid)

    orders = list(rows(os.path.join(root, "orders.csv")))
    trial_orders = defaultdict(list)
    paid_orders = defaultdict(list)
    order_status = Counter()
    for r in orders:
        uid = r.get("user_id", "")
        status = (r.get("status") or "").lower()
        order_status[status] += 1
        dt = as_dt(r.get("created_at"))
        if r.get("trial", "").lower() in ("t", "true", "1"):
            trial_orders[uid].append(dt)
        if status == "paid" and r.get("trial", "").lower() not in ("t", "true", "1"):
            paid_orders[uid].append(dt)

    trial_buyers = {u for u, ds in trial_orders.items() if ds}
    paid_users = {u for u, ds in paid_orders.items() if ds}
    trial_to_paid = set()
    paid_before_trial = set()
    trial_to_paid_30d = set()
    for uid in trial_buyers:
        first_trial = min((d for d in trial_orders[uid] if d), default=None)
        first_paid = min((d for d in paid_orders.get(uid, []) if d), default=None)
        if first_trial and first_paid:
            if first_paid >= first_trial:
                trial_to_paid.add(uid)
                if (first_paid - first_trial).days <= 30:
                    trial_to_paid_30d.add(uid)
            else:
                paid_before_trial.add(uid)

    device_users = defaultdict(set)
    user_platform = defaultdict(Counter)
    for r in rows(os.path.join(root, "devices.csv")):
        uid = r.get("user_id", "")
        identifier = (r.get("device_identifier") or "").strip()
        if uid and identifier:
            device_users[identifier].add(uid)
        if uid:
            platform = (r.get("client_type") or r.get("os") or "unknown").strip() or "unknown"
            user_platform[uid][platform] += 1

    shared_devices = {d: us for d, us in device_users.items() if len(us) >= 2}
    shared_accounts = set().union(*shared_devices.values()) if shared_devices else set()
    shared_trial_users = shared_accounts & trial_used
    shared_trial_device_count = sum(1 for us in shared_devices.values() if len(us & trial_used) >= 2)

    # Client logs are zipped by user. Count error records and frequent normalized messages.
    log_users = set()
    users_with_error = set()
    error_lines = 0
    error_categories = Counter()
    user_error_counts = Counter()
    app_versions = Counter()
    platform_from_logs = Counter()
    log_archives = 0
    logs_path = os.path.join(root, "logs.zip")
    if os.path.exists(logs_path):
        with zipfile.ZipFile(logs_path) as outer:
            archive_infos = [i for i in outer.infolist() if i.filename.endswith(".zip")]
            if a.max_log_archives > 0 and len(archive_infos) > a.max_log_archives:
                step = (len(archive_infos) - 1) / max(1, a.max_log_archives - 1)
                archive_infos = [archive_infos[round(i * step)] for i in range(a.max_log_archives)]
            for info in archive_infos:
                m = re.search(r"logs/(\d+)/[^/]+\.zip$", info.filename)
                uid = m.group(1) if m else ""
                try:
                    raw = outer.read(info.filename)
                    with zipfile.ZipFile(io.BytesIO(raw)) as inner:
                        log_archives += 1
                        if uid:
                            log_users.add(uid)
                        for item in inner.infolist():
                            low_name = item.filename.lower()
                            if low_name == "vpn_error_log.txt" or low_name.endswith("error.log"):
                                with inner.open(item) as f:
                                    for bline in f:
                                        line = bline.decode("utf-8", "replace").strip()
                                        if not line or not re.search(r"\[(?:Error|Fatal)\]", line, re.I):
                                            continue
                                        error_lines += 1
                                        if uid:
                                            users_with_error.add(uid)
                                            user_error_counts[uid] += 1
                                        msg = re.sub(r"^\d{4}/\d\d/\d\d\s+\d\d:\d\d:\d\d(?:\.\d+)?\s*", "", line)
                                        msg = re.sub(r"\b\d+\b", "N", msg.lower())
                                        msg = re.sub(r"\s+", " ", msg).strip()
                                        error_categories[msg[:100] or "(empty)"] += 1
                            elif low_name.endswith(".log") and "vpn_access" not in low_name and "peepster" not in low_name:
                                with inner.open(item) as f:
                                    for bline in f:
                                        line = bline.decode("utf-8", "replace")
                                        pm = re.search(r"Running on Os\.([\w]+); OS version ([^;]+); App version ([\w.\-]+)", line)
                                        if pm:
                                            platform_from_logs[pm.group(1)] += 1
                                            app_versions[pm.group(3)] += 1
                                        severity = re.search(r"\[(?:E|F)\]\s*(.*)$", line, re.I)
                                        if severity:
                                            error_lines += 1
                                            if uid:
                                                users_with_error.add(uid)
                                                user_error_counts[uid] += 1
                                            msg = re.sub(r"\s+", " ", severity.group(1)).strip()
                                            error_categories[msg[:100] or "app error"] += 1
                except (zipfile.BadZipFile, OSError):
                    continue

    cohort_log = set(users) & log_users
    paid_log = cohort_log & paid_users
    errors_log = cohort_log & users_with_error
    paid_errors_log = paid_log & users_with_error
    paid_clean_log = paid_log - users_with_error
    paid_error_rate = len(paid_errors_log) / len(paid_log) if paid_log else 0
    clean_error_rate = (len(errors_log - paid_users) / len(cohort_log - paid_users)) if cohort_log - paid_users else 0

    summary = [
        ("Всего аккаунтов", len(users), "Число записей в users.csv"),
        ("Аккаунты с заполненным trial_used_at", len(trial_used), "Поле заполнено в users.csv"),
        ("Аккаунты с заказом-триалом", len(trial_buyers), "Уникальные user_id в orders.csv"),
        ("Аккаунты с оплаченной нетриальной покупкой", len(paid_users), "Уникальные user_id в orders.csv"),
        ("Оплата после заказа-триала", len(trial_to_paid), "Первая нетриальная покупка позже первого заказа-триала"),
        ("Оплата в течение 30 дней после триала", len(trial_to_paid_30d), "Разница между датами заказов не более 30 дней"),
        ("Оплата раньше заказа-триала", len(paid_before_trial), "Случаи для проверки порядка событий"),
        ("Повторяющиеся значения device_identifier", len(shared_devices), "Похоже на общие строки сборок Android, не ID устройства"),
        ("Аккаунты с повторяющимися значениями", len(shared_accounts), "Не означает использование одного физического устройства"),
        ("Триал-аккаунты с повторяющимися значениями", len(shared_trial_users), "Не доказывает обход триала"),
        ("Значения с двумя и более триал-аккаунтами", shared_trial_device_count, "Не доказывает обход триала"),
        ("Обработано архивов логов", log_archives, "Равномерная выборка вложенных архивов"),
        ("Аккаунты, найденные в базе и логах", len(cohort_log), "Пересечение user_id"),
        ("Аккаунты хотя бы с одной ошибкой", len(errors_log), "В выбранных архивах клиентских логов"),
        ("Всего строк с ошибками", error_lines, "vpn_error_log и клиентские логи"),
        ("Платившие аккаунты с ошибками", len(paid_errors_log), "Среди аккаунтов, попавших в выборку логов"),
        ("Платившие аккаунты без найденных ошибок", len(paid_clean_log), "Среди аккаунтов, попавших в выборку логов"),
    ]
    write_csv(a.out + "_summary.csv", ["Показатель", "Значение", "Пояснение"], summary)
    write_csv(a.out + "_error_patterns.csv", ["Сообщение ошибки из лога", "Количество строк"], error_categories.most_common(30))
    top_repeated = sorted(shared_devices.items(), key=lambda item: (-len(item[1]), item[0]))[:20]
    write_csv(a.out + "_repeated_device_values.csv", ["Обезличенное значение", "Количество аккаунтов", "Аккаунты с триалом"],
              [("V" + str(i).zfill(2), len(us), len(us & trial_used)) for i, (d, us) in enumerate(top_repeated, 1)])

    print("Всего аккаунтов:", len(users))
    print("Аккаунтов с заполненным trial_used_at:", len(trial_used))
    print("Аккаунтов с заказом-триалом:", len(trial_buyers), "с оплаченной покупкой:", len(paid_users))
    print("Оплата после заказа-триала:", len(trial_to_paid), "в течение 30 дней:", len(trial_to_paid_30d))
    print("Повторяющиеся значения device_identifier:", len(shared_devices), "(это не ID устройства)")
    print("Архивов логов:", log_archives, "совпало с user_id базы:", len(cohort_log))
    print("Аккаунты с ошибками:", len(errors_log), "строк ошибок:", error_lines)
    print("Частые сообщения:", error_categories.most_common(10))


if __name__ == "__main__":
    main()
