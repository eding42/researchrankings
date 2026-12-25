import json
import pathlib
import sys
import tempfile
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'pipeline'))
import aggregate  # noqa: E402
from build_release import institution_metadata  # noqa: E402
from fields import get_field  # noqa: E402
from institution_umbrellas import OPEN, Umbrellas  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parents[1]

# Copied from the OpenAlex institution records, never from memory. Before adding
# an ID, open https://api.openalex.org/institutions/<id> and copy display_name.
# Check the record's country too: names repeat across countries.
OPENALEX_NAMES = {
    'I205783295': 'Cornell University',
    'I4387153466': 'Weill Cornell Medicine',
    'I24943067': 'Fudan University',
    'I133868755': 'Shanghai Medical College of Fudan University',
    'I592451': 'Indiana University',
    'I4394709130': 'Indiana University School of Medicine',
    'I102322142': 'Rutgers, The State University of New Jersey',
    'I4402554120': 'Rutgers New Jersey Medical School',
    'I91045830': 'Texas A&M University',
    'I125029298': 'Texas A&M Health Science Center',
    'I139290212': 'Hofstra University',
    'I4210106353': 'Donald & Barbara Zucker School of Medicine at Hofstra/Northwell',
    'I44265643': 'Rowan University',
    'I4210089330': 'Cooper Medical School of Rowan University',
    'I164861460': 'Manipal Academy of Higher Education',
    'I76414455': 'Kasturba Medical College, Manipal',
    'I4387153400': 'Kasturba Medical College, Mangalore',
    'I91357014': 'Banaras Hindu University',
    'I51317819': 'Institute of Medical Sciences',
    'I3019271933': 'Nicolaus Copernicus University',
    'I4210148386': 'Collegium Medicum in Bydgoszcz',
    'I63596082': 'Tunis El Manar University',
    'I4403386600': 'Faculté de médecine de Tunis',
    'I169521973': 'University of New Mexico',
    'I4405255059': 'University of New Mexico Health Sciences Center',
    'I180726961': 'Shenzhen University',
    'I4210145292': 'Shenzhen University Health Science Center',
    'I32574673': 'Shantou University',
    'I4210120522': 'Shantou University Medical College',
    'I138006243': 'University of Arizona',
    'I4405259572': 'University of Arizona College of Medicine- Phoenix',
    'I126744593': 'University of Maryland, Baltimore',
    'I4405257352': 'University of Maryland School of Medicine',
    'I33213144': 'University of Florida',
    'I61515104': 'University of Florida Health Science Center',
    'I150149174': 'Mercer University',
    'I2801518522': 'Mercer University Health Sciences Center',
    'I867280407': 'The University of Texas Southwestern Medical Center',
    'I1343551460': 'The University of Texas MD Anderson Cancer Center',
    'I1334819555': 'Memorial Sloan Kettering Cancer Center',
    'I123431417': 'Scripps Research Institute',
}


FUDAN_SCHOOL = ('https://openalex.org/I133868755', 'Shanghai Medical College', 'education')


def url(openalex_id):
    return f'https://openalex.org/{openalex_id}'


def institution(openalex_id, kind='education', country='US'):
    return {'id': url(openalex_id), 'display_name': OPENALEX_NAMES.get(openalex_id, openalex_id),
            'type': kind, 'country_code': country}


BIOLOGY = get_field('biology')
UNITS = aggregate.load_umbrellas(BIOLOGY)
MEDICAL_SCHOOLS = {unit: rules for unit, rules in UNITS.rules.items() if unit.rsplit('/', 1)[-1] in OPENALEX_NAMES}


def resolve(*institutions, umbrellas=UNITS, year=2024):
    return aggregate.resolve_authorship(
        {'institutions': list(institutions)}, {}, {}, {'education'}, umbrellas=umbrellas, year=year,
        corrections=aggregate.type_corrections())[0]


def credited(*institutions):
    return {key: name for key, (name, _) in resolve(*institutions).items()}


class BiologyInstitutionIdTests(unittest.TestCase):
    def test_every_id_carries_its_openalex_name(self):
        self.assertEqual(len(MEDICAL_SCHOOLS), 19)
        for unit, rules in MEDICAL_SCHOOLS.items():
            with self.subTest(unit):
                self.assertEqual([(r.start, r.end, len(r.targets)) for r in rules], [(2005, OPEN, 1)])
                self.assertEqual(rules[0].targets[0].name, OPENALEX_NAMES.get(rules[0].targets[0].id.rsplit('/', 1)[-1]))
        corrections = json.loads((ROOT / 'data/institution-metadata-corrections.json').read_text())
        for row in corrections:
            name = OPENALEX_NAMES.get(row['id'].rsplit('/', 1)[-1])
            if name:
                self.assertEqual(name, row['display_name'])

    def test_no_university_that_receives_credit_is_itself_merged_away(self):
        universities = UNITS.universities()
        merged = {unit for unit, rules in UNITS.rules.items() if any(rule.targets for rule in rules)}
        self.assertFalse(merged & set(universities))

    def test_medical_institutions_that_award_degrees_count_in_their_own_right(self):
        for openalex_id in ('I867280407', 'I1343551460', 'I1334819555', 'I123431417'):
            self.assertEqual(set(credited(institution(openalex_id, kind='healthcare'))), {url(openalex_id)})


class BiologyCreditTests(unittest.TestCase):
    def test_medical_school_counts_once_toward_its_university(self):
        expected = {url('I205783295'): 'Cornell University'}
        self.assertEqual(credited(institution('I4387153466')), expected)
        self.assertEqual(credited(institution('I4387153466'), institution('I205783295')), expected)

    def test_hospital_alone_counts_only_through_a_reviewed_decision(self):
        # Massachusetts General Hospital is not university-owned; Stanford Medicine is.
        self.assertEqual(credited(institution('I4210087915', kind='healthcare')), {})
        self.assertEqual(set(credited(institution('I4210137306', kind='healthcare'))), {url('I97018004')})

    def test_university_named_beside_a_hospital_keeps_full_credit(self):
        self.assertEqual(
            credited(institution('I4210087915', kind='healthcare'), institution('I136199984')),
            {url('I136199984'): 'I136199984'})

    def test_staged_shared_unit_credits_all_owners_until_one_is_named(self):
        unit = institution('I2802422659', kind='healthcare')
        harvard = institution('I136199984', kind='healthcare')
        unrelated = institution('I32971472')
        rule = {'unit_id': url('I2802422659'), 'from_year': 2018, 'to_year': 2022,
                'targets': [
                    {'id': url('I136199984'), 'name': 'Harvard University', 'country': 'US'},
                    {'id': url('I63966007'), 'name': 'Massachusetts Institute of Technology', 'country': 'US'},
                ]}
        ongoing = institution('I4210155419', kind='facility')
        still = {**rule, 'unit_id': url('I4210155419'), 'to_year': 2025, 'targets': rule['targets'][:1]}
        scenario = {'schema_version': 2, 'from_year': 2016,
                    'to_year': 2025, 'decisions': [rule, still]}
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / 'scenario.json'
            path.write_text(json.dumps(scenario))
            umbrellas = Umbrellas(path)

        def owners(*institutions, year):
            return set(resolve(*institutions, umbrellas=umbrellas, year=year))

        self.assertEqual(owners(unit, year=2017), set())
        # A decision that reaches the last reviewed year continues; one that ended does not.
        self.assertEqual(owners(unit, year=2023), set())
        self.assertEqual(owners(ongoing, year=2026), {url('I136199984')})
        self.assertEqual(owners(unit, year=2018), {url('I136199984'), url('I63966007')})
        self.assertEqual(owners(unit, harvard, unrelated, year=2022), {url('I136199984'), url('I32971472')})

    def test_a_university_listed_under_its_former_name_keeps_the_credit(self):
        # Institut Jacques Monod belongs to Paris Cité, formed from Paris Diderot and Paris Descartes in 2019.
        monod, diderot = institution('I4210113761', kind='facility'), institution('I4387154366', country='FR')
        self.assertEqual(set(resolve(monod, year=2018)), {url('I204730241')})
        self.assertEqual(set(resolve(monod, diderot, year=2018)), {url('I4387154366')})

    def aggregate(self, works):
        """Biology's credit tables for these works, through the engine every field uses."""
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / 'venue/2024/works.jsonl'
            path.parent.mkdir(parents=True)
            path.write_text(''.join(json.dumps(w) + '\n' for w in works))
            return aggregate.process_venues(
                ['venue'], {'venue': ('area', 'Area')}, None, {'Shanghai Medical College': FUDAN_SCHOOL}, cache_dir=tmp,
                prepared=True, umbrellas=UNITS, corrections=aggregate.type_corrections(),
                research_filter=aggregate.field_research_filter(BIOLOGY))

    def test_merged_university_outside_the_us_keeps_its_country_and_type(self):
        with tempfile.TemporaryDirectory() as tmp:
            metadata = institution_metadata(
                [{'institution_id': url('I24943067'), 'institution_name': 'Fudan University'}],
                pathlib.Path(tmp), {'areas': {}}, workers=1, umbrellas=UNITS)
        self.assertEqual(metadata, {url('I24943067'): {'name': 'Fudan University', 'country': 'CN', 'type': 'education'}})

    def test_affiliation_text_under_openalex_s_own_field_name_is_mapped(self):
        table = self.aggregate([{'id': 'w1', 'title': 'A study', 'type': 'article', 'publication_year': 2024, 'authorships': [
            {'author_id': 'a1', 'author_name': 'A', 'raw_affiliation_strings': ['Shanghai Medical College']}]}])[0]
        self.assertEqual({key[0] for key in table}, {url('I24943067')})

    def test_front_matter_typed_as_an_article_earns_nothing(self):
        news = {'id': 'w1', 'doi': 'https://doi.org/10.1038/d41586-024-00001-1', 'title': 'News', 'type': 'article',
                'publication_year': 2024, 'authorships': [
                    {'author_id': 'a1', 'author_name': 'A', 'institutions': [institution('I136199984')]}]}
        self.assertEqual(self.aggregate([news])[0], {})
        self.assertIsNone(aggregate.field_research_filter(get_field('ece')))

    def test_paper_counts_once_per_institution(self):
        school, other = institution('I133868755', country='CN'), institution('I136199984')
        university = institution('I24943067', country='CN')
        area, venue, authors, *_ = self.aggregate([
            # Three authors at one university, one of them through its medical school.
            {'id': 'w1', 'title': 'One', 'type': 'article', 'publication_year': 2024, 'authorships': [
                {'author_id': 'a1', 'author_name': 'A', 'institutions': [university]},
                {'author_id': 'a2', 'author_name': 'B', 'institutions': [school]},
                {'author_id': 'a3', 'author_name': 'C', 'institutions': [university, other]},
                {'author_id': 'a4', 'author_name': 'D', 'institutions': [other]}]},
            {'id': 'w2', 'title': 'Two', 'type': 'article', 'publication_year': 2024, 'authorships': [
                {'author_id': 'a1', 'author_name': 'A', 'institutions': [university]}]},
        ])
        for table in (area, venue):
            self.assertEqual({key[0]: (row['pub_count'], row['adjusted_count']) for key, row in table.items()},
                             {url('I24943067'): (2, 1.625), url('I136199984'): (1, 0.375)})
        self.assertAlmostEqual(sum(authors.values()), 2)


if __name__ == '__main__':
    unittest.main()
