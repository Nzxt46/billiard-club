import random
from datetime import datetime, timedelta

from werkzeug.security import generate_password_hash

from main import app, db, encrypt, DAY_START, DAY_END, initial_password
from models import User, BilliardTable, BarItem, Booking, BarOrder

CLEAR = False          # True: удалить тестовые данные вместо создания
CLIENTS = 150          # сколько тестовых клиентов
START_DATE = datetime(2026, 1, 1)
DOMAIN = "@example.com"       # по этому домену узнаём тестовых клиентов

FIRST = ["Александр", "Дмитрий", "Максим", "Иван", "Артём", "Никита",
         "Михаил", "Сергей", "Андрей", "Егор", "Анна", "Мария", "Елена",
         "Ольга", "Наталья", "Дарья", "Екатерина", "Алексей", "Павел",
         "Кирилл"]
LAST = ["Иванов", "Смирнов", "Кузнецов", "Попов", "Васильев", "Петров",
        "Соколов", "Михайлов", "Новиков", "Фёдоров", "Морозов", "Волков",
        "Алексеев", "Лебедев", "Семёнов", "Егоров", "Павлов", "Козлов",
        "Степанов", "Николаев"]


def clear_test_data():
    users = db.session.scalars(
        db.select(User).where(User.username.like("%" + DOMAIN))).all()
    ids = [u.id for u in users]
    if not ids:
        print("Тестовых данных нет.")
        return
    bookings = db.session.scalars(
        db.select(Booking).where(Booking.user_id.in_(ids))).all()
    for b in bookings:          # заказы бара удаляются каскадом
        db.session.delete(b)
    for u in users:
        db.session.delete(u)
    db.session.commit()
    print(f"Удалено броней: {len(bookings)}, клиентов: {len(users)}")


def make_clients():
    pwd_hash = generate_password_hash(initial_password("TEST_CLIENT_PASSWORD"))
    clients = []
    for i in range(1, CLIENTS + 1):
        name = f"{random.choice(FIRST)} {random.choice(LAST)}"
        phone = "+79" + "".join(random.choices("0123456789", k=9))
        clients.append(User(
            username=f"client{i:03d}{DOMAIN}", role="client",
            full_name=name, phone_enc=encrypt(phone),
            password_hash=pwd_hash))
    db.session.add_all(clients)
    db.session.commit()
    return clients


def day_slots():
    """Непересекающиеся интервалы (начало, часы) в течение одного дня."""
    slots = []
    cursor = DAY_START + random.choice([0, 0, 1, 2])
    for _ in range(random.randint(2, 4)):
        hours = random.choice([1, 1, 2, 2, 3])
        if cursor + hours > DAY_END:
            break
        slots.append((cursor, hours))
        cursor += hours + random.choice([0, 1, 1, 2])
    return slots


def make_bookings(clients):
    tables = db.session.scalars(db.select(BilliardTable)).all()
    items = db.session.scalars(db.select(BarItem)).all()
    last_day = datetime.now().replace(hour=0, minute=0, second=0,
                                      microsecond=0)
    count = 0
    day = START_DATE
    while day < last_day:                       # до вчерашнего дня включительно
        for table in tables:
            for hour, hours in day_slots():
                start = day + timedelta(hours=hour)
                client = random.choice(clients)
                status = "cancelled" if random.random() < 0.12 else "closed"
                orders = []
                if status == "closed" and random.random() < 0.6:
                    for item in random.sample(items, random.randint(1, 3)):
                        orders.append(BarOrder(item_id=item.id,
                                               quantity=random.randint(1, 4)))
                db.session.add(Booking(
                    table_id=table.id, user_id=client.id,
                    client_name=client.full_name,
                    start_time=start, end_time=start + timedelta(hours=hours),
                    status=status, orders=orders))
                count += 1
        day += timedelta(days=1)
        if day.day == 1:                        # сохраняем по месяцам
            db.session.commit()
    db.session.commit()
    return count


if __name__ == "__main__":
    with app.app_context():
        if CLEAR:
            clear_test_data()
        elif db.session.scalar(db.select(User.id).where(
                User.username.like("%" + DOMAIN)).limit(1)):
            print("Тестовые данные уже есть. Для повтора поставьте "
                  "CLEAR = True, запустите, потом верните False.")
        else:
            random.seed(42)                     # одинаковый результат при повторе
            clients = make_clients()
            total = make_bookings(clients)
            print(f"Создано клиентов: {len(clients)}, броней: {total}")
