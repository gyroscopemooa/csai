"""Meter Responses requests independently of product quota settlement."""
from contextlib import contextmanager
from contextvars import ContextVar
import logging
import math
import os

from store import db, now, uid

LOGGER = logging.getLogger(__name__)
RATES = {'gpt-6.2-sol': (2.0, 10.0, 0.10), 'gpt-6-luna': (0.10, 0.50, 0.01)}
SCOPE = ContextVar('llm_usage_scope', default=('', '', 'unattributed', None, None, None))


@contextmanager
def scope(ws, agent, source, *, training_job=None, chat_activity=None):
    recorded = []
    token = SCOPE.set((ws, agent or '', source, recorded, training_job, chat_activity))
    try:
        yield recorded
    finally:
        SCOPE.reset(token)


def estimate(model, requested_model, source, inp, cached, out):
    rates = RATES.get(model, RATES.get(requested_model))
    prefix = 'TRAIN' if source.startswith('training_') else 'CHAT'
    import ai
    if requested_model == (ai.TRAIN if prefix == 'TRAIN' else ai.CHAT):
        defaults = rates or (None, None, None)
        rates = [os.getenv(f'{prefix}_{key}_USD_PER_M', default)
                 for key, default in zip(('INPUT', 'OUTPUT', 'CACHED'), defaults)]
    try:
        ri, ro, rc = map(float, rates)
    except (TypeError, ValueError):
        return None
    if not all(math.isfinite(rate) and rate >= 0 for rate in (ri, ro, rc)):
        return None
    cost = ((inp - cached) * ri + cached * rc + out * ro) / 1_000_000
    return cost if math.isfinite(cost) else None


def begin(model):
    ws, agent, source, _, training_job, chat_activity = SCOPE.get()
    ref = uid()
    try:
        with db(True) as c:
            c.execute('INSERT INTO llm_call(id,ws,agent,source,model,state,created) VALUES(?,?,?,?,?,?,?)',
                      (ref, ws, agent, source, model, 'pending', now()))
            if chat_activity:
                c.execute('INSERT INTO llm_chat_activity VALUES(?,?)', (ref, chat_activity))
            if training_job:
                c.execute('INSERT INTO llm_training_job VALUES(?,?,?)', (ref, ws, training_job))
    except Exception:
        LOGGER.exception('Could not start LLM usage record')
        return None
    return ref


def finish(ref, requested_model, state, response=None, payload=None):
    if ref is None:
        return False
    payload = payload if isinstance(payload, dict) else {}
    model = payload.get('model')
    if not isinstance(model, str) or not model:
        model = requested_model
    usage = payload.get('usage')
    inp = cached = out = cost = None
    if isinstance(usage, dict):
        details = usage.get('input_tokens_details')
        inp, out = usage.get('input_tokens'), usage.get('output_tokens')
        cached = details.get('cached_tokens', 0) if isinstance(details, dict) else 0
        if all(type(n) is int and n >= 0 for n in (inp, cached, out)) and cached <= inp:
            cost = estimate(model, requested_model, SCOPE.get()[2], inp, cached, out)
        else:
            inp = cached = out = None
    headers = getattr(response, 'headers', {})
    provider_ref = headers.get('x-request-id') or ''
    try:
        with db(True) as c:
            c.execute('UPDATE llm_call SET model=?,state=?,http_status=?,provider_ref=?,input_tokens=?,cached_input_tokens=?,output_tokens=?,estimated_cost_usd=? WHERE id=?',
                      (model, state, getattr(response, 'status_code', None), provider_ref[:128], inp, cached, out, cost, ref))
    except Exception:
        LOGGER.exception('Could not finish LLM usage record')
        return False
    if SCOPE.get()[3] is not None:
        SCOPE.get()[3].append(ref)
    return True
