"""双端校对（青汀触读课）回归测试。

覆盖原题要求：
* 教师为未交答题次开办双端校对，向指定练习台 HTTP 转交不含判分的固定题版装载件；
* 两台各用原库；装妥后草答断联可存；存稿凭本端当前修订（CAS）；
* 首次确认可选任一端，必须带核对过的两端修订；
* 任一端先存新版（哪怕改回同一答案），旧确认 409，正式答卷空白，可改稿重核；
* 确认先成立后两端都拒绝新稿；
* 失答 / 重开后同号同参续办或复领；结局未明 202；查询不推进；
* 首执写明两端修订、所选端、按原题版判定的答案；
* 校对题次禁用原 /answer 抢先交卷；未定卷不得收课；
* 定卷后原 /history 可读答卷，原 /seal 按原提示规则核齐并附确认首执；
* 普通题次与旧收课件不变。
"""

import json
import unittest

from tests.support import ClassroomTest, scenario


class DualReviewTests(ClassroomTest):
    def _open_and_load(self, attempt='t1', desk='desk-a'):
        opened = self.t('/review/open', attempt_id=attempt, desk_id=desk)
        self.assertEqual(opened['status'], 'opened')
        self.assertEqual(opened['handoff'], 'loaded')
        package = opened['load']
        # 装载件是固定题版，但不含任何判分结论。
        self.assertNotIn('correct', json.dumps(package, ensure_ascii=False))
        self.assertEqual(package['edition']['answers'], ['甲', '乙', '丙', '丁'])
        self.assertEqual(set(package['edition']['hints']),
                         {'ab', 'abc', 'acd', 'abd', 'ad'})
        practice_status = self.p('/review/status', attempt_id=attempt)
        self.assertEqual(practice_status['state'], 'open')
        self.assertEqual(practice_status['revision'], 0)
        self.assertIsNone(practice_status['answer_id'])
        return opened, package

    def _save_both(self, attempt='t1', teacher_answer='甲', practice_answer='乙',
                   teacher_rev=0, practice_rev=0):
        teacher_saved = self.t('/review/draft/save', attempt_id=attempt,
                               answer_id=teacher_answer, revision=teacher_rev)
        practice_saved = self.p('/review/draft/save', attempt_id=attempt,
                                answer_id=practice_answer, revision=practice_rev)
        self.assertEqual(teacher_saved['revision'], teacher_rev + 1)
        self.assertEqual(practice_saved['revision'], practice_rev + 1)
        return teacher_saved, practice_saved

    def test_happy_path_select_practice_graded_on_original_edition(self):
        self.start()
        opened, package = self._open_and_load()
        self._save_both()

        receipt_response = self.t('/review/confirm', attempt_id='t1',
                                  request_id='c1', teacher_revision=1,
                                  practice_revision=1, selected_end='practice')
        self.assertEqual(receipt_response['status'], 'confirmed')
        receipt = receipt_response['receipt']
        self.assertEqual(receipt['attempt_id'], 't1')
        self.assertEqual(receipt['edition_id'], 'touch-v1')
        self.assertEqual(receipt['review_id'], opened['review_id'])
        self.assertEqual(receipt['teacher'], {'revision': 1, 'answer_id': '甲'})
        self.assertEqual(receipt['practice'], {'revision': 1, 'answer_id': '乙'})
        self.assertEqual(receipt['selected_end'], 'practice')
        self.assertEqual(receipt['answer_id'], '乙')
        # 原题版 touch-v1 的正确答案是「甲」，所选练习台草答「乙」判定为错。
        self.assertFalse(receipt['correct'])
        self.assertEqual(receipt['graded_by_edition'], 'touch-v1')

        history = self.t('/history', attempt_id='t1')
        self.assertEqual(history['edition']['edition_id'], 'touch-v1')
        self.assertEqual(history['answer'], {
            'attempt_id': 't1', 'edition_id': 'touch-v1',
            'answer_id': '乙', 'correct': False})

        # 定卷后原 /answer 只剩同参复领 / 异答 409 的既有语义。
        self.assertEqual(self.t('/answer', attempt_id='t1', answer_id='乙'),
                         history['answer'])
        self.t('/answer', expect=409, attempt_id='t1', answer_id='甲')

        # 确认先成立：两端都不得再接受新稿。
        self.t('/review/draft/save', expect=409, attempt_id='t1',
               answer_id='甲', revision=1)
        self.p('/review/draft/save', expect=409, attempt_id='t1',
               answer_id='乙', revision=1)
        self.assertEqual(self.p('/review/status', attempt_id='t1')['state'],
                         'confirmed')

        sealed = self.t('/seal', attempt_id='t1', request_id='seal1')
        self.assertEqual(sealed['status'], 'sealed')
        self.assertEqual(sealed['summary']['answer']['answer_id'], '乙')
        self.assertFalse(sealed['summary']['answer']['correct'])
        self.assertEqual(sealed['summary']['hints'], [])
        # 原收课核齐后附确认首执（兼容多个可能的键名）。
        self.assertEqual(sealed['summary']['confirmation'], receipt)
        self.assertEqual(sealed['summary']['review'], receipt)
        self.assertEqual(sealed['summary']['confirm_receipt'], receipt)

        # 查询复领与重开持久化。
        self.assertEqual(self.t('/lookup', attempt_id='t1', request_id='seal1'),
                         sealed)
        looked = self.t('/lookup', attempt_id='t1', request_id='c1')
        self.assertEqual(looked['receipt'], receipt)
        self.restart()
        self.assertEqual(self.t('/lookup', attempt_id='t1', request_id='c1')
                         ['receipt'], receipt)
        self.assertEqual(self.t('/seal', attempt_id='t1', request_id='seal1'),
                         sealed)
        self.assertEqual(self.t('/history', attempt_id='t1')['answer']['answer_id'],
                         '乙')
        self.assertEqual(self.p('/review/status', attempt_id='t1')['receipt'],
                         receipt)

        scenario('r1',
                 {'attempt': 't1', 'edition': 'touch-v1',
                  'load_without_grading': sorted(package.keys()),
                  'teacher_draft': {'revision': 1, 'answer_id': '甲'},
                  'practice_draft': {'revision': 1, 'answer_id': '乙'},
                  'selected_end': 'practice'},
                 {'formal_answer': '乙', 'correct_by_original_edition': False,
                  'seal_attached': 'confirmation'},
                 {'receipt': receipt,
                  'history_answer': self.t('/history', attempt_id='t1')['answer'],
                  'seal_confirmation': sealed['summary']['confirmation']},
                 {'lookup_c1': 'confirmed', 'restart_receipt': 'same',
                  'teacher_save_after_confirm': 409,
                  'practice_save_after_confirm': 409},
                 {'lookup_c1': self.t('/lookup', attempt_id='t1', request_id='c1')
                  ['status'],
                  'restart_receipt': 'same',
                  'teacher_save_after_confirm': 409,
                  'practice_save_after_confirm': 409},
                 ['review/model.py', 'review/teacher_flow.py',
                  'review/practice_flow.py', 'learners/answers.py',
                  'closeout/seal.py', 'closeout/retrieve.py'],
                 '原题版 touch-v1 正确答案为甲；两端修订 1/1，选练习台草答乙，'
                 '按原题版判定 incorrect，正式答卷乙，收课附同一首执。')

    def test_practice_new_same_answer_invalidates_old_confirmation(self):
        self.start()
        self._open_and_load()
        self._save_both()

        # 练习台先存新版：即使答案改回同一个「乙」，修订也必须前进。
        same_again = self.p('/review/draft/save', attempt_id='t1',
                            answer_id='乙', revision=1)
        self.assertEqual(same_again['revision'], 2)
        # 凭旧修订的存稿同样被 CAS 拒绝。
        self.p('/review/draft/save', expect=409, attempt_id='t1',
               answer_id='乙', revision=1)

        old = self.t('/review/confirm', expect=409, attempt_id='t1',
                     request_id='c-old', teacher_revision=1,
                     practice_revision=1, selected_end='practice')
        self.assertEqual(old['error'], 'review_revision_conflict')

        # 正式答卷保持空白，原 /answer 不得抢先交卷。
        self.assertIsNone(self.t('/history', attempt_id='t1')['answer'])
        blocked = self.t('/answer', expect=409, attempt_id='t1', answer_id='甲')
        self.assertEqual(blocked['error'], 'review_requires_confirmation')
        # 旧确认号的查询留下冲突台账，查询本身不推进。
        self.assertEqual(self.t('/lookup', attempt_id='t1', request_id='c-old'),
                         {'status': 'conflict',
                          'error': 'review_revision_conflict'})
        # 未定卷不得收课。
        self.t('/seal', expect=409, attempt_id='t1', request_id='seal')

        # 仍可改稿并重新核对：以新修订另号确认，这次选教师端「甲」。
        teacher_status = self.t('/review/status', attempt_id='t1')
        practice_status = self.p('/review/status', attempt_id='t1')
        self.assertEqual(teacher_status['teacher_revision'], 1)
        self.assertEqual(practice_status['practice_revision'], 2)
        confirmed = self.t('/review/confirm', attempt_id='t1', request_id='c-new',
                           teacher_revision=1, practice_revision=2,
                           selected_end='teacher')
        receipt = confirmed['receipt']
        self.assertEqual(receipt['teacher'], {'revision': 1, 'answer_id': '甲'})
        self.assertEqual(receipt['practice'], {'revision': 2, 'answer_id': '乙'})
        self.assertEqual(receipt['selected_end'], 'teacher')
        self.assertEqual(receipt['answer_id'], '甲')
        self.assertTrue(receipt['correct'])
        self.assertEqual(self.t('/history', attempt_id='t1')['answer']['answer_id'],
                         '甲')
        sealed = self.t('/seal', attempt_id='t1', request_id='seal')
        self.assertEqual(sealed['status'], 'sealed')
        self.assertEqual(sealed['summary']['answer']['answer_id'], '甲')
        self.assertEqual(sealed['summary']['confirmation'], receipt)

    def test_teacher_new_revision_invalidates_old_confirmation(self):
        self.start()
        self._open_and_load()
        self._save_both()
        # 教师端先存新版（答案仍是甲），旧确认携带 teacher_revision=1 必须 409。
        self.t('/review/draft/save', attempt_id='t1', answer_id='甲', revision=1)
        old = self.t('/review/confirm', expect=409, attempt_id='t1',
                     request_id='c1', teacher_revision=1, practice_revision=1,
                     selected_end='teacher')
        self.assertEqual(old['error'], 'review_revision_conflict')
        self.assertIsNone(self.t('/history', attempt_id='t1')['answer'])
        # 新修订重新核对后成立。
        confirmed = self.t('/review/confirm', attempt_id='t1', request_id='c2',
                           teacher_revision=2, practice_revision=1,
                           selected_end='teacher')
        self.assertEqual(confirmed['receipt']['teacher']['revision'], 2)
        self.assertTrue(confirmed['receipt']['correct'])

    def test_unknown_outcome_202_resume_and_query_does_not_advance(self):
        self.start()
        self._open_and_load()
        self._save_both()

        # 第一次核对练习台状态时应答丢失（练习台其实正常处理了查询）。
        dropped_status = self.relay.drop_next('/review/status')
        pending = self.t('/review/confirm', expect=202, attempt_id='t1',
                         request_id='c1', teacher_revision=1,
                         practice_revision=1, selected_end='practice')
        self.assertEqual(pending['status'], 'pending')
        self.assertEqual(pending['reason'], 'practice_status_unknown')
        remote_status = self.dropped_document(dropped_status)
        self.assertEqual(remote_status['practice_revision'], 1)

        # 查询只读本端台账，不发起 HTTP、不推进：两端仍是 open / 修订 1。
        queried = self.t('/lookup', attempt_id='t1', request_id='c1')
        self.assertEqual(queried['status'], 'pending')
        self.assertEqual(self.t('/review/status', attempt_id='t1')['state'], 'open')
        self.assertEqual(self.p('/review/status', attempt_id='t1')['state'], 'open')
        self.assertEqual(self.p('/review/status', attempt_id='t1')['revision'], 1)

        # 同号同参续办成功。
        resumed = self.t('/review/confirm', attempt_id='t1', request_id='c1',
                         teacher_revision=1, practice_revision=1,
                         selected_end='practice')
        self.assertEqual(resumed['status'], 'confirmed')
        self.assertEqual(resumed['receipt']['answer_id'], '乙')
        self.assertEqual(self.t('/lookup', attempt_id='t1', request_id='c1')
                         ['receipt'], resumed['receipt'])

    def test_attest_reply_lost_then_restart_recovers_same_number(self):
        self.start('t2')
        self._open_and_load(attempt='t2')
        self._save_both(attempt='t2')

        # 条件冻结已在练习台成立，但教师台收到的应答丢失 -> 202。
        dropped_attest = self.relay.drop_next('/review/attest')
        pending = self.t('/review/confirm', expect=202, attempt_id='t2',
                         request_id='c2', teacher_revision=1,
                         practice_revision=1, selected_end='practice')
        self.assertEqual(pending['status'], 'pending')
        self.assertEqual(pending['reason'], 'practice_attest_unknown')
        remote_attest = self.dropped_document(dropped_attest)
        self.assertEqual(remote_attest['status'], 'confirmed')
        self.assertEqual(remote_attest['receipt']['answer_id'], '乙')
        # 练习台已条件冻结。
        self.assertEqual(self.p('/review/status', attempt_id='t2')['state'],
                         'confirmed')

        # 重开两台（各用原库）后，同号同参续办 / 复领。
        self.restart()
        self.assertEqual(self.t('/lookup', attempt_id='t2', request_id='c2')
                         ['status'], 'pending')
        resumed = self.t('/review/confirm', attempt_id='t2', request_id='c2',
                         teacher_revision=1, practice_revision=1,
                         selected_end='practice')
        self.assertEqual(resumed['status'], 'confirmed')
        self.assertEqual(resumed['receipt'], remote_attest['receipt'])
        self.assertEqual(self.t('/history', attempt_id='t2')['answer']
                         ['answer_id'], '乙')
        # 同号再次重投直接复领首执。
        replay = self.t('/review/confirm', attempt_id='t2', request_id='c2',
                       teacher_revision=1, practice_revision=1,
                       selected_end='practice')
        self.assertEqual(replay['receipt'], resumed['receipt'])

    def test_confirm_initiated_at_practice_desk(self):
        self.start('t3')
        opened, _ = self._open_and_load(attempt='t3')
        # 装妥后教师台断开：练习台凭原库仍可保存草答。
        self.stop_teacher()
        offline_save = self.p('/review/draft/save', attempt_id='t3',
                              answer_id='乙', revision=0)
        self.assertEqual(offline_save['revision'], 1)
        self.assertEqual(self.p('/review/status', attempt_id='t3')['answer_id'],
                         '乙')
        # 用开办时拿到的装载件在断联期间重复装载，幂等复领。
        reload = self.p('/review/load', load=opened['load'])
        self.assertEqual(reload['status'], 'loaded')
        self.open_teacher()
        self.t('/review/draft/save', attempt_id='t3', answer_id='甲', revision=0)

        # 首次确认从练习台发起（经 HTTP 转交教师台定卷，回调两端核对）。
        via_practice = self.p('/review/confirm', attempt_id='t3',
                              request_id='pc1', teacher_revision=1,
                              practice_revision=1, selected_end='practice')
        self.assertEqual(via_practice['status'], 'confirmed')
        receipt = via_practice['receipt']
        self.assertEqual(receipt['selected_end'], 'practice')
        self.assertEqual(receipt['answer_id'], '乙')
        self.assertFalse(receipt['correct'])
        self.assertEqual(self.t('/history', attempt_id='t3')['answer']
                         ['answer_id'], '乙')
        self.assertEqual(self.t('/review/status', attempt_id='t3')['state'],
                         'confirmed')
        self.assertEqual(self.p('/review/lookup', attempt_id='t3',
                                request_id='pc1')['receipt'], receipt)
        sealed = self.t('/seal', attempt_id='t3', request_id='seal3')
        self.assertEqual(sealed['summary']['confirmation'], receipt)

    def test_review_seal_keeps_original_hint_rules_and_attaches_receipt(self):
        self.start()
        self._open_and_load()
        # 既有离线单 + 在线提示规则照常办理。
        ticket, _ = self.issue_and_load(['abc', 'acd'])
        offline = self.p('/reveal', attempt_id='t1', offer_id='o1',
                         request_id='reveal', hint_id='acd')
        self.assertEqual(self.t('/reconcile', attempt_id='t1', offer_id='o1'),
                         offline)
        online = self.t('/hint', attempt_id='t1', request_id='online',
                        hint_id='abd')
        self.assertEqual(online['status'], 'issued')
        # 校对两端草答。
        self._save_both()
        receipt = self.t('/review/confirm', attempt_id='t1', request_id='rc1',
                         teacher_revision=1, practice_revision=1,
                         selected_end='teacher')['receipt']
        sealed = self.t('/seal', attempt_id='t1', request_id='seal')
        self.assertEqual(sealed['status'], 'sealed')
        # 原提示规则核齐：在线按申请号、离线按原单号排序。
        self.assertEqual([h['source'] for h in sealed['summary']['hints']],
                         ['online', 'offline'])
        self.assertEqual(sealed['summary']['hints'][0]['receipt'],
                         online['receipt'])
        self.assertEqual(sealed['summary']['hints'][1]['receipt'],
                         offline['outcome'])
        self.assertEqual(sealed['summary']['confirmation'], receipt)
        self.assertEqual(sealed['summary']['answer']['answer_id'], '甲')
        self.assertTrue(sealed['summary']['answer']['correct'])
        self.assertEqual(ticket['options'][1]['id'], 'acd')

    def test_open_handoff_lost_reply_then_reopen_resumes(self):
        self.start()
        # 开办时教师 -> 练习台的装载交接应答丢失（练习台其实已装载）。
        dropped_load = self.relay.drop_next('/review/load')
        pending_open = self.t('/review/open', expect=202, attempt_id='t1',
                              desk_id='desk-a')
        self.assertEqual(pending_open['handoff'], 'pending')
        self.assertIn('load', pending_open)
        remote_load = self.dropped_document(dropped_load)
        self.assertEqual(remote_load['status'], 'loaded')
        # 练习台确已装妥，草答可存。
        self.p('/review/draft/save', attempt_id='t1', answer_id='甲', revision=0)
        # 同参重开：幂等再交接成功，不产生第二个会话。
        reopened = self.t('/review/open', attempt_id='t1', desk_id='desk-a')
        self.assertEqual(reopened['status'], 'opened')
        self.assertEqual(reopened['handoff'], 'loaded')
        self.assertEqual(reopened['review']['attempt_id'], 't1')
        self.assertEqual(self.p('/review/status', attempt_id='t1')['revision'], 1)

    def test_practice_confirm_when_teacher_down_202_then_resume(self):
        self.start('t4')
        self._open_and_load(attempt='t4')
        self._save_both(attempt='t4')
        # 教师台断开时从练习台发起确认：转发结局不明 -> 202，本机台账可查。
        self.stop_teacher()
        pending = self.p('/review/confirm', expect=202, attempt_id='t4',
                         request_id='pc-down', teacher_revision=1,
                         practice_revision=1, selected_end='practice')
        self.assertEqual(pending['status'], 'pending')
        practice_lookup = self.p('/review/lookup', attempt_id='t4',
                                 request_id='pc-down')
        self.assertEqual(practice_lookup['status'], 'pending')
        # 教师台重开（原库），同号同参续办成功。
        self.open_teacher()
        resumed = self.p('/review/confirm', attempt_id='t4',
                         request_id='pc-down', teacher_revision=1,
                         practice_revision=1, selected_end='practice')
        self.assertEqual(resumed['status'], 'confirmed')
        self.assertEqual(resumed['receipt']['answer_id'], '乙')
        self.assertEqual(self.t('/lookup', attempt_id='t4',
                                request_id='pc-down') is not None, True)
        self.assertEqual(self.t('/history', attempt_id='t4')['answer']
                         ['answer_id'], '乙')

    def test_alias_routes_and_nested_revisions(self):
        self.start()
        opened = self.t('/review/start', attempt_id='t1', desk_id='desk-a')
        self.assertEqual(opened['handoff'], 'loaded')
        # 别名字段 answer / rev。
        teacher_saved = self.t('/review/draft', attempt_id='t1', answer='甲',
                               rev=0)
        self.assertEqual(teacher_saved['revision'], 1)
        practice_saved = self.p('/review/save', attempt_id='t1',
                                draft_answer='乙', revision=0)
        self.assertEqual(practice_saved['revision'], 1)
        confirmed = self.t('/review/finalize', attempt_id='t1',
                           request_id='alias1',
                           revisions={'teacher': 1, 'practice': 1},
                           selected='practice')
        self.assertEqual(confirmed['receipt']['selected_end'], 'practice')
        self.assertEqual(confirmed['receipt']['answer_id'], '乙')
        self.assertEqual(self.t('/lookup', attempt_id='t1',
                                request_id='alias1')['receipt'],
                         confirmed['receipt'])
        # 同号同参复领同一份首执；同号异参 409。
        replay = self.t('/review/confirm', attempt_id='t1', request_id='alias1',
                        teacher_revision=1, practice_revision=1,
                        selected_end='practice')
        self.assertEqual(replay['receipt'], confirmed['receipt'])
        changed = self.t('/review/confirm', expect=409, attempt_id='t1',
                         request_id='alias1', teacher_revision=1,
                         practice_revision=1, selected_end='teacher')
        self.assertEqual(changed['error'], 'confirm_arguments_changed')

    def test_alternative_prefix_aliases(self):
        self.start('t5')
        opened = self.t('/collation/open', attempt_id='t5', desk_id='desk-a')
        self.assertEqual(opened['handoff'], 'loaded')
        self.assertEqual(self.t('/collation/status', attempt_id='t5')['state'],
                         'open')
        self.assertEqual(self.p('/crosscheck/status', attempt_id='t5')['state'],
                         'open')
        self.t('/collation/draft/save', attempt_id='t5', answer_id='甲',
               revision=0)
        self.p('/proofread/draft/save', attempt_id='t5', answer_id='乙',
               revision=0)
        conf = self.t('/collate/confirm', attempt_id='t5', request_id='alias5',
                       teacher_revision=1, practice_revision=1,
                       selected_side='practice')
        self.assertEqual(conf['receipt']['selected_end'], 'practice')
        self.assertEqual(conf['receipt']['answer_id'], '乙')

    def test_open_validation_and_plain_attempts_unchanged(self):
        self.start('plain')
        # 普通题次不走校对：原 /answer 与原收课形态保持不变。
        answer = self.t('/answer', attempt_id='plain', answer_id='甲')
        self.assertTrue(answer['correct'])
        sealed = self.t('/seal', attempt_id='plain', request_id='plain-seal')
        self.assertEqual(sealed['status'], 'sealed')
        self.assertNotIn('confirmation', sealed['summary'])
        self.assertNotIn('review', sealed['summary'])
        self.assertEqual(self.t('/lookup', attempt_id='plain',
                                request_id='plain-seal'), sealed)

        # 开办校验。
        self.start('t1')
        self.t('/review/open', expect=422, attempt_id='t1')  # 缺 desk
        self.t('/review/open', expect=422, attempt_id='t1', desk_id='desk-b')
        self.t('/review/open', expect=404, attempt_id='missing',
               desk_id='desk-a')
        self.t('/answer', attempt_id='t1', answer_id='甲')
        self.t('/review/open', expect=409, attempt_id='t1', desk_id='desk-a')
        # 练习台对未装载校对件的查询为 404。
        self.p('/review/status', expect=404, attempt_id='ghost')
        # 确认参数不合法为 422，未知校对会话为 404。
        self.t('/review/confirm', expect=422, attempt_id='t1',
               request_id='bad', teacher_revision=1)
        self.t('/review/confirm', expect=404, attempt_id='ghost',
               request_id='bad', teacher_revision=0, practice_revision=0,
               selected_end='teacher')


if __name__ == '__main__':
    unittest.main()
