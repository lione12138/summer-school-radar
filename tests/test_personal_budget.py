"""Offline regression tests for the optional, browser-only expense estimator."""
from dataclasses import replace
from datetime import date
import shutil
import subprocess

from bs4 import BeautifulSoup
import pytest

from research_school_radar.extract import sample_candidate
from research_school_radar.publication import is_archive_candidate
from research_school_radar.run_date import evaluation_date
from research_school_radar.site_assets import STATIC_ROOT, read_static_asset
from research_school_radar.site_detail import render_opportunity_detail
from research_school_radar.site_localization import localize_html, read_i18n_contract


@pytest.fixture
def school():
    with evaluation_date(date(2027, 1, 2)):
        yield replace(sample_candidate({}), source_layer="1", fee="Free registration", fee_eur=0,
                      fee_evidence="Registration is free.", funding_available=True,
                      funding_evidence="Travel support is up to $800.", funding_scope="")


@pytest.mark.parametrize("language,summary,support,clear", [
    ("en", "Estimate my out-of-pocket costs", "Confirmed support paid to me", "Clear amounts"),
    ("zh", "估算我的自付费用", "已确认会收到的补助", "清空金额"),
])
def test_open_budget_localizes_labels_and_connects_cost_hints(school, language, summary, support, clear):
    doc = BeautifulSoup(localize_html(
        render_opportunity_detail(school), language=language, page_path="opportunities/test.html",
        root_prefix="../../", i18n=read_i18n_contract(read_static_asset("js/i18n.js")),
    ), "html.parser")
    assert doc.select_one('script[src*="personal-budget.js"]')
    sheet = doc.select_one("details[data-budget][hidden]")
    assert sheet.summary.get_text(strip=True) == summary
    assert sheet.select_one("button[type=button][data-clear]").get_text(strip=True) == clear
    assert sheet.select_one('[role=status][aria-live=polite][aria-atomic=true] #budget-error[hidden]')
    fields = sheet.select("input[data-amount]")
    assert [field["data-amount"] for field in fields] == [
        "fee", "travel", "accommodation", "meals", "other", "support",
    ]
    for field in fields:
        assert field["inputmode"] == "decimal" and not field.get("value")
        label = sheet.find("label", attrs={"for": field["id"]}).get_text(strip=True)
        assert label and (label.isascii() == (language == "en"))
        if field["data-amount"] == "support":
            assert label == support
        refs = field["aria-describedby"].split()
        assert {"budget-guide", "budget-error"}.issubset(refs)
        for ref in refs:
            assert len(doc.find_all(id=ref)) == 1
        if field["data-amount"] in {"fee", "travel", "other", "support"}:
            assert field["id"] + "-note" in refs
    assert "$800" in sheet.select_one("#budget-travel-note").get_text()


@pytest.mark.parametrize("status,layer,archived", [
    ("closed", "1", True), ("closed", "2", False), ("unknown", "1", False), ("not_open", "1", False),
])
def test_closed_archived_or_unconfirmed_calls_omit_budget_and_script(school, status, layer, archived):
    deadline = date(2027, 1, 1) if status == "closed" else None
    item = replace(school, deadline_status=status, deadline=deadline, source_layer=layer)
    assert is_archive_candidate(item) is archived
    html = render_opportunity_detail(item)
    assert "data-budget" not in html and "personal-budget.js" not in html


def test_budget_distinguishes_unknown_costs_from_zero_and_validates_support():
    node = shutil.which("node")
    if node is None:
        pytest.skip("Optional JavaScript checks require Node.js")
    script = """
      const assert = require('node:assert/strict');
      const controls = {};
      let focused;
      const fields = ['fee', 'travel', 'accommodation', 'meals', 'other', 'support'].map(amount => ({
        dataset: {amount}, value: '', focus() { focused = amount; },
        setAttribute(name, value) { this[name] = value; }
      }));
      const budget = {
        hidden: true,
        addEventListener(event, fn) { this[event] = fn; },
        querySelectorAll(selector) { assert.equal(selector, '[data-amount]'); return fields; },
        querySelector(selector) { return controls[selector] ??= {addEventListener: this.addEventListener}; }
      };
      global.document = {documentElement: {lang: 'en'}, querySelector: () => budget};
      require('./personal-budget.js');
      const view = key => controls['[data-' + key + ']'];
      const result = () => [view('total').textContent, view('net').textContent];
      assert.equal(budget.hidden, false);
      assert.deepEqual(result(), ['—', '—']);
      fields[0].value = '０．１０';
      budget.input();
      assert.deepEqual(result(), ['0.1', '—']);
      assert.equal(view('incomplete').hidden, false);
      fields[1].value = '0,20';
      fields.slice(2, 5).forEach(field => field.value = '0');
      budget.input();
      assert.deepEqual(result(), ['0.3', '0.3']);
      assert.equal(view('incomplete').hidden, true);
      const support = fields[5];
      support.value = '0.10';
      budget.input();
      assert.deepEqual(result(), ['0.3', '0.2']);
      support.value = '0.30';
      budget.input();
      assert.deepEqual(result(), ['0.3', '0']);
      assert.equal(view('surplus').hidden, true);
      support.value = '0.31';
      budget.input();
      assert.deepEqual(result(), ['0.3', '0']);
      assert.equal(view('surplus').hidden, false);
      for (const invalid of ['-1', '1e2', '0.001', '1,000', '1000000000']) {
        support.value = invalid;
        budget.input();
        assert.equal(support['aria-invalid'], 'true');
        assert.equal(controls['#budget-error'].hidden, false);
        assert.deepEqual(result(), ['—', '—']);
      }
      view('clear').click();
      assert.equal(focused, 'fee');
      assert.ok(fields.every(field => field.value === '' && field['aria-invalid'] === 'false'));
      assert.equal(controls['#budget-error'].hidden, true);
      assert.deepEqual(result(), ['—', '—']);
    """
    subprocess.run([node, "-"], input=script, encoding="utf8", cwd=STATIC_ROOT / "js", timeout=10, check=True)
