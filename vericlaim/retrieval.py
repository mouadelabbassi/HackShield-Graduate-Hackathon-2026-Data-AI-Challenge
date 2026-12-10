import math
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass


STOP_WORDS = set((
    "a an and as at be by does for from has how in is it of on or that the to was what when which with "
    "au aux avec ce ces dans de des du en et il la le les ou par pour quand que quel quelle qui sur un une"
).split())


@dataclass(frozen=True)
class Match:
    clause_id: str
    score: float


def tokens(text: str) -> list[str]:
    ascii_like = "".join(
        char for char in unicodedata.normalize("NFKD", text.casefold()) if not unicodedata.combining(char)
    )
    return [word for word in re.findall(r"[^\W_]+", ascii_like) if word not in STOP_WORDS]


def rank_lexical(query: str, passages: dict[str, str]) -> list[Match]:
    if not passages:
        return []
    terms = set(tokens(query))
    counts = {key: Counter(tokens(text)) for key, text in passages.items()}
    lengths = {key: sum(words.values()) for key, words in counts.items()}
    average = sum(lengths.values()) / len(lengths) or 1.0
    idf = {}
    for term in sorted(terms):
        frequency = sum(term in words for words in counts.values())
        idf[term] = math.log1p((len(counts) - frequency + 0.5) / (frequency + 0.5))
    matches = []
    for key, words in counts.items():
        length_factor = 1.5 * (0.25 + 0.75 * lengths[key] / average)
        score = sum(weight * words[term] * 2.5 / (words[term] + length_factor) for term, weight in idf.items())
        if score > 0:
            matches.append(Match(key, score))
    return sorted(matches, key=lambda hit: (-hit.score, hit.clause_id))


def fuse_ranks(*rankings: list[Match]) -> list[Match]:
    scores: dict[str, float] = {}
    for ranking in rankings:
        for rank, hit in enumerate(ranking, start=1):
            scores[hit.clause_id] = scores.get(hit.clause_id, 0.0) + 1 / (60 + rank)
    return sorted((Match(key, score) for key, score in scores.items()), key=lambda hit: (-hit.score, hit.clause_id))
