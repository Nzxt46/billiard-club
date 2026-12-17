from datetime import datetime

from flask_login import UserMixin
from flask_sqlalchemy import SQLAlchemy

db = SQLAlchemy()


class User(UserMixin, db.Model):
    __tablename__ = "users"
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(120), unique=True, nullable=False)  # логин или email
    password_hash = db.Column(db.String(255), nullable=False)
    role = db.Column(db.String(10), nullable=False)       # admin / staff / client
    failed_attempts = db.Column(db.Integer, default=0, nullable=False)
    locked_until = db.Column(db.DateTime)
    full_name = db.Column(db.String(100))
    phone_enc = db.Column(db.Text)                        # телефон в зашифрованном виде


class BilliardTable(db.Model):
    __tablename__ = "tables_list"
    id = db.Column(db.Integer, primary_key=True)
    number = db.Column(db.Integer, unique=True, nullable=False)
    type = db.Column(db.String(50), nullable=False)
    price_per_hour = db.Column(db.Integer, nullable=False)


class BarItem(db.Model):
    __tablename__ = "bar_items"
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(50), nullable=False)
    price = db.Column(db.Integer, nullable=False)


class Booking(db.Model):
    __tablename__ = "bookings"
    id = db.Column(db.Integer, primary_key=True)
    table_id = db.Column(db.Integer, db.ForeignKey("tables_list.id"),
                         nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    client_name = db.Column(db.String(50), nullable=False)
    start_time = db.Column(db.DateTime, nullable=False, index=True)
    end_time = db.Column(db.DateTime, nullable=False)
    status = db.Column(db.String(10), default="active", nullable=False,
                       index=True)   # active / closed / cancelled

    table = db.relationship("BilliardTable")
    user = db.relationship("User")
    orders = db.relationship("BarOrder", cascade="all, delete-orphan")


class BarOrder(db.Model):
    __tablename__ = "bar_orders"
    id = db.Column(db.Integer, primary_key=True)
    booking_id = db.Column(db.Integer, db.ForeignKey("bookings.id"),
                           nullable=False, index=True)
    item_id = db.Column(db.Integer, db.ForeignKey("bar_items.id"),
                        nullable=False)
    quantity = db.Column(db.Integer, nullable=False)

    item = db.relationship("BarItem")


class AuditLog(db.Model):
    __tablename__ = "audit_log"
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(120))
    action = db.Column(db.Text, nullable=False)
    ip = db.Column(db.String(45))
    created_at = db.Column(db.DateTime, default=datetime.now, nullable=False)