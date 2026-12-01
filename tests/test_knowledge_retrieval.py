import unittest
from unittest.mock import patch
from knowledge_retrieval import maybe_select_faq, select_faq


def faq(q, a='승인된 답변'):
    return {'q': q, 'a': a}


class RetrievalTests(unittest.TestCase):
    def test_korean_paraphrase(self):
        delivery = faq('배송 소요 기간은?', '2~3일')
        fee = faq('배송비는 얼마인가요?', '3000원')
        self.assertEqual(select_faq('물건 언제 와요?', [fee, delivery], []), [delivery])

    def test_refund_and_exchange_are_not_equivalent(self):
        refund, exchange = faq('환불 규정'), faq('교환 규정')
        self.assertEqual(select_faq('돈 돌려받을 수 있나요?', [exchange, refund], []), [refund])

    def test_preserves_legacy_and_deduplicates(self):
        old = [faq('일반 배송 안내'), faq('상품 안내')]
        extra = faq('배송 기간')
        self.assertEqual(select_faq('언제 도착하나요?', [extra, extra], old), old + [extra])

    def test_specific_numeric_query_keeps_legacy(self):
        old = [faq('123 상품 배송')]
        self.assertEqual(select_faq('123 상품 언제 와요?', [faq('456 상품 배송 기간')], old), old)

    def test_generic_query_does_not_add_numeric_candidate(self):
        specific = faq('상품 456 배송 기간')
        generic = faq('배송 기간')
        self.assertEqual(select_faq('물건 언제 와요?', [specific, generic], []), [generic])

    def test_unknown_question_keeps_legacy(self):
        old = [faq('이용 안내')]
        self.assertEqual(select_faq('외계 행성은?', [faq('배송 기간')], old), old)

    def test_exact_match_not_replaced(self):
        exact = faq('배송 기간')
        self.assertEqual(select_faq('배송 기간', [faq('배송 소요 시간')], [exact]), [exact])

    def test_limit_and_bad_records(self):
        entries = [faq('배송 기간 '+str(i)) for i in range(8)]
        self.assertLessEqual(len(select_faq('언제 도착?', [None, {}, *entries], entries, 99)), 5)

    def test_flag_default_and_demo_off(self):
        old = [faq('기존 답변')]
        with patch.dict('os.environ', {}, clear=True):
            self.assertIs(maybe_select_faq('언제 와요', [faq('배송 기간')], old, live_model=True), old)
        with patch.dict('os.environ', {'CSAI_KNOWLEDGE_RETRIEVAL': 'pilot'}):
            self.assertIs(maybe_select_faq('언제 와요', [faq('배송 기간')], old, live_model=False), old)
            self.assertEqual(len(maybe_select_faq('언제 와요', [faq('배송 기간')], old, live_model=True)), 2)

    def test_failure_falls_back(self):
        old = [faq('기존 답변')]
        with patch.dict('os.environ', {'CSAI_KNOWLEDGE_RETRIEVAL': 'pilot'}), patch('knowledge_retrieval.select_faq', side_effect=RuntimeError):
            self.assertIs(maybe_select_faq('배송', [], old, live_model=True), old)


if __name__ == '__main__':
    unittest.main()
def test_pet_photo_retrieval_adds_relevant_approved_faq():
    from knowledge_retrieval import pet_photo_candidates

    fee = {'q': '반려동물 동반 추가 요금이 있나요?', 'a': '촬영 시 추가 요금이 있습니다.'}
    cat_fee = {'q': '고양이 촬영 추가 요금은 얼마인가요?', 'a': '고양이 촬영 별도 요금입니다.'}
    carrier = {'q': '고양이 촬영은 어떻게 하나요?', 'a': '이동장을 가져오세요.'}
    visit = {'q': '반려동물 데리고 가도 되나요?', 'a': '동반 가능합니다.'}
    approved = [cat_fee, visit, fee, carrier]
    assert pet_photo_candidates('댕댕이 데리고 사진 찍으면 돈 더 받아요?', approved, [visit]) == [fee, visit]
    assert pet_photo_candidates('냥이 사진 찍는데 캐리어 있어야 해요?', approved, [visit]) == [carrier, visit]
    assert pet_photo_candidates('사진 찍으면 돈 더 받아요?', approved, [visit]) == [visit]
def test_pet_fee_followup_does_not_return_unrelated_base_price():
    from ai import answer
    from store import DEFAULT
    from unittest.mock import patch

    faq = [{'q': '반려동물 데리고 가도 되나요?', 'a': '반려동물 동반 가능합니다.'}]
    query = '“강아지 데려가도 돼요?'
    settings = DEFAULT | {'price': '1시간 20만원'}
    with patch('ai.KEY', ''), patch('ai.DEMO', True):
        first = answer(query, [], settings, [], {'faq': faq}, set(), friendly_business_reply=True)
        assert first['reply'] == faq[0]['a']
        history = [{'role': 'user', 'body': query}, {'role': 'assistant', 'body': first['reply']}]
        followup = answer('그럼 비용은요?', history, settings, [], {'faq': faq}, set(), friendly_business_reply=True)
        assert followup['unknown'] and followup['reply'] == '반려동물 동반 비용은 담당자에게 확인해볼게요.'
        fee = {'q': '반려동물 동반 추가 요금이 있나요?', 'a': '반려동물 동반 추가 요금은 만원입니다.'}
        published = {'faq': [*faq, fee]}
        for text, context in [('반려동물 같이가면 추가요금 있나요?', []), ('비용은요?', history)]:
            answer_with_fee = answer(text, context, settings, [], published, set(), friendly_business_reply=True)
            assert not answer_with_fee['unknown'] and answer_with_fee['reply'] == fee['a']
        standalone = answer('촬영 비용은요?', [], settings, [], {'faq': faq}, set(), friendly_business_reply=True)
        assert '20만원' in standalone['reply']
def test_exact_approved_hours_precede_generic_hours():
    from ai import answer
    from store import DEFAULT

    question = '평일 몇 시까지 영업해요?'
    reply = '평일에는 자정까지 운영합니다.'
    settings = DEFAULT | {'hours': '평일 07:00~24:00'}
    published = {'faq': [{'q': question, 'a': reply}]}
    result = answer(question, [], settings, [], published, set(), friendly_business_reply=True)
    assert result['reply'] == reply
    assert result['_context']['type'] == 'exact_faq'
