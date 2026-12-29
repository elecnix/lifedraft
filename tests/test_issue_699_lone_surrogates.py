"""#699: a label can hold half a character, and the report writer cannot.

JSON joins a valid surrogate pair and also ACCEPTS a lone half. The loader took
such a document, the projection ran to the end, and writing the HTML or CSV
report then failed because UTF-8 has no form for it: the run was lost and what
was left was an empty or partial report. The fix refuses at load, before the
projection starts, and checks keys as well as values because a key can be half a
character too and it lands in the same report.

The idea and the report come from @buchardexme-spec in pull request 906; this
implementation is ours, and the walk is iterative rather than recursive so that
it holds for every document the parser can deliver.

The depth tests measure the ceiling instead of asserting a number: the property
is that OUR walk introduces no ceiling below the one the input path already has,
and a number written here would go stale the moment the interpreter changes.
"""
import json
import os
import sys
import tempfile
import unittest
import unittest.mock
from functools import lru_cache

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import contract_errors  # noqa: E402
import contract_schema  # noqa: E402
import input_contract as ic  # noqa: E402


def _nested(depth, leaf=None):
    """A dict nested ``depth`` levels, built in memory (no parsing)."""
    node = {'x': 1} if leaf is None else leaf
    for _ in range(depth):
        node = {'a': node}
    return node


@lru_cache(maxsize=1)
def _parser_ceiling():
    """The deepest document ``json.loads`` accepts on this interpreter.

    This is the only ceiling that matters: a document reaches
    ``validate_contract`` through the parser, so anything the parser refuses
    never arrives, and anything it accepts must be walked.
    """
    low, high = 1, 40000
    while low < high:
        middle = (low + high + 1) // 2
        text = '{"a":' * middle + '1' + '}' * middle
        try:
            json.loads(text)
            low = middle
        except RecursionError:
            high = middle - 1
    return low


def _valid_document():
    return contract_schema.load_contract_json(str(contract_schema.EXAMPLE_PATH))


class LoneSurrogateTest(unittest.TestCase):
    def test_a_lone_surrogate_in_a_label_is_refused_at_load(self):
        doc = _valid_document()
        doc['decisions']['income'][0]['label'] = 'a\ud800'
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, 'input.json')
            with open(path, 'w', encoding='utf-8') as handle:
                json.dump(doc, handle)
            with self.assertRaisesRegex(
                    contract_errors.ContractValidationError,
                    'decisions/income/0/label'):
                ic.load_and_map(path)

    def test_lone_surrogates_are_reported_beside_the_schema_errors(self):
        doc = _valid_document()
        doc['decisions']['income'][0]['label'] = json.loads(r'"a\ud800"')
        doc['decisions']['income'][1]['label'] = json.loads(r'"\udfff"')
        del doc['as_of']
        with self.assertRaises(contract_errors.ContractValidationError) as caught:
            contract_schema.validate_contract(doc)
        message = str(caught.exception)
        self.assertIn(
            'decisions/income/0/label: unpaired Unicode surrogate', message)
        self.assertIn(
            'decisions/income/1/label: unpaired Unicode surrogate', message)
        self.assertIn('as_of', message)

    def test_a_lone_surrogate_in_a_key_is_printable_in_the_message(self):
        doc = _valid_document()
        entry = next(iter(doc['provenance'].values()))
        doc['provenance']['/broken\ud800'] = entry
        with self.assertRaises(contract_errors.ContractValidationError) as caught:
            contract_schema.validate_contract(doc)
        self.assertIn(b'/broken\\ud800', str(caught.exception).encode('utf-8'))

    def test_valid_unicode_in_a_label_is_accepted(self):
        doc = _valid_document()
        doc['decisions']['income'][0]['label'] = json.loads(
            r'"Caf\u00e9 \ud83d\ude00"')
        contract_schema.validate_contract(doc)

    def test_the_walk_holds_at_the_depth_the_parser_accepts(self):
        """Our walk introduces no ceiling below the one the input path has."""
        ceiling = _parser_ceiling()
        document = json.loads('{"a":' * ceiling + '1' + '}' * ceiling)
        with self.assertRaises(contract_errors.ContractValidationError):
            contract_schema.validate_contract(document)

    def test_past_the_parser_ceiling_a_document_is_refused_not_crashed(self):
        """Deeper than anything the parser can produce, built in memory.

        The property is the refusal: callers catch ``ContractValidationError``,
        and any other exception escapes every ``--input`` entry point. A gate
        that can be crashed by a document it exists to refuse fails open.
        """
        document = _nested(_parser_ceiling() * 2)
        with self.assertRaises(contract_errors.ContractValidationError):
            contract_schema.validate_contract(document)

    def test_a_validator_that_cannot_descend_is_a_refusal_not_a_crash(self):
        """The other half of the failure mode, and it needs forcing.

        A document deeper than the *schema* walk can descend makes
        ``iter_errors`` raise ``RecursionError``, which is not what any caller
        catches. It cannot be produced through ``iter_errors`` today because
        this schema's own depth is bounded, so the branch is exercised through a
        validator that raises: the property under test is that the conversion
        happens, not that ``jsonschema`` recurses on this particular schema.
        """
        class Deep:
            def iter_errors(self, document):
                raise RecursionError('maximum recursion depth exceeded')

        with unittest.mock.patch.object(
                contract_schema, 'get_validator', return_value=Deep()):
            with self.assertRaises(contract_errors.ContractValidationError) as caught:
                contract_schema.validate_contract({'as_of': '2026-01-01'})
        self.assertIn('Refused rather than crashed', str(caught.exception))
        self.assertIn(str(sys.getrecursionlimit()), str(caught.exception))


if __name__ == '__main__':
    unittest.main()
