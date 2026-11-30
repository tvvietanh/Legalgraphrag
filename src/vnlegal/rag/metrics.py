"""Transparent lexical proxies and ranked retrieval metrics, not legal grading."""
from collections import Counter
import math
import re
import statistics
import unicodedata


def normalize(text):
    text = re.sub('<[^>]+>', ' ', text)
    return ' '.join(re.findall(r'\w+', unicodedata.normalize('NFC', text).casefold()))


def answer_scores(answer, golds):
    a = normalize(answer)
    values = []
    for gold in golds:
        g = normalize(gold)
        ac, gc = Counter(a.split()), Counter(g.split())
        common = sum((ac & gc).values())
        f1 = 2 * common / (sum(ac.values()) + sum(gc.values())) if ac or gc else 1.0
        values.append((float(a == g), f1))
    return dict(exact_match=max(v[0] for v in values), token_f1=max(v[1] for v in values)) if values else dict(exact_match=None, token_f1=None)


def retrieval_scores(ranked_sources, gold_sources, ks=(1, 3, 5)):
    ranked = list(dict.fromkeys(ranked_sources))
    gold = set(gold_sources)
    if not gold:
        return {**{f'recall@{k}': None for k in ks}, 'mrr': None, 'ndcg@5': None}
    result = {f'recall@{k}': len(set(ranked[:k]) & gold) / len(gold) for k in ks}
    result['mrr'] = next((1 / (i + 1) for i, sid in enumerate(ranked) if sid in gold), 0.0)
    dcg = sum(1 / math.log2(i + 2) for i, sid in enumerate(ranked[:5]) if sid in gold)
    ideal = sum(1 / math.log2(i + 2) for i in range(min(5, len(gold))))
    result['ndcg@5'] = dcg / ideal
    return result


def distribution(values):
    if not values:
        return None
    values = sorted(values)
    def quantile(p):
        x = (len(values) - 1) * p
        a, b = math.floor(x), math.ceil(x)
        return values[a] + (values[b] - values[a]) * (x - a)
    return dict(n=len(values), mean=statistics.mean(values), median=statistics.median(values),
                stddev=statistics.stdev(values) if len(values) > 1 else 0,
                p95=quantile(.95), minimum=values[0], maximum=values[-1])


def report(rows):
    systems = {}
    for variant in sorted({r['variant'] for r in rows}):
        records = [r for r in rows if r['variant'] == variant]
        measured = [r for r in records if r['status'] in ('completed', 'insufficient_evidence', 'retrieval_only')]
        names = sorted({name for r in measured for name in r.get('metrics', {})})
        systems[variant] = dict(total=len(records), statuses=dict(Counter(r['status'] for r in records)),
            metrics={name: dict(mean=statistics.mean(values), n=len(values)) if
                     (values := [r['metrics'][name] for r in measured if r.get('metrics', {}).get(name) is not None])
                     else dict(mean=None, n=0) for name in names},
            seconds=distribution([r['seconds'] for r in measured]),
            billed_tokens=sum(r.get('billed_tokens', 0) for r in records),
            model_calls=sum(r.get('model_calls', 0) for r in records))
    return dict(schema_version='vnlegal.rag-report.v1', systems=systems,
        limitations=['Token F1/EM are lexical QA proxies, not legal correctness.',
                     'Citation-ID validity is not semantic support; human review is required.',
                     'Scores are conditional on measured rows; statuses/coverage must be reported.',
                     'TF-IDF is lexical, not dense embedding; restricted corpus scores are pilot-only.'])
