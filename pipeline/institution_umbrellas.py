"""Reviewed units credited to the universities that own them, for the years they did.

Fields opt in through `institution_umbrellas` in data/fields.json.
"""

import hashlib
import json
import re
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path


ID = re.compile(r'https://openalex\.org/I[0-9]+\Z')
RELEASE_ARTIFACT = 'institution-umbrellas.json'


@dataclass(frozen=True)
class University:
    id: str
    name: str
    country: str


@dataclass(frozen=True)
class Rule:
    start: int
    end: int
    targets: tuple[University, ...]


class Umbrellas:
    def __init__(self, path):
        raw = Path(path).read_bytes()
        self.sha256 = hashlib.sha256(raw).hexdigest()
        document = json.loads(raw)
        if document['schema_version'] != 2:
            raise ValueError('Expected version 2 umbrella decisions')
        self.rules = defaultdict(list)
        self.years = (document['from_year'], document['to_year'])
        for decision in document['decisions']:
            unit = decision['unit_id']
            start, end = decision['from_year'], decision['to_year']
            targets = tuple(University(**target) for target in decision['targets'])
            if not ID.fullmatch(unit) or not self.years[0] <= start <= end <= self.years[1]:
                raise ValueError(f'Invalid umbrella interval for {unit}')
            if len({target.id for target in targets}) != len(targets):
                raise ValueError(f'Duplicate umbrella targets for {unit}')
            for target in targets:
                if (not ID.fullmatch(target.id) or target.id == unit or not target.name.strip()
                        or not re.fullmatch('[A-Z]{2}', target.country)):
                    raise ValueError(f'Invalid umbrella target for {unit}: {target}')
            if any(start <= rule.end and rule.start <= end for rule in self.rules[unit]):
                raise ValueError(f'Overlapping umbrella intervals for {unit}')
            self.rules[unit].append(Rule(start, end, targets))

    def targets(self, unit, year):
        for rule in self.rules.get(unit, ()):
            if rule.start <= year <= rule.end:
                return rule.targets
        return None

    def universities(self):
        """Every university that receives a unit's credit, by ID."""
        return {target.id: target for rules in self.rules.values() for rule in rules for target in rule.targets}
