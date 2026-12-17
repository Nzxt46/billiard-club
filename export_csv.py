import csv

from sqlalchemy.orm import joinedload, selectinload

from main import app, db
from models import Booking, BarOrder

OUT_FILE = "bookings_export.csv"
WEEKDAYS = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"]
STATUSES = {"closed": "Закрыта", "cancelled": "Отменена", "active": "Активна"}

with app.app_context():
    query = (db.select(Booking)
             .options(joinedload(Booking.table),
                      selectinload(Booking.orders).selectinload(BarOrder.item))
             .order_by(Booking.start_time))

    count = 0
    with open(OUT_FILE, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["id", "date", "month", "weekday", "start_hour", "hours",
                    "table_number", "table_type", "status", "client_id",
                    "rent", "bar", "total", "revenue"])
        for b in db.session.scalars(query):
            hours = (b.end_time - b.start_time).total_seconds() / 3600
            rent = round(hours * b.table.price_per_hour)
            bar = sum(o.item.price * o.quantity for o in b.orders)
            total = rent + bar
            revenue = total if b.status == "closed" else 0
            w.writerow([b.id, b.start_time.strftime("%Y-%m-%d"),
                        b.start_time.strftime("%Y-%m"),
                        WEEKDAYS[b.start_time.weekday()],
                        b.start_time.hour, round(hours),
                        b.table.number, b.table.type,
                        STATUSES.get(b.status, b.status), b.user_id,
                        rent, bar, total, revenue])
            count += 1
    print(f"Выгружено строк: {count}, файл: {OUT_FILE}")