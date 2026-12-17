"""Offline fictional examples for demonstrating evidence traces, not model inference."""
from __future__ import annotations

PROFILE = ("Skills: Python, SQL.\n"
           "Work: Built Python reports for a small inventory team.\n"
           "Education: BSc Computer Science, Northstar College.\n"
           "Certification: Cloud Fundamentals, 2024.")
ASSESSMENTS = {
    'mention_only': ('SQL', 'Skills: SQL.', 'The source names SQL but gives no application.'),
    'supported': ('Python', 'Built Python reports for an inventory team.', 'A specific application is described.'),
    'strongly_demonstrated': ('Python', 'Built a Python reporting pipeline that reduced processing time by 30%.', 'The source describes an application and a stated outcome.'),
    'abstain_insufficient_evidence': ('Kubernetes', 'The profile provides no information about Kubernetes.', 'There is not enough evidence to assess the claim.'),
}

def citation(text: str, quote: str) -> dict:
    start = text.find(quote)
    if start < 0 or text.count(quote) != 1:
        raise ValueError('Evidence quotation must occur exactly once in the source')
    return {'source_path': '/text', 'quote': quote, 'start': start, 'end': start + len(quote)}

def extract_demo(text: str) -> dict:
    if text != PROFILE:
        raise ValueError('Demo extraction only supports the unchanged fictional example.')
    sections = {
        'skills': [('Python', 'Python'), ('SQL', 'SQL')],
        'employment': [('Inventory reporting', 'Built Python reports for a small inventory team.')],
        'education': [('BSc Computer Science', 'BSc Computer Science, Northstar College.')],
        'certifications': [('Cloud Fundamentals', 'Cloud Fundamentals, 2024.')],
    }
    # The skill Python occurs twice. Select the exact occurrence in the Skills line.
    out = {}
    for section, items in sections.items():
        out[section] = []
        for value, quote in items:
            if section == 'skills':
                start = text.index(quote)
                source = {'source_path': '/text', 'quote': quote, 'start': start, 'end': start + len(quote)}
            else:
                source = citation(text, quote)
            if text[source['start']:source['end']] != source['quote']:
                raise ValueError('Source verification failed')
            out[section].append({'value': value, 'evidence': source})
    return {'mode': 'fictional_fixture', 'sections': out, 'missing_information': 'Unstated fields are not inferred.'}

def assess_demo(label: str, skill: str, evidence: str) -> dict:
    expected = ASSESSMENTS.get(label)
    if expected is None or (skill, evidence) != expected[:2]:
        raise ValueError('Demo assessment only supports an unchanged fictional example.')
    return {'mode': 'fictional_fixture', 'evidence_category': label, 'rationale': expected[2],
            'evidence': citation(evidence, evidence)}
