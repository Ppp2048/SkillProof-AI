"""Hosted Task B interface with explicit evidence and strict output validation.

The selected hosted baseline measures agreement with one reviewer; this module
does not claim to verify candidate ability, identity, or factual truth.
"""
from __future__ import annotations
import json
from typing import Any,Callable

MODEL='qwen3.8-27b'
LABELS=frozenset({'mention_only','supported','strongly_demonstrated','abstain_insufficient_evidence'})
TEMPLATE=('Assess the claimed skill using only the evidence. mention_only: interpretable claim without meaningful attributable application. supported: concrete attributable application. strongly_demonstrated: specific contribution and substantive detail plus a relevant outcome or second distinct substantive application. abstain_insufficient_evidence: evidence cannot be interpreted dependably. Do not infer proficiency or invent facts. Return exactly one JSON object with only case_id and evidence_category; no markdown.\ncase_id: {case_id}\nclaimed_skill: {skill}\ncandidate_evidence:\n{evidence}')

class HostedAssessmentError(ValueError):
 """The hosted model failed the output contract."""

def make_prompt(case_id:str,skill:str,evidence:str)->str:
 if not all(isinstance(x,str) and x.strip() for x in (case_id,skill,evidence)):
  raise ValueError('case_id, skill, and evidence must be non-empty strings')
 return TEMPLATE.format(case_id=case_id,skill=skill,evidence=evidence)

def parse_response(content:str,case_id:str)->dict[str,str]:
 try:obj=json.loads(content)
 except (TypeError,ValueError) as exc:raise HostedAssessmentError('Response is not strict JSON') from exc
 if not isinstance(obj,dict) or set(obj)!={'case_id','evidence_category'}:raise HostedAssessmentError('Response keys differ from contract')
 if obj['case_id']!=case_id or obj['evidence_category'] not in LABELS:raise HostedAssessmentError('Response identity or category is invalid')
 return obj

def assess(client:Any,*,case_id:str,skill:str,evidence:str)->dict[str,Any]:
 """Submit one explicit profile-evidence request through an initialized SDK client.

 Caller is responsible for rights, consent, retention, and provider costs.
 """
 response=client.chat.completions.create(model=MODEL,messages=[{'role':'user','content':make_prompt(case_id,skill,evidence)}],reasoning_effort='low',max_completion_tokens=2048,temperature=0,response_format={'type':'json_object'},store=False,stream=False)
 if not response.choices:raise HostedAssessmentError('Provider returned no choices')
 choice=response.choices[0]
 if choice.finish_reason!='stop':raise HostedAssessmentError('Provider response was incomplete')
 result=parse_response(choice.message.content or '',case_id)
 return {'case_id':result['case_id'],'evidence_category':result['evidence_category'],'model':MODEL,'provider_response_id':response.id,'interpretation':'evidence assessment; not proof of skill or factual truth'}

def extract(client:Any,*,prompt:str,verify:Callable[[dict[str,Any]],bool])->dict[str,Any]:
 """Run a frozen extraction prompt and require a caller-supplied source verifier.

 The verifier must bind the response to the actual input and check every source
 pointer, quote, offset, and contract rule. No extraction is returned on failure.
 """
 if not isinstance(prompt,str) or not prompt.strip() or not callable(verify):raise ValueError('Prompt and source verifier are required')
 response=client.chat.completions.create(model=MODEL,messages=[{'role':'user','content':prompt}],reasoning_effort='low',max_completion_tokens=8192,temperature=0,response_format={'type':'json_object'},store=False,stream=False)
 if not response.choices or response.choices[0].finish_reason!='stop':raise HostedAssessmentError('Provider response was incomplete')
 try:output=json.loads(response.choices[0].message.content or '')
 except (ValueError,TypeError) as exc:raise HostedAssessmentError('Extraction is not strict JSON') from exc
 if not isinstance(output,dict) or verify(output) is not True:raise HostedAssessmentError('Source verification failed')
 return {'output':output,'model':MODEL,'provider_response_id':response.id,'verification':'caller-supplied source verifier'}
