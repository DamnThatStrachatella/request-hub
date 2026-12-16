"""Bounded research/review/synthesis protocol with explicit partial outcomes."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Answer:
    text: str
    sources: tuple[str, ...]


def valid_answer(value):
    return (
        isinstance(value, Answer)
        and isinstance(value.text, str)
        and 0 < len(value.text) <= 12000
        and isinstance(value.sources, tuple)
        and 0 < len(value.sources) <= 20
        and all(isinstance(s, str) and 0 < len(s) <= 500 for s in value.sources)
    )


class Council:
    """Callables are trusted adapters; this class does not sandbox or time them out."""

    def __init__(self, researchers, reviewer, synthesizer, max_calls=7):
        if not 1 <= len(researchers) <= 3 or type(max_calls) is not int or not 1 <= max_calls <= 7:
            raise ValueError("one to three researchers and a 1..7 call budget are required")
        self.researchers = dict(researchers)
        self.reviewer, self.synthesizer = reviewer, synthesizer
        self.max_calls, self.calls = max_calls, 0

    def _call(self, fn, *args):
        if self.calls >= self.max_calls:
            raise RuntimeError("call budget exhausted")
        self.calls += 1
        return fn(*args)

    def run(self, question, *, public=False):
        if not isinstance(question, str) or not 0 < len(question.strip()) <= 2000:
            raise ValueError("a bounded question is required")
        result = dict(state="blocked", answers={}, failures=[], ranking={}, synthesis=None, calls=0)
        if public is not True:
            return result
        before = self.calls
        answers = {}
        for name, researcher in self.researchers.items():
            if self.calls >= self.max_calls:
                result["failures"].append(dict(stage="research", agent=name, reason="budget"))
                continue
            try:
                answer = self._call(researcher, question)
                if not valid_answer(answer):
                    raise ValueError("invalid answer contract")
                answers[name] = answer
            except (ValueError, RuntimeError, TimeoutError, OSError):
                result["failures"].append(dict(stage="research", agent=name, reason="failed"))
        result["answers"] = answers
        if not answers:
            result.update(state="failed", calls=self.calls - before)
            return result
        if len(answers) == 1:
            result.update(state="single_opinion", calls=self.calls - before)
            return result
        names = list(answers)
        votes = {name: [] for name in names}
        if len(answers) >= 3:
            for i, own_name in enumerate(names):
                if self.calls + 1 >= self.max_calls:
                    break
                other_names = names[i + 1 :] + names[:i]
                labels = {chr(65 + j): name for j, name in enumerate(other_names)}
                visible = {label: answers[name] for label, name in labels.items()}
                try:
                    ranks = self._call(self.reviewer, question, own_name, visible)
                    if (
                        not isinstance(ranks, list)
                        or len(ranks) != len(labels)
                        or any(not isinstance(label, str) for label in ranks)
                        or set(ranks) != set(labels)
                    ):
                        raise ValueError("review must rank each supplied label once")
                    for rank, label in enumerate(ranks, 1):
                        votes[labels[label]].append(rank)
                except (ValueError, RuntimeError, TimeoutError, OSError):
                    result["failures"].append(dict(stage="review", agent=own_name, reason="failed"))
        result["ranking"] = {name: sum(v) / len(v) for name, v in votes.items() if len(v) >= 2}
        if self.calls < self.max_calls:
            try:
                synthesis = self._call(
                    self.synthesizer, question, dict(answers), dict(result["ranking"])
                )
                allowed = {source for answer in answers.values() for source in answer.sources}
                if not valid_answer(synthesis) or not set(synthesis.sources) <= allowed:
                    raise ValueError("synthesis introduced an unknown source")
                result["synthesis"] = synthesis
            except (ValueError, RuntimeError, TimeoutError, OSError):
                result["failures"].append(dict(stage="synthesis", reason="failed"))
        else:
            result["failures"].append(dict(stage="synthesis", reason="budget"))
        result.update(
            state="complete" if result["synthesis"] else "partial", calls=self.calls - before
        )
        return result
