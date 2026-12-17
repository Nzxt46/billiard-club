from main import app, db, init_db, initial_password

with app.app_context():
    initial_password("INITIAL_ADMIN_PASSWORD")
    initial_password("INITIAL_STAFF_PASSWORD")
    db.drop_all()
    init_db()
    print("Таблицы пересозданы")
