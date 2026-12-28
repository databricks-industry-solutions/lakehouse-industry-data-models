"""Behavioral tests for alias=harvest-skip-removals in _v367_harvest_vibe_named_entities.

A requirement that drops a whole product, table or domain must not pin it as required (else the
drop guard keeps it). A requirement that removes something inside a product (a column, a foreign
key) must still pin that product. Extracts the real function from the notebook.
"""
import json
import os
import re

NB = os.path.join(os.path.dirname(__file__), "..", "..", "agent", "dbx_vibe_modelling_agent.ipynb")


def _harvest():
    nb = json.load(open(NB))
    src = "".join("".join(c["source"]) for c in nb["cells"] if c.get("cell_type") == "code")
    g = {"re": re, "_USER_PINNED_DOMAINS_RUNTIME": set()}
    for fn in ("_v367_norm_entity", "_v367_harvest_vibe_named_entities"):
        m = re.search(rf"\ndef {fn}\(.*?\n(?=\ndef |\n[^ \n])", src, re.DOTALL)
        assert m, f"function {fn} not found in notebook"
        exec(m.group(0), g)
    return g["_v367_harvest_vibe_named_entities"]


class _Req:
    def __init__(self, scope, scope_targets, intent):
        self.scope = scope
        self.scope_targets = scope_targets
        self.intent = intent


def _pinned(scope, targets, text):
    doms, prods = _harvest()([_Req(scope, targets, text)], {}, None)
    return doms, prods


def test_whole_product_drop_is_not_pinned():
    for text in ("Drop the product datamanagement.codelist_sex.",
                 "Delete the datamanagement.codelist_sex table.",
                 "remove products datamanagement.codelist_sex and datamanagement.codelist_race"):
        _, prods = _pinned("table", ["datamanagement.codelist_sex"], text)
        assert "datamanagement.codelist_sex" not in prods, text


def test_whole_domain_drop_is_not_pinned():
    for text in ("Remove the clinops domain by folding its two products into their existing owners.",
                 "Drop the domain clinops."):
        doms, _ = _pinned("domain", ["clinops"], text)
        assert "clinops" not in doms, text


def test_removal_inside_a_product_still_pins_it():
    for text in ("Remove column A from product safety.adverse_event.",
                 "Remove every other codelist_term foreign key on safety.adverse_event.",
                 "Drop the outcome_term_id column from safety.adverse_event.",
                 "Delete the stray race column in safety.adverse_event."):
        doms, prods = _pinned("table", ["safety.adverse_event"], text)
        assert "safety.adverse_event" in prods, text
        assert "safety" in doms, text


def test_non_removal_requirement_pins_as_before():
    doms, prods = _pinned("table", ["subject.demographic"], "Add a sex_codelist_term_id to subject.demographic.")
    assert "subject.demographic" in prods and "subject" in doms
