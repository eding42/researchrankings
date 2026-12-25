"""Write llms.txt: a short English guide to one site for AI tools (llmstxt.org)."""
import json

from split_sites import NAMES, ORIGINS

SUBJECTS = {
    'ece': 'electrical and computer engineering',
    'biology': 'the biosciences',
    'earth-space': 'astronomy, planetary science, geosciences and climate science',
}
SOURCES = {
    'ece': 'OpenAlex, Crossref and conference publishers',
    'biology': 'OpenAlex',
    'earth-space': 'OpenAlex',
}


def llms_text(field, site):
    """The guide for `field`, with every fact read from its published files in `site`."""
    origin, name, subject = ORIGINS[field], NAMES[field], SUBJECTS[field]
    areas = json.loads((site / 'data/areas.json').read_text(encoding='utf-8'))['areas']
    view = json.loads((site / 'bootstrap.json').read_text(encoding='utf-8'))
    manifest = json.loads((site / 'data/manifest.json').read_text(encoding='utf-8'))
    methodology = f'{origin if field == "earth-space" else ORIGINS["ece"]}methodology'
    pages = [('', 'Rankings', 'Interactive table with filters for region, years and research areas')]
    if field == 'ece':
        pages.append(('institution/', 'Top US institutions', 'One page per school, with its rank in each area and year'))
    if field != 'biology':
        pages.append(('coverage', 'Data coverage', 'Journals and conferences counted, by year'))
    lines = [
        f'# {name}', '',
        f'> Institutions worldwide ranked by research papers in {subject}. '
        'Rankings count papers in selected venues. They do not use surveys, citations or reputation.', '',
        f'- The default view ranks US institutions over {view["from"]} to {view["to"]}.',
        '- Each paper is worth 1, split evenly among its authors and then among the institutions each author listed. '
        "The sum is an institution's adjusted count.",
        '- The score is the geometric mean of (1 + adjusted count) across the selected areas, minus 1.',
        '- Ranks change with the region, years and areas selected, so state them when quoting a rank.',
        f'- Paper and affiliation data: {SOURCES[field]}.',
        *([f'- Dataset built: {manifest["generated_at"][:10]}.'] if manifest.get('generated_at') else []),
        f'- Cite as: {name}, {origin}', '',
        '## Pages', '',
        *(f'- [{title}]({origin}{path}): {note}' for path, title, note in pages),
        f'- [Methodology]({methodology}): How papers are credited and scored', '',
        '## Data by research area', '',
        'Each JSON file lists institution ID (`i`), name (`n`), year (`y`), papers (`p`) and adjusted count (`a`).', '',
        *(f'- [{area["name"]}]({origin}data/{key}.json)' for key, area in areas.items()), '',
        '## Other rankings', '',
        *(f'- [{NAMES[other]}]({ORIGINS[other]}): {SUBJECTS[other][0].upper() + SUBJECTS[other][1:]}'
          for other in ORIGINS if other != field), '',
        '## Optional', '',
        f'- [Areas and venues]({origin}data/areas.json): Every area with its journals and conferences',
        f'- [Institutions]({origin}data/institutions.json): Names, countries and types by OpenAlex ID',
        '- [Source code](https://github.com/eding42/researchrankings): Data pipeline and site',
    ]
    return '\n'.join(lines) + '\n'
