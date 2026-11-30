"""Opt-in customer booking mail: verified email only, shared quota, bounded outbox."""
import os,re,secrets,hashlib,json,logging
from datetime import datetime,timezone
from zoneinfo import ZoneInfo
from urllib.parse import urlsplit
from fastapi import Depends
from fastapi.responses import HTMLResponse
import httpx
from store import db,one,rows,getw,entitlements,loads,now,uid,DEMO,SHARED_TEST,APP_URL
import notifications

KINDS={'verify':'예약 이메일 주소 확인','received':'예약 접수','confirmed':'예약 확정','changed':'예약 일정 변경','cancelled':'예약 취소','reminder':'방문 전 예약 안내'}
REMINDER_SECONDS=86400

def init():
    with db(True) as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS booking_mail_contact(ws TEXT NOT NULL REFERENCES workspace(id),agent TEXT NOT NULL,booking TEXT NOT NULL,email TEXT NOT NULL,generation TEXT NOT NULL,verify_token TEXT UNIQUE NOT NULL,unsubscribe_token TEXT UNIQUE NOT NULL,expires INTEGER NOT NULL,verified INTEGER NOT NULL DEFAULT 0,active INTEGER NOT NULL DEFAULT 1,last_status TEXT NOT NULL DEFAULT '',last_start TEXT NOT NULL DEFAULT '',revision INTEGER NOT NULL DEFAULT 0,reminded_start TEXT NOT NULL DEFAULT '',updated INTEGER NOT NULL,checked INTEGER NOT NULL DEFAULT 0,PRIMARY KEY(ws,agent,booking));
        CREATE TABLE IF NOT EXISTS booking_mail_outbox(id TEXT PRIMARY KEY,ws TEXT NOT NULL,agent TEXT NOT NULL,booking TEXT NOT NULL,generation TEXT NOT NULL,kind TEXT NOT NULL,event_key TEXT NOT NULL,status_snapshot TEXT NOT NULL,start_snapshot TEXT NOT NULL,state TEXT NOT NULL,created INTEGER NOT NULL,retry_after INTEGER NOT NULL DEFAULT 0,UNIQUE(ws,agent,booking,generation,event_key));
        CREATE INDEX IF NOT EXISTS booking_mail_queue ON booking_mail_outbox(state,retry_after,created);
        CREATE TABLE IF NOT EXISTS booking_mail_optin_log(id TEXT PRIMARY KEY,ws TEXT NOT NULL,booking TEXT NOT NULL,recipient_hash TEXT NOT NULL,created INTEGER NOT NULL);
        CREATE INDEX IF NOT EXISTS booking_mail_optin_recent ON booking_mail_optin_log(recipient_hash,created);
        CREATE TABLE IF NOT EXISTS booking_alert_defaults(ws TEXT PRIMARY KEY REFERENCES workspace(id),events TEXT NOT NULL,hours INTEGER NOT NULL,templates TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS booking_alert_channel_templates(ws TEXT NOT NULL,agent TEXT NOT NULL,channel TEXT NOT NULL,templates TEXT NOT NULL,PRIMARY KEY(ws,agent,channel));
        CREATE TABLE IF NOT EXISTS booking_alert_brand_defaults(ws TEXT NOT NULL,agent TEXT NOT NULL,events TEXT NOT NULL,hours INTEGER NOT NULL,templates TEXT NOT NULL,PRIMARY KEY(ws,agent));
        CREATE INDEX IF NOT EXISTS booking_mail_history ON booking_mail_outbox(ws,created);
        CREATE INDEX IF NOT EXISTS booking_mail_scope_queue ON booking_mail_outbox(ws,state,retry_after,created);
        CREATE INDEX IF NOT EXISTS booking_mail_scope_history ON booking_mail_outbox(ws,agent,booking,generation,created);
        CREATE TABLE IF NOT EXISTS booking_alert_policy(ws TEXT NOT NULL,agent TEXT NOT NULL,booking TEXT NOT NULL,events TEXT NOT NULL,hours INTEGER NOT NULL,PRIMARY KEY(ws,agent,booking));
        CREATE INDEX IF NOT EXISTS booking_mail_contact_scan ON booking_mail_contact(active,verified,checked);
        CREATE INDEX IF NOT EXISTS booking_mail_contact_scope_scan ON booking_mail_contact(ws,active,verified,checked);
        """)
init()

ALERT_EVENTS=('received','confirmed','changed','cancelled','reminder')
ALERT_HOURS=(2,3,6,12,24,48,72)

TEMPLATE_VARIABLES=('업체명','예약번호','예약일시','알림유형')
DEFAULT_TEMPLATES={kind:'' for kind in ALERT_EVENTS}

def default_policy(c,ws,agent=''):
    p=one(c,'SELECT events,hours,templates FROM booking_alert_brand_defaults WHERE ws=? AND agent=?',(ws,agent)) if agent else None
    if not p:p=one(c,'SELECT events,hours,templates FROM booking_alert_defaults WHERE ws=?',(ws,))
    return {'events':json.loads(p['events']),'hours':p['hours'],'templates':json.loads(p['templates'])} if p else {'events':list(ALERT_EVENTS),'hours':24,'templates':dict(DEFAULT_TEMPLATES)}

def default_job_scope(table,agent):
    # table is a fixed internal identifier, never supplied by the caller.
    scope=" AND NOT EXISTS (SELECT 1 FROM booking_alert_policy p WHERE p.ws="+table+".ws AND p.agent="+table+".agent AND p.booking="+table+".booking)"
    if agent:return scope+" AND agent=?",(agent,)
    return scope+" AND NOT EXISTS (SELECT 1 FROM booking_alert_brand_defaults d WHERE d.ws="+table+".ws AND d.agent="+table+".agent)",()

def channel_templates(c,ws,agent,channel):
    p=one(c,'SELECT templates FROM booking_alert_channel_templates WHERE ws=? AND agent=? AND channel=?',(ws,agent,channel))
    if not p and agent:p=one(c,'SELECT templates FROM booking_alert_channel_templates WHERE ws=? AND agent=? AND channel=?',(ws,'',channel))
    return json.loads(p['templates']) if p else dict(DEFAULT_TEMPLATES)

def render_template(template,values):
    return re.sub(r'\{\{([^{}]+)\}\}',lambda m:values.get(m.group(1),m.group(0)),template)

def validate_templates(templates):
    from app import require
    require(isinstance(templates,dict) and set(templates)==set(ALERT_EVENTS),'문구 유형 오류',422)
    for value in templates.values():
        require(isinstance(value,str) and len(value)<=300,'문구는 300자 이내로 입력하세요.',422)
        require(all(x in TEMPLATE_VARIABLES for x in re.findall(r'\{\{([^{}]+)\}\}',value)),'지원하지 않는 변수입니다.',422)
        require(not any(x in re.sub(r'\{\{[^{}]+\}\}','',value) for x in ('{','}')),'변수 형식 오류',422)
        require(not re.search(r'https?://|www\.|[\x00-\x08\x0b-\x1f]',value,re.I),'링크 또는 제어문자는 사용할 수 없습니다.',422)
    return {k:templates[k].strip() for k in ALERT_EVENTS}

def alert_policy(c,ws,agent,i):
    p=one(c,'SELECT events,hours FROM booking_alert_policy WHERE ws=? AND agent=? AND booking=?',(ws,agent,i))
    return {'events':json.loads(p['events']),'hours':p['hours']} if p else {k:v for k,v in default_policy(c,ws,agent).items() if k!='templates'}

def policy_allows(c,m,kind):
    return kind=='verify' or kind in alert_policy(c,m['ws'],m['agent'],m['booking'])['events']

def enabled():
    return (DEMO and not SHARED_TEST) or os.getenv('ENABLE_CUSTOMER_BOOKING_EMAIL','0')=='1'

def can_send():
    return enabled() and (DEMO or (notifications.live_enabled() and urlsplit(APP_URL).scheme=='https'))

def has_right(w):
    return bool(w and 'email' in entitlements(w) and loads(w['settings'])['modes'].get('email')!='off')

def get_booking(c,ws,agent,i,w=None):
    if w is None:w=getw(c,ws)
    if not w:return None,None
    if agent:
        from brand_calendar import config
        from branding import agent_allowed
        profile=one(c,'SELECT id,slot FROM agent_profile WHERE ws=? AND id=?',(ws,agent))
        if 'extra_agent' not in entitlements(w) or not agent_allowed(w,profile) or one(c,'SELECT agent FROM archived_brand WHERE ws=? AND agent=?',(ws,agent)):return None,None
        b=one(c,'SELECT * FROM brand_booking WHERE ws=? AND agent=? AND id=?',(ws,agent,i))
        return b,config(c,ws,agent) if b else None
    b=one(c,'SELECT * FROM booking WHERE ws=? AND id=?',(ws,i))
    if b and one(c,"SELECT id FROM demo_sample_entity WHERE ws=? AND kind='booking' AND id=?",(ws,i)):return None,None
    return b,loads(w['settings']) if b else None

def valid_email(value):
    return isinstance(value,str) and len(value)<=254 and bool(re.fullmatch(r"[A-Za-z0-9.!#$%&'*+/=?^_{}~\x60|-]{1,64}@[A-Za-z0-9](?:[A-Za-z0-9.-]{0,187})\.[A-Za-z]{2,63}",value)) and '..' not in value

def contact(c,ws,agent,i):
    return one(c,'SELECT * FROM booking_mail_contact WHERE ws=? AND agent=? AND booking=?',(ws,agent,i))

def queue(c,m,b,kind,key):
    if not policy_allows(c,m,kind):return
    c.execute('INSERT OR IGNORE INTO booking_mail_outbox VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',(uid(),m['ws'],m['agent'],m['booking'],m['generation'],kind,key,b['status'],b['start'],'queued',now(),0))

def new_contact(c,w,agent,b,email):
    from app import require
    require(can_send() and has_right(w),'고객 이메일 알림 서버 설정 또는 이용권이 필요합니다.',403)
    require(b and b['status'] in ('pending','pending_payment','confirmed'),'진행 중인 실제 예약만 등록할 수 있습니다.',409)
    require(datetime.fromisoformat(b['start'])>datetime.now(timezone.utc),'이미 지난 예약입니다.',409)
    require(valid_email(email),'이메일 형식 오류',422)
    email=email.lower();ws=w['id'];i=b['id']
    existing=contact(c,ws,agent,i)
    if existing and existing['active'] and existing['email']==email and (existing['verified'] or existing['expires']>now()):return
    require(not existing or existing['updated']<=now()-60,'잠시 후 다시 시도하세요.',429)
    hashed=hashlib.sha256(email.encode()).hexdigest();cutoff=now()-86400
    require(one(c,'SELECT count(*) n FROM booking_mail_optin_log WHERE recipient_hash=? AND created>?',(hashed,cutoff))['n']<3,'이메일 확인 요청 한도에 도달했습니다.',429)
    require(one(c,'SELECT count(*) n FROM booking_mail_optin_log WHERE ws=? AND created>?',(ws,cutoff))['n']<100,'이메일 확인 요청 한도에 도달했습니다.',429)
    c.execute('DELETE FROM booking_mail_optin_log WHERE created<?',(now()-30*86400,))
    c.execute('INSERT INTO booking_mail_optin_log VALUES(?,?,?,?,?)',(uid(),ws,i,hashed,now()))
    if existing:
        # Superseded consent must not leave an old address queued for delivery.
        c.execute("UPDATE booking_mail_outbox SET state='skipped' WHERE ws=? AND agent=? AND booking=? AND generation=? AND state='queued'",(ws,agent,i,existing['generation']))
    c.execute("INSERT INTO booking_mail_contact VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(ws,agent,booking) DO UPDATE SET email=excluded.email,generation=excluded.generation,verify_token=excluded.verify_token,unsubscribe_token=excluded.unsubscribe_token,expires=excluded.expires,verified=0,active=1,last_status='',last_start='',revision=0,reminded_start='',updated=excluded.updated,checked=0",(ws,agent,i,email,uid(),secrets.token_urlsafe(32),secrets.token_urlsafe(32),now()+86400,0,1,'','',0,'',now(),0))
    queue(c,contact(c,ws,agent,i),b,'verify','verify')

def verification_open(m,t):
    return bool(m and m['active'] and not m['verified'] and m['expires']>t)

def status(c,ws,agent,i):
    m=contact(c,ws,agent,i)
    if not m:return {'active':False,'verified':False,'email':'','deliveries':[]}
    local,domain=m['email'].split('@',1)
    jobs=rows(c,"SELECT o.kind,o.state,o.created,q.source AS quota_source FROM booking_mail_outbox o LEFT JOIN email_quota_claim q ON q.ws=o.ws AND q.event=('booking-mail:' || o.id) WHERE o.ws=? AND o.agent=? AND o.booking=? AND o.generation=? ORDER BY o.created DESC LIMIT 20",(ws,agent,i,m['generation']))
    return {'active':bool(m['active']),'verified':bool(m['verified']),'email':local[:1]+'***@'+domain,'deliveries':jobs,'expires':m['expires']}

def observe(c,m,b):
    """Persist only real booking state transitions; never infer payment from text."""
    if not m['active'] or not m['verified'] or not b:return
    current=b['status'];start=b['start'];old=m['last_status'];prior=m['last_start']
    kind=''
    if current=='cancelled' and old!='cancelled':kind='cancelled'
    elif current=='confirmed' and old!='confirmed':kind='confirmed'
    elif current=='confirmed' and prior and prior!=start:kind='changed'
    elif current in ('pending','pending_payment') and not old:kind='received'
    if current!=old or start!=prior:
        rev=m['revision']+1
        if kind:queue(c,m,b,kind,'transition:'+str(rev))
        c.execute('UPDATE booking_mail_contact SET last_status=?,last_start=?,revision=? WHERE ws=? AND agent=? AND booking=?',(current,start,rev,m['ws'],m['agent'],m['booking']))
        return
    if current=='confirmed' and m['reminded_start']!=start and policy_allows(c,m,'reminder'):
        seconds=datetime.fromisoformat(start).timestamp()-now()
        if 3600<seconds<=alert_policy(c,m['ws'],m['agent'],m['booking'])['hours']*3600 and not one(c,"SELECT id FROM booking_mail_outbox WHERE ws=? AND agent=? AND booking=? AND generation=? AND kind IN ('confirmed','changed') AND created>?",(m['ws'],m['agent'],m['booking'],m['generation'],now()-1800)):
            queue(c,m,b,'reminder','reminder:'+start)
            c.execute('UPDATE booking_mail_contact SET reminded_start=? WHERE ws=? AND agent=? AND booking=?',(start,m['ws'],m['agent'],m['booking']))

def transition(c,ws,i,agent=''):
    m=contact(c,ws,agent,i)
    if not m or not m['active'] or not m['verified']:return
    b,_=get_booking(c,ws,agent,i)
    observe(c,m,b)

class BookingTokenLogFilter(logging.Filter):
    """Redact customer access credentials and query values from access logs."""
    def filter(self,record):
        if isinstance(record.args,tuple) and len(record.args)==5 and isinstance(record.args[2],str):
            args=list(record.args)
            path=args[2].split('?',1)[0]
            path=re.sub(r'(/booking-email/(?:verify|unsubscribe)/|/api/session/|/api/booking/form/)[^/?#\s]+',r'\g<1>[redacted]',path)
            args[2]=path
            record.args=tuple(args)
        return True

logging.getLogger('uvicorn.access').addFilter(BookingTokenLogFilter())

TOKEN_PAGE_HEADERS={'Cache-Control':'no-store','Referrer-Policy':'no-referrer','Content-Security-Policy':"default-src 'none'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'",'X-Robots-Tag':'noindex, nofollow','X-Content-Type-Options':'nosniff'}

def deactivate(c,m):
    if not m:return
    c.execute('UPDATE booking_mail_contact SET active=0,updated=? WHERE ws=? AND agent=? AND booking=? AND active=1',(now(),m['ws'],m['agent'],m['booking']))
    c.execute("UPDATE booking_mail_outbox SET state='skipped' WHERE ws=? AND agent=? AND booking=? AND generation=? AND state='queued'",(m['ws'],m['agent'],m['booking'],m['generation']))

def token_page(mode):
    # GET never mutates: mail scanners cannot verify/unsubscribe by following links.
    label='예약 이메일 주소 확인' if mode=='verify' else '예약 이메일 수신 해제'
    return HTMLResponse('<!doctype html><html lang="ko"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>'+label+'</title><main><h1>'+label+'</h1><p>본인이 요청한 경우에만 아래 버튼을 누르세요.</p><form method="post"><button type="submit">'+label+'</button></form></main></html>',headers=TOKEN_PAGE_HEADERS)

def result_page(message):
    return HTMLResponse('<!doctype html><html lang="ko"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><main><p>'+message+'</p></main></html>',headers=TOKEN_PAGE_HEADERS)

def register(app,ident):
    from app import require,visitor
    def policy_access(c,ws,agent,i):
        from store import sandbox_allowed,public_access
        w=getw(c,ws)
        require(w and ('email' in entitlements(w) or (DEMO and not SHARED_TEST and public_access(w) and sandbox_allowed(c,w))),'예약 알림 이용권 필요',403)
        b,_=get_booking(c,ws,agent,i);require(b,'예약 없음',404)
        return b
    def defaults_access(c,ws):
        from store import sandbox_allowed,public_access
        w=getw(c,ws)
        require(w and ('email' in entitlements(w) or (DEMO and not SHARED_TEST and public_access(w) and sandbox_allowed(c,w))),'예약 알림 이용권 필요',403)
    def check_brand(c,ws,agent):
        require(isinstance(agent,str) and len(agent)<=100,'브랜드 오류',422)
        if agent:
            from branding import owned_agent
            owned_agent(c,getw(c,ws),agent)
            require(not one(c,'SELECT agent FROM archived_brand WHERE ws=? AND agent=?',(ws,agent)),'보관된 브랜드',403)
    @app.get('/api/booking-alert-channel-templates')
    def get_channel_templates(agent:str='',channel:str='SMS',ws=Depends(ident)):
        require(channel in ('SMS','알림톡'),'채널 오류',422)
        with db() as c:
            defaults_access(c,ws);check_brand(c,ws,agent)
            return {'templates':channel_templates(c,ws,agent,channel),'live':False}
    @app.post('/api/booking-alert-channel-templates')
    def save_channel_templates(body:dict,ws=Depends(ident)):
        agent=body.get('agent','');channel=body.get('channel')
        require(channel in ('SMS','알림톡'),'채널 오류',422)
        templates=validate_templates(body.get('templates'))
        with db(True) as c:
            defaults_access(c,ws);check_brand(c,ws,agent)
            c.execute('INSERT INTO booking_alert_channel_templates VALUES(?,?,?,?) ON CONFLICT(ws,agent,channel) DO UPDATE SET templates=excluded.templates',(ws,agent,channel,json.dumps(templates,ensure_ascii=False)))
            return {'templates':templates,'live':False}
    @app.get('/api/booking-alert-diagnostics')
    def diagnostics(ws=Depends(ident)):
        with db() as c:
            w=getw(c,ws);require(w and 'email' in entitlements(w),'이메일 이용권 필요',403)
            return queue_diagnostics(c,w)
    @app.post('/api/booking-alert-recover')
    def recover(ws=Depends(ident)):
        with db(True) as c:
            w=getw(c,ws);require(w and 'email' in entitlements(w),'이메일 이용권 필요',403)
            count=recover_stale(c,ws)
            return {'recovered':count,'resent':0}
    @app.get('/api/booking-alert-retention')
    def retention_status(ws=Depends(ident)):
        # Read-only audit; existing service policy forbids automatic deletion before approval.
        with db() as c:
            defaults_access(c,ws)
            cutoff=now()-90*86400
            w=getw(c,ws)
            from store import sandbox_allowed,public_access
            email=bool('email' in entitlements(w))
            preview=bool(DEMO and not SHARED_TEST and public_access(w) and sandbox_allowed(c,w) and one(c,"SELECT name FROM sqlite_master WHERE type='table' AND name='booking_message_preview'"))
            def count(q,args):return one(c,q,args)['n']
            return {'automatic_deletion':False,'review_days':90,
                    'email_contacts':count('SELECT count(*) AS n FROM booking_mail_contact WHERE ws=?',(ws,)) if email else 0,
                    'email_inactive':count('SELECT count(*) AS n FROM booking_mail_contact WHERE ws=? AND active=0',(ws,)) if email else 0,
                    'email_expired_unverified':count('SELECT count(*) AS n FROM booking_mail_contact WHERE ws=? AND active=1 AND verified=0 AND expires<=?',(ws,now())) if email else 0,
                    'email_old_records':count('SELECT count(*) AS n FROM booking_mail_outbox WHERE ws=? AND created<?',(ws,cutoff)) if email else 0,
                    # Old creation timestamps do not prove a job is safe to purge.
                    # Preserve unresolved, recently attempted and unknown states.
                    'email_old_terminal_review':count("SELECT count(*) AS n FROM booking_mail_outbox WHERE ws=? AND created<? AND retry_after<? AND state IN ('accepted','simulated','skipped')",(ws,cutoff,cutoff)) if email else 0,
                    'email_old_protected':count("SELECT count(*) AS n FROM booking_mail_outbox WHERE ws=? AND created<? AND (retry_after>=? OR state NOT IN ('accepted','simulated','skipped'))",(ws,cutoff,cutoff)) if email else 0,
                    'preview_old_terminal_review':count("SELECT count(*) AS n FROM booking_message_preview WHERE ws=? AND created<? AND state IN ('simulated','skipped')",(ws,cutoff)) if preview else 0,
                    'preview_old_protected':count("SELECT count(*) AS n FROM booking_message_preview WHERE ws=? AND created<? AND state NOT IN ('simulated','skipped')",(ws,cutoff)) if preview else 0,
                    'preview_contacts':count('SELECT count(*) AS n FROM booking_message_contact WHERE ws=?',(ws,)) if preview else 0,
                    'preview_old_records':count('SELECT count(*) AS n FROM booking_message_preview WHERE ws=? AND created<?',(ws,cutoff)) if preview else 0}
    @app.get('/api/booking-alert-history')
    def alert_history(days:int=30,agent:str='all',state:str='all',export:bool=False,ws=Depends(ident)):
        require(days in (7,30,90),'조회 기간 오류',422)
        require(state in ('all','attention','queued','accepted','simulated','skipped'),'조회 상태 오류',422)
        with db() as c:
            defaults_access(c,ws)
            if agent!='all':check_brand(c,ws,agent)
            w=getw(c,ws)
            from store import sandbox_allowed,public_access
            can_preview=DEMO and not SHARED_TEST and public_access(w) and sandbox_allowed(c,w)
            cutoff=now()-days*86400
            parts=[]
            args=[]
            if 'email' in entitlements(w):
                parts.append("SELECT agent,booking,'이메일' AS channel,kind,state,created FROM booking_mail_outbox WHERE ws=? AND created>=?")
                args.extend((ws,cutoff))
            if can_preview and one(c,"SELECT name FROM sqlite_master WHERE type='table' AND name='booking_message_preview'"):
                parts.append("SELECT agent,booking,channel,kind,state,created FROM booking_message_preview WHERE ws=? AND created>=?")
                args.extend((ws,cutoff))
            if not parts:return {'counts':[],'records':[],'days':days,'truncated':False}
            # Historical entries stay workspace-scoped; never expose contacts, tokens or message bodies.
            base=" FROM ("+" UNION ALL ".join(parts)+") history WHERE 1=1"
            if agent!='all':base+=" AND agent=?";args.append(agent)
            counts=rows(c,"SELECT channel,state,count(*) AS total"+base+" GROUP BY channel,state",tuple(args))
            if state=='attention':base+=" AND state IN ('failed','rejected','uncertain')"
            elif state!='all':base+=" AND state=?";args.append(state)
            limit=5000 if export else 100
            records=rows(c,"SELECT agent,booking,channel,kind,state,created"+base+" ORDER BY created DESC,channel,booking,kind,state LIMIT ?",(*args,limit+1))
            return {'counts':counts,'records':records[:limit],'days':days,'truncated':len(records)>limit}
    @app.get('/api/booking-alert-defaults')
    def get_defaults(agent:str='',ws=Depends(ident)):
        with db() as c:
            defaults_access(c,ws)
            check_brand(c,ws,agent)
            return default_policy(c,ws,agent)
    @app.post('/api/booking-alert-defaults')
    def save_defaults(body:dict,ws=Depends(ident)):
        agent=body.get('agent','');events=body.get('events');hours=body.get('hours')
        require(isinstance(events,list) and all(isinstance(x,str) and x in ALERT_EVENTS for x in events),'알림 유형 오류',422)
        require(type(hours) is int and hours in ALERT_HOURS,'알림 시간 오류',422)
        templates=validate_templates(body.get('templates'))
        selected=[x for x in ALERT_EVENTS if x in events]
        with db(True) as c:
            defaults_access(c,ws)
            check_brand(c,ws,agent)
            values=(json.dumps(selected),hours,json.dumps(templates,ensure_ascii=False))
            if agent:
                c.execute('INSERT INTO booking_alert_brand_defaults VALUES(?,?,?,?,?) ON CONFLICT(ws,agent) DO UPDATE SET events=excluded.events,hours=excluded.hours,templates=excluded.templates',(ws,agent,*values))
            else:
                c.execute('INSERT INTO booking_alert_defaults VALUES(?,?,?,?) ON CONFLICT(ws) DO UPDATE SET events=excluded.events,hours=excluded.hours,templates=excluded.templates',(ws,*values))
            # Existing per-booking overrides are unchanged. Re-evaluate only inherited pending jobs.
            for kind in ALERT_EVENTS:
                if kind not in selected:
                    for table in ('booking_mail_outbox','booking_message_preview'):
                        if one(c,"SELECT name FROM sqlite_master WHERE type='table' AND name=?",(table,)):
                            scope,params=default_job_scope(table,agent)
                            c.execute("UPDATE "+table+" SET state='skipped' WHERE ws=? AND kind=? AND state='queued'"+scope,(ws,kind,*params))
            scope,params=default_job_scope('booking_mail_outbox',agent)
            c.execute("UPDATE booking_mail_outbox SET retry_after=0 WHERE ws=? AND kind='reminder' AND state='queued'"+scope,(ws,*params))
            return default_policy(c,ws,agent)
    @app.get('/api/booking-alert-policy/{i}')
    def get_policy(i:str,agent:str='',ws=Depends(ident)):
        with db() as c:
            policy_access(c,ws,agent,i)
            return alert_policy(c,ws,agent,i)
    @app.post('/api/booking-alert-policy/{i}')
    def save_policy(i:str,body:dict,ws=Depends(ident)):
        agent=body.get('agent','');events=body.get('events');hours=body.get('hours')
        require(isinstance(agent,str) and len(agent)<=100,'브랜드 오류',422)
        require(isinstance(events,list) and all(isinstance(x,str) and x in ALERT_EVENTS for x in events),'알림 유형 오류',422)
        require(type(hours) is int and hours in ALERT_HOURS,'알림 시간 오류',422)
        with db(True) as c:
            policy_access(c,ws,agent,i)
            selected=[x for x in ALERT_EVENTS if x in events]
            c.execute('INSERT INTO booking_alert_policy VALUES(?,?,?,?,?) ON CONFLICT(ws,agent,booking) DO UPDATE SET events=excluded.events,hours=excluded.hours',(ws,agent,i,json.dumps(selected),hours))
            # Discard only unsent jobs disabled by the new policy. Never replay past transitions.
            for kind in ALERT_EVENTS:
                if kind not in selected:
                    c.execute("UPDATE booking_mail_outbox SET state='skipped' WHERE ws=? AND agent=? AND booking=? AND kind=? AND state='queued'",(ws,agent,i,kind))
                    if one(c,"SELECT name FROM sqlite_master WHERE type='table' AND name='booking_message_preview'"):
                        c.execute("UPDATE booking_message_preview SET state='skipped' WHERE ws=? AND agent=? AND booking=? AND kind=? AND state='queued'",(ws,agent,i,kind))
            c.execute("UPDATE booking_mail_outbox SET retry_after=0 WHERE ws=? AND agent=? AND booking=? AND kind='reminder' AND state='queued'",(ws,agent,i))
            return alert_policy(c,ws,agent,i)
    @app.get('/api/booking-notifications/{i}')
    def admin_status(i:str,agent:str='',ws=Depends(ident)):
        with db() as c:
            w=getw(c,ws);require('email' in entitlements(w))
            b,_=get_booking(c,ws,agent,i);require(b,'일정 없음',404)
            return status(c,ws,agent,i)|{'enabled':can_send(),'live':not DEMO and can_send(),'demo':DEMO}
    @app.post('/api/booking-notifications/{i}')
    def admin_save(i:str,body:dict,ws=Depends(ident)):
        agent=body.get('agent','')
        require(isinstance(agent,str) and len(agent)<=100,'브랜드 오류',422)
        require(body.get('consent') is True,'고객의 이메일 수신 요청 또는 동의를 확인하세요.',422)
        with db(True) as c:
            w=getw(c,ws);require(w and 'email' in entitlements(w))
            b,_=get_booking(c,ws,agent,i);require(b,'일정 없음',404)
            new_contact(c,w,agent,b,body.get('email',''))
            return status(c,ws,agent,i)
    @app.delete('/api/booking-notifications/{i}')
    def admin_disable(i:str,agent:str='',ws=Depends(ident)):
        with db(True) as c:
            deactivate(c,contact(c,ws,agent,i))
        return {'ok':True}
    @app.post('/api/customer/bookings/{i}/email')
    def customer_save(i:str,body:dict):
        require(body.get('consent') is True,'예약 이메일 수신 동의가 필요합니다.',422)
        with db(True) as c:
            v=visitor(c,body.get('token',''),kind='public');ws=v['ws'];agent=v.get('agent','') or ''
            w=getw(c,ws);b,_=get_booking(c,ws,agent,i);require(b,'예약 없음',404)
            if agent:
                link=one(c,'SELECT secret FROM brand_booking_customer WHERE ws=? AND agent=? AND booking=? AND visitor=?',(ws,agent,i,v['token']))
                secret=link['secret'] if link else ''
            else:secret=b['token'] if b['visitor']==v['token'] else ''
            require(secret and secrets.compare_digest(secret,str(body.get('confirmation',''))),'본인 예약 확인 필요',403)
            new_contact(c,w,agent,b,body.get('email',''))
        return {'ok':True,'verification_required':True,'demo':DEMO}
    @app.get('/booking-email/verify/{token}')
    def verify_page(token:str):return token_page('verify')
    @app.post('/booking-email/verify/{token}')
    def verify(token:str):
        with db(True) as c:
            m=one(c,'SELECT * FROM booking_mail_contact WHERE verify_token=? AND active=1',(token,))
            if not m or m['expires']<=now():return result_page('유효기간이 지났거나 해제된 확인 링크입니다.')
            w=getw(c,m['ws']);b,_=get_booking(c,m['ws'],m['agent'],m['booking'])
            if not has_right(w) or not b or b['status'] not in ('confirmed','pending','pending_payment') or datetime.fromisoformat(b['start']).timestamp()<=now():return result_page('현재 예약 이메일 알림을 이용할 수 없습니다.')
            if not m['verified']:
                c.execute('UPDATE booking_mail_contact SET verified=1 WHERE ws=? AND agent=? AND booking=?',(m['ws'],m['agent'],m['booking']))
                transition(c,m['ws'],m['booking'],m['agent'])
        return result_page('이메일 주소 확인이 완료되었습니다. 이 예약의 안내 메일을 받을 수 있습니다.')
    @app.get('/booking-email/unsubscribe/{token}')
    def unsubscribe_page(token:str):return token_page('unsubscribe')
    @app.post('/booking-email/unsubscribe/{token}')
    def unsubscribe(token:str):
        with db(True) as c:deactivate(c,one(c,'SELECT * FROM booking_mail_contact WHERE unsubscribe_token=?',(token,)))
        return result_page('예약 이메일 수신을 해제했습니다.')
    @app.post('/api/booking-notifications-demo/dispatch')
    def demo_dispatch(ws=Depends(ident)):
        from store import sandbox_allowed
        with db() as c:require(DEMO and not SHARED_TEST and sandbox_allowed(c,getw(c,ws)),'로컬 모의 발송 전용',403)
        return {'processed':tick(ws)}

    @app.post('/api/booking-notifications-demo/{i}/verify')
    def demo_verify(i:str,body:dict,ws=Depends(ident)):
        from store import sandbox_allowed
        agent=body.get('agent','')
        with db(True) as c:
            w=getw(c,ws)
            require(DEMO and not SHARED_TEST and sandbox_allowed(c,w),'로컬 모의 확인 전용',403)
            require(has_right(w),'이용권 필요',403)
            m=contact(c,ws,agent,i)
            b,_=get_booking(c,ws,agent,i)
            require(m and m['active'] and b and b['status'] in ('confirmed','pending','pending_payment') and datetime.fromisoformat(b['start']).timestamp()>now(),'활성 예약 이메일 없음',409)
            require(m['verified'] or verification_open(m,now()),'이메일 인증 유효기간 만료',409)
            require(one(c,"SELECT id FROM booking_mail_outbox WHERE ws=? AND agent=? AND booking=? AND generation=? AND kind='verify' AND state='simulated'",(ws,agent,i,m['generation'])),'모의 확인 메일을 먼저 처리하세요.',409)
            c.execute('UPDATE booking_mail_contact SET verified=1 WHERE ws=? AND agent=? AND booking=?',(ws,agent,i))
            transition(c,ws,i,agent)
        return {'ok':True,'demo':True}

def message(c,m,b,s,kind):
    if kind=='verify':
        return KINDS[kind],'예약 안내 이메일 수신을 요청한 경우 아래 주소에서 이메일 소유권을 확인해 주세요. 요청하지 않았다면 무시하세요.\n'+APP_URL+'/booking-email/verify/'+m['verify_token']
    z=ZoneInfo(s.get('timezone','Asia/Seoul'))
    dt=datetime.fromisoformat(b['start']).astimezone(z).strftime('%Y-%m-%d %H:%M %Z')
    if m['agent']:
        profile=one(c,'SELECT settings FROM agent_profile WHERE ws=? AND id=?',(m['ws'],m['agent']))
        brand=loads(profile['settings']).get('brand','예약 업체') if profile else '예약 업체'
    else:brand=loads(getw(c,m['ws'])['settings']).get('brand','')
    brand=' '.join(str(brand).split())[:100]
    extra=render_template(default_policy(c,m['ws'],m['agent'])['templates'].get(kind,''),{'업체명':brand,'예약번호':b['id'],'예약일시':dt,'알림유형':KINDS[kind]})
    return KINDS[kind],brand+'\n예약번호: '+b['id']+'\n예약 일시: '+dt+'\n안내: '+KINDS[kind]+('\n결제 확인 후 확정됩니다.' if b['status']=='pending_payment' else '')+('\n업체 추가 안내: '+extra if extra else '')+'\n취소 안내는 환불 완료를 의미하지 않습니다.\n수신 해제: '+APP_URL+'/booking-email/unsubscribe/'+m['unsubscribe_token']

def eligible(m,b,job,policy=None):
    if not m or not m['active'] or m['generation']!=job['generation'] or not b:return False
    if job['kind']=='verify':return verification_open(m,now()) and b['status'] in ('confirmed','pending','pending_payment') and datetime.fromisoformat(b['start']).timestamp()>now()
    if policy is not None and job['kind'] not in policy['events']:return False
    if not m['verified'] or b['status']!=job['status_snapshot'] or b['start']!=job['start_snapshot']:return False
    if job['kind']=='reminder':return b['status']=='confirmed' and 0<datetime.fromisoformat(b['start']).timestamp()-now()<=(policy['hours']*3600 if policy else REMINDER_SECONDS)
    if job['kind']=='received':return b['status'] in ('pending','pending_payment')
    if job['kind']=='cancelled':return b['status']=='cancelled'
    return b['status']=='confirmed'

def response_state(response):
    """Explicit provider rejection differs from an ambiguous network result."""
    if response.is_success:return 'accepted'
    try:name=response.json().get('name','')
    except Exception:return 'uncertain'
    known={400:{'validation_error','invalid_idempotency_key'},401:{'authentication_error','invalid_api_key','missing_api_key','restricted_api_key'},403:{'authorization_error'},422:{'validation_error','unprocessable_entity','invalid_from_address'},429:{'rate_limit_exceeded','daily_quota_exceeded','monthly_quota_exceeded'}}
    return 'rejected' if name in known.get(response.status_code,set()) else 'uncertain'

def finish(c,job,state):
    # Never release quota for an ambiguous send; never overwrite an already final job.
    updated=c.execute("UPDATE booking_mail_outbox SET state=? WHERE id=? AND state='sending'",(state,job['id']))
    if updated.rowcount==1 and state in ('skipped','rejected'):
        notifications.release_email(c,job['ws'],'booking-mail:'+job['id'])

def recover_stale(c,only_ws=None):
    """A crashed send may already have reached the provider. Never requeue it."""
    scope=' AND ws=?' if only_ws else '';args=(only_ws,) if only_ws else ()
    return c.execute("UPDATE booking_mail_outbox SET state='uncertain' WHERE state='sending' AND retry_after<?"+scope,(now()-1800,*args)).rowcount

def queue_diagnostics(c,w):
    ws=w['id'];t=now()
    data=one(c,"SELECT count(CASE WHEN state='queued' AND retry_after<=? THEN 1 END) AS ready,count(CASE WHEN state='queued' AND retry_after>? THEN 1 END) AS deferred,count(CASE WHEN state='sending' THEN 1 END) AS sending,count(CASE WHEN state='sending' AND retry_after<? THEN 1 END) AS stale,count(CASE WHEN state='uncertain' THEN 1 END) AS uncertain,count(CASE WHEN state IN ('rejected','failed') THEN 1 END) AS failed,MIN(CASE WHEN state='queued' AND retry_after<=? THEN created END) AS oldest_ready FROM booking_mail_outbox WHERE ws=?",(t,t,t-1800,t,ws))
    return dict(data)|{'oldest_ready_age':max(0,t-data['oldest_ready']) if data['oldest_ready'] is not None else 0,'quota':notifications.email_quota(c,w),'server_enabled':can_send(),'workspace_enabled':has_right(w),'worker_configured':os.getenv('ENABLE_CUSTOMER_BOOKING_EMAIL')=='1','demo':DEMO,'live':not DEMO and can_send()}

def tick(only_ws=None):
    if not can_send():return 0
    scope=' AND ws=?' if only_ws else '';args=(only_ws,) if only_ws else ()
    with db(True) as c:
        recover_stale(c,only_ws)
        for m in rows(c,'SELECT * FROM booking_mail_contact WHERE active=1 AND verified=1'+scope+' ORDER BY checked LIMIT 200',args):
            b,_=get_booking(c,m['ws'],m['agent'],m['booking'])
            observe(c,m,b)
            c.execute('UPDATE booking_mail_contact SET checked=? WHERE ws=? AND agent=? AND booking=?',(now(),m['ws'],m['agent'],m['booking']))
        jobs=rows(c,"SELECT * FROM booking_mail_outbox WHERE state='queued' AND retry_after<=?"+scope+" ORDER BY created LIMIT 30",(now(),*args))
    sent=0
    for job in jobs:
        with db(True) as c:
            fresh=one(c,'SELECT * FROM booking_mail_outbox WHERE id=?',(job['id'],))
            if not fresh or fresh['state']!='queued':continue
            m=contact(c,job['ws'],job['agent'],job['booking'])
            w=getw(c,job['ws']);b,s=get_booking(c,job['ws'],job['agent'],job['booking'],w=w)
            policy=alert_policy(c,job['ws'],job['agent'],job['booking'])
            if job['kind']=='reminder' and m and m['active'] and m['verified'] and m['generation']==job['generation'] and b and b['status']=='confirmed' and b['start']==job['start_snapshot'] and 'reminder' in policy['events']:
                due=int(datetime.fromisoformat(b['start']).timestamp())-policy['hours']*3600
                if due>now():
                    c.execute('UPDATE booking_mail_outbox SET retry_after=? WHERE id=?',(due,job['id']));continue
            if not has_right(w) or not eligible(m,b,job,policy):
                c.execute("UPDATE booking_mail_outbox SET state='skipped' WHERE id=?",(job['id'],));continue
            # Build before reserving quota; malformed data must not starve later jobs.
            try:subject,body=message(c,m,b,s,job['kind'])
            except (ValueError,KeyError,TypeError,OverflowError):
                c.execute("UPDATE booking_mail_outbox SET state='failed' WHERE id=?",(job['id'],))
                continue
            if one(c,'SELECT event FROM email_quota_claim WHERE ws=? AND event=?',(job['ws'],'booking-mail:'+job['id'])):
                c.execute("UPDATE booking_mail_outbox SET state='uncertain' WHERE id=?",(job['id'],))
                continue
            if not notifications.claim_email(c,w,'booking-mail:'+job['id']):
                c.execute('UPDATE booking_mail_outbox SET retry_after=? WHERE id=?',(now()+300,job['id']));continue
            c.execute("UPDATE booking_mail_outbox SET state='sending',retry_after=? WHERE id=?",(now(),job['id']))
        state='simulated'
        if not DEMO:
            state='uncertain'
            try:
                with db() as c:
                    latest=contact(c,job['ws'],job['agent'],job['booking'])
                    w=getw(c,job['ws']);b,_=get_booking(c,job['ws'],job['agent'],job['booking'],w=w)
                    permitted=can_send() and has_right(w) and eligible(latest,b,job,alert_policy(c,job['ws'],job['agent'],job['booking']))
                if permitted:
                    response=httpx.post('https://api.resend.com/emails',headers={'Authorization':'Bearer '+os.environ['RESEND_API_KEY'],'Idempotency-Key':'csai-booking-'+job['id']},json={'from':notifications.official_from(),'to':[m['email']],'subject':subject,'text':body},timeout=15,follow_redirects=False)
                    state=response_state(response)
                else:state='skipped'
            except Exception:pass
        with db(True) as c:finish(c,job,state)
        sent+=1
    return sent
