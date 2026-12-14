"""Regression tests for meaningful evaluation failure modes; no ML dependencies."""
import math
import tempfile
import unittest
from pathlib import Path
from data_utils import LABELS, assert_disjoint, load_records
from evaluate import compute_metrics, compute_system_metrics
from reporting import reserve_report

class EvaluationTests(unittest.TestCase):
    def test_confusion_denominators_and_fp_fn(self):
        m=compute_metrics(['transfer_human','transfer_human','logistics','chitchat'],
                          ['transfer_human','logistics','transfer_human','chitchat'],[.9,.9,.9,.9])
        self.assertEqual(m['accuracy'],.5)
        self.assertEqual(m['per_class']['transfer_human']['fp'],1)
        self.assertEqual(m['per_class']['transfer_human']['fn'],1)
        self.assertEqual(m['per_class']['transfer_human']['support'],2)
        self.assertEqual(m['human_miss_rate'],.5)
        self.assertEqual(m['human_false_transfer_rate'],.5)

    def test_missing_candidates_not_zero(self):
        m=compute_metrics(['logistics'],['logistics'],[.9],[[]])
        self.assertIsNone(m['top2_accuracy'])
        self.assertIsNone(m['top3_accuracy'])

    def test_top2_and_top3_are_different(self):
        m=compute_metrics(['logistics'],['chitchat'],[.8],[['chitchat','return_consult','logistics']])
        self.assertEqual(m['top2_accuracy'],0)
        self.assertEqual(m['top3_accuracy'],1)

    def test_no_accepted_samples_not_zero_accuracy(self):
        m=compute_metrics(['logistics'],['logistics'],[.1],threshold=.9)
        self.assertEqual(m['confidence']['locked_threshold']['accepted_count'],0)
        self.assertIsNone(m['confidence']['locked_threshold']['accuracy_above'])
        self.assertIsNone(m['confidence']['locked_threshold']['accuracy_ci95'])

    def test_unequal_lengths_rejected(self):
        with self.assertRaises(ValueError):
            compute_metrics(['logistics'],[],[.9])

    def test_nan_and_invalid_label_rejected(self):
        for confidence in (math.nan,math.inf,-.1,1.1):
            with self.assertRaises(ValueError):
                compute_metrics(['logistics'],['logistics'],[confidence])
        with self.assertRaises(ValueError):
            compute_metrics(['logistics'],['unknown'],[.9])

    def test_calibration_detects_confident_mistake(self):
        probs={label:0. for label in LABELS}
        probs['chitchat']=1.
        m=compute_metrics(['logistics'],['chitchat'],[1.],probabilities=[probs])
        self.assertEqual(m['calibration']['ece_10'],1.)
        self.assertEqual(m['calibration']['brier_multiclass'],2.)

    def test_probability_contract(self):
        with self.assertRaises(ValueError):
            compute_metrics(['logistics'],['logistics'],[.9],probabilities=[{'logistics':.9}])

    def test_perfect_confidence_calibration(self):
        probs={label:float(label=='logistics') for label in LABELS}
        m=compute_metrics(['logistics'],['logistics'],[1.],probabilities=[probs])
        self.assertEqual(m['calibration']['brier_multiclass'],0.)
        self.assertEqual(m['calibration']['ece_10'],0.)

    def test_small_sample_uncertainty(self):
        m=compute_metrics(['transfer_human']*15,['transfer_human']*15,[.9]*15)
        self.assertLess(m['per_class']['transfer_human']['recall_ci95'][0],.8)

    def test_system_route_needs_correct_intent(self):
        gold=[dict(id='A',text='到哪了',expected_action='route',expected_label='logistics',scenario='context')]
        m=compute_system_metrics(gold,[dict(id='A',action='route',intent='refund_progress')])
        self.assertEqual(m['action_accuracy'],1.)
        self.assertEqual(m['end_to_end_accuracy'],0.)

    def test_system_false_accept(self):
        gold=[dict(id='A',text='发票',expected_action='fallback',expected_label=None,scenario='out_of_scope')]
        m=compute_system_metrics(gold,[dict(id='A',action='route',intent='chitchat')])
        self.assertEqual(m['groups']['out_of_scope']['false_accept_rate'],1.)

    def test_missing_and_duplicate_system_predictions(self):
        gold=[dict(id='A',expected_action='clarify',scenario='information_missing')]
        with self.assertRaises(ValueError):
            compute_system_metrics(gold,[])
        with self.assertRaises(ValueError):
            compute_system_metrics(gold,[dict(id='B',action='clarify')])

    def test_cross_split_paraphrase_normalization(self):
        with self.assertRaises(ValueError):
            assert_disjoint(dict(train=[dict(text='退款 到账？')],test=[dict(text='退款到账!')]))

    def test_group_split_leakage(self):
        with self.assertRaises(ValueError):
            assert_disjoint(dict(train=[dict(text='短句',group_id='same')],test=[dict(text='较长改写句',group_id='same')]))

    def test_report_counter_does_not_overwrite(self):
        with tempfile.TemporaryDirectory() as folder:
            first,n=reserve_report(folder,'2026-11-17')
            first.write_text('preserve',encoding='utf-8')
            second,k=reserve_report(folder,'2026-11-17')
            self.assertEqual((n,k),(1,2))
            self.assertEqual(first.read_text(encoding='utf-8'),'preserve')
            self.assertNotEqual(first,second)

    def test_system_gold_cannot_masquerade_as_chitchat(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'bad.jsonl'
            path.write_text('{"id":"X","text":"发票怎么开","expected_action":"fallback","expected_label":"chitchat"}\n',encoding='utf-8')
            with self.assertRaises(ValueError):
                load_records(path,system=True)

    def test_canonical_markdown_reads_gold_and_escaped_pipe(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'intent_test.md'
            path.write_text('<!-- intent-classifier:start -->\n| ID | 意图 | 测试分组 | 场景 | 变体组 | 用户输入 |\n|---|---|---|---|---|---|\n| X | `logistics` | core | 单意图 | G | 运单\\|查轨迹 |\n<!-- intent-classifier:end -->\n',encoding='utf-8')
            rows=load_records(path)
            self.assertEqual(rows[0]['text'],'运单|查轨迹')
            self.assertEqual(rows[0]['label'],'logistics')

    def test_unmarked_markdown_is_not_silently_empty(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'bad.md'
            path.write_text('普通文本，不是样本表',encoding='utf-8')
            with self.assertRaises(ValueError):
                load_records(path)

if __name__=='__main__':
    unittest.main()
