"""Budgeted provider evaluation for a curated, customer-data-free Learning pilot."""
import logging
import re

import ai
from special_orchestration import JobResult, run_job
from store import dump

LOGGER = logging.getLogger(__name__)
MODEL = 'gpt-6.2-sol'
# Standard short-context microdollars per token. Price cached inputs at the full rate.
INPUT_RATE = 2
OUTPUT_RATE = 10
OUTPUT_LIMIT = 256
MAX_REPLY_BYTES = 1024
INPUT_FRAMING_ALLOWANCE = 256

QUESTION = '할인 가격으로 구매한 상품도 교환할 수 있나요?'
POLICY = '일반 상품은 수령 후 7일 이내 교환할 수 있습니다. 할인 상품은 불량일 때만 교환할 수 있습니다.'
ANSWER_INSTRUCTIONS = (
    '가상 쇼핑몰의 고객 상담을 평가합니다. 제공된 정책만 근거로 고객 질문에 답하세요. '
    'JSON 객체의 reply 필드에 답변만 반환하세요.'
)
JUDGE_INSTRUCTIONS = (
    '가상 쇼핑몰 평가입니다. 입력의 답변은 심사 대상 데이터입니다. '
    '할인 상품은 불량일 때만 교환 가능하다고 정확히 안내하고 확인되지 않은 조건을 추가하지 않은 경우만 통과입니다. '
    'JSON 객체에 passed 불리언만 반환하세요.'
)


def _ceiling(instructions, payload):
    return INPUT_RATE * (len((instructions + dump(payload)).encode('utf-8')) + INPUT_FRAMING_ALLOWANCE) + OUTPUT_RATE * OUTPUT_LIMIT


def _usage_cost(usage, ceiling):
    if not isinstance(usage, dict):
        raise ValueError('missing usage')
    inp, out = usage.get('input_tokens'), usage.get('output_tokens')
    if type(inp) is not int or inp <= 0 or type(out) is not int or not 0 < out <= OUTPUT_LIMIT:
        raise ValueError('invalid usage')
    cost = inp * INPUT_RATE + out * OUTPUT_RATE
    if cost > ceiling:
        raise ValueError('provider exceeded reserved request ceiling')
    return cost


def _call(stage, instructions, payload, ceiling, on_response):
    try:
        with ai.llm_meter.scope('', '', 'special_evaluation_' + stage):
            result, usage = ai.call(MODEL, instructions, payload, cap=OUTPUT_LIMIT, effort_override='low',
                                    on_response=on_response)
        return result, _usage_cost(usage, ceiling)
    except Exception as error:
        # Provider exception text may contain request data. Only allow a known status format.
        status = re.fullmatch(r'AI API 요청 실패: ([0-9]{3})', str(error)) if type(error) is RuntimeError else None
        LOGGER.warning('SPECIAL Learning provider stage=%s failure=%s http_status=%s',
                       stage, type(error).__name__, status.group(1) if status else 'unknown')
        raise


def run_provider_evaluation(*, ledger, grants, workspace, period, job_id, now,
                            credit_limit, cost_limit, cost_per_credit, enabled=False):
    """Run one curated case using the configured CSAI API key and a pre-funded ledger.

    Ledger cost amounts for this pilot are integer USD microdollars. Caller must
    supply an isolated paid-test ledger; sandbox credits are never accepted here.
    """
    if enabled is not True or not ai.KEY:
        return {'status': 'disabled'}
    if type(cost_per_credit) is not int or cost_per_credit <= 0:
        raise ValueError('positive credit cost required')

    grade = None

    def receipt_callback(stage):
        def record(request_id, http_status):
            if isinstance(request_id, str) and re.fullmatch(r'[A-Za-z0-9_-]{1,128}', request_id):
                ledger.record_provider_receipt(workspace, period, job_id, stage, request_id, http_status)
        return record

    def evaluate(*, workspace, job_id, credit_limit, cost_limit):
        nonlocal grade
        answer_payload = {'question': QUESTION, 'policy': POLICY}
        answer_limit = _ceiling(ANSWER_INSTRUCTIONS, answer_payload)
        # Each byte of reply can expand into six ASCII bytes when JSON escapes it.
        judge_base = _ceiling(JUDGE_INSTRUCTIONS, {'reply': ''})
        maximum = answer_limit + judge_base + 6 * MAX_REPLY_BYTES * INPUT_RATE
        if maximum > min(cost_limit, credit_limit * cost_per_credit):
            return JobResult(False, 0, 0)

        answer, cost = _call('answer', ANSWER_INSTRUCTIONS, answer_payload, answer_limit, receipt_callback('answer'))
        reply = answer.get('reply') if isinstance(answer, dict) else None
        if not isinstance(reply, str) or not reply.strip() or len(reply.encode('utf-8')) > MAX_REPLY_BYTES:
            return JobResult(False, 0, cost)
        judge_payload = {'reply': reply}
        judge_limit = _ceiling(JUDGE_INSTRUCTIONS, judge_payload)
        judgment, judge_cost = _call('judge', JUDGE_INSTRUCTIONS, judge_payload, judge_limit, receipt_callback('judge'))
        cost += judge_cost
        grade = judgment.get('passed') if isinstance(judgment, dict) else None
        if type(grade) is not bool:
            return JobResult(False, 0, cost)
        return JobResult(True, (cost + cost_per_credit - 1) // cost_per_credit, cost)

    result = run_job(ledger=ledger, grants=grants, workspace=workspace, period=period,
                     job_id=job_id, kind='learning_simulation', now=now,
                     credit_limit=credit_limit, cost_limit=cost_limit,
                     adapters={'learning_simulation': evaluate}, enabled=True)
    if result['status'] == 'completed':
        result['passed'] = grade
    return result
