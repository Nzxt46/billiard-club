import os
import re
from datetime import datetime, timedelta
from functools import wraps

from dotenv import load_dotenv
from flask_login import (LoginManager, login_user, logout_user,
                         login_required)
from flask_wtf.csrf import CSRFProtect, generate_csrf
from cryptography.fernet import Fernet, InvalidToken
from flask import (Flask, render_template, request, redirect,
                   url_for, session, flash, abort)
from sqlalchemy import or_
from sqlalchemy.orm import selectinload, joinedload
from werkzeug.security import check_password_hash, generate_password_hash

from models import (db, User, BilliardTable, BarItem, Booking,
                    BarOrder, AuditLog)

load_dotenv()  # читаем секреты из файла .env

app = Flask(__name__)
app.config.update(
    SECRET_KEY=os.environ["SECRET_KEY"],
    SQLALCHEMY_DATABASE_URI=os.environ["DATABASE_URL"],
    SQLALCHEMY_TRACK_MODIFICATIONS=False,
    WTF_CSRF_TIME_LIMIT=None,  # токен CSRF живёт, пока жива сессия
    SESSION_COOKIE_HTTPONLY=True,       # cookie недоступна из JavaScript
    SESSION_COOKIE_SAMESITE="Lax",      # защита от CSRF
    SESSION_COOKIE_SECURE=os.environ.get("SESSION_COOKIE_SECURE", "0") == "1",
    PERMANENT_SESSION_LIFETIME=timedelta(minutes=30),  # автовыход
)
db.init_app(app)
csrf = CSRFProtect(app)                 # Flask-WTF: защита всех POST-форм

login_manager = LoginManager(app)       # Flask-Login: управление сессиями
login_manager.login_view = "login"      # куда отправлять неавторизованных
login_manager.login_message = None
login_manager.session_protection = "strong"


@login_manager.user_loader
def load_user(user_id):
    return db.session.get(User, int(user_id))

MAX_ATTEMPTS = 5      # неверных попыток до блокировки
LOCK_MINUTES = 5      # время блокировки
MAX_ID = 2 ** 31 - 1  # больше этого номера в базе не бывает
DAY_START = 9        # клуб работает с 9:00
DAY_END = 24          # до 24:00
CLUB_NAME = "Восьмой шар	"  # название клуба: меняется только здесь

# Меню бара: название -> (категория, эмодзи, описание, цена).
# Новые позиции добавляются в базу сами при запуске.
MENU_INFO = {
    "Кофе": ("Напитки", "☕", "Американо из свежей обжарки, 250 мл", 150),
    "Капучино": ("Напитки", "☕", "Двойной эспрессо с молочной пенкой, 300 мл", 190),
    "Латте": ("Напитки", "🥛", "Нежный кофе с молоком, 350 мл", 200),
    "Чай": ("Напитки", "🍵", "Чайник на выбор: чёрный, зелёный, фруктовый, 500 мл", 100),
    "Лимонад": ("Напитки", "🍋", "Домашний, лимон и мята, 400 мл", 180),
    "Морс клюквенный": ("Напитки", "🍒", "Клюква и мёд, 300 мл", 160),
    "Газировка 0,33 л": ("Напитки", "🥤", "Кола, лимон-лайм или апельсин", 120),
    "Вода без газа": ("Напитки", "💧", "Негазированная, 0,5 л", 70),
    "Пиво 0,5 л": ("Пиво", "🍺", "Светлое разливное лагер, 0,5 л", 250),
    "Пиво тёмное 0,5 л": ("Пиво", "🍺", "Разливное тёмное с карамельными нотами", 280),
    "Пшеничное 0,5 л": ("Пиво", "🍻", "Нефильтрованное, с нотами банана и гвоздики", 300),
    "Безалкогольное пиво 0,33 л": ("Пиво", "🍻", "Светлое, для тех, кто за рулём", 200),
    "Мохито": ("Коктейли", "🍹", "Ром, лайм, мята, содовая", 380),
    "Мохито безалкогольный": ("Коктейли", "🍹", "Лайм, мята, содовая, лёд", 250),
    "Лонг-Айленд": ("Коктейли", "🍹", "Водка, ром, текила, джин, ликёр, кола", 450),
    "Куба Либре": ("Коктейли", "🍹", "Ром, кола, лайм", 350),
    "Апероль Шприц": ("Коктейли", "🍊", "Апероль, игристое, содовая, апельсин", 420),
    "Маргарита": ("Коктейли", "🍸", "Текила, ликёр, лайм, соль по краю бокала", 400),
    "Глинтвейн": ("Коктейли", "🍷", "Горячее красное вино со специями (сезонное)", 300),
    "Виски 50 мл": ("Крепкие напитки", "🥃", "Купажированный, подаётся со льдом", 300),
    "Коньяк 50 мл": ("Крепкие напитки", "🥃", "Пятилетний, с долькой лимона", 280),
    "Водка 50 мл": ("Крепкие напитки", "🥃", "Классическая, подаётся охлаждённой", 150),
    "Ром 50 мл": ("Крепкие напитки", "🥃", "Золотой ром с долькой апельсина", 250),
    "Текила 50 мл": ("Крепкие напитки", "🥃", "Подаётся с лаймом и солью", 250),
    "Чипсы": ("Закуски", "🍟", "Картофельные, на выбор: сметана-зелень, паприка, сыр", 120),
    "Сухарики": ("Закуски", "🥖", "Ржаные: чесночные или с сыром", 90),
    "Орешки": ("Закуски", "🥜", "Ассорти из арахиса и фисташек", 160),
    "Начос": ("Закуски", "🌮", "Кукурузные чипсы с сырным соусом и сальсой", 280),
    "Сырные палочки": ("Закуски", "🧀", "Хрустящие, 8 шт., с соусом на выбор", 290),
    "Куриные крылья": ("Закуски", "🍗", "Острые в медовом соусе, 8 шт.", 360),
    "Наггетсы": ("Закуски", "🥡", "Куриные, 9 шт., с кисло-сладким соусом", 270),
    "Картофель фри": ("Закуски", "🥔", "Хрустящий, с соусом на выбор", 180),
    "Сырная тарелка": ("Закуски", "🧀", "Три вида сыра, мёд, виноград", 520),
    "Мясная тарелка": ("Закуски", "🥓", "Ветчина, бекон, копчёная колбаса, горчица", 540),
    "Сэндвич": ("Основные блюда", "🥪", "Клаб-сэндвич: курица, бекон, томат, сыр, 250 г", 220),
    "Бургер": ("Основные блюда", "🍔", "Говяжья котлета, чеддер, маринованный огурец, 280 г", 390),
    "Пицца Маргарита": ("Основные блюда", "🍕", "Томатный соус, моцарелла, базилик, 30 см", 450),
    "Пицца Пепперони": ("Основные блюда", "🍕", "Пепперони, моцарелла, томатный соус, 30 см", 520),
    "Цезарь с курицей": ("Основные блюда", "🥗", "Ромэн, курица, пармезан, сухарики", 380),
    "Паста Карбонара": ("Основные блюда", "🍝", "Бекон, сливочный соус, пармезан", 410),
    "Чизкейк": ("Десерты", "🍰", "Классический Нью-Йорк с ягодным соусом", 250),
    "Мороженое": ("Десерты", "🍨", "Три шарика на выбор: пломбир, шоколад, клубника", 180),
    "Брауни": ("Десерты", "🍫", "Тёплый шоколадный, с шариком мороженого", 230),
}
CATEGORY_ORDER = ["Напитки", "Пиво", "Коктейли", "Крепкие напитки",
                  "Закуски", "Основные блюда", "Десерты"]

# Новости и акции (tag: tournament / promo / news)
NEWS = [
    {"title": "Новогодний турнир по пулу", "tag": "tournament",
     "tag_name": "Турнир", "date": "27 декабря", "icon": "bi-trophy",
     "text": "Кубок клуба в формате «Восьмёрка», до 16 участников. Взнос "
             "500 ₽ идёт в призовой фонд, победителю достаются кубок и час "
             "игры в подарок. Запись у администратора."},
    {"title": "Глинтвейн в подарок", "tag": "promo", "tag_name": "Акция",
     "date": "20–31 декабря", "icon": "bi-snow",
     "text": "Забронируйте стол на два часа и больше, и бар угостит вас "
             "бокалом горячего глинтвейна. Согреваемся перед праздниками."},
    {"title": "Скидка 20% в день рождения", "tag": "promo",
     "tag_name": "Акция", "date": "Всегда", "icon": "bi-gift",
     "text": "В день рождения и ещё три дня после него скидка 20% на аренду "
             "стола. Нужен документ с датой рождения. Для компании от "
             "четырёх человек бар дарит десерт."},
    {"title": "Утренний тариф", "tag": "promo", "tag_name": "Акция",
     "date": "Будни, 9:00–12:00", "icon": "bi-sunrise",
     "text": "Скидка 30% на аренду любого стола в будние дни с открытия "
             "до полудня. Хороший повод начать день с партии."},
    {"title": "Студенческая среда", "tag": "promo", "tag_name": "Акция",
     "date": "Каждую среду", "icon": "bi-mortarboard",
     "text": "Скидка 15% на аренду по студенческому билету. Приходите "
             "компанией после пар."},
    {"title": "Открытый турнир по снукеру", "tag": "tournament",
     "tag_name": "Турнир", "date": "17 января", "icon": "bi-bullseye",
     "text": "Олимпийская система, матчи до трёх побед. Участвовать могут и "
             "новички, для них отдельная сетка."},
    {"title": "Обновили меню бара", "tag": "news", "tag_name": "Новость",
     "date": "Декабрь", "icon": "bi-cup-hot",
     "text": "В меню более 40 позиций: коктейли, горячие блюда, десерты и "
             "разливное пиво трёх сортов."},
    {"title": "Счастливые часы", "tag": "promo", "tag_name": "Акция",
     "date": "Будни, 15:00–18:00", "icon": "bi-stopwatch",
     "text": "Каждый будний день с 15:00 до 18:00 второй час аренды стола "
             "со скидкой 50%, а лимонады и кофе в баре на 20% дешевле. "
             "Успейте сыграть после работы или учёбы."},
]
MAX_CLIENT_BOOKINGS = 3   # активных броней у одного клиента
CANCEL_HOURS = 2          # отмена клиентом не позднее чем за N часов
fernet = Fernet(os.environ["FERNET_KEY"].encode())


# ---------- Вспомогательные функции ----------
def fmt(dt):
    """Дата в строку 'ГГГГ-ММ-ДД ЧЧ:ММ'."""
    return dt.strftime("%Y-%m-%d %H:%M")


def get_or_404(model, obj_id):
    """Находит запись по номеру или отвечает 404."""
    if not 0 < obj_id <= MAX_ID:
        abort(404)
    obj = db.session.get(model, obj_id)
    if obj is None:
        abort(404)
    return obj


def log_action(action, username=None):
    db.session.add(AuditLog(username=username, action=action,
                            ip=request.remote_addr))
    db.session.commit()


def initial_password(name):
    value = os.getenv(name)
    if not value or check_password_strength(value):
        raise ValueError(f"Задайте {name} в .env (8–100 символов, буквы обоих регистров и цифра)")
    return value


def init_db():
    """Создаёт таблицы и добавляет начальные данные."""
    db.create_all()
    if db.session.scalar(db.select(User.id).limit(1)) is None:
        db.session.add_all([
            User(username="admin", role="admin",
                 password_hash=generate_password_hash(initial_password("INITIAL_ADMIN_PASSWORD"))),
            User(username="staff", role="staff",
                 password_hash=generate_password_hash(initial_password("INITIAL_STAFF_PASSWORD"))),
        ])
    if db.session.scalar(db.select(BilliardTable.id).limit(1)) is None:
        db.session.add_all([
            BilliardTable(number=1, type="Русский бильярд", price_per_hour=500),
            BilliardTable(number=2, type="Русский бильярд", price_per_hour=500),
            BilliardTable(number=3, type="Пул", price_per_hour=400),
            BilliardTable(number=4, type="Пул", price_per_hour=400),
            BilliardTable(number=5, type="Снукер", price_per_hour=700),
        ])

    # шестой стол добавляется отдельно, чтобы не пересоздавать базу
    if db.session.scalar(
            db.select(BilliardTable.id).where(BilliardTable.number == 6)) is None:
        db.session.add(BilliardTable(number=6, type="Снукер",
                                     price_per_hour=700))

    # меню: добавляем все позиции из MENU_INFO, которых ещё нет в базе
    existing = set(db.session.scalars(db.select(BarItem.name)))
    for name, (cat, emoji, desc, price) in MENU_INFO.items():
        if name not in existing:
            db.session.add(BarItem(name=name, price=price))

    db.session.commit()


# ---------- Защита от CSRF ----------

@app.context_processor
def inject_globals():
    return {"csrf_token": generate_csrf(), "club_name": CLUB_NAME}



def admin_required(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        if session.get("role") != "admin":
            log_action("Попытка доступа без прав: " + request.path,
                       session.get("username"))
            abort(403)
        return f(*args, **kwargs)
    return wrapper

def staff_required(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        if session.get("role") not in ("admin", "staff"):
            log_action("Попытка доступа без прав: " + request.path,
                       session.get("username"))
            abort(403)
        return f(*args, **kwargs)
    return wrapper


def client_required(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        if session.get("role") != "client":
            log_action("Попытка доступа без прав: " + request.path,
                       session.get("username"))
            abort(403)
        return f(*args, **kwargs)
    return wrapper


# ---------- Шифрование персональных данных ----------
def encrypt(text):
    return fernet.encrypt(text.encode()).decode()


def decrypt(token):
    if not token:
        return "—"
    try:
        return fernet.decrypt(token.encode()).decode()
    except InvalidToken:
        return "—"

# ---------- Вход и выход ----------



@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()[:120]
        if "@" in username:
            username = username.lower()  # email регистронезависимый
        password = request.form.get("password", "")

        user = db.session.scalar(
            db.select(User).where(User.username == username))
        now = datetime.now()

        # 1. Аккаунт заблокирован?
        if user and user.locked_until and user.locked_until > now:
            log_action("Вход в заблокированный аккаунт", username)
            flash("Аккаунт временно заблокирован. Попробуйте позже.", "danger")

        # 2. Верный пароль
        elif user and check_password_hash(user.password_hash, password):
            user.failed_attempts = 0
            user.locked_until = None
            db.session.commit()
            session.clear()
            session.permanent = True
            login_user(user)
            session["user_id"] = user.id
            session["username"] = user.username
            session["role"] = user.role
            log_action("Успешный вход", username)
            return redirect(url_for("cabinet" if user.role == "client"
                                    else "bookings"))

        # 3. Неверный логин или пароль
        else:
            if user:
                user.failed_attempts += 1
                if user.failed_attempts >= MAX_ATTEMPTS:
                    user.locked_until = now + timedelta(minutes=LOCK_MINUTES)
                    user.failed_attempts = 0
                    log_action("Аккаунт заблокирован после неверных попыток",
                               username)
                db.session.commit()
            log_action("Неудачная попытка входа", username)
            # одинаковое сообщение, чтобы нельзя было узнать, есть ли такой логин
            flash("Неверный логин или пароль.", "danger")

    return render_template("login.html")


@app.route("/logout", methods=["POST"])
@login_required
def logout():
    log_action("Выход", session.get("username"))
    logout_user()
    session.clear()
    return redirect(url_for("login"))

# ---------- Регистрация и личный кабинет клиента ----------
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-]{1,64}@[A-Za-z0-9.\-]{1,200}\.[A-Za-z]{2,}")


@app.route("/register", methods=["GET", "POST"])
def register():
    if "user_id" in session:
        return redirect(url_for("index"))
    form = {}
    if request.method == "POST":
        name = request.form.get("full_name", "").strip()
        email = request.form.get("email", "").strip().lower()
        phone_raw = request.form.get("phone", "").strip()
        phone = re.sub(r"[\s\-()]", "", phone_raw)
        password = request.form.get("password", "")
        password2 = request.form.get("password2", "")
        form = {"full_name": name, "email": email, "phone": phone_raw}

        # проверка введённых данных
        error = None
        if not re.fullmatch(r"[A-Za-zА-Яа-яЁё\- ]{2,50}", name):
            error = "Имя и фамилия: 2-50 символов, только буквы, пробел и дефис."
        elif len(email) > 100 or not EMAIL_RE.fullmatch(email):
            error = "Введите корректный email."
        elif not re.fullmatch(r"\+?\d{10,15}", phone):
            error = "Телефон: от 10 до 15 цифр, например +79001234567."
        elif password != password2:
            error = "Пароли не совпадают."
        else:
            error = check_password_strength(password)

        if error is None and db.session.scalar(
                db.select(User.id).where(User.username == email)):
            error = "Этот email уже зарегистрирован."

        if error:
            flash(error, "danger")
        else:
            user = User(username=email, role="client", full_name=name,
                        phone_enc=encrypt(phone),   # телефон шифруется
                        password_hash=generate_password_hash(password))
            db.session.add(user)
            db.session.commit()
            session.clear()
            session.permanent = True
            login_user(user)
            session["user_id"] = user.id
            session["username"] = user.username
            session["role"] = user.role
            log_action("Регистрация клиента", email)
            flash("Аккаунт создан. Добро пожаловать!", "success")
            return redirect(url_for("cabinet"))
    return render_template("register.html", form=form)


def user_bookings(user_id):
    """Все брони пользователя с суммами и признаком 'можно отменить'."""
    now = datetime.now()
    query = (db.select(Booking)
             .options(joinedload(Booking.table),
                      selectinload(Booking.orders).selectinload(BarOrder.item))
             .where(Booking.user_id == user_id)
             .order_by(Booking.start_time.desc()))
    rows = []
    for b in db.session.scalars(query):
        hours = (b.end_time - b.start_time).total_seconds() / 3600
        rent = round(hours * b.table.price_per_hour)
        bar = sum(o.item.price * o.quantity for o in b.orders)
        rows.append({
            "id": b.id, "number": b.table.number, "type": b.table.type,
            "start_time": fmt(b.start_time), "end_time": fmt(b.end_time),
            "status": b.status, "total": rent + bar,
            "can_cancel": b.status == "active" and
                          b.start_time - now >= timedelta(hours=CANCEL_HOURS)})
    return rows


@app.route("/cabinet")
@login_required

@client_required
def cabinet():
    user = db.session.get(User, session["user_id"])
    rows = user_bookings(user.id)
    return render_template(
        "cabinet.html", user=user, phone=decrypt(user.phone_enc),
        active=[r for r in rows if r["status"] == "active"],
        past=[r for r in rows if r["status"] != "active"],
        cancel_hours=CANCEL_HOURS)


@app.route("/cabinet/cancel/<int:booking_id>", methods=["POST"])
@login_required

@client_required
def client_cancel(booking_id):
    booking = get_or_404(Booking, booking_id)
    # клиент может отменять только свои брони
    if booking.user_id != session["user_id"]:
        log_action(f"Попытка отменить чужую бронь №{booking_id}",
                   session["username"])
        abort(403)
    if booking.status != "active":
        flash("Эта бронь уже не активна.", "danger")
    elif booking.start_time - datetime.now() < timedelta(hours=CANCEL_HOURS):
        flash(f"Отмена возможна не позднее чем за {CANCEL_HOURS} ч до начала. "
              "Позвоните в клуб.", "danger")
    else:
        booking.status = "cancelled"
        db.session.commit()
        log_action(f"Клиент отменил бронь №{booking_id}", session["username"])
        flash("Бронирование отменено.", "success")
    return redirect(url_for("cabinet"))


@app.route("/cabinet/password", methods=["POST"])
@login_required

@client_required
def client_password():
    user = db.session.get(User, session["user_id"])
    old = request.form.get("old_password", "")
    new = request.form.get("new_password", "")
    if not check_password_hash(user.password_hash, old):
        flash("Текущий пароль указан неверно.", "danger")
    else:
        error = check_password_strength(new)
        if error:
            flash(error, "danger")
        else:
            user.password_hash = generate_password_hash(new)
            db.session.commit()
            log_action("Клиент сменил пароль", session["username"])
            flash("Пароль изменён.", "success")
    return redirect(url_for("cabinet"))

@app.route("/stats")
@login_required
@client_required
def stats():
    query = (db.select(Booking)
             .options(joinedload(Booking.table),
                      selectinload(Booking.orders).selectinload(BarOrder.item))
             .where(Booking.user_id == session["user_id"],
                    Booking.status == "closed"))
    visits, hours, spent, by_type = 0, 0.0, 0, {}
    for b in db.session.scalars(query):
        h = (b.end_time - b.start_time).total_seconds() / 3600
        hours += h
        spent += round(h * b.table.price_per_hour) + \
            sum(o.item.price * o.quantity for o in b.orders)
        visits += 1
        by_type[b.table.type] = by_type.get(b.table.type, 0) + h
    favorite = max(by_type, key=by_type.get) if by_type else None

    levels = [(0, "Новичок"), (5, "Игрок"), (15, "Мастер"), (30, "Легенда")]
    level, nxt = levels[0], None
    for i, lv in enumerate(levels):
        if visits >= lv[0]:
            level = lv
            nxt = levels[i + 1] if i + 1 < len(levels) else None
    if nxt:
        percent = round((visits - level[0]) / (nxt[0] - level[0]) * 100)
        to_next = nxt[0] - visits
    else:
        percent, to_next = 100, 0

    return render_template("stats.html", visits=visits, hours=round(hours),
                           spent=spent, favorite=favorite, level=level[1],
                           next_name=nxt[1] if nxt else None,
                           to_next=to_next, percent=percent)

# ---------- Столы и бронирование ----------



def tables_data():
    """Столы со статусом 'занят до ...' и полосками занятости на сегодня."""
    now = datetime.now().replace(second=0, microsecond=0)
    day_start = now.replace(hour=DAY_START, minute=0)
    day_end = day_start + timedelta(hours=DAY_END - DAY_START)
    total_min = (DAY_END - DAY_START) * 60

    result = []
    for t in db.session.scalars(
            db.select(BilliardTable).order_by(BilliardTable.number)):
        busy = db.session.scalar(
            db.select(db.func.max(Booking.end_time)).where(
                Booking.table_id == t.id, Booking.status == "active",
                Booking.start_time <= now, Booking.end_time > now))

        bars = []
        for b in db.session.scalars(
                db.select(Booking).where(
                    Booking.table_id == t.id, Booking.status == "active",
                    Booking.start_time < day_end,
                    Booking.end_time > day_start)):
            s = max(b.start_time, day_start)
            e = min(b.end_time, day_end)
            bars.append({
                "left": round((s - day_start).total_seconds() / 60
                              / total_min * 100, 1),
                "width": round((e - s).total_seconds() / 60
                               / total_min * 100, 1),
                "label": f"{s:%H:%M}–{e:%H:%M}"})

        result.append({"id": t.id, "number": t.number, "type": t.type,
                       "price_per_hour": t.price_per_hour,
                       "busy_until": fmt(busy) if busy else None,
                       "bars": bars})
    return result


def menu_grouped():
    """Меню, сгруппированное по категориям: [(категория, [позиции])]."""
    items = db.session.scalars(
        db.select(BarItem).order_by(BarItem.id)).all()
    groups = {c: [] for c in CATEGORY_ORDER}
    groups["Прочее"] = []
    for it in items:
        cat, emoji, desc, _ = MENU_INFO.get(it.name, ("Прочее", "🍽️", "", 0))
        groups[cat].append({"name": it.name, "price": it.price,
                            "emoji": emoji, "desc": desc})
    return [(c, v) for c, v in groups.items() if v]


@app.route("/")
def index():
    menu_count = db.session.scalar(db.select(db.func.count(BarItem.id)))
    return render_template("home.html", tables=tables_data(),
                           news=NEWS[:3], menu_count=menu_count)


@app.route("/menu")
def menu():
    return render_template("menu.html", groups=menu_grouped())


@app.route("/news")
def news():
    return render_template("news.html", news=NEWS)


@app.route("/tables")
def tables():
    return render_template("tables.html", tables=tables_data())


@app.route("/book/<int:table_id>", methods=["GET", "POST"])
@login_required
def book(table_id):
    table = get_or_404(BilliardTable, table_id)
    me = db.session.get(User, session["user_id"])
    if me is None:                      # пользователя удалили, пока он был в системе
        session.clear()
        return redirect(url_for("login"))
    is_client = session.get("role") == "client"

    if request.method == "POST":
        # имя клиента берём из профиля, а не из формы (его нельзя подменить)
        client = me.full_name if is_client else \
            request.form.get("client_name", "").strip()
        error = None

        # проверка введённых данных
        try:
            start = datetime.strptime(request.form.get("start_time", ""),
                                      "%Y-%m-%dT%H:%M")
            hours = int(request.form.get("hours", ""))
        except ValueError:
            error = "Некорректная дата или длительность."
        else:
            if not 2 <= len(client or "") <= 50:
                error = "Имя клиента: от 2 до 50 символов."
            elif not 1 <= hours <= 8:
                error = "Длительность аренды: от 1 до 8 часов."
            elif start < datetime.now() - timedelta(minutes=5):
                error = "Нельзя бронировать на прошедшее время."
            elif start > datetime.now() + timedelta(days=30):
                error = "Бронировать можно не более чем на 30 дней вперёд."
            elif start.hour < DAY_START or \
                    start + timedelta(hours=hours) > \
                    start.replace(hour=0, minute=0) + timedelta(hours=DAY_END):
                error = f"Клуб работает с {DAY_START}:00 до {DAY_END}:00."

        # проверка пересечения с другими бронированиями
        if error is None:
            end = start + timedelta(hours=hours)
            busy = db.session.scalar(
                db.select(Booking.id).where(
                    Booking.table_id == table_id, Booking.status == "active",
                    Booking.start_time < end, Booking.end_time > start
                ).limit(1))
            if busy:
                error = "Стол уже занят на это время."

        # лимит активных броней для клиента
        if error is None and is_client:
            count = db.session.scalar(
                db.select(db.func.count(Booking.id)).where(
                    Booking.user_id == me.id, Booking.status == "active",
                    Booking.end_time > datetime.now()))
            if count >= MAX_CLIENT_BOOKINGS:
                error = (f"Можно иметь не более {MAX_CLIENT_BOOKINGS} "
                         "активных бронирований.")

        if error:
            flash(error, "danger")
        else:
            db.session.add(Booking(table_id=table_id, user_id=me.id,
                                   client_name=client,
                                   start_time=start, end_time=end))
            db.session.commit()
            log_action(f"Бронь: стол {table.number}, {client}, "
                       f"{fmt(start)} - {fmt(end)}", session["username"])
            flash("Бронирование оформлено.", "success")
            return redirect(url_for("cabinet" if is_client else "bookings"))

    now_str = datetime.now().strftime("%Y-%m-%dT%H:%M")
    return render_template("book.html", table=table, now_str=now_str,
                           is_client=is_client,
                           client_name=me.full_name or "")


def bookings_with_totals(status, limit=None):
    """Список бронирований с суммой аренды, бара и итогом."""
    query = (db.select(Booking)
             .options(joinedload(Booking.table), joinedload(Booking.user),
                      selectinload(Booking.orders).selectinload(BarOrder.item))
             .where(Booking.status == status))
    if status == "active":
        query = query.order_by(Booking.start_time)
    else:
        query = query.order_by(Booking.start_time.desc())
    if limit:
        query = query.limit(limit)

    result = []
    for b in db.session.scalars(query):
        hours = (b.end_time - b.start_time).total_seconds() / 3600
        rent = round(hours * b.table.price_per_hour)
        bar = sum(o.item.price * o.quantity for o in b.orders)
        result.append({
            "id": b.id, "number": b.table.number, "type": b.table.type,
            "client_name": b.client_name,
            "start_time": fmt(b.start_time), "end_time": fmt(b.end_time),
            "rent": rent, "bar": bar, "total": rent + bar,
            "username": b.user.username})
    return result


@app.route("/bookings")
@login_required
@staff_required
def bookings():
    return render_template("bookings.html",
                           bookings=bookings_with_totals("active"))


@app.route("/history")
@login_required
@staff_required
def history():
    # пока показываем последние 200 счетов
    return render_template("history.html",
                           bookings=bookings_with_totals("closed", limit=200))


@app.route("/bookings/<int:booking_id>/cancel", methods=["POST"])
@login_required
@staff_required
def cancel_booking(booking_id):
    booking = get_or_404(Booking, booking_id)
    if booking.status == "active":
        booking.status = "cancelled"
        db.session.commit()
        log_action(f"Отмена брони №{booking_id}", session["username"])
        flash("Бронирование отменено.", "success")
    return redirect(url_for("bookings"))


# ---------- Барный счёт ----------
def load_bill(booking_id):
    """Бронь (объект), её данные для страницы и позиции бара."""
    bk = get_or_404(Booking, booking_id)
    hours = int((bk.end_time - bk.start_time).total_seconds() / 3600)
    rent = round(hours * bk.table.price_per_hour)

    items = []
    bar_total = 0
    for o in sorted(bk.orders, key=lambda o: o.id):
        s = o.item.price * o.quantity
        items.append({"id": o.id, "name": o.item.name, "price": o.item.price,
                      "quantity": o.quantity, "sum": s})
        bar_total += s

    b = {"id": bk.id, "status": bk.status, "number": bk.table.number,
         "type": bk.table.type, "price_per_hour": bk.table.price_per_hour,
         "client_name": bk.client_name,
         "start_time": fmt(bk.start_time), "end_time": fmt(bk.end_time),
         "hours": hours, "rent": rent, "bar_total": bar_total,
         "total": rent + bar_total}
    return bk, b, items


@app.route("/bookings/<int:booking_id>/bill")
@login_required
@staff_required
def bill(booking_id):
    bk, b, items = load_bill(booking_id)
    menu = db.session.scalars(
        db.select(BarItem).order_by(BarItem.name)).all()
    return render_template("bill.html", b=b, items=items, menu=menu)


@app.route("/bookings/<int:booking_id>/bar/add", methods=["POST"])
@login_required
@staff_required
def bar_add(booking_id):
    booking = get_or_404(Booking, booking_id)
    if booking.status != "active":
        flash("Счёт уже закрыт, изменить его нельзя.", "danger")
        return redirect(url_for("bill", booking_id=booking_id))

    # проверка введённых данных
    try:
        item_id = int(request.form.get("item_id", ""))
        quantity = int(request.form.get("quantity", ""))
    except ValueError:
        flash("Некорректные данные.", "danger")
        return redirect(url_for("bill", booking_id=booking_id))

    item = db.session.get(BarItem, item_id) if 0 < item_id <= MAX_ID else None
    if item is None or not 1 <= quantity <= 20:
        flash("Выберите позицию и количество от 1 до 20.", "danger")
        return redirect(url_for("bill", booking_id=booking_id))

    db.session.add(BarOrder(booking_id=booking_id, item_id=item_id,
                            quantity=quantity))
    db.session.commit()
    log_action(f"Бар: {item.name} x{quantity} в счёт брони №{booking_id}",
               session["username"])
    flash(f"Добавлено: {item.name} x{quantity}.", "success")
    return redirect(url_for("bill", booking_id=booking_id))


@app.route("/bookings/<int:booking_id>/bar/<int:order_id>/delete",
           methods=["POST"])
@login_required
@staff_required
def bar_delete(booking_id, order_id):
    booking = get_or_404(Booking, booking_id)
    if booking.status != "active":
        flash("Счёт уже закрыт, изменить его нельзя.", "danger")
        return redirect(url_for("bill", booking_id=booking_id))

    # удаляем только позицию, которая относится именно к этой брони
    order = db.session.get(BarOrder, order_id) if order_id <= MAX_ID else None
    if order is not None and order.booking_id == booking_id:
        db.session.delete(order)
        db.session.commit()
        log_action(f"Бар: удалена позиция №{order_id} из брони №{booking_id}",
                   session["username"])
        flash("Позиция удалена.", "success")
    return redirect(url_for("bill", booking_id=booking_id))


@app.route("/bookings/<int:booking_id>/close", methods=["POST"])
@login_required
@staff_required
def close_bill(booking_id):
    bk, b, items = load_bill(booking_id)
    if bk.status == "active":
        bk.status = "closed"
        db.session.commit()
        log_action(f"Счёт брони №{booking_id} закрыт, итого {b['total']} руб.",
                   session["username"])
        flash(f"Счёт закрыт. К оплате: {b['total']} ₽.", "success")
    return redirect(url_for("bill", booking_id=booking_id))


# ---------- Админ-панель ----------
def check_password_strength(password):
    """Возвращает текст ошибки или None, если пароль подходит."""
    if len(password) < 8 or len(password) > 100:
        return "Пароль: от 8 до 100 символов."
    if not re.search(r"[A-ZА-Я]", password) or not re.search(r"[a-zа-я]", password):
        return "Пароль должен содержать заглавные и строчные буквы."
    if not re.search(r"\d", password):
        return "Пароль должен содержать хотя бы одну цифру."
    return None


@app.route("/admin/log")
@login_required
@admin_required
def admin_log():
    q = request.args.get("q", "").strip()[:50]
    query = db.select(AuditLog).order_by(AuditLog.id.desc()).limit(200)
    if q:
        query = query.where(or_(AuditLog.action.ilike(f"%{q}%"),
                                AuditLog.username.ilike(f"%{q}%")))
    rows = [{"created_at": r.created_at.strftime("%Y-%m-%d %H:%M:%S"),
             "username": r.username, "action": r.action, "ip": r.ip}
            for r in db.session.scalars(query)]
    return render_template("admin_log.html", rows=rows, q=q)


@app.route("/admin/users")
@login_required
@admin_required
def admin_users():
    now = datetime.now()
    users = [{"id": u.id, "username": u.username, "role": u.role,
              "locked": bool(u.locked_until and u.locked_until > now)}
             for u in db.session.scalars(db.select(User).order_by(User.id))]
    return render_template("admin_users.html", users=users)


@app.route("/admin/users/add", methods=["POST"])
@login_required
@admin_required
def admin_user_add():
    username = request.form.get("username", "").strip()
    password = request.form.get("password", "")
    role = request.form.get("role", "")

    error = None
    if not re.fullmatch(r"[A-Za-z0-9_]{3,30}", username):
        error = "Логин: 3-30 символов, только латиница, цифры и «_»."
    elif role not in ("admin", "staff"):
        error = "Некорректная роль."
    else:
        error = check_password_strength(password)

    if error is None:
        exists = db.session.scalar(
            db.select(User.id).where(User.username == username))
        if exists:
            error = "Пользователь с таким логином уже есть."
        else:
            db.session.add(User(username=username, role=role,
                                password_hash=generate_password_hash(password)))
            db.session.commit()

    if error:
        flash(error, "danger")
    else:
        log_action(f"Создан пользователь {username} (роль {role})",
                   session["username"])
        flash(f"Пользователь {username} создан.", "success")
    return redirect(url_for("admin_users"))


@app.route("/admin/users/<int:user_id>/unlock", methods=["POST"])
@login_required
@admin_required
def admin_user_unlock(user_id):
    user = get_or_404(User, user_id)
    user.failed_attempts = 0
    user.locked_until = None
    db.session.commit()
    log_action(f"Разблокирован пользователь {user.username}",
               session["username"])
    flash("Пользователь разблокирован.", "success")
    return redirect(url_for("admin_users"))


@app.route("/admin/users/<int:user_id>/password", methods=["POST"])
@login_required
@admin_required
def admin_user_password(user_id):
    user = get_or_404(User, user_id)
    password = request.form.get("password", "")

    error = check_password_strength(password)
    if error:
        flash(error, "danger")
        return redirect(url_for("admin_users"))

    user.password_hash = generate_password_hash(password)
    db.session.commit()
    log_action(f"Сменён пароль пользователя {user.username}",
               session["username"])
    flash("Пароль изменён.", "success")
    return redirect(url_for("admin_users"))


@app.route("/admin/users/<int:user_id>/delete", methods=["POST"])
@login_required
@admin_required
def admin_user_delete(user_id):
    user = get_or_404(User, user_id)

    # нельзя удалить самого себя
    if user_id == session["user_id"]:
        flash("Нельзя удалить собственную учётную запись.", "danger")
        return redirect(url_for("admin_users"))

    # нельзя удалить пользователя, оформлявшего брони (иначе потеряется история)
    has_bookings = db.session.scalar(
        db.select(Booking.id).where(Booking.user_id == user_id).limit(1))
    if has_bookings:
        flash("Нельзя удалить: пользователь оформлял бронирования. "
              "Смените ему пароль, чтобы закрыть доступ.", "danger")
        return redirect(url_for("admin_users"))

    username = user.username
    db.session.delete(user)
    db.session.commit()
    log_action(f"Удалён пользователь {username}", session["username"])
    flash(f"Пользователь {username} удалён.", "success")
    return redirect(url_for("admin_users"))


# ---------- Страницы ошибок ----------
@app.errorhandler(403)
def forbidden(e):
    return render_template("error.html", code=403,
                           text="Доступ запрещён"), 403


@app.errorhandler(400)
def bad_request(e):
    return render_template("error.html", code=400,
                           text="Некорректный запрос"), 400


@app.errorhandler(404)
def not_found(e):
    return render_template("error.html", code=404,
                           text="Страница не найдена"), 404


if __name__ == "__main__":
    with app.app_context():
        init_db()
    app.run(debug=True)
