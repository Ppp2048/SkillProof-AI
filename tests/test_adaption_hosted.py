import json,unittest
from types import SimpleNamespace
from skillproof.llm.adaption_hosted import HostedAssessmentError,assess,extract,make_prompt,parse_response

class HostedInterfaceTests(unittest.TestCase):
 def test_prompt_preserves_exact_evidence(self):
  evidence='Built Python tools.\nNo production deployment.'
  self.assertTrue(make_prompt('p_1','Python',evidence).endswith(evidence))
 def test_parser_rejects_wrong_identity_and_unapproved_fields(self):
  for x in [{'case_id':'other','evidence_category':'supported'},{'case_id':'p_1','evidence_category':'expert'},{'case_id':'p_1','evidence_category':'supported','proficiency':'high'}]:
   with self.assertRaises(HostedAssessmentError):parse_response(json.dumps(x),'p_1')
 def test_assessment_uses_fixed_configuration_and_checks_finish(self):
  class MockCompletions:
   def create(self,**kwargs):
    self.kwargs=kwargs
    return SimpleNamespace(id='r',choices=[SimpleNamespace(finish_reason='stop',message=SimpleNamespace(content='{"case_id":"p_1","evidence_category":"mention_only"}'))])
  api=MockCompletions();client=SimpleNamespace(chat=SimpleNamespace(completions=api))
  self.assertEqual(assess(client,case_id='p_1',skill='SQL',evidence='SQL')['evidence_category'],'mention_only')
  self.assertEqual(api.kwargs['model'],'qwen3.8-27b');self.assertFalse(api.kwargs['store'])
 def test_extraction_refuses_unverified_claims(self):
  class MockCompletions:
   def create(self,**kwargs):return SimpleNamespace(id='r',choices=[SimpleNamespace(finish_reason='stop',message=SimpleNamespace(content='{"value":"Python"}'))])
  client=SimpleNamespace(chat=SimpleNamespace(completions=MockCompletions()))
  with self.assertRaises(HostedAssessmentError):extract(client,prompt='fictional source',verify=lambda x:False)
  self.assertEqual(extract(client,prompt='fictional source',verify=lambda x:x=={'value':'Python'})['output']['value'],'Python')
if __name__=='__main__':unittest.main()
