"""Select a hand-authored design precedent from the task's training examples."""
from collections import Counter
import json
import math
import re
from functools import lru_cache
from pathlib import Path


COMMON = set("the and are for from into with without beside below above between before after under "
             "that this their each one keep place put use add give show include suggest want need "
             "should would could page interface visitor visitor's".split())


@lru_cache(maxsize=1)
def examples():
    path = Path(__file__).with_name("training") / "train.jsonl"
    return [json.loads(line)["messages"] for line in path.read_text().splitlines()]


def terms(text):
    return {word.rstrip("s") for word in re.findall(r"[a-z0-9]+", text.lower()) if len(word) > 2 and word not in COMMON}


def select(task, brief):
    prefix = f"Interface {task}\n"
    candidates = [(row[0]["content"][len(prefix):], row[1]["content"])
                  for row in examples() if row[0]["content"].startswith(prefix)]
    query = terms(brief)
    documents = [terms(source + " " + advice) for source, advice in candidates]
    counts = Counter(term for document in documents for term in document)
    weights = {term: math.log((1 + len(documents)) / (1 + count)) for term, count in counts.items()}
    scores = [sum(weights[term] for term in query & document) for document in documents]
    best = max(range(len(scores)), key=scores.__getitem__)
    if len(query & documents[best]) < 2 or scores[best] < 1.5:
        return None
    source, advice = candidates[best]
    return {"brief": source, "example": advice}
