import math
import os
from datetime import datetime, timezone

from store import ADD, CAT, OPERATOR_ANSWER_REFERENCE, OPERATOR_ANSWER_UNIT_KRW, PACK, PLAN, is_operator, loads, month, now, rows


# Historical successful jobs contain aggregate usage. New rows represent individual
# provider requests, including attempts without a response or a known rate.
USAGE = '''
    SELECT ws, kind, model, mode, input_tokens, cached_input_tokens, output_tokens, created,
           CASE WHEN mode='actual' AND estimated_cost_usd=0 AND input_tokens+output_tokens>0
                THEN NULL ELSE estimated_cost_usd END AS estimated_cost_usd
    FROM model_usage
    UNION ALL
    SELECT ws, source, model, state, input_tokens, cached_input_tokens, output_tokens, created, estimated_cost_usd
    FROM llm_call
'''


def training_economics(c, workspace_id=None):
    # Use the lowest published paid pack unit value as a conservative benchmark.
    pack = min((p for p in CAT['education'] if p['price'] > 0), key=lambda p: p['price'] / p['quantity'])
    unit = pack['price'] / pack['quantity']
    raw_rate = os.getenv('OPERATOR_COST_USD_KRW', '1500')
    try:
        rate = float(raw_rate)
    except ValueError:
        rate = 0
    rate = rate if rate > 0 and math.isfinite(rate) else None
    jobs = rows(c, '''
        WITH recent AS (
            SELECT ws,id,wallet,state,cost,created FROM education_reservation
            WHERE (CAST(? AS TEXT) IS NULL OR ws=?)
            ORDER BY created DESC,id DESC LIMIT 50
        ), calls AS (
            SELECT link.ws,link.job,MIN(p.source) AS source,COUNT(*) AS calls,
                   SUM(p.estimated_cost_usd) AS api_usd, SUM(p.input_tokens) AS input_tokens, SUM(p.output_tokens) AS output_tokens,
                   COUNT(*)-COUNT(p.estimated_cost_usd) AS unknown_calls
            FROM recent e JOIN llm_training_job link ON link.ws=e.ws AND link.job=e.id
            JOIN llm_call p ON p.id=link.call_id AND p.ws=link.ws
            GROUP BY link.ws,link.job
        )
        SELECT e.id,e.wallet,e.state,e.cost,e.created,w.slug,t.state AS training_state,t.source AS metadata,
               p.source,p.calls,p.api_usd,p.unknown_calls,p.input_tokens,p.output_tokens
        FROM recent e JOIN workspace w ON w.id=e.ws
        LEFT JOIN training t ON t.ws=e.ws AND t.id=e.id
        LEFT JOIN calls p ON p.ws=e.ws AND p.job=e.id
        ORDER BY e.created DESC,e.id DESC
    ''', (workspace_id, workspace_id))
    for job in jobs:
        metadata = loads(job.pop('metadata') or '{}')
        job['source'] = job['source'] or metadata.get('meter_source')
        job['material_chars'] = metadata.get('material_chars')
        job['material_images'] = metadata.get('material_images')
        settled = job['state'] == 'settled'
        job['credit_value_krw'] = round(job['cost'] * unit, 2) if settled else None
        known = job['calls'] and not job['unknown_calls'] and job['api_usd'] is not None
        job['api_krw'] = round(job['api_usd'] * rate, 2) if known and rate else None
        job['api_margin_estimate_krw'] = None
        job['api_margin_estimate_percent'] = None
        if settled and known and rate:
            value = job['cost'] * unit
            margin = value - job['api_usd'] * rate
            job['api_margin_estimate_krw'] = round(margin, 2)
            if value > 0:
                job['api_margin_estimate_percent'] = round(margin / value * 100, 1)
        job['api_assessment'] = 'unknown'
        if settled and job['cost'] > 0 and known and rate:
            job['api_assessment'] = ('within' if job['api_usd'] * rate <= job['cost'] * unit / 10 else 'above')
        job['verified_revenue_krw'] = None
    return {'jobs': jobs, 'credit_unit_krw': unit, 'exchange_rate': rate, 'reference_pack': pack['name']}


def recent_chat_tests(c):
    calls = rows(c, """
        SELECT w.slug,p.created,p.id,p.model,p.state,p.estimated_cost_usd
        FROM llm_call p LEFT JOIN workspace w ON w.id=p.ws
        WHERE p.source='chat_test' ORDER BY p.created DESC,p.id DESC LIMIT 10
    """)
    # Demo responses never enter the provider meter. Read the saved result
    # only to identify demo mode and return no conversation text.
    demos = rows(c, """
        SELECT w.slug,r.created,r.client AS id,r.result
        FROM request r JOIN thread t ON t.id=r.thread AND t.ws=r.ws
        JOIN workspace w ON w.id=r.ws
        WHERE t.kind='test' AND r.state='done' AND r.result IS NOT NULL
        ORDER BY r.created DESC,r.client DESC LIMIT 50
    """)
    calls.extend({
        'slug': demo['slug'], 'created': demo['created'], 'id': demo['id'],
        'model': None, 'state': 'simulation', 'estimated_cost_usd': 0,
    } for demo in demos if loads(demo['result']).get('demo') is True)
    calls.sort(key=lambda row: (row['created'], row['id']), reverse=True)
    return [{key: value for key, value in call.items() if key != 'id'} for call in calls[:10]]


CHAT_ACTIVITY = """
    SELECT a.id,a.ws,a.period,a.channel,a.created,a.question_chars,a.reply_chars,a.unit_krw,
           COUNT(p.id) AS calls, COUNT(p.id)-COUNT(p.estimated_cost_usd) AS unknown_calls,
           SUM(p.estimated_cost_usd) AS api_usd, SUM(p.input_tokens) AS input_tokens,
           SUM(p.cached_input_tokens) AS cached_input_tokens, SUM(p.output_tokens) AS output_tokens
    FROM operator_chat_activity a
    LEFT JOIN llm_chat_activity link ON link.activity=a.id
    LEFT JOIN llm_call p ON p.id=link.call_id AND p.ws=a.ws
"""


def recent_consultations(c, workspace_id):
    return rows(c, CHAT_ACTIVITY + """
        WHERE a.ws=? GROUP BY a.id,a.ws,a.period,a.channel,a.created,a.question_chars,a.reply_chars,a.unit_krw
        ORDER BY a.created DESC,a.id DESC LIMIT 30
    """, (workspace_id,))


def consultation_threads(c, workspace_id):
    return rows(c, f"""
        WITH activity AS (
            {CHAT_ACTIVITY}
            WHERE a.ws=?
            GROUP BY a.id,a.ws,a.period,a.channel,a.created,a.question_chars,a.reply_chars,a.unit_krw
        )
        SELECT t.thread,a.channel,COUNT(*) AS turns,COUNT(a.reply_chars) AS charged_turns,
               SUM(a.calls) AS calls,SUM(a.api_usd) AS api_usd,MAX(a.api_usd) AS peak_usd,
               SUM(a.unknown_calls) AS unknown_calls,
               SUM(CASE WHEN a.calls=0 THEN 1 ELSE 0 END) AS unmetered_turns,
               MAX(a.created) AS last_at
        FROM activity a JOIN operator_chat_thread t ON t.activity=a.id
        GROUP BY thread,channel
        ORDER BY CASE WHEN SUM(api_usd) IS NULL THEN 1 ELSE 0 END,
                 SUM(api_usd) DESC,MAX(created) DESC,thread LIMIT 30
    """, (workspace_id,))


def consultation_thread_turns(c, workspace_id, thread):
    return rows(c, CHAT_ACTIVITY + """
        JOIN operator_chat_thread t ON t.activity=a.id
        WHERE a.ws=? AND t.thread=?
        GROUP BY a.id,a.ws,a.period,a.channel,a.created,a.question_chars,a.reply_chars,a.unit_krw
        ORDER BY CASE WHEN SUM(p.estimated_cost_usd) IS NULL THEN 1 ELSE 0 END,
                 SUM(p.estimated_cost_usd) DESC,a.created DESC,a.id DESC LIMIT 30
    """, (workspace_id, thread))


def recent_consultation_cost_sample(c):
    return rows(c, """
        WITH recent AS (SELECT id FROM operator_chat_activity ORDER BY created DESC,id DESC LIMIT 50)
        SELECT a.channel,a.reply_chars,a.unit_krw,
               COUNT(p.id)-COUNT(p.estimated_cost_usd) AS unknown_calls,
               SUM(p.estimated_cost_usd) AS api_usd
        FROM recent r JOIN operator_chat_activity a ON a.id=r.id
        LEFT JOIN llm_chat_activity link ON link.activity=a.id
        LEFT JOIN llm_call p ON p.id=link.call_id AND p.ws=a.ws
        GROUP BY a.id,a.channel,a.reply_chars,a.unit_krw
    """)


def paired_consultation_totals(c):
    return {(r['ws'], r['period']): r for r in rows(c, f"""
        SELECT ws,period,COUNT(*) AS count,SUM(unit_krw) AS value_krw,SUM(api_usd) AS cost_usd
        FROM ({CHAT_ACTIVITY}
              GROUP BY a.id,a.ws,a.period,a.channel,a.created,a.question_chars,a.reply_chars,a.unit_krw
        ) AS activity WHERE reply_chars IS NOT NULL AND unit_krw IS NOT NULL AND api_usd IS NOT NULL AND unknown_calls=0
        GROUP BY ws,period
    """)}

def workspace_activity(c, workspace_id):
    return {
        'training_economics': training_economics(c, workspace_id),
        'consultations': recent_consultations(c, workspace_id),
        'consultation_threads': consultation_threads(c, workspace_id),
        'calls': rows(c, '''
            SELECT source,model,state,created,input_tokens,output_tokens,estimated_cost_usd
            FROM llm_call WHERE ws=? ORDER BY created DESC,id DESC LIMIT 30
        ''', (workspace_id,)),
    }


def consultation_period_costs(c, timestamp, current_month):
    month_start = int(datetime.strptime(current_month, '%Y-%m').replace(tzinfo=timezone.utc).timestamp())
    return {r['ws']: r for r in rows(c, """
        WITH costs AS (
            SELECT ws,created,
                   CASE WHEN estimated_cost_usd=0 AND input_tokens+output_tokens>0
                        THEN NULL ELSE estimated_cost_usd END AS cost
            FROM model_usage WHERE kind='chat' AND mode='actual'
            UNION ALL
            SELECT ws,created,estimated_cost_usd
            FROM llm_call WHERE source IN ('chat_customer','chat_test','reply_draft','marketplace_draft')
        )
        SELECT p.ws,SUM(p.cost) AS cost_usd
        FROM costs p LEFT JOIN subscription s ON s.ws=p.ws
        WHERE p.created>=CASE WHEN s.period_end>? THEN s.period_start ELSE ? END
          AND p.created<=?
        GROUP BY p.ws HAVING COUNT(*)=COUNT(p.cost)
    """, (timestamp, month_start, timestamp))}


def report(c):
    economics = training_economics(c)
    model_rows = rows(c, f'''
        SELECT kind,model,mode,COUNT(*) AS calls,
               COALESCE(SUM(input_tokens),0) AS input_tokens,
               COALESCE(SUM(cached_input_tokens),0) AS cached_input_tokens,
               COALESCE(SUM(output_tokens),0) AS output_tokens,
               SUM(estimated_cost_usd) AS estimated_cost_usd,
               COUNT(*)-COUNT(estimated_cost_usd) AS unknown_calls
        FROM ({USAGE}) AS combined GROUP BY kind,model,mode ORDER BY kind,model,mode
    ''')
    by_workspace = {r['ws']: r for r in rows(c, f'''
        SELECT ws,COUNT(*) AS calls,SUM(estimated_cost_usd) AS estimated_cost_usd,
               COUNT(*)-COUNT(estimated_cost_usd) AS unknown_calls
        FROM ({USAGE}) AS combined
        WHERE mode NOT IN ('simulation','local_rule') GROUP BY ws
    ''')}
    source_rows = rows(c, '''
        SELECT w.slug, p.source, COUNT(*) AS calls,
               SUM(p.estimated_cost_usd) AS estimated_cost_usd,
               COUNT(*)-COUNT(p.estimated_cost_usd) AS unknown_calls
        FROM llm_call p LEFT JOIN workspace w ON w.id=p.ws
        GROUP BY w.slug,p.source ORDER BY w.slug,p.source
    ''')
    recent_issues = rows(c, '''
        SELECT w.slug,p.source,p.model,p.state,p.created,p.http_status,p.provider_ref,p.estimated_cost_usd
        FROM llm_call p LEFT JOIN workspace w ON w.id=p.ws
        WHERE p.state<>'completed' OR p.estimated_cost_usd IS NULL OR w.id IS NULL
        ORDER BY p.created DESC,p.id DESC LIMIT 50
    ''')
    education = {r['ws']: r for r in rows(c, '''
        SELECT ws, SUM(cost) AS credits_used, COUNT(*) AS jobs
        FROM education_reservation WHERE state='settled' AND cost>0 GROUP BY ws
    ''')}
    # checkout_order is written by the sandbox checkout. Its paid status is
    # never payment-provider confirmation.
    orders = {r['ws']: r for r in rows(c, '''
        SELECT ws, SUM(amount) AS amount,
               SUM(CASE WHEN kind IN ('education','memory_import','special_learning') THEN amount ELSE 0 END) AS education_amount
        FROM checkout_order WHERE status='paid' GROUP BY ws
    ''')}
    current_time, current_month = now(), month()
    workspaces = rows(c, '''
        SELECT w.id,w.slug,w.owner,w.owner_email,w.plan,w.addons,w.free_used,w.settings,
               s.period_end,s.period_start,t.chat_used AS trial_used,o.chat_used AS operator_used,u.n AS paid_used
        FROM workspace w
        LEFT JOIN subscription s ON s.ws=w.id
        LEFT JOIN trial_access t ON t.ws=w.id AND t.expires>?
        LEFT JOIN operator_wallet o ON o.ws=w.id AND o.period=?
        LEFT JOIN usage u ON u.ws=w.id AND u.period=CASE WHEN s.period_end>?
            THEN 'sub:' || CAST(s.period_start AS TEXT) ELSE ? END
        ORDER BY w.slug
    ''', (current_time, current_month, current_time, current_month))
    pairs = paired_consultation_totals(c)
    period_costs = consultation_period_costs(c, current_time, current_month)
    accounts = []
    for w in workspaces:
        expired = w['period_end'] is not None and w['period_end'] <= current_time
        plan_id = 'free' if expired else w['plan']
        plan = PLAN.get(plan_id, {}).get('name', plan_id)
        packages = [(PACK.get(k) or ADD.get(k) or {}).get('name', k) for k in loads(w['addons'])] if plan_id != 'free' else []
        answer_unit = None
        operator = is_operator(w)
        if operator:
            plan, used = '운영자', w['operator_used'] or 0
            answer_unit = OPERATOR_ANSWER_UNIT_KRW
        elif w['trial_used'] is not None:
            plan = '초청 체험' if plan_id == 'free' else f'{plan} · 초청 체험'
            used = w['trial_used']
        elif plan_id == 'free':
            # Expiration can block the free quota without consuming a reply.
            used = w['free_used']
            answer_unit = 0
        else:
            used = w['paid_used'] or 0
            product = PLAN.get(plan_id)
            if product and product['quantity'] > 0:
                answer_unit = product['price'] / product['quantity']
        cost = by_workspace.get(w['id'], {})
        credits = education.get(w['id'], {})
        paid = orders.get(w['id'], {})
        education_credits = credits.get('credits_used', 0)
        period = 'sub:'+str(w['period_start']) if w['period_end'] and not expired else current_month
        pair = pairs.get((w['id'], period))
        period_cost = period_costs.get(w['id'])
        if answer_unit and used and period_cost and (not operator or period == current_month) and (not pair or pair['count'] < used):
            pair = {'count': used, 'value_krw': used * answer_unit, 'cost_usd': period_cost['cost_usd'],
                    'basis': 'period'}
        if pair and economics['exchange_rate']:
            cost_krw = pair['cost_usd'] * economics['exchange_rate']
            pair = {**pair, 'cost_krw': round(cost_krw, 2),
                    'difference_krw': round(pair['value_krw'] - cost_krw, 2)}
        else:
            pair = None
        accounts.append({
            'consultation_comparison': pair,
            'slug': w['slug'], 'owner_email': w['owner_email'],
            'login_provider': w['owner'].partition(':')[0], 'brand': loads(w['settings']).get('brand', ''), 'plan': plan, 'packages': packages, 'answers_used': used,
            'answer_reference_plan': OPERATOR_ANSWER_REFERENCE['name'] if operator else None,
            'answer_unit_krw': answer_unit,
            'answer_usage_value_krw': round(used * answer_unit, 2) if answer_unit is not None else None,
            'education_jobs': credits.get('jobs', 0), 'education_credits': education_credits,
            'education_usage_value_krw': round(education_credits * economics['credit_unit_krw'], 2),
            'sandbox_paid_krw': paid.get('amount', 0),
            'sandbox_education_paid_krw': paid.get('education_amount', 0),
            'verified_revenue_krw': None,
            'api_margin_krw': None, 'calls': cost.get('calls', 0),
            'estimated_cost_usd': cost.get('estimated_cost_usd'), 'unknown_calls': cost.get('unknown_calls', 0),
        })
    real = [r for r in model_rows if r['mode'] not in ('simulation', 'local_rule')]
    return {
        'account_activity_available': True, 'training_economics': economics,
        'consultation_cost_sample': recent_consultation_cost_sample(c), 'recent_chat_tests': recent_chat_tests(c),
        'rows': model_rows, 'accounts': accounts, 'sources': source_rows, 'recent_issues': recent_issues,
        'summary': {
            'estimated_cost_usd': sum(r['estimated_cost_usd'] or 0 for r in real),
            'unknown_calls': sum(r['unknown_calls'] for r in real),
            'sandbox_paid_krw': sum(r['amount'] for r in orders.values()),
            'unattributed_calls': sum(r['calls'] for r in source_rows if r['slug'] is None),
        },
    }
