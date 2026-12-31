"""One field's credit rules, for audits that must agree with the credit engine.

An audit with its own idea of who earns credit checks a ranking nobody
publishes: it misses hospitals credited to a university in one field and labs
with their own row in another.
"""
import os
import sys
from dataclasses import dataclass, field

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import aggregate  # noqa: E402


@dataclass(frozen=True)
class CreditRules:
    affil_map: dict = field(default_factory=dict)
    credit_types: frozenset = frozenset({"education"})
    aliases: dict = field(default_factory=dict)
    umbrellas: object = None
    corrections: dict = field(default_factory=dict)

    def credited(self, author, year=None):
        """Institutions this authorship earns credit for: {id: (name, lineage)}."""
        return aggregate.resolve_authorship(author, self.affil_map, self.aliases, self.credit_types,
                                            umbrellas=self.umbrellas, year=year, corrections=self.corrections)[0]


def load_rules(field_cfg):
    return CreditRules(
        affil_map=aggregate.prepare_affiliation_map(aggregate.load_affiliation_map()),
        credit_types=frozenset(field_cfg.default_credit_types),
        aliases=aggregate.canonical_aliases(aggregate.load_aliases()),
        umbrellas=aggregate.load_umbrellas(field_cfg),
        corrections=aggregate.type_corrections(),
    )
