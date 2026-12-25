"""Export display names for the reviewed units in each field's published release."""
import csv
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'pipeline'))
from fields import get_field, list_field_ids  # noqa: E402

SITES = [ROOT / get_field(field).site_dir for field in list_field_ids() if get_field(field).institution_umbrellas]


def unit_names(site):
    decisions = json.loads((site / 'data/institution-umbrellas.json').read_text())['decisions']
    snapshot = json.loads((ROOT / 'data/institutions.json').read_text())['by_id']
    with (ROOT / 'data/institution-units.csv').open(newline='') as stream:
        names = {row['unit_id']: row['unit_name'] for row in csv.DictReader(stream)}
    return {row['unit_id']: row.get('shown_as') or names.get(row['unit_id']) or snapshot[row['unit_id']]['display_name']
            for row in decisions if row['targets']}


if __name__ == '__main__':
    for site in SITES:
        (site / 'unit-names.json').write_text(
            json.dumps(unit_names(site), ensure_ascii=False, sort_keys=True, indent=2) + '\n')
