"""Genetic search harness (file 14 §7, IM-05). Harness only: no GA strategy is built.

A population search over a declared gene space. Fitness is the caller's (in the intended
use, in-sample net daily Sharpe, see ``sharpe_fitness``). Fixed seed, so a run repeats
exactly. Every distinct chromosome evaluated is passed to ``record`` (the trial ledger:
GA fitness is an in-sample trial, so it is written with context ``wfa_is``). A run makes
at most 500 evaluations; the 501st is refused.
"""
from __future__ import annotations

import random
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Sequence, Tuple

MAX_EVALUATIONS = 500


class EvaluationLimit(RuntimeError):
    """The run has used all its evaluations."""


@dataclass(frozen=True)
class GeneSpace:
    genes: Dict[str, Tuple]            # gene name -> allowed values

    def __post_init__(self):
        if not self.genes or any(len(v) == 0 for v in self.genes.values()):
            raise ValueError("every gene needs at least one allowed value")

    @property
    def names(self) -> List[str]:
        return sorted(self.genes)

    def size(self) -> int:
        out = 1
        for values in self.genes.values():
            out *= len(values)
        return out


@dataclass
class GaResult:
    best: dict
    best_score: float
    evaluations: int
    generations: int
    history: List[float] = field(default_factory=list)    # best score after each generation


class GeneticSearch:
    def __init__(self, space: GeneSpace, fitness: Callable[[dict], float], *, seed: int,
                 population: int = 20, generations: int = 30, elite: int = 2, tournament: int = 3,
                 mutation: float = 0.1, record: Optional[Callable[[dict, float], None]] = None,
                 max_evaluations: int = MAX_EVALUATIONS):
        if not 1 <= max_evaluations <= MAX_EVALUATIONS:
            raise ValueError(f"max_evaluations must be between 1 and {MAX_EVALUATIONS}")
        if population < 2 or not 0 <= elite < population or tournament < 1 or not 0 <= mutation <= 1:
            raise ValueError("invalid GA settings")
        self.space, self.fitness, self.record = space, fitness, record
        self.population, self.generations, self.elite = population, generations, elite
        self.tournament, self.mutation, self.max_evaluations = tournament, mutation, max_evaluations
        self.rng = random.Random(seed)
        self.scores: Dict[tuple, float] = {}

    @property
    def evaluations(self) -> int:
        return len(self.scores)

    def _key(self, chromosome: dict) -> tuple:
        return tuple(chromosome[name] for name in self.space.names)

    def evaluate(self, chromosome: dict) -> float:
        """Score a chromosome. A repeat is answered from memory and is not a new evaluation."""
        key = self._key(chromosome)
        if key in self.scores:
            return self.scores[key]
        if self.evaluations >= self.max_evaluations:
            raise EvaluationLimit(f"evaluation {self.evaluations + 1} refused (limit {self.max_evaluations})")
        score = float(self.fitness(dict(chromosome)))
        self.scores[key] = score
        if self.record:
            self.record(dict(chromosome), score)
        return score

    def _random(self) -> dict:
        return {name: self.rng.choice(self.space.genes[name]) for name in self.space.names}

    def _pick(self, scored: Sequence[Tuple[float, dict]]) -> dict:
        return max(self.rng.sample(list(scored), min(self.tournament, len(scored))), key=lambda x: x[0])[1]

    def _child(self, a: dict, b: dict) -> dict:
        child = {name: (a if self.rng.random() < 0.5 else b)[name] for name in self.space.names}
        for name in self.space.names:
            if self.rng.random() < self.mutation:
                child[name] = self.rng.choice(self.space.genes[name])
        return child

    def run(self) -> GaResult:
        people = [self._random() for _ in range(self.population)]
        history, done = [], 0
        try:
            for _ in range(self.generations):
                scored = [(self.evaluate(c), c) for c in people]
                scored.sort(key=lambda x: (-x[0], self._key(x[1])))
                history.append(scored[0][0])
                done += 1
                if self.evaluations >= min(self.max_evaluations, self.space.size()):
                    break
                people = [c for _, c in scored[:self.elite]]
                while len(people) < self.population:
                    people.append(self._child(self._pick(scored), self._pick(scored)))
        except EvaluationLimit:
            pass
        best = sorted(self.scores.items(), key=lambda kv: (-kv[1], kv[0]))[0]
        return GaResult(dict(zip(self.space.names, best[0])), best[1], self.evaluations, done, history)


def sharpe_fitness(strategy: str, bars, exchange: str, timeframe: str, start, end, cost,
                   intrabar=None) -> Callable[[dict], float]:
    """In-sample net daily Sharpe of ``strategy`` with the chromosome as its parameters."""
    from strategies.signals.registry import SIGNAL_REGISTRY
    from validation.runner import run_params, sharpe_of

    meta = SIGNAL_REGISTRY[strategy]
    return lambda params: sharpe_of(run_params(meta, bars, params, exchange, timeframe, start, end, cost,
                                               intrabar=intrabar), exchange)


def ledger_recorder(session, *, strategy: str, symbol: str, exchange: str, timeframe: str,
                    validation_id: Optional[str] = None) -> Callable[[dict, float], None]:
    from validation.ledger import record_trial

    def record(params: dict, score: float) -> None:
        record_trial(session, strategy=strategy, symbol=symbol, exchange=exchange, timeframe=timeframe,
                     params=params, context="wfa_is", sharpe_net=score, validation_id=validation_id)
    return record
