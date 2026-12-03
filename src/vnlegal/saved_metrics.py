"""Arithmetic-only metrics over saved text and source identifiers; no inference."""
import re
import statistics
import unicodedata


def vi_tokens(text):
    """Accent-preserving syllable/surface tokens, not Vietnamese word segmentation."""
    return re.findall(r'\w+', unicodedata.normalize('NFC', text).casefold())


def canonical_sources(context, qrel_level, documents):
    if qrel_level not in ('article', 'document'):
        raise ValueError('Unknown qrel level')
    ranked = []
    for chunk in context:
        sid = chunk['source_id']
        if sid not in documents:
            raise ValueError('Unknown saved source: ' + sid)
        document = documents[sid].get('document_id')
        if qrel_level == 'document' and document:
            sid = 'document:' + ' '.join(unicodedata.normalize('NFC', document).casefold().split())
        if sid not in ranked:
            ranked.append(sid)
    return ranked


def harmonic(precision, recall):
    return 2 * precision * recall / (precision + recall) if precision + recall else 0.0


def retrieval_metrics(ranked, gold, ks=(1, 3, 5)):
    ranked = list(dict.fromkeys(ranked)); gold = set(gold)
    if not gold:
        raise ValueError('Missing gold sources; do not silently assign zero')
    if len(ranked) > 5:
        raise ValueError('This protocol covers only saved contexts of at most five sources')
    hits = len(set(ranked) & gold)
    p = hits / len(ranked) if ranked else 0.0
    r = hits / len(gold)
    result = dict(precision_context=p, recall_context=r, f1_context=harmonic(p, r),
                  mrr_saved_context=next((1/(i+1) for i, sid in enumerate(ranked) if sid in gold), 0.0))
    for k in ks:
        if type(k) is not int or k <= 0:
            raise ValueError('Positive integer cutoff required')
        hits = len(set(ranked[:k]) & gold)
        p, r = hits/k, hits/len(gold)
        result.update({f'precision@{k}': p, f'recall@{k}': r, f'f1@{k}': harmonic(p, r)})
    return result


def lcs_length(left, right):
    """Exact LCS with two DP rows and O(min(lengths)) memory."""
    if len(left) < len(right):
        left, right = right, left
    previous = [0] * (len(right) + 1)
    for token in left:
        current = [0]
        for j, other in enumerate(right):
            current.append(previous[j]+1 if token == other else max(previous[j+1], current[-1]))
        previous = current
    return previous[-1]


def rouge_l(hypothesis, reference):
    if not hypothesis or not reference:
        return dict(rouge_l_precision=0.0, rouge_l_recall=0.0, rouge_l_f1=0.0)
    common = lcs_length(hypothesis, reference)
    p, r = common/len(hypothesis), common/len(reference)
    return dict(rouge_l_precision=p, rouge_l_recall=r, rouge_l_f1=harmonic(p, r))


class IdentityStemmer:
    def stem(self, token):
        return token


class EmptyWordNet:
    def synsets(self, token):
        return []


def meteor_exact_vi(hypothesis, reference):
    import nltk
    if nltk.__version__ != '3.9.4':
        raise RuntimeError('This evaluation pins nltk==3.9.4; no automatic installation or fallback')
    from nltk.translate.meteor_score import single_meteor_score
    if not hypothesis or not reference:
        return 0.0
    return single_meteor_score(reference, hypothesis, preprocess=lambda s: s,
        stemmer=IdentityStemmer(), wordnet=EmptyWordNet(), alpha=0.9, beta=3.0, gamma=0.5)


def answer_metrics(answer, references):
    if not references or any(not vi_tokens(r) for r in references):
        raise ValueError('Missing or empty reference answer')
    hyp = vi_tokens(answer)
    refs = [vi_tokens(r) for r in references]
    rouge = max((rouge_l(hyp, ref) for ref in refs), key=lambda x: x['rouge_l_f1'])
    return dict(rouge, meteor_exact_vi=max(meteor_exact_vi(hyp, ref) for ref in refs))


def summarize(rows):
    result = {}
    for variant in sorted({r['variant'] for r in rows}):
        group = [r for r in rows if r['variant'] == variant]
        names = sorted({name for row in group for name in row['metrics']})
        result[variant] = {'total': len(group), 'metrics': {name: {
            'n': len(values), 'mean': statistics.mean(values)}
            for name in names if (values := [r['metrics'][name] for r in group if name in r['metrics']])}}
    return result


def paired_ci(left, right, *, seed=20261203, samples=10000):
    import numpy as np
    values = [left[k]-right[k] for k in sorted(left.keys() & right.keys())]
    if not values:
        return dict(n=0, mean=None, ci95=None)
    if samples < 100:
        raise ValueError('At least 100 bootstrap samples required')
    array = np.asarray(values, dtype=np.float64)
    rng = np.random.default_rng(seed); draws = []
    for offset in range(0, samples, 250):
        idx = rng.integers(0, len(values), size=(min(250, samples-offset), len(values)))
        draws.extend(array[idx].mean(axis=1).tolist())
    draws.sort()
    return dict(n=len(values), mean=statistics.mean(values), ci95=[draws[int(.025*samples)], draws[int(.975*samples)]])
