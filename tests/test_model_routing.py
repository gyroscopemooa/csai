import ai
from app import MODEL_RATES

class Response:
    status_code=200
    def json(self):
        return {'status':'completed','output':[{'content':[{'type':'output_text','text':'{}'}]}],'usage':{}}

def test_same_model_separate_effort(monkeypatch):
    model='gpt-6.2-sol'; sent=[]
    monkeypatch.setattr(ai,'KEY','mock')
    monkeypatch.setattr(ai,'TRAIN',model)
    monkeypatch.setattr(ai,'CHAT',model)
    monkeypatch.setattr(ai,'TRAIN_EFFORT','high')
    monkeypatch.setattr(ai,'CHAT_EFFORT','low')
    monkeypatch.setattr(ai.httpx,'post',lambda *a,**kw:sent.append(kw['json']) or Response())
    ai.call(ai.CHAT,'chat',{})
    ai.train('training',[],{'tone':'formal'})
    ai.call(ai.CHAT,'booking',{},effort_override='low')
    assert [r['reasoning']['effort'] for r in sent]==['low','high','low']
    assert all(r['model']==model for r in sent)
    assert sent[1]['max_output_tokens']==ai.TRAIN_OUTPUT_CAP
    assert all(r['input'][0]['role']=='system' and 'JSON' in r['input'][0]['content'] for r in sent)
    assert all(r['input'][1]['role']=='user' for r in sent)

def test_legacy_none_and_standard_rates(monkeypatch):
    sent=[]
    monkeypatch.setattr(ai,'KEY','mock')
    monkeypatch.setattr(ai,'CHAT_EFFORT','none')
    monkeypatch.setattr(ai.httpx,'post',lambda *a,**kw:sent.append(kw['json']) or Response())
    ai.call('gpt-6.2-sol','chat',{})
    assert sent[0]['reasoning']['effort']=='low'
    assert MODEL_RATES['gpt-6.2-sol']==(2.0,10.0,0.10)

def test_live_estimate_includes_repeated_guidance_and_cap(monkeypatch):
    monkeypatch.setattr(ai,'KEY','mock')
    text='a'*24000
    assert ai.estimate(text,[],'b'*12000)>ai.estimate(text,[])
    assert ai.estimate(text,[])>=2*ai.TRAIN_OUTPUT_CAP/200

def test_order_address_reaches_trained_policy_instead_of_store_location(monkeypatch):
    sent=[]
    rule='발송 전에는 배송지 변경을 요청할 수 있습니다.'
    monkeypatch.setattr(ai,'KEY','mock')
    monkeypatch.setattr(ai,'call',lambda model,prompt,data,**kw:(
        sent.append(data) or {'reply':rule,'unknown':False},{}
    ))
    settings={
        'fallback':'담당자 확인이 필요합니다.','tone':'natural','emoji':False,
        'brand':'은하수','price':'','location':'서울 매장','hours':'','links':[],
        'prompt':'','modes':{'location':'manual','purchase':'auto'},
    }
    result=ai.answer('은하수 키트 방금 주문했는데 주소 잘못 넣었어요. 바꿀 수 있어요?',
                     [],settings,[],{'rules':[rule]},set())
    assert result['reply']==rule
    assert sent[0]['rules']==[rule]
    assert ai.answer('매장 주소가 어디예요?',[],settings,[],{},set())['unknown']
    settings['modes']['purchase']='manual'
    assert ai.answer('배송지 바꿀 수 있나요?',[],settings,[],{},set())['unknown']
    assert len(sent)==1
