"""Brand-scoped manual commerce records. No provider, payment or refund execution."""
from urllib.parse import urlsplit
import re
from fastapi import Depends
from app import app,ident,require,bounded,visitor,limit
from store import *
import ops
CHANNELS={'smartstore','coupang','cafe24','imweb','shopify','11st','gmarket','auction','own','other'}
ORDER_STATES={'received','preparing','shipped','delivered','cancelled'}
REQUEST_KINDS={'delivery','exchange','return','refund','defect','restock','other'}
REQUEST_STATES={'pending','review','resolved','rejected'}

def init():
    with db(True) as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS commerce_settings(ws TEXT NOT NULL,agent TEXT NOT NULL,enabled INTEGER NOT NULL,PRIMARY KEY(ws,agent));
        CREATE TABLE IF NOT EXISTS commerce_product(id TEXT PRIMARY KEY,ws TEXT NOT NULL,agent TEXT NOT NULL,sku TEXT NOT NULL,name TEXT NOT NULL,variant TEXT NOT NULL,price INTEGER NOT NULL CHECK(price>=0),stock INTEGER NOT NULL CHECK(stock>=0),url TEXT NOT NULL,description TEXT NOT NULL,published INTEGER NOT NULL,updated INTEGER NOT NULL,UNIQUE(ws,agent,sku));
        CREATE TABLE IF NOT EXISTS commerce_order(id TEXT PRIMARY KEY,ws TEXT NOT NULL,agent TEXT NOT NULL,channel TEXT NOT NULL,reference TEXT NOT NULL,product TEXT NOT NULL,quantity INTEGER NOT NULL CHECK(quantity>0),amount INTEGER NOT NULL CHECK(amount>=0),state TEXT NOT NULL,carrier TEXT NOT NULL,tracking TEXT NOT NULL,created INTEGER NOT NULL,updated INTEGER NOT NULL,UNIQUE(ws,agent,channel,reference));
        CREATE TABLE IF NOT EXISTS commerce_request(id TEXT PRIMARY KEY,ws TEXT NOT NULL,agent TEXT NOT NULL,thread TEXT NOT NULL REFERENCES thread(id) ON DELETE CASCADE,client TEXT NOT NULL,kind TEXT NOT NULL,channel TEXT NOT NULL,reference TEXT NOT NULL,details TEXT NOT NULL,state TEXT NOT NULL,created INTEGER NOT NULL,updated INTEGER NOT NULL,UNIQUE(ws,thread,client));
        CREATE INDEX IF NOT EXISTS commerce_product_scope ON commerce_product(ws,agent,published);
        CREATE INDEX IF NOT EXISTS commerce_order_scope ON commerce_order(ws,agent,created);
        CREATE INDEX IF NOT EXISTS commerce_request_scope ON commerce_request(ws,agent,state,created);
        """)
init()

def enabled(c,ws,agent):
    r=one(c,'SELECT enabled FROM commerce_settings WHERE ws=? AND agent=?',(ws,agent))
    return bool(r and r['enabled'])

def access(c,ws,agent,write=False,need_enabled=True):
    w=getw(c,ws);ops.work_scope(c,w,agent,write);require(public_access(w),'유료 상담 또는 체험 이용 권한 필요',403)
    if need_enabled:require(enabled(c,ws,agent),'판매 관리 활성화 필요',409)
    return w

def public_enabled(c,w,agent):
    if not public_access(w):return False
    aid=agent['id'] if agent else ''
    return enabled(c,w['id'],aid) and bool(agent['enabled'] if agent else w['enabled']) and (not aid or not one(c,'SELECT agent FROM archived_brand WHERE ws=? AND agent=?',(w['id'],aid)))

def public_products(c,ws,agent):
    return rows(c,'SELECT name,variant,price,url,description FROM commerce_product WHERE ws=? AND agent=? AND published=1 ORDER BY name,variant LIMIT 100',(ws,agent))

def chat_products(c,w,agent,msg):
    if not public_enabled(c,w,agent):return []
    from smartstore_sync import candidates
    from coupang_catalog import candidates as cp_candidates
    aid=agent['id'] if agent else ''
    all_items=rows(c,'SELECT name,variant,price,url,description FROM commerce_product WHERE ws=? AND agent=? AND published=1',(w['id'],aid))+candidates(c,w['id'],aid)+cp_candidates(c,w['id'],aid)
    from product_education import enrich
    selected=rank_products(all_items,msg)
    from coupang_detail import enrich as cp_enrich
    return [{**p,**enrich(c,w['id'],aid,p['product_id'])} if p.get('source')=='smartstore' else {**p,**cp_enrich(c,w['id'],aid,p['product_id'])} if p.get('source')=='coupang' else p for p in selected]

def rank_products(items,msg):
    def norm(x):return re.sub(r'[^\w]','',x.lower())
    query=norm(msg);words={norm(x) for x in re.findall(r'[\w]+',msg) if len(x)>=2}
    def score(p):
        title=norm(p['name'])
        if not title:return 0
        if p.get('product_id') and p['product_id'] in re.findall(r'[0-9]+',msg):return 200
        if title in query:return 100+min(len(title),50)
        overlap=sum(len(x) for x in words if len(x)>=2 and x in title and x not in {'상품','가격','배송','얼마','재고','문의','제품','있나요'})
        return overlap if overlap>=2 else 0
    ranked=sorted(((score(p),p) for p in items),key=lambda x:x[0],reverse=True)
    # Keep context bounded regardless of catalog size.
    return [p for s,p in ranked[:3] if s>0]

def int_value(body,k,minimum,maximum):
    n=body.get(k);require(type(n) is int and minimum<=n<=maximum,'숫자 범위 오류: '+k,422);return n

def channel(body):
    ch=body.get('channel');require(isinstance(ch,str) and ch in CHANNELS,'판매처 오류',422);return ch

def valid_url(s):
    if not s:return True
    try:
        p=urlsplit(s)
        return p.scheme=='https' and bool(p.hostname) and not p.username and not p.password and not any(x.isspace() for x in s)
    except ValueError:return False

@app.get('/api/commerce')
def overview(agent:str='',ws=Depends(ident)):
    with db() as c:
        access(c,ws,agent,need_enabled=False)
        return {'enabled':enabled(c,ws,agent),'products':rows(c,'SELECT * FROM commerce_product WHERE ws=? AND agent=? ORDER BY updated DESC LIMIT 500',(ws,agent)), 'orders':rows(c,'SELECT * FROM commerce_order WHERE ws=? AND agent=? ORDER BY created DESC LIMIT 200',(ws,agent)), 'requests':rows(c,'SELECT * FROM commerce_request WHERE ws=? AND agent=? ORDER BY created DESC LIMIT 200',(ws,agent))}

@app.post('/api/commerce/settings')
def settings(body:dict,agent:str='',ws=Depends(ident)):
    require(type(body.get('enabled')) is bool,'설정 오류',422)
    with db(True) as c:
        access(c,ws,agent,True,False)
        c.execute('INSERT INTO commerce_settings VALUES(?,?,?) ON CONFLICT(ws,agent) DO UPDATE SET enabled=excluded.enabled',(ws,agent,int(body['enabled'])))
    return {'ok':True}

@app.post('/api/commerce/products')
def save_product(body:dict,agent:str='',ws=Depends(ident)):
    i=bounded(body.get('id',''),100);sku=bounded(body.get('sku',''),80);name=bounded(body.get('name',''),120);variant=bounded(body.get('variant',''),120);url=bounded(body.get('url',''),500);desc=bounded(body.get('description',''),1000);price=int_value(body,'price',0,100000000);stock=int_value(body,'stock',0,1000000);published=body.get('published',False)
    require(sku and name and valid_url(url) and type(published) is bool,'상품명·SKU·HTTPS 링크 확인 필요',422)
    with db(True) as c:
        access(c,ws,agent,True)
        old=one(c,'SELECT id FROM commerce_product WHERE ws=? AND agent=? AND id=?',(ws,agent,i)) if i else None
        require(not i or old,'상품 없음',404)
        require(not one(c,'SELECT id FROM commerce_product WHERE ws=? AND agent=? AND sku=? AND id<>?',(ws,agent,sku,i)),'이미 등록된 SKU',409)
        if i:c.execute('UPDATE commerce_product SET sku=?,name=?,variant=?,price=?,stock=?,url=?,description=?,published=?,updated=? WHERE ws=? AND agent=? AND id=?',(sku,name,variant,price,stock,url,desc,int(published),now(),ws,agent,i))
        else:
            require(one(c,'SELECT COUNT(*) n FROM commerce_product WHERE ws=? AND agent=?',(ws,agent))['n']<500,'상품 최대 500개',409);i=uid()
            c.execute('INSERT INTO commerce_product VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',(i,ws,agent,sku,name,variant,price,stock,url,desc,int(published),now()))
    return {'id':i}

@app.post('/api/commerce/orders')
def save_order(body:dict,agent:str='',ws=Depends(ident)):
    i=bounded(body.get('id',''),100);ch=channel(body);ref=bounded(body.get('reference',''),120);product=bounded(body.get('product',''),200);qty=int_value(body,'quantity',1,100000);amount=int_value(body,'amount',0,1000000000);state=body.get('state','received');carrier=bounded(body.get('carrier',''),80);tracking=bounded(body.get('tracking',''),100)
    require(ref and product and isinstance(state,str) and state in ORDER_STATES,'주문 정보 오류',422)
    with db(True) as c:
        access(c,ws,agent,True)
        old=one(c,'SELECT id FROM commerce_order WHERE ws=? AND agent=? AND id=?',(ws,agent,i)) if i else None
        require(not i or old,'주문 없음',404)
        require(not one(c,'SELECT id FROM commerce_order WHERE ws=? AND agent=? AND channel=? AND reference=? AND id<>?',(ws,agent,ch,ref,i)),'이미 등록된 판매처 주문번호',409)
        if i:c.execute('UPDATE commerce_order SET channel=?,reference=?,product=?,quantity=?,amount=?,state=?,carrier=?,tracking=?,updated=? WHERE ws=? AND agent=? AND id=?',(ch,ref,product,qty,amount,state,carrier,tracking,now(),ws,agent,i))
        else:
            i=uid();c.execute('INSERT INTO commerce_order VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)',(i,ws,agent,ch,ref,product,qty,amount,state,carrier,tracking,now(),now()))
    return {'id':i}

@app.patch('/api/commerce/requests/{i}')
def review(i:str,body:dict,agent:str='',ws=Depends(ident)):
    state=body.get('state');require(isinstance(state,str) and state in REQUEST_STATES,'상태 오류',422)
    with db(True) as c:
        access(c,ws,agent,True)
        require(one(c,'SELECT id FROM commerce_request WHERE ws=? AND agent=? AND id=?',(ws,agent,i)),'요청 없음',404)
        c.execute('UPDATE commerce_request SET state=?,updated=? WHERE ws=? AND agent=? AND id=?',(state,now(),ws,agent,i))
    return {'ok':True}

@app.get('/api/customer/commerce/{token}')
def customer_catalog(token:str):
    with db() as c:
        v=visitor(c,token,kind='public');w=getw(c,v['ws']);agent=ops.public_work_scope(c,w,v)
        require(enabled(c,v['ws'],agent),'판매 관리 비활성화',403)
        return {'products':public_products(c,v['ws'],agent)}

@app.post('/api/customer/commerce')
def customer_request(body:dict):
    token=bounded(body.get('token',''),100);client=bounded(body.get('client',''),100);kind=body.get('kind');ch=channel(body);ref=bounded(body.get('reference',''),120);details=bounded(body.get('details',''),1500)
    require(body.get('confirmed') is True and isinstance(kind,str) and kind in REQUEST_KINDS and client and details,'요청 내용과 고객 확인 필요',422)
    require(kind in ('restock','other') or ref,'주문번호 필요',422)
    limit('commerce:'+token,10,60)
    with db(True) as c:
        v=visitor(c,token,kind='public');ws=v['ws'];w=getw(c,ws);agent=ops.public_work_scope(c,w,v)
        require(enabled(c,ws,agent),'판매 관리 비활성화',403)
        t=one(c,"SELECT id FROM thread WHERE ws=? AND visitor=? AND kind='public'",(ws,token));require(t and ops.thread_brand(c,w,t['id'],True)==agent,'상담 없음',404)
        old=one(c,'SELECT id FROM commerce_request WHERE ws=? AND thread=? AND client=?',(ws,t['id'],client))
        if old:return {'id':old['id'],'duplicate':True}
        i=uid();c.execute('INSERT INTO commerce_request VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',(i,ws,agent,t['id'],client,kind,ch,ref,details,'pending',now(),now()))
        ops.event(c,ws,'work','온라인 판매 고객 확인 요청',i)
        return {'id':i,'duplicate':False}


ORDER_QUESTIONS = {
    (False, False): '구매하신 판매처와 주문번호를 알려주시겠어요?',
    (True, False): '주문번호를 알려주시겠어요?',
    (False, True): '어느 판매처에서 구매하셨나요?',
}
ORDER_SHOPS = {
    'smartstore': r'스마트\s*스토어|네이버\s*(?:쇼핑|페이|스토어)',
    'coupang': '쿠팡', 'cafe24': r'카페\s*24', 'imweb': '아임웹',
    'shopify': '쇼피파이', '11st': '11번가', 'gmarket': '지마켓',
    'auction': '옥션', 'own': '자사몰|공식 홈페이지', 'other': '기타 판매처',
}
ORDER_ID = r'(?=[A-Za-z0-9-]*[0-9])[A-Za-z0-9][A-Za-z0-9-]{3,119}'
ORDER_LABEL = re.compile(r'주문\s*번호\s*[:：#]?\s*(' + ORDER_ID + r')(?![A-Za-z0-9-])')


CONTINUATION = re.compile(
    r'이어서|다른\s*채널|(?:아까|이전|전에|앞서|네이버|카카오|톡톡|카톡).{0,30}(?:상담|문의|연락)'
)
BOOKING_QUESTION = '예약하신 날짜와 시간(알고 계신 범위)을 알려주시겠어요?'
TOPIC_QUESTION = '이전에 어떤 내용으로 상담하셨는지 한두 문장으로 알려주시겠어요?'
BOOKING_DATE = re.compile(r'\d{1,2}\s*월\s*\d{1,2}\s*일|\d{1,2}[-/.]\d{1,2}|오늘|내일|모레|[월화수목금토일]요일')
BOOKING_STATUS = {
    'confirmed': '확정', 'pending': '담당자 승인 대기',
    'pending_payment': '결제 확인 대기', 'cancelled': '취소',
}


def consultation_kind(text):
    if re.search(r'예약|일정', text):
        return 'booking'
    if re.search(r'취소|환불|반품', text):
        return 'refund'
    if re.search(r'배송|택배|운송장', text):
        return 'delivery'
    if re.search(r'교환', text):
        return 'exchange'
    if re.search(r'주문|결제|결재|구매|입금', text):
        return 'other'
    return ''


def continue_consultation(c, w, visitor, thread, msg, history, settings):
    if thread['kind'] not in ('public', 'naver', 'kakao', 'telegram', 'line'):
        return None
    questions = (*ORDER_QUESTIONS.values(), BOOKING_QUESTION, TOPIC_QUESTION)
    previous = history[-1] if history else {}
    question = previous.get('body') if previous.get('role') == 'assistant' else ''
    continuing = question in questions
    if not continuing and not CONTINUATION.search(msg):
        return None
    turns = [msg]
    if continuing:
        for i in range(len(history)-1, 0, -2):
            if history[i]['role'] != 'assistant' or history[i]['body'] not in questions or history[i-1]['role'] != 'user':
                break
            turns.append(history[i-1]['body'])
    topic = next((kind for turn in reversed(turns) if (kind := consultation_kind(turn))), '')
    if not topic and not continuing:
        previous_thread = one(c, '''
            SELECT m.body FROM channel_customer_thread current
            JOIN channel_customer_thread earlier
              ON earlier.ws=current.ws AND earlier.channel=current.channel
             AND earlier.connection=current.connection AND earlier.customer_hash=current.customer_hash
            JOIN thread t ON t.ws=earlier.ws AND t.id=earlier.thread
            JOIN visitor v ON v.ws=t.ws AND v.token=t.visitor
            JOIN message m ON m.ws=t.ws AND m.thread=t.id
            WHERE current.ws=? AND current.thread=? AND earlier.thread<>current.thread
              AND COALESCE(v.agent,'')=? AND m.role='user' AND m.created>=?
              AND NOT EXISTS(SELECT 1 FROM demo_sample d WHERE d.ws=t.ws AND d.thread=t.id)
            ORDER BY m.created DESC LIMIT 1
        ''',(w['id'],thread['id'],visitor.get('agent',''),history_cutoff(w)))
        if previous_thread:
            topic = consultation_kind(previous_thread['body'])
    if re.search(r'(?:새로운|다른)\s*(?:질문|문의)', msg):
        return None
    category = 'booking' if topic == 'booking' else 'purchase' if topic else 'general'
    modes = settings['modes']
    if modes.get('general') in ('off', 'manual') or modes.get(category) == 'off':
        return None
    if category == 'purchase' and modes.get(category) == 'manual':
        return None

    if topic == 'booking':
        ws, brand, token = w['id'], visitor.get('agent',''), visitor['token']
        owned = []
        if 'calendar' in entitlements(w):
            if brand:
                owned = rows(c,"SELECT b.status FROM brand_booking b JOIN brand_booking_customer x ON x.ws=b.ws AND x.agent=b.agent AND x.booking=b.id WHERE b.ws=? AND b.agent=? AND x.visitor=? AND b.customer_ok=1 AND b.status IN ('confirmed','pending','pending_payment') LIMIT 2",(ws,brand,token))
            else:
                owned = rows(c,"SELECT status FROM booking WHERE ws=? AND visitor=? AND customer_ok=1 AND status IN ('confirmed','pending','pending_payment') LIMIT 2",(ws,token))
        wants_change = any(re.search('취소|변경|환불', turn) for turn in turns)
        if len(owned) == 1 and not wants_change and not any(BOOKING_DATE.search(turn) for turn in turns):
            status = BOOKING_STATUS[owned[0]['status']]
            return {'reply': f'이 상담에서 확인된 예약 상태는 {status}입니다.'}
        date_given = any(BOOKING_DATE.search(turn) for turn in turns)
        return {'handoff': True, 'topic': topic, 'date_given': date_given} if date_given or question == BOOKING_QUESTION else {'reply': BOOKING_QUESTION}

    if not topic:
        return {'handoff': True, 'topic': 'general'} if question == TOPIC_QUESTION else {'reply': TOPIC_QUESTION}

    shops = set()
    reference = ''
    for turn in turns:
        shops.update(k for k, pattern in ORDER_SHOPS.items() if re.search(pattern, turn))
        refs = {match[1] for match in ORDER_LABEL.finditer(turn)}
        if len(refs) == 1 and not reference:
            reference = refs.pop()
        if continuing and not reference and re.fullmatch(ORDER_ID, turn.strip()):
            reference = turn.strip()
    if len(shops) == 1 and reference:
        return {'handoff': True, 'topic': topic, 'shop': shops.pop(), 'reference': reference}
    next_question = ORDER_QUESTIONS[(len(shops) == 1, bool(reference))]
    return {'handoff': True, 'topic': topic} if question == next_question else {'reply': next_question}


def capture_consultation_order(c, w, agent, thread, client, channel, inquiry):
    if not inquiry.get('reference') or not public_enabled(c,w,agent):
        return False
    ws, brand = w['id'], agent['id'] if agent else ''
    reference = inquiry['reference']
    scope = (ws,brand,thread,inquiry['topic'],inquiry['shop'],reference)
    if one(c,"SELECT id FROM commerce_request WHERE ws=? AND agent=? AND thread=? AND kind=? AND channel=? AND reference=? AND state IN ('pending','review')",scope):
        return True
    previous = rows(c,"SELECT t.id,m.body FROM message m JOIN thread t ON t.ws=m.ws AND t.id=m.thread JOIN visitor v ON v.ws=t.ws AND v.token=t.visitor WHERE m.ws=? AND t.kind IN ('naver','kakao','telegram','line','public') AND t.kind<>? AND COALESCE(v.agent,'')=? AND m.role='user' AND m.created>=? AND m.body LIKE ? AND NOT EXISTS(SELECT 1 FROM demo_sample d WHERE d.ws=t.ws AND d.thread=t.id) ORDER BY m.created DESC LIMIT 30",(ws,channel,brand,history_cutoff(w),'%'+reference+'%'))
    matches = {row['id'] for row in previous if any(m[1] == reference for m in ORDER_LABEL.finditer(row['body']))}
    details = '이전 상담에서 이어진 문의입니다. 구매자 확인 후 처리해 주세요.'
    if matches:
        details += f' 동일 주문번호가 적힌 다른 채널 상담 후보 {len(matches)}건이 있습니다.'
    if inquiry['shop'] == 'smartstore' and one(c,
        'SELECT s.reference FROM smartstore_order_state s JOIN smartstore_order_job j ON j.ws=s.ws AND j.agent=s.agent WHERE s.ws=? AND s.agent=? AND j.active=1 AND s.reference=?',
        (ws,brand,reference)):
        details += ' 연결된 스마트스토어에서 수집한 주문 기록이 있습니다. 최신 상태는 판매처에서 확인해 주세요.'
    stamp, i = now(), uid()
    c.execute('INSERT INTO commerce_request VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',(i,ws,brand,thread,client,inquiry['topic'],inquiry['shop'],reference,details,'pending',stamp,stamp))
    ops.event(c,ws,'work','온라인 판매 고객 확인 요청',i)
    return True
