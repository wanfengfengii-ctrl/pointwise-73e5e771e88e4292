import unittest

from tests.support import ClassroomTest, scenario


class WorkflowTests(ClassroomTest):
    def test_school_day(self):
        draft = self.t('/draft/read', draft_id='touch')
        draft['title'] = '晚班触辨压印卡'
        self.t('/draft/save', draft=draft)
        proof = self.t('/proof', draft_id='touch')
        self.assertEqual(proof['counts'], {'ab': 2, 'abc': 3, 'acd': 3, 'abd': 3, 'ad': 2})
        self.t('/publish', draft_id='touch', edition_id='evening-v1')
        self.start(edition_id='evening-v1')
        ticket, loaded = self.issue_and_load(['abc', 'acd'])
        self.assertEqual(loaded['options'], ['abc', 'acd'])
        first = self.t('/hint', attempt_id='t1', request_id='online', hint_id='abd')
        self.assertEqual(first['status'], 'issued')
        branches = [{'option': 'abc', 'candidates': ['甲', '乙'], 'count': 2},
                    {'option': 'acd', 'candidates': ['甲', '丁'], 'count': 2}]
        self.assertEqual(first['branches'], branches)
        self.stop_teacher()
        recorded = self.p('/reveal', attempt_id='t1', offer_id='o1', request_id='selected', hint_id='acd')
        self.assertEqual(recorded['outcome']['hint']['candidates'], ['甲', '丙', '丁'])
        self.open_teacher()
        self.assertEqual(self.t('/reconcile', attempt_id='t1', offer_id='o1'), recorded)
        answer = self.t('/answer', attempt_id='t1', answer_id='甲')
        self.assertTrue(answer['correct'])
        original = self.t('/seal', attempt_id='t1', request_id='finish')
        self.assertEqual(original['status'], 'sealed')
        self.restart()
        retrieved = self.t('/lookup', attempt_id='t1', request_id='finish')
        self.assertEqual(retrieved, original)
        self.assertEqual(retrieved['summary']['hints'], [
            {'source': 'online', 'receipt': first['receipt']},
            {'source': 'offline', 'receipt': recorded['outcome']},
        ])
        receipts = retrieved['summary']['hints']
        downstream = {
            'edition': retrieved['summary']['edition_id'],
            'answer': retrieved['summary']['answer']['answer_id'],
            'online': receipts[0]['receipt']['request_id'],
            'offline': [receipts[1]['receipt']['offer_id'], receipts[1]['receipt']['request_id'],
                        receipts[1]['receipt']['hint']['id']],
        }
        expected = {'edition': 'evening-v1', 'answer': '甲', 'online': 'online',
                    'offline': ['o1', 'selected', 'acd']}
        self.assertEqual(downstream, expected)
        scenario('f1', {'options': ticket['options'], 'online_hint': 'abd', 'selection': 'acd',
                        'answer': '甲'}, branches, first['branches'], expected, downstream,
                 ['lessons/publication.py', 'teacher/online.py', 'practice/reveal.py',
                  'closeout/seal.py', 'closeout/retrieve.py'],
                 '按两支候选手算各保留两个答案，按唯一实揭和在线首执手工列预期收课出处。')


if __name__ == '__main__':
    unittest.main()
