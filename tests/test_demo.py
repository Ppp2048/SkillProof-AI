import unittest
from skillproof.demo import ASSESSMENTS, PROFILE, assess_demo, extract_demo, citation

class DemoTests(unittest.TestCase):
    def test_extract_claims_have_exact_offsets(self):
        result = extract_demo(PROFILE)
        for records in result['sections'].values():
            for record in records:
                ref = record['evidence']
                self.assertEqual(PROFILE[ref['start']:ref['end']], ref['quote'])
                self.assertEqual(ref['source_path'], '/text')

    def test_changed_input_is_rejected(self):
        with self.assertRaises(ValueError): extract_demo(PROFILE + ' Java')
        with self.assertRaises(ValueError): assess_demo('supported', 'Python', 'different evidence')
        with self.assertRaises(ValueError): citation('one two', 'missing')

    def test_all_four_assessment_examples_are_source_bound(self):
        self.assertEqual(len(ASSESSMENTS), 4)
        for label, (skill, evidence, _) in ASSESSMENTS.items():
            result = assess_demo(label, skill, evidence)
            self.assertEqual(result['evidence_category'], label)
            ref = result['evidence']
            self.assertEqual(evidence[ref['start']:ref['end']], ref['quote'])
