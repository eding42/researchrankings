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
OPEN = 9999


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
        self.predecessors = defaultdict(list)
        for row in document.get('predecessors', ()):
            if not (ID.fullmatch(row['university_id']) and ID.fullmatch(row['id']) and row['name'].strip()):
                raise ValueError(f'Invalid predecessor: {row}')
            self.predecessors[row['university_id']].append(University(row['id'], row['name'], ''))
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
            # Ownership that held to the end of the review continues until a later review.
            self.rules[unit].append(Rule(start, end if end < self.years[1] else OPEN, targets))

    def owners(self, unit, year, listed):
        """Universities credited for a unit: the owners the author lists, or else all of them.

        An author who lists a university under the name it had before a merger
        or renaming keeps the unit's credit there.
        """
        targets = self.targets(unit, year)
        if not targets:
            return ()
        named = [u for target in targets for u in (target, *self.predecessors.get(target.id, ()))
                 if u.id in listed]
        return named or targets

    def targets(self, unit, year):
        for rule in self.rules.get(unit, ()):
            if rule.start <= year <= rule.end:
                return rule.targets
        return None

    def universities(self):
        """Every university that receives a unit's credit, by ID."""
        return {target.id: target for rules in self.rules.values() for rule in rules for target in rule.targets}
