"""Opt-in, deterministic FAQ candidate retrieval. No network, storage or model calls."""
import os
import re
import unicodedata

# These are domain-specific query expansions, not semantic embeddings.
_CONCEPTS = {
    'delivery_time': ('배송기간', '배송소요', '배송언제', '언제와', '언제도착', '며칠걸', '도착예정', '배송일정', '언제받', '언제오'),
    'delivery_fee': ('배송비', '택배비', '배송요금', '무료배송', '운송비'),
    'refund': ('환불', '반품', '돈돌려', '결제취소', '환급'),
    'exchange': ('교환', '바꿔주', '사이즈변경'),
    'opening': ('영업시간', '운영시간', '몇시오픈', '몇시열', '몇시닫', '문여는시간'),
    'location': ('위치', '주소', '어디에있', '어디로가', '찾아가는길'),
    'reservation': ('예약', '방문신청', '일정신청'),
    'stock': ('재고', '품절', '남아있', '구매가능'),
}
_INCOMPATIBLE = (frozenset(('delivery_time', 'delivery_fee')), frozenset(('refund', 'exchange')))


def normalize(value):
    return ''.join(c for c in unicodedata.normalize('NFKC', str(value)).casefold() if c.isalnum())


def concepts(value):
    text = normalize(value)
    return frozenset(key for key, terms in _CONCEPTS.items() if any(term in text for term in terms))


def grams(value):
    value = normalize(value)
    return {value[i:i + 2] for i in range(len(value) - 1)}


def hours_questions(faq):
    pattern = r'영업|운영시간|몇시.{0,8}(?:열|닫|오픈|마감)|휴무|문.{0,4}(?:열|닫)'
    return [pair for pair in faq if re.search(pattern,normalize(pair['q']))]


def similarity(query, question):
    a, b = grams(query), grams(question)
    return len(a & b) / max(1, len(a))


def identity(faq):
    return normalize(faq['q']), str(faq['a'])

_BOOKING_GUIDE = re.compile(
    r'(촬영|사진촬영|상담|방문)?예약(?:은|을|이)?'
    r'(?:어떻게(?:하나요|해요|하면되나요|하면돼요)|'
    r'하려면(?:뭘|무엇을|어떤정보를)알려드리면(?:되나요|돼요)|방법(?:을)?알려주세요|방법(?:이)?뭔가요)'
)


def approved_booking_guide(query, candidates):
    question = _BOOKING_GUIDE.fullmatch(normalize(query))
    if not question:
        return None
    scope = question[1].removeprefix('사진') if question[1] else None
    matches = {}
    for faq in candidates:
        candidate = _BOOKING_GUIDE.fullmatch(normalize(faq['q']))
        if candidate:
            other_scope = candidate[1].removeprefix('사진') if candidate[1] else None
            if scope == other_scope and faq['a'].strip():
                matches[faq['a'].strip()] = faq
    return next(iter(matches.values())) if len(matches) == 1 else None


_PET_VISIT = re.compile(
    r'(반려동물|반려견|강아지|반려묘|고양이)(?:을|를|이랑|랑|하고|와|과)?'
    r'(?:(?:같이)?(?:데리고|데려|함께|같이)(?:방문해도|가도|와도|들어가도)|'
    r'(?:동반|동행)(?:이|은|도|해도)?|(?:방문해도|가도|와도))'
    r'(?:되나요|돼요|될까요|가능한가요|가능할까요|가능해요|괜찮나요|괜찮을까요|ᄀᄎ나요)'
)
_PET_SCOPE = {'반려동물': 'all', '반려견': 'dog', '강아지': 'dog', '반려묘': 'cat', '고양이': 'cat'}


def approved_pet_visit(query, candidates):
    question = _PET_VISIT.fullmatch(normalize(query))
    if not question:
        return None
    scope = _PET_SCOPE[question[1]]
    matches = {}
    for faq in candidates:
        candidate = _PET_VISIT.fullmatch(normalize(faq['q']))
        if candidate and _PET_SCOPE[candidate[1]] in ('all', scope) and faq['a'].strip():
            matches[faq['a'].strip()] = faq
    return next(iter(matches.values())) if len(matches) == 1 else None


_PET_PHOTO = re.compile(r'촬영|사진.{0,5}찍')
_PET_FEE = re.compile(r'요금|비용|금액|가격|돈.{0,4}더|추가.{0,4}얼마')
_CAT_TERMS = re.compile(r'고양이|반려묘|냥이')
_DOG_TERMS = re.compile(r'반려견|강아지|댕댕이')
_PET_TERMS = re.compile(r'반려동물|반려견|강아지|댕댕이|고양이|반려묘|냥이')


def is_context_only_fee(query):
    return bool(re.fullmatch(r'(?:그럼|그러면|그경우)?(?:추가)?(?:비용|요금|가격|금액)(?:은요|이요|얼마인가요|얼마예요)?',normalize(query)))


def pet_fee_context(query, history):
    text = normalize(query)
    if _PET_TERMS.search(text) and _PET_FEE.search(text):
        return text
    if not is_context_only_fee(text):
        return ''
    prior = next((normalize(x['body']) for x in reversed(history) if x['role']=='user'), '')
    return prior + text if _PET_VISIT.fullmatch(prior) else ''


def approved_pet_fee(context, approved):
    scoped = [_CAT_TERMS, _DOG_TERMS]
    requested = {term for term in scoped if term.search(context)}
    matches = {}
    for row in approved:
        question = normalize(row['q'])
        if not re.fullmatch(
            r'(?:반려동물|반려견|강아지|고양이|반려묘)(?:을|를|이랑|랑|와|과)?(?:동반|같이가면|데려가면|같이방문하면)?'
            r'(?:추가)?(?:비용|요금|가격|금액)(?:이|은|는)?(?:있나요|있어요|얼마인가요|얼마예요)?', question):
            continue
        species = {term for term in scoped if term.search(question)}
        if species and species != requested:
            continue
        if row['a'].strip():
            matches[row['a'].strip()] = row
    return next(iter(matches.values())) if len(matches)==1 else None


def pet_photo_candidates(query, approved, legacy, fee_context=''):
    """Add approved evidence for pet photography fees or cat carriers."""
    text = fee_context or normalize(query)
    if not fee_context and not (_PET_TERMS.search(text) and _PET_PHOTO.search(text)):
        return legacy
    fee = bool(_PET_FEE.search(text))
    carrier = bool(_CAT_TERMS.search(text) and re.search(r'이동장|캐리어', text))
    if fee == carrier:
        return legacy
    species = (_CAT_TERMS, _DOG_TERMS)
    requested = {kind for kind in species if kind.search(text)}
    matches = []
    for row in approved:
        question = normalize(row['q'])
        specified = {kind for kind in species if kind.search(question)}
        if requested and specified and not requested & specified:
            continue
        if fee and _PET_TERMS.search(question) and _PET_FEE.search(question):
            matches.append(row)
        elif carrier and _CAT_TERMS.search(question) and _PET_PHOTO.search(question) and not _PET_FEE.search(question):
            matches.append(row)
    exact = [row for row in legacy if normalize(row['q']) == text]
    result, seen = [], set()
    for row in exact + matches[:2] + list(legacy):
        key = identity(row)
        if key not in seen:
            result.append(row)
            seen.add(key)
    return result[:5]


def select_faq(query, candidates, legacy, limit=5):
    """Rank approved FAQ candidates only; never produce a customer answer.

    Preserve the first two legacy candidates and fail conservatively on weak or
    conflicting intent matches. The existing model and policy checks remain authoritative.
    """
    limit = max(0, min(int(limit), 5))
    if not limit:
        return []
    old = list(legacy)[:limit]
    q = normalize(query)
    intent = concepts(query)
    if len(q) < 2 or not intent:
        return old
    # Specific numeric identifiers must not be broadened to another item.
    if re.search(r'\d', q):
        return old
    ranked = []
    seen = set()
    for index, row in enumerate(candidates):
        if not isinstance(row, dict) or not isinstance(row.get('q'), str) or not isinstance(row.get('a'), str):
            continue
        if not row['q'].strip() or not row['a'].strip():
            continue
        # Generic questions must not introduce a product/order-specific FAQ.
        if re.search(r'\d', normalize(row['q'])):
            continue
        key = identity(row)
        if key in seen:
            continue
        seen.add(key)
        other = concepts(row['q'])
        if not (intent & other):
            continue
        if any((intent & pair) and (other & pair) and (intent & pair) != (other & pair) for pair in _INCOMPATIBLE):
            continue
        overlap = similarity(query, row['q'])
        rank = (len(intent & other) / len(intent), overlap, -index)
        ranked.append((rank, row))
    ranked.sort(key=lambda item: item[0], reverse=True)
    if not ranked:
        return old
    # Never replace an exact approved question with a paraphrase candidate.
    if any(normalize(row['q']) == q for row in old):
        return old
    out, keys = [], set()
    def add(row):
        key = identity(row)
        if len(out) < limit and key not in keys:
            out.append(row)
            keys.add(key)
    for row in old[:2]:
        add(row)
    for _, row in ranked[:2]:
        add(row)
    for row in old[2:]:
        add(row)
    return out


def maybe_select_faq(query, candidates, legacy, *, live_model):
    """Off by default; preserve legacy output on failure. No added API usage."""
    if os.getenv('CSAI_KNOWLEDGE_RETRIEVAL', 'off') != 'pilot' or not live_model:
        return legacy
    try:
        return select_faq(query, candidates, legacy)
    except Exception:
        return legacy
