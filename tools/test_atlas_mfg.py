"""Tests for the Manufacturing tab (tools/atlas_mfg.py): every tile and row is the fact sheet's, coloured by a rule
written here independently. Run: python3 -m pytest tools/test_atlas_mfg.py -q"""
import json, pathlib, re, sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import atlas_mfg as M

T = json.loads((ROOT / "docs/tapeout/facts.json").read_text())["targets"]
HTML = M.section()


def expected(name, v):
    if "slack" in name:
        return "pass" if v > 0 else "fail"
    if "violations" in name:
        return "pass" if v == 0 else "warn"
    return "pass" if v == 0 else "fail"


@pytest.mark.parametrize("key", sorted(T))
def test_glance_tiles_follow_the_fact_sheet(key):
    g = M.glance(T[key])
    for n, lab in M.GLANCE:
        f = M.fact(T[key], n)
        if not f or not isinstance(f["value"], (int, float)):
            continue
        tile = re.search(rf'<li class="mf-g mf-(\w+)"><span class="mf-gk">{re.escape(lab)}</span><span class="mf-gv">([^<]*)</span>', g)
        assert tile, (key, lab)
        assert tile.group(1) == expected(n, f["value"]), (key, lab, f["value"])
        want = (f'{f["value"]:+.3f} ns' if abs(f["value"]) < 1 else f'{f["value"]:+.2f} ns') if "slack" in n else M.fmt(f)
        assert tile.group(2) == want


def test_every_target_has_a_glance_strip():
    assert HTML.count('class="mf-glance"') == len(T)


def test_open_warnings_callout_matches_the_numbers():
    for key, t in T.items():
        nonzero = [n for n, _ in M.OPEN if M.fact(t, n) and M.fact(t, n)["value"] not in (0, None)]
        block = HTML.split(f'id="mf-{key}"')[1].split("</section>")[0]
        assert ("Open warnings, not zero" in block) == bool(nonzero), key


def test_every_value_shown_has_its_source():
    rows = re.findall(r'<tr><th scope="row">[^<]*</th><td>(.*?)</td></tr>', HTML)
    assert rows
    for r in rows:
        assert 'class="mf-pending"' in r or '<details class="mf-src">' in r, r[:80]
