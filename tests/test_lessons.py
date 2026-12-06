from copy import deepcopy

from tests.support import ClassroomTest


class LessonTests(ClassroomTest):
    def test_repeat_seed_and_revision(self):
        original = self.t('/edition', edition_id='touch-v1')
        self.assertEqual(original['hints']['ab']['candidates'], ['甲', '乙'])
        self.start('old')
        draft = self.t('/draft/read', draft_id='touch')
        draft['hints']['ab'] = {'text': '修订后改用底缘的单凸纹。', 'candidates': ['丙', '甲', '丙']}
        self.t('/draft/save', draft=draft)
        self.assertEqual(self.t('/seed'), {'status': 'seeded', 'drafts': [], 'editions': []})
        self.assertEqual(self.t('/draft/read', draft_id='touch'), draft)
        self.assertEqual(self.t('/edition', edition_id='touch-v1'), original)
        proof = self.t('/proof', draft_id='touch')
        self.assertEqual(proof['hints']['ab']['candidates'], ['甲', '丙'])
        self.assertEqual(proof['counts']['ab'], 2)
        publication = self.t('/publish', draft_id='touch', edition_id='touch-v2')
        self.assertEqual(publication['proof'], proof)
        self.start('new', 'touch-v2')
        self.assertEqual(self.t('/history', attempt_id='old')['edition'], original)
        self.assertEqual(self.t('/history', attempt_id='new')['edition'], publication['edition'])
        self.t('/start', expect=409, attempt_id='old', learner_id='learner-1', edition_id='touch-v2')
        old = self.t('/hint', attempt_id='old', request_id='online', hint_id='ab')['receipt']
        new = self.t('/hint', attempt_id='new', request_id='online', hint_id='ab')['receipt']
        self.assertEqual((old['edition_id'], old['candidates']), ('touch-v1', ['甲', '乙']))
        self.assertEqual((new['edition_id'], new['candidates'], new['text']),
                         ('touch-v2', ['甲', '丙'], draft['hints']['ab']['text']))
        self.restart()
        self.assertEqual(self.t('/draft/read', draft_id='touch'), draft)
        self.assertEqual(self.t('/lookup', attempt_id='old', request_id='online')['receipt'], old)

    def test_invalid_publication(self):
        original = self.t('/edition', edition_id='touch-v1')
        draft = self.t('/draft/read', draft_id='touch')
        cases = [(['甲', '乙', '题外'], 'unknown_candidate:ab'),
                 ([], 'empty_candidates:ab'), (['乙', '丙'], 'missing_correct_candidate:ab')]
        for candidates, error in cases:
            with self.subTest(candidates=candidates):
                edited = deepcopy(draft)
                edited['hints']['ab']['candidates'] = candidates
                self.t('/draft/save', draft=edited)
                self.assertEqual(self.t('/proof', expect=422, draft_id='touch')['error'], error)
                self.assertEqual(self.t('/publish', expect=422, draft_id='touch',
                                        edition_id='bad-edition')['error'], error)
                self.t('/edition', expect=404, edition_id='bad-edition')
                self.assertEqual(self.t('/edition', edition_id='touch-v1'), original)
        self.t('/start', expect=404, attempt_id='t1', learner_id='learner-1', edition_id='bad-edition')
        self.assertEqual(self.start()['edition_id'], 'touch-v1')
