"""Text from the household document prints as it was typed in every report.

A label may contain ``<``, ``&``, ``|`` or a backtick. The HTML and Markdown reports
print it, so none of these may change the page around it. The list of fields comes
from the schema: a new free-text field fails here until it is marked or named below.
"""
import contextlib
import html
import io
import json
import os
import re
import sys
from html.parser import HTMLParser
from pathlib import Path

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import optimize
import output_plugins
import simulate
from contract_schema import compose_schema

ROOT = Path(__file__).resolve().parent.parent
SCHEMA = compose_schema()
SPECIAL = ' <x-{} a="1"></script>&amp;|`*z*'

#: Text by type, but the loader refuses a value that it does not know. A holding's
#: product is a key of ``assumptions.products``, which ``_marked_document`` changes.
CLOSED = {"product_definition-category", "holding-product", "decisions-objective",
          "sensitivity_grid-axes"}
#: Dates that are read as dates. The loader takes any text for the other ones.
READ_AS_DATES = {
    "root-as_of", "person-birth_date", "rrsp_room_grant-as_of", "room_grant-as_of",
    "liability-renewal_date", "income_override-from", "income_override-to",
    "installment_plan-start_date", "insurance_policy-term_end_date",
    "expense_segment-from", "expense_segment-to"}


def _resolve(node):
    name = ""
    while isinstance(node, dict) and "$ref" in node:
        path = node["$ref"].lstrip("#/").split("/")
        name = path[-1]
        target = SCHEMA
        for part in path:
            target = target.get(part, {})
        node = {**target, **{k: v for k, v in node.items() if k != "$ref"}}
    return node, name


def _options(node):
    """The node and its alternatives, each with its references followed."""
    node, _ = _resolve(node)
    found = [node]
    for key in ("anyOf", "oneOf", "allOf"):
        for option in node.get(key, []):
            found.extend(_options(option))
    return found


def _is_free_text(options):
    return (any("string" in str(o.get("type")) for o in options)
            and not any(k in o for o in options for k in ("enum", "const", "pattern")))


def _parts(options):
    """``(properties, value schema of a map, item schema)`` of a node."""
    properties, named, items = {}, None, None
    for option in options:
        properties.update(option.get("properties", {}))
        if isinstance(option.get("additionalProperties"), dict):
            named = option["additionalProperties"]
        if isinstance(option.get("items"), dict):
            items = option["items"]
    return properties, named, items


def _field(owner, key, options):
    """The name of a free-text field, or None for anything else."""
    field = f"{owner or 'root'}-{key}".lower()
    return field if _is_free_text(options) and field not in CLOSED | READ_AS_DATES else None


def _mark(value, node, owner, key, seen):
    """``value`` with special characters added to each free-text string in it."""
    _, name = _resolve(node)
    options = _options(node)
    properties, named, items = _parts(options)
    owner = name if name and (properties or named) else owner
    if isinstance(value, dict):
        return {k: _mark(v, properties.get(k, named) or {}, owner, k if k in properties else key,
                         seen) for k, v in value.items()}
    if isinstance(value, list):
        return [_mark(v, items or {}, owner, key, seen) for v in value]
    if (owner, key) == ("holding", "product"):
        return value + SPECIAL.format("product-name")
    field = _field(owner, key, options)
    if isinstance(value, str) and field:
        seen.add(field)
        return value + SPECIAL.format(field)
    return value


def _schema_fields():
    """Every free-text field that the schema accepts, named as ``_mark`` names it."""
    fields, visited = set(), set()

    def walk(node, owner, key):
        _, name = _resolve(node)
        if name and (name, owner, key) in visited:
            return
        visited.add((name, owner, key))
        options = _options(node)
        properties, named, items = _parts(options)
        owner = name if name and (properties or named) else owner
        fields.add(_field(owner, key, options))
        for k, sub in properties.items():
            walk(sub, owner, k)
        for sub in (named, items):
            if sub is not None:
                walk(sub, owner, key)

    walk(SCHEMA, "", "")
    return fields - {None}


def _document():
    """The shipped two-adult household, with the sections it leaves out."""
    doc = json.loads((ROOT / "examples/lifedraft/minimal-two-adult/input.json").read_text())
    example = json.loads((ROOT / "schema/example.json").read_text())
    doc["decisions"]["horizon"]["until_age"] = 48  # A short projection prints the same text.
    doc["transaction_costs"] = example["transaction_costs"]
    doc["estate"]["life_insurance"] = [
        p for p in example["estate"]["life_insurance"] if p["owner"] in ("p1", "p2")]
    doc["people"][0]["legal_name"] = "Person A"
    # A child without a grant history gets a caveat that starts with the child's label.
    # Both are young enough for the engine to accept a missing history.
    for child, birth_date in zip(doc["people"][2:], ("2014-04-22", "2016-01-09"), strict=True):
        child["birth_date"] = birth_date
    for account in doc["accounts"]:
        account.get("resp", {}).pop("beneficiary_history", None)
    doc["equity_grants"] = [{
        "id": "grant_a", "owner": "p1", "grantor": "Employer A", "grant_date": "2025-01-01",
        "vesting": {"cliff_date": "2026-01-01", "fully_vested_date": "2029-01-01",
                    "schedule": "monthly"},
        "liquidity": "private", "notes": "two rounds"}]
    doc["decisions"]["deposit_products"] = [{
        "id": "gic_5y", "label": "GIC", "account_kind": "non_reg", "fund_amount": 5_000,
        "funding_source": "non_reg", "tax_character": "interest",
        "rate_schedule": [{"rate": 0.04, "duration_years": 5}, {"rate": 0.015}]}]
    doc["outside_people"] = [{"id": "friend_a", "relationship": "friend"}]
    doc["installments"] = [{
        "id": "phone", "owner": "p1", "description": "phone plan", "start_date": "2026-08-01",
        "monthly_amount": 50, "number_of_payments": 24, "rate": 0.0, "non_discretionary": True}]
    return doc


def _marked_document():
    seen = set()
    doc = _mark(_document(), SCHEMA, "", "", seen)
    # The names in a map are text from the document too.
    for section, key, field in ((doc["assumptions"], "products", "product-name"),
                                (doc["sensitivity"], "presets", "preset-name"),
                                (doc, "provenance", "provenance-name")):
        section[key] = {name + SPECIAL.format(field): body for name, body in section[key].items()}
        seen.add(field)
    return doc, seen


class _Page(HTMLParser):
    """The elements of a page, its visible text and its embedded data."""

    def __init__(self, text):
        super().__init__(convert_charrefs=True)
        self.elements, self.text, self.data, self._in = set(), [], [], None
        self.feed(text)

    def handle_starttag(self, tag, attrs):
        self.elements.add(tag)
        self._in = ("data" if dict(attrs).get("id") == "yby-data" else tag)

    def handle_endtag(self, tag):
        self._in = None

    def handle_data(self, data):
        (self.data if self._in == "data" else self.text).append(data)


@pytest.fixture(scope="module")
def written(tmp_path_factory):
    """Both programs, run on the marked document: ``(fields, optimize's page and
    Markdown, simulate's page)``."""
    folder = tmp_path_factory.mktemp("reports")
    doc, fields = _marked_document()
    source = folder / "input.json"
    source.write_text(json.dumps(doc))
    patch = pytest.MonkeyPatch()
    patch.setenv("HOME", str(folder))
    patch.setenv("OPTIMIZE_WORKERS", "2")
    try:
        for module, arguments in (
                (optimize, ["--html", folder / "o.html", "--md", folder / "o.md"]),
                (simulate, ["--html", folder / "s.html"])):
            patch.setattr(sys, "argv", [module.__name__, "--input", str(source),
                                        *map(str, arguments)])
            with contextlib.redirect_stdout(io.StringIO()):
                module.main()
    finally:
        patch.undo()
    return fields, *((folder / name).read_text() for name in ("o.html", "o.md", "s.html"))


def _fields_in(text):
    return set(re.findall(r"<x-([a-z0-9_-]+) a=\"1\"></script>&amp;\|`\*z\*", text))


def _markdown_as_read(text):
    """The text that a reader sees: entities decoded, backslash escapes removed."""
    return html.unescape(re.sub(r"\\([!-/:-@\[-`{-~])", r"\1", text))


#: The fields that each report prints.
IN_BOTH = {
    "equity_vesting-fully_vested_date", "income_scenario-label", "person-label"}
PRINTED = {
    "optimize": IN_BOTH | {"contribution_strategy-id"},
    "simulate": IN_BOTH | {"refinance_option-label", "renewal_option-label", "resp_action-id"}}

#: Fields of the marked document that none of these reports prints.
NEVER_PRINTED = {
    "account-acquisition_date", "account-first_time_buyer_since", "account-opened_date",
    "account-purchase_date", "account-source_pension_plan", "account-transfer_date",
    "cash_flow-date", "cash_flow-description", "cash_flow-id",
    "contribution_strategy-label", "dated_amount-as_of", "deposit_product-id",
    "deposit_product-label", "designation_period-from", "equity_grant-grant_date",
    "equity_grant-grantor", "equity_grant-notes", "equity_vesting-cliff_date",
    "equity_vesting-schedule", "estate_election_candidate-id",
    "estate_election_candidate-label", "expense_segment-description", "income-from",
    "income-geography", "income-scope", "income_scenario-id",
    "installment_plan-description", "insurance_policy-as_of", "insurance_policy-id",
    "insurance_policy-renewal_end_date", "liability-term_start_date",
    "mortgage_structure_option-id", "mortgage_structure_option-label",
    "outside_person-relationship", "person-legal_name",
    "person-since", "preset-name", "private_loan_lender-relationship", "product-name",
    "provenance-name", "provenance_entry-as_of", "provenance_entry-resolved_by",
    "provenance_entry-source", "refinance_option-id", "relationship-from",
    "renewal_option-id", "resp_action-label", "sensitivity_preset-label",
    "study_period-end_date", "study_period-institution", "study_period-program",
    "study_period-start_date", "transaction_cost-date", "transaction_cost-label"}

#: Free-text fields that the marked document leaves out, so nothing here covers them.
NOT_IN_THE_DOCUMENT = {
    "account-conversion_date", "account-date", "account-redeemed_date",
    "benefit_claim-as_of", "benefit_claim-start_date", "benefit_entitlement-as_of",
    "borrow_to_invest_option-label", "borrow_to_invest_option-source",
    "designation_period-to", "income-probation_end", "income-to", "loan_prepayment-on",
    "mortality_belief-assumed_death_date", "person-death_date", "property-as_of",
    "property-date", "property-jurisdiction", "property_funding_option-label",
    "registered_contribution-date", "registered_contribution-deduct_from",
    "relationship-to", "rrsp_room_grant-contributed_on",
    "superficial_loss-substitute_pairs", "zev_purchase-acquisition_date"}


def test_every_free_text_field_of_the_schema_is_accounted_for():
    """A new free-text field goes into the marked document, or is named above."""
    assert _schema_fields() - _marked_document()[1] == NOT_IN_THE_DOCUMENT


@pytest.mark.parametrize("page", [1, 3], ids=["optimize", "simulate"])
def test_the_page_holds_only_its_own_elements(written, page):
    parsed = _Page(written[page])
    assert not {e for e in parsed.elements if e.startswith("x-")}
    assert parsed.data, "the page embeds its yearly data"
    assert "<" not in parsed.data[0]


@pytest.mark.parametrize("page", [1, 3], ids=["optimize", "simulate"])
def test_the_embedded_data_reads_back_as_typed(written, page):
    data = json.loads("".join(_Page(written[page]).data))
    assert _fields_in(json.dumps([row["label"] for row in data]).replace('\\"', '"'))


def test_each_report_prints_the_fields_that_it_should(written):
    """A field that no report prints proves nothing above, so it is named as such."""
    fields, page, markdown, simulated = written
    assert _fields_in("".join(_Page(page).text)) == PRINTED["optimize"]
    assert _fields_in(_markdown_as_read(markdown)) == PRINTED["optimize"]
    assert _fields_in("".join(_Page(simulated).text)) == PRINTED["simulate"]
    assert fields - PRINTED["optimize"] - PRINTED["simulate"] == NEVER_PRINTED


def test_no_text_changes_the_markdown_around_it(written):
    text = written[2]
    assert not re.search(r"<x-|</script", text)
    width = None
    for line in text.splitlines():
        cells = len(re.findall(r"(?<!\\)\|", line)) if line.startswith("|") else None
        assert width is None or cells is None or cells == width, line
        width = cells


@pytest.mark.parametrize("typed, markdown", [
    ("a_b 2 * 3 & #1 -5% ~6 (~7)", "a_b 2 * 3 & #1 -5% ~6 (~7)"),
    ("__init__", r"\_\_init\_\_"),
    ("*a* ~b~ `c`", r"\*a\* ~b\~ \`c\`"),
    ("[a](b) <i> &amp;", r"[a\](b) &lt;i> &amp;amp;"),
    (r"a\*b", r"a\\\*b"),
    ("# Kid #", r"\# Kid \#"),
    ("- [x] Kid", r"\- [x] Kid"),
    ("[x] Kid", r"\[x] Kid"),
    ("1. Kid", r"1\. Kid"),
    ("> Kid", r"\> Kid"),
    ("---", r"\---"),
    ("two\nlines", "two lines"),
])
def test_markdown_text_reads_as_typed(typed, markdown):
    assert output_plugins.md_text(typed) == markdown


def test_a_caveat_keeps_its_field_names_as_code():
    """Our own caveats name fields in backticks, beside a label that they quote."""
    assert (output_plugins._md_caveat("# A_ `x.y_z` *b* `c`")
            == r"\# A\_ `x.y_z` \*b\* `c`")
