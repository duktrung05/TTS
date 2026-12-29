"""Sparse Vietnamese term vectors shared by extractive summary and retrieval."""
from collections import Counter
import math
import re
import unicodedata

STOP = set("là và với của thì có ở đã sẽ các những cho gì nào ai trong cuộc họp về được này đó hãy tôi hỏi không".split())


def embed(text):
    words = re.findall(r"[^\W_]+", unicodedata.normalize("NFC", text).casefold())
    return Counter(w for w in words if w not in STOP)


def rank(query, documents):
    """Cosine similarity with corpus IDF, returning only positive matches."""
    counts = [embed(doc) for doc in documents]
    frequency = Counter(word for count in counts for word in count)
    idf = {w: 1 + math.log((len(counts) + 1) / (n + 1)) for w, n in frequency.items()}

    def vector(count):
        weights = {w: n * idf.get(w, 1) for w, n in count.items()}
        norm = math.sqrt(sum(v * v for v in weights.values())) or 1
        return {w: v / norm for w, v in weights.items()}

    question = vector(embed(query))
    scores = []
    for i, count in enumerate(counts):
        score = sum(question.get(w, 0) * v for w, v in vector(count).items())
        if score > 0:
            scores.append((score, i))
    return [i for _, i in sorted(scores, key=lambda item: -item[0])]
