"""Offline checks for the public shell and the browser-only planner data contract."""
from __future__ import annotations

from dataclasses import replace
from datetime import date
import json
from pathlib import Path
import shutil
import subprocess

from bs4 import BeautifulSoup
import pytest

from research_school_radar.extract import sample_candidate
from research_school_radar.site_assets import STATIC_ROOT, read_static_asset
from research_school_radar.site_detail import render_opportunity_detail
from research_school_radar.site_saved import write_saved_pages
from research_school_radar.site_filters import INTERNATIONAL_ROUTES
from research_school_radar.site_seo import SITE_URL


@pytest.fixture(scope="module")
def planner(tmp_path_factory):
    root = tmp_path_factory.mktemp("planner")
    write_saved_pages(root, i18n_source=read_static_asset("js/i18n.js"))
    return root


@pytest.mark.parametrize(("lang", "label", "prefix"), [
    ("en/", "Application planner", "../"), ("zh/", "申请计划", "../"), ("", "Application planner", ""),
])
def test_shell_keeps_static_language_links_without_private_data(planner, lang, label, prefix):
    page = BeautifulSoup((planner / lang / "saved.html").read_text(encoding="utf-8"), "html.parser")
    assert label in page.h1.get_text()
    assert page.select_one("link[rel=canonical]")["href"] == SITE_URL + (lang or "en/") + "saved.html"
    assert {link["hreflang"] for link in page.select("link[hreflang]")} == {"x-default", "en", "zh-Hans"}
    assert page.select_one("#planner-data")["href"] == prefix + "api/opportunities.json"
    assert page.select_one("meta[name=robots]")["content"].startswith("noindex")
    assert page.select_one("meta[name=referrer]")["content"] == "no-referrer"
    for script in page.select("script"):
        assert script["src"].startswith(prefix + "assets/js/")
        assert (STATIC_ROOT / "js" / Path(script["src"]).name).exists()
    assert not page.select_one("form, [data-save-edition]")
    labels = json.loads(page.select_one("#subscription-list")["data-filter-labels"])
    assert labels["country"]["Italy"] == ["Italy", "意大利"]
    assert labels["level"]["phd"] == ["Doctoral", "博士生"]
    assert page.select_one("#subscription-list")["data-international"].split("|") == list(INTERNATIONAL_ROUTES)
    assert labels["access"]["international"][1] == "国际生申请机会"
    assert labels["access"]["unconfirmed"][1] == "申请范围待核实"
    assert labels["condition"]["aid"][1] == "资助资格条件"
    assert labels["funding"]["competitive"][1] == "竞争性资助"
    assert {tab["href"] for tab in page.select(".planner nav a")} == {
        "#saved", "#calendar", "#subscriptions", "#compare", "#transfer"
    }
    assert all(page.select_one(a["href"]) is not None for a in page.select(".planner nav a"))
    if lang:
        assert not page.select(".lang-en, .lang-zh")
        assert not page.select("[data-label-en], [data-label-zh]")
        assert ("提前 7 天" if lang == "zh/" else "7 days before") in page.select_one("#calendar-alarm").get_text()


def test_saving_an_edition_preserves_existing_calendar_links():
    sample = sample_candidate({})
    candidate = replace(sample, identity_key='num:"4"', start_date=date(2099, 5, 22),
                        end_date=date(2099, 5, 26), deadline=date(2099, 2, 20), deadline_status="open")
    page = BeautifulSoup(render_opportunity_detail(candidate), "html.parser")
    assert page.select_one("[data-save-edition]")["data-save-edition"] == candidate.identity_key
    assert page.select_one(".cal-menu a[download]")
    assert page.select_one(".edition-tools a")["href"] == "../saved.html"
    closed = replace(candidate, deadline_status="closed", deadline=date(2000, 1, 1))
    assert "data-save-edition" not in render_opportunity_detail(closed)


def _run_script(source: str):
    node = shutil.which("node")
    if node is None:
        pytest.skip("Optional JavaScript checks require Node.js")
    setup = """
      global.window = {addEventListener() {}};
      global.document = {
        documentElement: {lang: 'en'}, addEventListener() {}, querySelectorAll() { return []; },
        getElementById(id) {
          if (id === 'subscription-list') return {dataset:{international:'__routes__'}};
        }
      };
      global.location = {search: ''};
      const assert = require('node:assert/strict');
      for (const name of ['bookmarks', 'planner-searches', 'planner-calendar', 'planner-transfer'])
        require('./' + name + '.js');
      const {SummaSaved: saved, SummaSearches: filters, SummaCalendar: cal, SummaTransfer: backup} = window;
    """
    setup = setup.replace("__routes__", "|".join(INTERNATIONAL_ROUTES))
    run = subprocess.run(
        [node, "-"], input=setup + source, encoding="utf8", capture_output=True,
        cwd=STATIC_ROOT / "js", timeout=10, check=True,
    )
    return run.stdout


def test_subscription_query_is_scoped_and_matches_filtered_ids():
    _run_script("""
      const query = saved.criteria('?token=secret&q=物理&page=4&topic=ai&country=Italy&level=phd&sort=deadline');
      assert.equal(query, 'q=%E7%89%A9%E7%90%86&topic=artificial+intelligence&country=Italy&level=phd');
      const record = {id:'a', country:'Italy|France', topics:'statistics|artificial intelligence', level:'master|phd'};
      assert.ok(filters.matches(record,query,{a:'物理学'}));
      assert.ok(!filters.matches(record,query,{}));
      assert.ok(!filters.matches(record,'country=unknown',{}));
      assert.ok(filters.matches({id:'x',topics:'',level:'', country:''},'country=unknown&level=unknown&topic=unknown',{}));
      assert.ok(!filters.matches(record,'country=Ita',{}));
      const results = filters.follow([query], [record], {a:'物理学'}, [{edition_id:'a'},{edition_id:'b'}]);
      assert.deepEqual(results[0][1], [{edition_id:'a'}]);
    """)


def test_subscriptions_keep_directory_order_and_only_current_matches():
    _run_script("""
      const index = [
        {id:'closed', funding:'funded', condition:'documents'},
        {id:'soon', funding:'funded', condition:'documents|references'},
        {id:'other', funding:'competitive', condition:'documents'},
        {id:'tie2', funding:'funded', condition:'english|documents'},
        {id:'tie1', funding:'funded', condition:'study|documents'},
        {id:'later', funding:'funded', condition:'documents'}
      ];
      // The open API uses a different ranking and omits an elapsed deadline.
      const open = ['later','missing','tie1','other','tie2','soon'].map(edition_id => ({edition_id}));
      const queries = ['funding=funded&condition=documents', 'condition=references',
                       'condition=english', 'month=2020-01'];
      const result = filters.follow(queries, index, {}, open);
      assert.deepEqual(result.map(([q,items]) => [q,items.map(x => x.edition_id)]), [
        [queries[0], ['soon','tie2','tie1','later']], [queries[1], ['soon']],
        [queries[2], ['tie2']], [queries[3], []]
      ]);
      assert.equal(open[0].edition_id,'later');
      assert.equal(index[0].id,'closed');
    """)


def test_subscription_deadline_and_seen_labels_survive_reordering():
    _run_script("""
      const node = (name,textContent='',css='') => ({
        name,textContent,css,children:[],
        append(...children) { this.children.push(...children); },
        replaceChildren() { this.children = []; },
      });
      const list = node('div');
      document.getElementById = () => list;
      const query = 'funding=funded', state = new Map([[saved.seenKey(query), '["multi"]']]);
      global.localStorage = {getItem: k => state.get(k),setItem: (k,v) => state.set(k,v)};
      const single = {edition_id:'single', application_deadline:'2030-02-03'};
      const multi = {edition_id:'multi', application_deadline:'2030-03-01',
                     sessions:[{application_deadline:'2030-01-01'},{application_deadline:'2030-03-01'}]};
      const draw = records => {
        filters.render({followed:[[query,records,'Funding']], node,
                        title:x=>x.edition_id, url:x=>x.edition_id+'.html', status:()=>{}});
        return list.children[0].children;
      };
      const collect = el => typeof el === 'string' ? el : el.textContent + el.children.map(collect).join('');
      const [,count,details,actions] = draw([single,multi]);
      const [first,second] = details.children[1].children;
      assert.match(collect(count), /2 open .* 1 unseen/);
      assert.match(collect(first), /Unseen.*Apply by 2030-02-03/);
      assert.equal(first.children.at(-1).href, 'single.html');
      assert.match(collect(second), /session deadlines/);
      assert.doesNotMatch(collect(second), /Unseen|Apply by 2030-03-01/);
      actions.children[0].onclick();
      assert.equal(actions.children[0].disabled, true);
      assert.deepEqual(JSON.parse(state.get(saved.seenKey(query))), ['single','multi']);
      document.documentElement.lang = 'zh-Hans';
      const [,zhCount,zhDetails] = draw([multi,single]);
      assert.match(collect(zhCount), /0 个未读/);
      assert.match(collect(zhDetails), /时段.*申请截止 2030-02-03/);
      assert.doesNotMatch(collect(zhDetails), /未读/);
    """)


def test_international_search_counts_explicit_routes_once_and_keeps_conditions():
    _run_script("""
      const q = saved.criteria('access=international&funding=funded&page=2');
      assert.equal(q, 'funding=funded&access=international');
      const row = {funding:'funded',access:'worldwide|nationality_priority'};
      assert.ok(filters.matches(row, q, {}));
      assert.equal(saved.accessValues('worldwide|us_visa').filter(k => k==='international').length, 1);
      for (const access of ['us_f1','us_limited','international_invited','us_visa','international_conditional']) {
        assert.ok(filters.matches({...row,access}, q, {}));
        assert.ok(!filters.matches({...row,access}, 'access=worldwide', {}));
      }
      for (const access of ['us_exception','nationality_priority','us_work_authorization','us_status',
                            'unconfirmed','developing_country_priority','',undefined]) {
        assert.ok(!filters.matches({...row,access}, q, {}));
      }
      assert.ok(!filters.matches({...row,funding:'competitive'}, q, {}));
    """)


def test_saved_applicant_conditions_are_independent_and_survive_backup():
    _run_script("""
      const q = saved.criteria('condition=aid&access=worldwide&level=phd&page=3');
      assert.equal(q, 'level=phd&access=worldwide&condition=aid');
      const old = {version:1, editions:['one'], searches:['country=France&benefit=travel']};
      const merged = saved.merge(old, {version:1, editions:[], searches:[q]});
      assert.deepEqual(saved.validate(JSON.parse(JSON.stringify(merged))).searches, [...old.searches, q]);
      const row = {level:'phd',access:'nationality_priority|worldwide',condition:'study|aid'};
      assert.ok(filters.matches(row, q, {}));
      assert.ok(!filters.matches({...row, access:'unconfirmed'}, q, {}));
      assert.ok(!filters.matches({...row, condition:'study'}, q, {}));
      assert.ok(filters.matches({...row, access:'unconfirmed'}, 'access=unconfirmed', {}));
      assert.match(filters.searchTitle(q), /Applicants.*Application details/);
    """)


def test_local_transfer_merges_without_duplicates_or_untrusted_fields():
    _run_script("""
      const first = {version:1, editions:['a'], searches:['level=phd']};
      const second = {version:1, editions:['b','a'], searches:[saved.criteria('q=地理'),'level=phd']};
      const data = backup.decode(backup.encode({...second, track:'ignored'}));
      assert.deepEqual(data,second);
      assert.deepEqual(saved.merge(first, data), {version:1, editions:['a','b'], searches:['level=phd','q=%E5%9C%B0%E7%90%86']});
      assert.equal(first.editions.length, 1);
      for (const patch of [{version:7}, {searches:['redirect=evil']}, {editions:[1]}, {searches:['q=%00']},
          {editions:Array(1001).fill('b')}, {searches:['']}, {searches:[{}]}])
        assert.throws(() => saved.validate({...first,...patch}));
      assert.throws(() => backup.decode('bad data!'));
      assert.throws(() => backup.encode({text:'x'.repeat(8000)}));
    """)


def test_cancelled_subscription_removes_its_local_read_history():
    _run_script("""
      const storage = new Map();
      global.localStorage = {
        getItem: key => storage.get(key) ?? null,
        setItem: (key, value) => storage.set(key, value),
        removeItem: key => storage.delete(key)
      };
      global.CustomEvent = class {};
      document.dispatchEvent = () => {};
      const query = 'q=summer';
      assert.ok(saved.toggle('searches',query));
      localStorage.setItem(saved.seenKey(query), '["first"]');
      assert.ok(saved.toggle('searches',query));
      assert.equal(localStorage.getItem(saved.seenKey(query)), null);
      assert.deepEqual(saved.state().searches, []);
      assert.ok(!JSON.stringify([...storage]).includes("summer"));
    """)


def test_calendar_excludes_closed_and_stale_windows_and_keeps_sessions_separate():
    _run_script("""
      const open = {application_status:'open',application_deadline:'2029-08-31'};
      const events = cal.deadlines([
        {...open,application_status:'closed'}, {...open,application_deadline:'2029-02-29'},
        {...open,application_deadline:'2029-01-01'}, {...open,sessions:[
          {name:'C',application_deadline:'2029-04-05'}, {name:'A',application_deadline:'2029-01-20'},
          {name:'B',application_deadline:'2029-03-02'}, {name:'D'}]}
      ], '2029-02-01');
      assert.deepEqual(events.map(e => [e.session,e.date]), [['B','2029-03-02'],['C','2029-04-05']]);
      assert.equal(cal.deadlines([open], '2029-08-31').length, 1);
    """)


def test_calendar_includes_a_verified_clock_only_for_its_own_edition():
    _run_script(r"""
      const record = {application_status:'open', application_deadline:'2027-01-11',
        application_cutoff:{utc:'2027-01-11T22:00:00Z',official:'23:00 CET',beijing:'2027-01-12 06:00'}};
      const event = {record,date:record.application_deadline,id:'winter',index:0,title:'School',url:'https://example.edu'};
      const result = cal.calendarFile([event],1);
      assert.ok(result.includes('DTSTART:20270111T220000Z\r\nDTEND:20270111T220100Z'));
      assert.ok(result.includes('TRIGGER:-P1D'));
      assert.match(cal.timeLabel(record), /23:00 CET/);
      for (const edit of [{sessions:[{}]}, {application_status:'closed'},
        {application_cutoff:{...record.application_cutoff, utc:'2027-02-29T22:00:00Z'}}]) {
        assert.equal(cal.timeLabel({...record,...edit}), '');
        assert.match(cal.calendarFile([{...event,record:{...record,...edit}}],0), /DTSTART;VALUE=DATE:/);
      }
    """)


def test_calendar_uses_the_shared_window_only_when_all_sessions_agree():
    _run_script(r"""
      const day = '2027-01-08';
      const lab = {name:'Lab',application_deadline:day}, talk = {name:'Talk',application_deadline:day};
      const record = {application_status:'open',application_deadline:day,sessions:[lab,talk],
        application_cutoff:{utc:'2027-01-08T00:00:00Z',official:'09:00 JST',beijing:'2027-01-08 08:00'}};
      const file = r => cal.calendarFile(cal.deadlines([r],'2027-01-01').map(event => ({
        ...event,id:'summer',title:event.session,url:'https://example.org'})),0);
      assert.match(cal.timeLabel(record), /09:00 JST/);
      assert.equal(file(record).split('DTSTART:20270108T000000Z').length, 3);
      for (const sessions of [[lab], [lab,{}], [lab,{...talk,application_deadline:'2027-01-07'}]]) {
        assert.equal(cal.timeLabel({...record,sessions}), '');
        assert.doesNotMatch(file({...record,sessions}), /DTSTART:/);
      }
    """)


def test_calendar_export_escapes_folds_and_obeys_reminder_setting():
    text = _run_script(r"""
      const event = {date:'2028-02-29',id:'一\r\nBAD:input',index:0,
        title:'Young scholars, science; research\r\nBEGIN:VEVENT' + '汉字'.repeat(42),url:'https://example.edu'};
      assert.ok(!cal.calendarFile([event],0).includes('VALARM'));
      assert.throws(() => cal.calendarFile([event],-5));
      console.log(JSON.stringify(cal.calendarFile([event],3)));
    """)
    raw = json.loads(text)
    assert all(len(line.encode("utf8")) <= 75 for line in raw.split("\r\n"))
    unfolded = raw.replace("\r\n ", "")
    assert unfolded.count("\r\nBEGIN:VEVENT\r\n") == 1
    assert "TRIGGER:-P3D\r\n" in unfolded
    assert "DTEND;VALUE=DATE:20280301\r\n" in unfolded
    assert r"scholars\, science\; research\nBEGIN:VEVENT" in unfolded
    assert "汉字" * 42 in unfolded
    assert "\r\nBAD:" not in unfolded
    assert raw.endswith("\r\nEND:VCALENDAR\r\n")
