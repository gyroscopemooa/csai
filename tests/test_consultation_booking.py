from test_app import future, owner, patch, post, public, setup_booking


def test_staff_can_register_payment_pending_booking_from_consultation():
    merchant = setup_booking(payment=True)
    customer, token = public(merchant)
    start = future()
    post(customer, '/api/chat', {'token': token, 'clientMessageId': 'booking-draft', 'message': f'{start[:10]} 14:00 예약하고 싶어요.\n고객명: 테스트'})
    threads = merchant.get('/api/inbox').json()
    thread = next(row['id'] for row in threads if row['kind'] == 'public')
    draft = merchant.get('/api/inbox/'+thread).json()['consultation']['booking_draft']
    assert (draft['date'], draft['time'], draft['payload']['name']) == (start[:10], '14:00', '테스트')
    body = {'start': start, 'payload': draft['payload'], 'thread': thread, 'paid': False}
    other = setup_booking()
    assert other.post('/api/bookings', json=body).status_code == 404
    booking = post(merchant, '/api/bookings', body)
    assert booking['status'] == 'pending_payment'
    assert merchant.get('/api/bookings').json()[0]['consultation_thread'] == thread
    assert merchant.get('/api/inbox/'+thread).json()['consultation']['booking']['id'] == booking['id']


def test_first_reply_link_rejects_non_https():
    merchant = owner()
    invalid = merchant.patch('/api/settings', json={'external_first_link': 'http://example.com'})
    assert invalid.status_code == 422
    patch(merchant, {'external_first_link': 'https://example.com/guide'})
    assert merchant.get('/api/me').json()['settings']['external_first_link'] == 'https://example.com/guide'
