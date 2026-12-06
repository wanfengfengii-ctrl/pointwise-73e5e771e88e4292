from tests.support import ClassroomTest


class CloseoutTests(ClassroomTest):
    def test_sealed_retrieval(self):
        self.start()
        self.issue_and_load(['abc', 'acd'])
        offline = self.p('/reveal', attempt_id='t1', offer_id='o1', request_id='reveal', hint_id='abc')
        self.assertEqual(self.t('/reconcile', attempt_id='t1', offer_id='o1'), offline)
        online = self.t('/hint', attempt_id='t1', request_id='online', hint_id='ab')
        self.assertEqual(online['status'], 'issued')
        self.t('/seal', expect=409, attempt_id='t1', request_id='seal')
        self.t('/answer', expect=422, attempt_id='t1', answer_id='题外')
        answer = self.t('/answer', attempt_id='t1', answer_id='甲')
        self.assertEqual(answer, {'attempt_id': 't1', 'edition_id': 'touch-v1', 'answer_id': '甲',
                                  'correct': True})
        self.assertEqual(self.t('/answer', attempt_id='t1', answer_id='甲'), answer)
        self.t('/answer', expect=409, attempt_id='t1', answer_id='乙')
        self.t('/hint', expect=409, attempt_id='t1', request_id='after-answer', hint_id='abc')
        result = self.t('/seal', attempt_id='t1', request_id='seal')
        self.assertEqual(result['status'], 'sealed')
        self.assertEqual(result['summary']['answer'], answer)
        self.assertEqual(result['summary']['hints'], [
            {'source': 'online', 'receipt': online['receipt']},
            {'source': 'offline', 'receipt': offline['outcome']},
        ])
        self.restart()
        self.assertEqual(self.t('/seal', attempt_id='t1', request_id='seal'), result)
        self.assertEqual(self.t('/lookup', attempt_id='t1', request_id='seal'), result)
        self.assertEqual(self.t('/lookup', attempt_id='t1', request_id='online'), online)
        self.assertEqual(self.t('/lookup', attempt_id='t1', request_id='o1'), offline)
        self.assertEqual(self.t('/history', attempt_id='t1')['answer'], answer)
        self.t('/answer', expect=409, attempt_id='t1', answer_id='乙')
        self.t('/lookup', expect=404, attempt_id='t1', request_id='unknown')

    def test_pending_offer_then_close(self):
        self.start()
        self.issue_and_load(['ab', 'acd'])
        pending_hint = self.t('/hint', attempt_id='t1', request_id='online', hint_id='ab')
        self.assertEqual(pending_hint['status'], 'pending')
        self.t('/answer', attempt_id='t1', answer_id='乙')
        self.assertEqual(self.t('/lookup', attempt_id='t1', request_id='online'),
                         {'status': 'rejected', 'reason': 'attempt_answered'})
        waiting = self.t('/seal', attempt_id='t1', request_id='seal')
        self.assertEqual(waiting, {'status': 'pending', 'offers': ['o1']})
        self.assertEqual(self.t('/lookup', attempt_id='t1', request_id='seal'), waiting)
        self.start('other', learner_id='learner-2')
        second_hint = self.t('/hint', attempt_id='other', request_id='online', hint_id='ab')
        self.assertEqual(second_hint['status'], 'issued')
        self.t('/answer', attempt_id='other', answer_id='甲')
        other = self.t('/seal', attempt_id='other', request_id='seal')
        self.assertEqual(other['status'], 'sealed')
        self.assertEqual(other['summary']['hints'], [{'source': 'online', 'receipt': second_hint['receipt']}])
        returned = self.t('/return', attempt_id='t1', offer_id='o1', request_id='return')
        self.assertEqual(returned['outcome']['kind'], 'returned')
        self.restart()
        self.assertEqual(self.t('/lookup', attempt_id='t1', request_id='return'), returned)
        sealed = self.t('/seal', attempt_id='t1', request_id='seal')
        self.assertEqual(sealed['status'], 'sealed')
        self.assertEqual(sealed['summary']['hints'], [])
        self.assertEqual(sealed['summary']['answer']['answer_id'], '乙')
        self.assertFalse(sealed['summary']['answer']['correct'])
        self.assertEqual(self.t('/lookup', attempt_id='other', request_id='seal'), other)

    def test_request_number_collision(self):
        self.start()
        self.issue_and_load(['abc', 'acd'])
        collision = self.t('/hint', expect=409, attempt_id='t1', request_id='o1', hint_id='abd')
        self.assertEqual(collision['error'], 'request_number_in_use')
        returned = self.t('/return', attempt_id='t1', offer_id='o1', request_id='return')
        self.t('/hint', expect=409, attempt_id='t1', request_id='return', hint_id='abd')
        self.assertEqual(self.t('/lookup', attempt_id='t1', request_id='return'), returned)
