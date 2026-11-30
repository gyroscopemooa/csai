"""Signed Cloudflare email intake. Incoming content is evidence for review, never authority to write a booking."""
import base64
import hashlib
import hmac
import json
import os
import re
import secrets
from email import policy
from email.parser import BytesParser
from email.utils import parseaddr
from datetime import date
from fastapi import Depends, Request
from store import db, one, rows, getw, entitlements, dump, loads, now, uid

MAX_RAW = 512 * 1024
MAX_REQUEST = 730000
MAX_DAILY = 100
ADDRESS = re.compile(r"[a-z0-9][a-z0-9._-]{0,62}@[a-z0-9][a-z0-9.-]+\.[a-z]{2,63}")
TOKEN = re.compile(r"[a-f0-9]{32}")

def config():
    address = os.getenv('BOOKING_INBOUND_ADDRESS','').strip().lower()
    secret = os.getenv('BOOKING_INBOUND_SECRET','')
    return (address, secret) if ADDRESS.fullmatch(address) and len(secret)>=32 else ('','')

def alias(address, token):
    local, domain = address.split('@',1)
    return local+'+'+token+'@'+domain

def alias_token(address, recipient):
    local, domain = address.split('@',1)
    match=re.fullmatch(re.escape(local)+r'\+([a-f0-9]{32})@'+re.escape(domain),recipient.lower())
    return match.group(1) if match else ''

def valid_signature(secret, stamp, body, signature, current=None):
    if not isinstance(stamp,str) or not re.fullmatch(r'\d{1,12}',stamp):return False
    if abs((now() if current is None else current)-int(stamp))>300:return False
    if not re.fullmatch(r'[a-f0-9]{64}',signature or ''):return False
    expected=hmac.new(secret.encode(),stamp.encode()+b'.'+body,hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected,signature)

def candidate(raw):
    msg=BytesParser(policy=policy.default).parsebytes(raw)
    part=msg.get_body(preferencelist=('plain',))
    text=part.get_content()[:24000] if part else ''
    if not isinstance(text,str):text=''
    def field(labels, maxlen=120):
        m=re.search(r'(?im)^\s*(?:'+labels+r')\s*[:：]\s*([^\r\n]{1,200})',text)
        return ' '.join(m.group(1).split())[:maxlen] if m else ''
    ref=field(r'예약번호|예약\s*번호|주문번호|booking\s*(?:id|reference|number)|reservation\s*(?:id|number|reference)',100)
    when=field(r'예약\s*일시|이용\s*일시|방문\s*일시|예약\s*날짜|booking\s*date|reservation\s*date|start\s*time')
    status=field(r'예약\s*상태|reservation\s*status|booking\s*status',80)
    payment=field(r'결제\s*상태|payment\s*status',80)
    return {'reference':ref,'reported_datetime':when,'reported_status':status,'reported_payment':payment,
            'sender':parseaddr(str(msg.get('From','')))[1][:254]}

def init():
    with db(True) as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS booking_email_address(ws TEXT PRIMARY KEY REFERENCES workspace(id), token TEXT UNIQUE NOT NULL, created INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS booking_email_candidate(id TEXT PRIMARY KEY,ws TEXT NOT NULL REFERENCES workspace(id),fingerprint TEXT NOT NULL,auth_result TEXT NOT NULL,candidate TEXT NOT NULL,created INTEGER NOT NULL,UNIQUE(ws,fingerprint));
        CREATE INDEX IF NOT EXISTS booking_email_candidate_recent ON booking_email_candidate(ws,created);
        """)

def register(app, ident):
    from app import require, limit
    init()

    def paid(c,ws):
        w=getw(c,ws)
        require(w and 'external_booking' in entitlements(w),'외부 예약 자동화 이용권 필요',403)
        return w

    def status(c,ws):
        address,secret=config()
        mailbox=one(c,'SELECT token FROM booking_email_address WHERE ws=?',(ws,))
        incoming=rows(c,'SELECT id,auth_result,candidate,created FROM booking_email_candidate WHERE ws=? ORDER BY created DESC LIMIT 50',(ws,))
        return {'configured':bool(address),'address':alias(address,mailbox['token']) if address and mailbox else '',
                'received':bool(incoming),'candidates':[{'id':r['id'],'auth_result':r['auth_result'],'data':loads(r['candidate']),'created':r['created']} for r in incoming],
                'automatic_registration':False}

    @app.get('/api/booking-email')
    def get_status(ws=Depends(ident)):
        with db() as c:
            paid(c,ws)
            return status(c,ws)

    @app.post('/api/booking-email')
    def issue_address(ws=Depends(ident)):
        require(bool(config()[0]),'수신 도메인 및 Worker 설정이 필요합니다.',409)
        with db(True) as c:
            paid(c,ws)
            if not one(c,'SELECT token FROM booking_email_address WHERE ws=?',(ws,)):
                c.execute('INSERT INTO booking_email_address VALUES(?,?,?)',(ws,secrets.token_hex(16),now()))
            return status(c,ws)

    @app.post('/api/webhooks/booking-email')
    async def receive(req:Request):
        address,secret=config()
        require(bool(address),'이메일 수신 비활성화',503)
        buf=bytearray()
        async for chunk in req.stream():
            require(len(buf)+len(chunk)<=MAX_REQUEST,'메일 크기 초과',413)
            buf.extend(chunk)
        body=bytes(buf)
        require(valid_signature(secret,req.headers.get('x-csai-timestamp',''),body,req.headers.get('x-csai-signature','')),'잘못된 수신 서명',401)
        try:
            event=json.loads(body)
            token=alias_token(address,event['recipient'])
            raw=base64.b64decode(event['raw'],validate=True)
            auth='dmarc_pass' if event.get('dmarc') is True else 'unverified'
        except (ValueError,TypeError,KeyError,AttributeError):
            require(False,'이메일 형식 오류',422)
        require(bool(token) and 0<len(raw)<=MAX_RAW,'수신 주소 또는 메일 형식 오류',422)
        fingerprint=hashlib.sha256(raw).hexdigest()
        with db(True) as c:
            mailbox=one(c,'SELECT ws FROM booking_email_address WHERE token=?',(token,))
            if not mailbox:return {'accepted':False}
            ws=mailbox['ws'];w=getw(c,ws)
            if not w or 'external_booking' not in entitlements(w):return {'accepted':False}
            if one(c,'SELECT id FROM booking_email_candidate WHERE ws=? AND fingerprint=?',(ws,fingerprint)):return {'accepted':True,'duplicate':True}
            require(one(c,'SELECT count(*) n FROM booking_email_candidate WHERE ws=? AND created>?',(ws,now()-86400))['n']<MAX_DAILY,'일일 이메일 처리 한도 초과',429)
            try: parsed=candidate(raw)
            except Exception: parsed={}
            # Only store bounded, structured candidates. No HTML, attachments, raw mail or agent execution.
            c.execute('DELETE FROM booking_email_candidate WHERE ws=? AND created<?',(ws,now()-30*86400))
            c.execute('INSERT INTO booking_email_candidate VALUES(?,?,?,?,?,?)',(uid(),ws,fingerprint,auth,dump(parsed),now()))
        return {'accepted':True,'review_required':True}
