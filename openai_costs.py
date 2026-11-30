import math
import os
from datetime import datetime, timezone

import httpx

from store import db, rows

DAY = 86400


def reconcile(now):
    key = os.getenv('OPENAI_ADMIN_API_KEY', '').strip()
    project = os.getenv('OPENAI_COST_PROJECT_ID', '').strip()
    if not key or not project:
        return {'status': 'unconfigured'}

    end = now - now % DAY
    start = end - 7 * DAY
    params = {'start_time': start, 'end_time': end, 'bucket_width': '1d',
              'limit': 7, 'project_ids': [project]}
    try:
        response = httpx.get('https://api.openai.com/v1/organization/costs',
                             headers={'Authorization': 'Bearer ' + key}, params=params, timeout=10)
        if response.status_code in (401, 403):
            return {'status': 'unauthorized'}
        response.raise_for_status()
        result = response.json()
        if result['has_more']:
            return {'status': 'unavailable'}
        provider = {}
        for bucket in result['data']:
            stamp = bucket['start_time']
            if stamp not in range(start, end, DAY) or stamp in provider:
                return {'status': 'unavailable'}
            amounts = [item['amount'] for item in bucket['results']]
            if any(a['currency'].lower() != 'usd' or not math.isfinite(a['value']) for a in amounts):
                return {'status': 'unavailable'}
            provider[stamp] = sum(a['value'] for a in amounts)
    except (httpx.HTTPError, KeyError, TypeError, ValueError):
        return {'status': 'unavailable'}

    from operator_usage import USAGE
    with db() as c:
        local = {r['day']: r for r in rows(c, f'''
            SELECT (created / 86400) * 86400 AS day, SUM(estimated_cost_usd) AS usd,
                   COUNT(*)-COUNT(estimated_cost_usd) AS unknown
            FROM ({USAGE}) AS calls
            WHERE created>=? AND created<? AND mode NOT IN ('simulation','local_rule')
            GROUP BY (created / 86400) * 86400
        ''', (start, end))}
    days = []
    for day in range(start, end, DAY):
        ours = local.get(day, {})
        billed = provider.get(day)
        estimate = ours.get('usd', 0)
        unknown = ours.get('unknown', 0)
        days.append({
            'date': datetime.fromtimestamp(day, timezone.utc).date().isoformat(),
            'provider_usd': billed, 'local_usd': estimate, 'unknown': unknown,
            'difference_usd': round(billed - estimate, 8) if billed is not None and estimate is not None and not unknown else None,
        })
    return {'status': 'ok', 'days': days}
