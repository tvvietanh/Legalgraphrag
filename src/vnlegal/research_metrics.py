"""Explicit denominators for research QA; automatic judgments are not legal review."""
from collections import Counter
import statistics

from .rag.metrics import answer_scores, retrieval_scores


def ratio(numerator, denominator):
    return numerator / denominator if denominator else None


def retrieval_metrics(ranked, gold, level):
    scores = retrieval_scores(ranked, gold)
    scores['all_gold_in_context'] = float(set(gold) <= set(ranked)) if gold else None
    return {level + '_' + k: v for k, v in scores.items()}


def semantic_metrics(claims, verdicts, reference_count):
    """Verdicts contain one decision per atomic claim, never a free-form score."""
    if len(claims) != len(verdicts):
        raise ValueError('Missing claim verdicts')
    allowed = {'supported', 'contradicted', 'unknown'}
    supported, correct, cited, covered = 0, 0, 0, set()
    contradictions, unsupported_premises, citation_hits, citation_total = 0, 0, 0, 0
    for claim, verdict in zip(claims, verdicts):
        if verdict['context'] not in allowed or verdict['reference'] not in allowed:
            raise ValueError('Unknown semantic verdict')
        refs = verdict['reference_ids']
        if (not isinstance(refs, list) or len(refs) != len(set(refs))
                or any(type(i) is not int or not 0 <= i < reference_count for i in refs)):
            raise ValueError('Unknown reference claim')
        if type(verdict['citation_supported']) is not bool or type(verdict['premises_supported']) is not bool:
            raise ValueError('Semantic verdict flags must be boolean')
        supported += verdict['context'] == 'supported'
        correct += verdict['reference'] == 'supported'
        contradictions += verdict['context'] == 'contradicted'
        unsupported_premises += not verdict['premises_supported']
        if verdict['citation_supported'] and verdict['context'] != 'supported':
            raise ValueError('Citation support contradicts context verdict')
        cited += bool(claim['citations']) and verdict['citation_supported']
        citation_verdicts = verdict['citation_verdicts']
        if (set(citation_verdicts) != set(claim['citations']) or
                any(type(v) is not bool for v in citation_verdicts.values())):
            raise ValueError('Missing citation support verdicts')
        citation_hits += sum(citation_verdicts.values())
        citation_total += len(citation_verdicts)
        if verdict['reference'] == 'supported':
            covered.update(refs)
    precision, recall = ratio(correct, len(claims)), ratio(len(covered), reference_count)
    return dict(claim_correctness_precision=precision, claim_correctness_recall=recall,
        claim_correctness_f1=(2*precision*recall/(precision+recall) if precision is not None and recall is not None and precision+recall else 0.)
            if precision is not None and recall is not None else None,
        faithfulness=ratio(supported,len(claims)), contradiction_rate=ratio(contradictions,len(claims)),
        citation_support_coverage=ratio(cited,len(claims)),
        citation_support_precision=ratio(citation_hits,citation_total),
        unsupported_premise_rate=ratio(unsupported_premises,len(claims)),
        judged_claims=len(claims), reference_claims=reference_count,
        legal_applicability_accuracy=None, temporal_accuracy=None)


def bootstrap_difference(left, right, *, seed=20261202, samples=10000):
    """Paired per-question differences; missing judgments are not filled with zero."""
    shared = sorted(left.keys() & right.keys())
    values = [left[k]-right[k] for k in shared if left[k] is not None and right[k] is not None]
    if not values:
        return dict(n=0, mean=None, ci95=None)
    import numpy as np
    rng = np.random.default_rng(seed)
    array = np.asarray(values, dtype=np.float64)
    draws = []
    for offset in range(0, samples, 250):
        indices = rng.integers(0, len(values), size=(min(250, samples-offset), len(values)))
        draws.extend(array[indices].mean(axis=1).tolist())
    draws.sort()
    return dict(n=len(values), mean=statistics.mean(values), ci95=[draws[int(.025*samples)],draws[int(.975*samples)]])


def summary(records):
    result = {}
    for variant in sorted({r['variant'] for r in records}):
        group = [r for r in records if r['variant'] == variant]
        names = {name for r in group for name in r.get('metrics',{})}
        metrics = {}
        for name in sorted(names):
            values = [r['metrics'][name] for r in group if r.get('metrics',{}).get(name) is not None]
            metrics[name] = dict(n=len(values), mean=statistics.mean(values) if values else None)
        result[variant] = dict(total=len(group), statuses=dict(Counter(r['status'] for r in group)), metrics=metrics,
            generation_calls=sum(r.get('generation_calls',0) for r in group),
            judge_calls=sum(r.get('judge_calls',0) for r in group),
            generation_replays=sum(r.get('generation_replays',0) for r in group),
            judge_replays=sum(r.get('judge_replays',0) for r in group),
            answer_coverage=ratio(sum(r['status']=='completed' for r in group),len(group)))
    return result


def judge_answer(question, answer, contexts, model):
    """Blind, cached local claim checking. Gold is confined to this evaluator."""
    reference_schema = dict(type='object',properties=dict(claims=dict(type='array',maxItems=12,
        items=dict(type='string',minLength=1))),required=['claims'],additionalProperties=False)
    reference = model.generate('reference_claim_extractor',dict(question=question['question'],
        reference_answers=question['gold_answers'],instruction='Tách đáp án tham chiếu thành tối đa 12 khẳng định nguyên tử. '
        'Giữ nguyên nghĩa, không thêm thông tin.'),reference_schema)['claims']
    if not answer['claims']:
        return dict(claim_correctness_precision=None,claim_correctness_recall=0. if reference else None,
                    claim_correctness_f1=0. if reference else None,faithfulness=None,
                    citation_support_precision=None,citation_support_coverage=None,contradiction_rate=None,
                    unsupported_premise_rate=None,judged_claims=0,reference_claims=len(reference),
                    legal_applicability_accuracy=None,temporal_accuracy=None), dict(reference=reference,verdicts=[])
    verdict_schema = judgment_schema(answer['claims'],len(reference))
    value = model.generate('blind_claim_checker',dict(question=question['question'],claims=answer['claims'],
        reference_claims=[dict(id=i,text=t) for i,t in enumerate(reference)],context=contexts,
        instruction='Chấm mỗi claim đúng một lần bằng khóa claim_0, claim_1,... theo thứ tự. '
        'context: có được nguồn hỗ trợ không; reference: có đúng theo '
        'tham chiếu không. citation_verdicts: ánh xạ MỌI citation ID của claim sang true/false về hỗ trợ nội dung. '
        'premises_supported=false nếu có giả định thêm. Không biết thì unknown. Không đánh giá pháp lý ngoài nguồn.'),
        verdict_schema,tokens=1536)
    verdicts=[value['verdicts']['claim_'+str(i)] for i in range(len(answer['claims']))]
    return semantic_metrics(answer['claims'],verdicts,len(reference)),dict(reference=reference,verdicts=verdicts)


def judgment_schema(claims,reference_count):
    """Bound every judgment and citation key before a local request is submitted."""
    verdicts={}
    for i,claim in enumerate(claims):
        properties=dict(context=dict(type='string',enum=['supported','contradicted','unknown']),
            reference=dict(type='string',enum=['supported','contradicted','unknown']),
            reference_ids=dict(type='array',items=dict(type='integer',minimum=0,maximum=max(0,reference_count-1)),
                uniqueItems=True,maxItems=reference_count),
            citation_supported=dict(type='boolean'),premises_supported=dict(type='boolean'),
            citation_verdicts=dict(type='object',properties={cid:dict(type='boolean') for cid in claim['citations']},
                required=list(claim['citations']),additionalProperties=False))
        verdicts['claim_'+str(i)]=dict(type='object',properties=properties,required=list(properties),additionalProperties=False)
    return dict(type='object',properties=dict(verdicts=dict(type='object',properties=verdicts,
        required=list(verdicts),additionalProperties=False)),required=['verdicts'],additionalProperties=False)
