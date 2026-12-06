import json
from concurrent.futures import ThreadPoolExecutor
from http.client import RemoteDisconnected

from tests.support import ClassroomTest, post, scenario


class GuideTests(ClassroomTest):
    def test_offline_reveal(self):
        self.start()
        ticket, loaded = self.issue_and_load(['abc', 'acd'])
        self.assertEqual(loaded, {'status': 'loaded', 'attempt_id': 't1', 'offer_id': 'o1',
                                  'options': ['abc', 'acd']})
        hidden = ticket['options'][1]['text']
        self.assertNotIn(hidden, json.dumps(loaded, ensure_ascii=False))
        self.t('/issue', expect=409, attempt_id='t1', offer_id='o1', desk_id=self.desk,
               options=['acd', 'abc'])
        self.t('/issue', expect=409, attempt_id='t1', offer_id='o2', desk_id=self.desk,
               options=['abc', 'acd'])
        self.p('/load', expect=409, ticket={**ticket, 'desk_id': 'other'})
        self.stop_teacher()
        args = {'attempt_id': 't1', 'offer_id': 'o1', 'request_id': 'r1'}
        self.p('/reveal', expect=422, hint_id='unknown', **args)
        won = self.p('/reveal', hint_id='abc', **args)
        self.assertEqual(won['outcome']['hint'], ticket['options'][0])
        self.assertNotIn(hidden, json.dumps(won, ensure_ascii=False))
        self.assertEqual(self.p('/reveal', hint_id='abc', **args), won)
        self.p('/reveal', expect=409, hint_id='acd', **args)
        self.p('/reveal', expect=409, hint_id='abc', **{**args, 'request_id': 'r2'})
        self.open_teacher()
        self.assertEqual(self.t('/reconcile', attempt_id='t1', offer_id='o1'), won)
        self.assertEqual(self.t('/issue', attempt_id='t1', offer_id='o1', desk_id=self.desk,
                                options=['abc', 'acd'])['ticket'], ticket)

    def test_lost_reveal_then_online(self):
        self.start()
        self.issue_and_load(['ab', 'acd'])
        reveal = {'attempt_id': 't1', 'offer_id': 'o1', 'request_id': 'r1', 'hint_id': 'acd'}
        lost = self.relay.drop_next('/reveal')
        with self.assertRaises(RemoteDisconnected):
            self.p('/reveal', **reveal)
        actual_reveal = self.dropped_document(lost)
        self.assertEqual(actual_reveal['outcome']['hint']['id'], 'acd')
        self.assertEqual(self.t('/offer', attempt_id='t1', offer_id='o1'), {'status': 'pending'})
        args = {'attempt_id': 't1', 'request_id': 'online', 'hint_id': 'ab'}
        waiting = self.t('/hint', **args)
        self.assertEqual(waiting['status'], 'pending', 'g2.mixed_wait')
        self.assertNotIn('receipt', waiting)
        self.assertEqual([branch['candidates'] for branch in waiting['branches']], [['甲', '乙'], ['甲']])
        self.assertEqual(self.t('/lookup', attempt_id='t1', request_id='online'), waiting)
        self.t('/hint', expect=409, **{**args, 'hint_id': 'abc'})
        self.restart()
        self.assertEqual(self.t('/reconcile', attempt_id='t1', offer_id='o1'), actual_reveal)
        rejected = self.t('/hint', **args)
        self.assertEqual(rejected['status'], 'rejected', 'g2.recovered_reveal')
        self.assertNotIn('receipt', rejected)
        self.assertEqual(self.t('/return', attempt_id='t1', offer_id='o1', request_id='return'), actual_reveal)
        self.assertEqual(self.p('/reveal', **reveal), actual_reveal)
        self.t('/answer', attempt_id='t1', answer_id='甲')
        summary = self.t('/seal', attempt_id='t1', request_id='seal')['summary']
        self.assertEqual(summary['hints'], [{'source': 'offline', 'receipt': actual_reveal['outcome']}])

    def test_return_then_late_reveal(self):
        self.start()
        ticket, loaded = self.issue_and_load(['ab', 'acd'])
        args = {'attempt_id': 't1', 'offer_id': 'o1'}
        online = {'attempt_id': 't1', 'request_id': 'online', 'hint_id': 'ab'}
        surrender = {**args, 'request_id': 'return'}
        self.assertEqual(self.t('/reconcile', **args), {'status': 'pending'})
        self.assertEqual(self.t('/hint', **online)['status'], 'pending')
        with ThreadPoolExecutor(max_workers=1) as pool, self.relay.hold('/reveal') as held:
            late = pool.submit(post, self.relay.port, '/reveal', **args, request_id='late', hint_id='acd')
            self.assertTrue(held.arrived.wait(5))
            reply = self.relay.drop_next('/surrender')
            self.assertEqual(self.t('/return', **surrender), {'status': 'pending'})
            terminal = self.dropped_document(reply)
            self.assertEqual(terminal['outcome']['kind'], 'returned', 'g3.return_replay')
            self.assertIsNone(terminal['outcome']['hint'])
            self.assertEqual(self.t('/lookup', attempt_id='t1', request_id='return'), {'status': 'pending'})
            self.assertEqual(self.t('/hint', **online)['status'], 'pending')
            self.restart()
            self.assertEqual(self.p('/result', **args), terminal)
            self.assertEqual(self.t('/return', **surrender), terminal)
            self.assertEqual(self.t('/return', **surrender), terminal)
            self.t('/return', expect=409, **{**surrender, 'offer_id': 'other'})
            self.assertEqual(self.t('/lookup', attempt_id='t1', request_id='return'), terminal)
            receipt = self.t('/hint', **online)
            self.assertEqual(receipt['status'], 'issued')
            self.assertEqual(self.p('/load', ticket=ticket), loaded)
            held.release.set()
            status, late_result = late.result(timeout=10)
            self.assertEqual((status, late_result['error']), (409, 'offer_already_returned'), 'g3.late_reveal')
        self.assertEqual(self.p('/result', **args), terminal)
        self.assertEqual(self.t('/lookup', attempt_id='t1', request_id='online'), receipt)

    def test_distinct_compatible_outcomes(self):
        examples = [
            ('shared', ['abc', 'abd'], 'ab', [
                {'option': 'abc', 'candidates': ['甲', '乙'], 'count': 2},
                {'option': 'abd', 'candidates': ['甲', '乙'], 'count': 2}]),
            ('distinct', ['abc', 'acd'], 'abd', [
                {'option': 'abc', 'candidates': ['甲', '乙'], 'count': 2},
                {'option': 'acd', 'candidates': ['甲', '丁'], 'count': 2}]),
        ]
        for attempt, options, hint, expected in examples:
            with self.subTest(attempt=attempt):
                self.start(attempt)
                ticket, _ = self.issue_and_load(options, attempt_id=attempt)
                result = self.t('/hint', attempt_id=attempt, request_id='online', hint_id=hint)
                self.assertEqual(result['status'], 'issued', 'g4.distinct_branches')
                self.assertEqual(result['branches'], expected)
                original = self.t('/lookup', attempt_id=attempt, request_id='online')
                self.assertEqual(original, result)
                offer = self.t('/offer', attempt_id=attempt, offer_id='o1')
                self.assertEqual(offer, {'status': 'pending'})
                if attempt == 'distinct':
                    scenario('g4', {'options': ticket['options'], 'hint': result['receipt']},
                             expected, result['branches'], {'lookup': 'issued', 'offer': 'pending'},
                             {'lookup': original['status'], 'offer': offer['status']},
                             ['lessons/candidates.py', 'teacher/online.py', 'closeout/retrieve.py'],
                             '按甲乙丙丁手算，甲乙丁分别交甲乙丙和甲丙丁，保留甲乙和甲丁。')
                    mixed = self.t('/hint', attempt_id=attempt, request_id='later', hint_id='abc')
                    self.assertEqual(mixed['status'], 'pending')
                    self.assertEqual([b['candidates'] for b in mixed['branches']], [['甲', '乙'], ['甲']])

    def test_all_outcomes_unsafe(self):
        self.start()
        self.issue_and_load(['ab', 'abc'])
        result = self.t('/hint', attempt_id='t1', request_id='unsafe', hint_id='ad')
        self.assertEqual(result['status'], 'rejected')
        self.assertNotIn('receipt', result)
        self.assertEqual([b['candidates'] for b in result['branches']], [['甲'], ['甲']])
        self.assertEqual(self.t('/lookup', attempt_id='t1', request_id='unsafe'), result)
