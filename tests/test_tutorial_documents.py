"""Every household document printed in docs/TUTORIAL.md must load.

The tutorial asks the reader to save each one and run it. Three of the four were
refused, because their TFSA room was dated earlier than the document itself (#565)
and no test read them.
"""
import json
import re
from pathlib import Path

import pytest

from input_contract import load_and_map

TUTORIAL = Path(__file__).resolve().parent.parent / 'docs' / 'TUTORIAL.md'


def _json_blocks():
    """Each ```json block with the line it starts on. One that isn't JSON raises."""
    text = TUTORIAL.read_text(encoding='utf-8')
    return [(text.count('\n', 0, m.start()) + 1, json.loads(m[1]))
            for m in re.finditer(r'^```json\n(.*?)^```', text, re.S | re.M)]


# A document is an object. The other JSON in the tutorial is an excerpt of a
# report's rows, which is a list.
DOCUMENTS = [pytest.param(block, id=f'line_{line}')
             for line, block in _json_blocks() if isinstance(block, dict)]


def test_the_tutorial_prints_every_document_it_runs():
    """Otherwise a document written another way would go unread here."""
    run = set(re.findall(r'--input (ex\d+\.json)', TUTORIAL.read_text(encoding='utf-8')))
    assert run and len(DOCUMENTS) == len(run)


@pytest.mark.parametrize('document', DOCUMENTS)
def test_a_tutorial_document_loads(document, tmp_path):
    path = tmp_path / 'document.json'
    path.write_text(json.dumps(document), encoding='utf-8')
    assert load_and_map(str(path))['family']['members']
