"""Customer reservation SMS/Alimtalk preview; no provider calls or live activation."""
from datetime import datetime
from fastapi import Depends
from store import db,one,rows,getw,now,uid,DEMO,SHARED_TEST,sandbox_allowed,public_access
import booking_notifications as mail
import message_notifications as messages

def init():
    with db(True) as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS booking_message_contact(ws TEXT NOT NULL,agent TEXT NOT NULL,booking TEXT NOT NULL,channel TEXT NOT NULL,phone TEXT NOT NULL,generation TEXT NOT NULL,active INTEGER NOT NULL,verified INTEGER NOT NULL,last_status TEXT NOT NULL,last_start TEXT NOT NULL,revision INTEGER NOT NULL,reminded_start TEXT NOT NULL,PRIMARY KEY(ws,agent,booking,channel));
        CREATE TABLE IF NOT EXISTS booking_message_preview(id TEXT PRIMARY KEY,ws TEXT NOT NULL,agent TEXT NOT NULL,booking TEXT NOT NULL,channel TEXT NOT NULL,generation TEXT NOT NULL,event_key TEXT NOT NULL,kind TEXT NOT NULL,status_snapshot TEXT NOT NULL,start_snapshot TEXT NOT NULL,state TEXT NOT NULL,created INTEGER NOT NULL,UNIQUE(ws,agent,booking,channel,generation,event_key));
        CREATE INDEX IF NOT EXISTS booking_message_preview_queue ON booking_message_preview(ws,state,created);
        CREATE INDEX IF NOT EXISTS booking_message_preview_history ON booking_message_preview(ws,created);
        CREATE INDEX IF NOT EXISTS booking_message_contact_active ON booking_message_contact(ws,active,verified);
        """)
init()

def allowed(c,w):
    return bool(DEMO and not SHARED_TEST and w and public_access(w) and sandbox_allowed(c,w))

def contact(c,ws,agent,i,channel):
    return one(c,'SELECT * FROM booking_message_contact WHERE ws=? AND agent=? AND booking=? AND channel=?',(ws,agent,i,channel))

def queue(c,m,b,kind,key):
    if not mail.policy_allows(c,m,kind):return
    c.execute('INSERT OR IGNORE INTO booking_message_preview VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',(uid(),m['ws'],m['agent'],m['booking'],m['channel'],m['generation'],key,kind,b['status'],b['start'],'queued',now()))

def observe(c,m,b):
    if not m['active'] or not m['verified'] or not b:return
    status,start=b['status'],b['start']
    old,prior=m['last_status'],m['last_start']
    key=(m['ws'],m['agent'],m['booking'],m['channel'])
    if (status,start)!=(old,prior):
        kind=''
        if status=='cancelled' and old!='cancelled':kind='cancelled'
        elif status=='confirmed' and old!='confirmed':kind='confirmed'
        elif status=='confirmed' and prior and prior!=start:kind='changed'
        elif status in ('pending','pending_payment') and not old:kind='received'
        revision=m['revision']+1
        if kind:queue(c,m,b,kind,'transition:'+str(revision))
        c.execute('UPDATE booking_message_contact SET last_status=?,last_start=?,revision=? WHERE ws=? AND agent=? AND booking=? AND channel=?',(status,start,revision,*key))
    elif status=='confirmed' and m['reminded_start']!=start and mail.policy_allows(c,m,'reminder'):
        seconds=datetime.fromisoformat(start).timestamp()-now()
        if 3600<seconds<=mail.alert_policy(c,m['ws'],m['agent'],m['booking'])['hours']*3600:
            queue(c,m,b,'reminder','reminder:'+start)
            c.execute('UPDATE booking_message_contact SET reminded_start=? WHERE ws=? AND agent=? AND booking=? AND channel=?',(start,*key))

def preview(c,ws):
    count=0
    w=getw(c,ws)
    if not allowed(c,w):return 0
    bookings={}
    def booking(agent,i):
        key=(agent,i)
        if key not in bookings:bookings[key]=mail.get_booking(c,ws,agent,i,w=w)[0]
        return bookings[key]
    for m in rows(c,'SELECT * FROM booking_message_contact WHERE ws=? AND active=1 AND verified=1',(ws,)):
        b=booking(m['agent'],m['booking'])
        observe(c,m,b)
    for job in rows(c,"SELECT * FROM booking_message_preview WHERE ws=? AND state='queued' ORDER BY created LIMIT 30",(ws,)):
        m=contact(c,ws,job['agent'],job['booking'],job['channel'])
        b=booking(job['agent'],job['booking'])
        policy=mail.alert_policy(c,job['ws'],job['agent'],job['booking'])
        if job['kind']=='reminder' and m and m['active'] and m['verified'] and m['generation']==job['generation'] and b and b['status']=='confirmed' and b['start']==job['start_snapshot'] and 'reminder' in policy['events'] and datetime.fromisoformat(b['start']).timestamp()-now()>policy['hours']*3600:continue
        valid=mail.eligible(m,b,job,policy)
        c.execute('UPDATE booking_message_preview SET state=? WHERE id=?',('simulated' if valid else 'skipped',job['id']))
        count+=int(valid)
    return count

def register(app,ident):
    from app import require
    def check(c,ws):
        require(allowed(c,getw(c,ws)),'로컬 예약 메시지 모의 검수 전용',403)
    def validate(channel,agent):
        require(channel in messages.KINDS,'채널 오류',422)
        require(isinstance(agent,str) and len(agent)<=100,'브랜드 오류',422)
    @app.get('/api/booking-message-preview/{i}')
    def status(i:str,agent:str='',ws=Depends(ident)):
        with db() as c:
            check(c,ws)
            b,_=mail.get_booking(c,ws,agent,i);require(b,'예약 없음',404)
            result={}
            for channel in messages.KINDS:
                m=contact(c,ws,agent,i,channel)
                result[channel]={'active':bool(m and m['active']),'verified':bool(m and m['verified']),'phone':messages.mask(m['phone']) if m else '', 'deliveries':rows(c,'SELECT kind,state,created FROM booking_message_preview WHERE ws=? AND agent=? AND booking=? AND channel=? AND generation=? ORDER BY created DESC LIMIT 20',(ws,agent,i,channel,m['generation'])) if m else [],'balance':messages.balance(c,ws,channel)}
            return {'demo':True,'live':False,'charges_applied':False,'channels':result}
    @app.post('/api/booking-message-preview/{i}')
    def save(i:str,body:dict,ws=Depends(ident)):
        channel=body.get('channel');agent=body.get('agent','');validate(channel,agent)
        require(body.get('consent') is True,'채널별 수신 동의 필요',422)
        p=messages.phone(body.get('phone'))
        with db(True) as c:
            check(c,ws);b,_=mail.get_booking(c,ws,agent,i)
            require(b and b['status'] in ('pending','pending_payment','confirmed'),'진행 중인 예약만 등록 가능',409)
            require(datetime.fromisoformat(b['start']).timestamp()>now(),'이미 지난 예약입니다.',409)
            m=contact(c,ws,agent,i,channel)
            if not m or not m['active'] or m['phone']!=p:
                c.execute("INSERT INTO booking_message_contact VALUES(?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(ws,agent,booking,channel) DO UPDATE SET phone=excluded.phone,generation=excluded.generation,active=1,verified=0,last_status='',last_start='',revision=0,reminded_start=''",(ws,agent,i,channel,p,uid(),1,0,'','',0,''))
        return {'ok':True,'verification_required':True,'demo':True}
    @app.post('/api/booking-message-preview/{i}/verify')
    def verify(i:str,body:dict,ws=Depends(ident)):
        channel=body.get('channel');agent=body.get('agent','');validate(channel,agent)
        with db(True) as c:
            check(c,ws);m=contact(c,ws,agent,i,channel);b,_=mail.get_booking(c,ws,agent,i)
            require(m and m['active'] and b and b['status'] in ('pending','pending_payment','confirmed'),'활성 예약 메시지 없음',409)
            c.execute('UPDATE booking_message_contact SET verified=1 WHERE ws=? AND agent=? AND booking=? AND channel=?',(ws,agent,i,channel))
            observe(c,contact(c,ws,agent,i,channel),b)
        return {'ok':True,'simulated_verification':True}
    @app.delete('/api/booking-message-preview/{i}')
    def disable(i:str,channel:str,agent:str='',ws=Depends(ident)):
        validate(channel,agent)
        with db(True) as c:
            check(c,ws)
            m=contact(c,ws,agent,i,channel)
            if m:
                c.execute('UPDATE booking_message_contact SET active=0 WHERE ws=? AND agent=? AND booking=? AND channel=?',(ws,agent,i,channel))
                c.execute("UPDATE booking_message_preview SET state='skipped' WHERE ws=? AND agent=? AND booking=? AND channel=? AND generation=? AND state='queued'",(ws,agent,i,channel,m['generation']))
        return {'ok':True}
    @app.post('/api/booking-message-preview-dispatch')
    def dispatch(ws=Depends(ident)):
        with db(True) as c:
            check(c,ws);return {'processed':preview(c,ws),'demo':True,'charges_applied':False}
