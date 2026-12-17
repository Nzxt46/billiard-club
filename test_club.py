"""Run as a standalone process with python test_club.py. No external DB."""
import os, secrets, re, sys
from pathlib import Path
from datetime import datetime, timedelta
from cryptography.fernet import Fernet

def run():
    assert 'main' not in sys.modules
    admin_pw = 'Aa1' + secrets.token_hex(16)
    staff_pw = 'Bb2' + secrets.token_hex(16)
    os.environ.update(INITIAL_ADMIN_PASSWORD=admin_pw, INITIAL_STAFF_PASSWORD=staff_pw)
    os.environ.update(DATABASE_URL='sqlite://', SECRET_KEY=secrets.token_hex(32),
                      FERNET_KEY=Fernet.generate_key().decode(), SESSION_COOKIE_SECURE='0')
    import main as m
    from models import User, Booking, BarOrder, AuditLog, db
    app=m.app
    app.testing=True
    with app.app_context():
        assert db.engine.url.drivername=='sqlite'
        m.init_db()
    def count(model):
        with app.app_context():
            return model.query.count()
    def check(label,ok):
        assert ok,label
        print('PASS',label)
    def snap(name,r):
        if '--html' in sys.argv:
            Path('.work',name+'.html').write_text(re.sub(r'name="csrf_token" value="[^"]+"','name="csrf_token" value=""',r.text),encoding='utf8')
        return r
    def post(c,url,**data):
        c.get('/login')
        with c.session_transaction() as s:
            raw=s.get('csrf_token')
        from itsdangerous import URLSafeTimedSerializer
        data['csrf_token']=URLSafeTimedSerializer(app.secret_key,salt='wtf-csrf-token').dumps(raw)
        return c.post(url,data=data,follow_redirects=True)
    g,c,s,a=[app.test_client() for i in range(4)]
    snap('tables',g.get('/tables'))
    check('T2',all(g.get(u).location.startswith('/login') for u in ['/cabinet','/bookings','/admin/log']))
    check('T8',snap('csrf',g.post('/login')).status_code==400)
    info=dict(full_name='Иван Тестов',email='demo@example.com',phone='+79000000000')
    check('T10','от 8 до 100' in post(c,'/register',**info,password='12345',password2='12345').text and count(User)==2)
    pw='DemoClub123'
    post(c,'/register',**info,password=pw,password2=pw)
    check('F1',count(User)==3)
    with app.app_context():
        u=User.query.filter_by(role='client').one()
        check('T11',u.phone_enc!=info['phone'] and m.decrypt(u.phone_enc)==info['phone'])
        check('T12',u.password_hash.startswith('scrypt:') and m.check_password_hash(u.password_hash,pw))
    def login(client,user,password):
        return post(client,'/login',username=user,password=password)
    login(c,info['email'],pw)
    check('T1',all(snap('deny',c.get(u)).status_code==403 for u in ['/bookings','/history','/admin/users','/admin/log']))
    day=(datetime.now()+timedelta(days=2)).strftime('%Y-%m-%dT')
    def book(client,h,name='Гость'):
        return post(client,'/book/1',client_name=name,start_time=day+str(h)+':00',hours='2')
    book(c,12)
    snap('cabinet',c.get('/cabinet'))
    check('F2',count(Booking)==1 and 'уже занят' in book(c,13).text and count(Booking)==1)
    login(s,'staff',staff_pw)
    book(s,14,'Алексей Орлов')
    check('F3',count(Booking)==2)
    check('T3',c.get('/bookings/2/bill').status_code==403)
    add='/bookings/2/bar/add'
    check('T9','от 1 до 20' in post(s,add,item_id='1',quantity='100').text and not count(BarOrder))
    snap('bill',post(s,add,item_id='1',quantity='2'))
    with app.test_request_context():
        check('F4',m.load_bill(2)[1]['total']==1300)
    post(s,'/bookings/2/close')
    post(s,add,item_id='1',quantity='1')
    post(c,'/cabinet/cancel/1')
    with app.app_context():
        check('F5',db.session.get(Booking,2).status=='closed' and count(BarOrder)==1 and db.session.get(Booking,1).status=='cancelled')
    book(s,16,'<b>Тест</b>')
    check('T4','&lt;b&gt;Тест&lt;/b&gt;' in s.get('/bookings').text)
    check('T5','Неверный логин' in login(g,"O'Neil",'demo').text)
    login(a,'admin',admin_pw)
    check('T6',a.get('/admin/log',query_string={'q':"O'Neil"}).status_code==200 and count(User)==3)
    with app.app_context():
        user=User.query.filter_by(role='staff').one()
        user.failed_attempts=4
        db.session.commit()
    login(g,'staff','wrong')
    with app.app_context():
        user=User.query.filter_by(role='staff').one()
        check('T7',290<(user.locked_until-datetime.now()).total_seconds()<=300)
    snap('audit',a.get('/admin/log'))
    with app.app_context():
        actions=' '.join(x.action for x in AuditLog.query.all())
        check('T13',all(t in actions for t in ['без прав','заблокирован','Неудачная']))
    cookie=app.test_client().get('/login').headers['Set-Cookie']
    check('T14','HttpOnly' in cookie and 'SameSite=Lax' in cookie)
if __name__=='__main__':
    run()
