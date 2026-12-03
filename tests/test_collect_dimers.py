import datetime as dt
import sqlite3
from pathlib import Path

import pytest

import collect_dimers as cd
import collect_moneypuck as cm
import collect_odds as co

HTML = (Path(__file__).parent / "fixtures" / "dimers_predictions.htm").read_text(encoding="utf-8")
BEFORE = dt.datetime(2026, 12, 3, 12, 0, tzinfo=dt.timezone.utc)


def test_parse_real_page():
    games = cd.parse_page(HTML, now=BEFORE)
    assert len(games) == 12
    # Visiteur puis local, comme au calendrier LNH : FLA @ TOR
    pa, ph = games[("2026-12-03", "FLA", "TOR")]
    assert pa + ph == pytest.approx(1)
    assert pa == pytest.approx(0.559, abs=1e-3)
    # Codes Dimers LA, NJ et SJ : on passe par le surnom
    assert {("SJS", "NYR"), ("NJD", "OTT"), ("MIN", "LAK")} <= {(a, h) for _g, a, h in games}
    # 03 h UTC le 4 = 22 h HE le 3 : reste au 3 décembre
    assert {g for g, _a, _h in games} == {"2026-12-03"}


def test_started_games_skipped():
    # Les 5 matchs de 00 h UTC sont commencés, il reste les 7 de 00 h 30 et plus tard
    after_first = dt.datetime(2026, 12, 4, 0, 10, tzinfo=dt.timezone.utc)
    assert len(cd.parse_page(HTML, now=after_first)) == 7


def test_page_without_predictions_is_an_error():
    with pytest.raises(cd.DimersError):
        cd.parse_page("<html>maintenance</html>")


def test_day_without_games_is_not_an_error():
    assert cd.parse_page('<div class="predictions"></div>', now=BEFORE) == {}


def test_swapped_order_is_an_error():
    # Lien « visiteur_local » au lieu de « local_visiteur » : on refuse
    inverse = HTML.replace("2026_66_tor_fla", "2026_66_fla_tor")
    with pytest.raises(cd.DimersError, match="ordre"):
        cd.parse_page(inverse, now=BEFORE)


def test_consensus_three_sources_renormalized(tmp_path):
    conn = sqlite3.connect(tmp_path / "t.db")
    co.init_db(conn)
    rows = [
        ("A", "VAN", "COL", 0.30, "moneypuck"), ("A", "VAN", "COL", 0.20, "dimers"),
        ("A", "VAN", "COL", 0.25, "market"),
        ("B", "TOR", "MTL", 0.50, "moneypuck"), ("B", "TOR", "MTL", 0.60, "dimers"),
        ("C", "SEA", "CHI", 0.45, "moneypuck"),
    ]
    conn.executemany("INSERT INTO probs VALUES ('s','t',?,?,?,?,1-?,?)",
                     [(g, a, h, p, p, s) for g, a, h, p, s in rows])
    w = {"market": 0.6, "moneypuck": 0.2, "dimers": 0.2}
    assert co.build_consensus(conn, "s", w) == (1, 2)
    cons = dict(((g), pa) for g, pa in conn.execute(
        "SELECT game_date, p_away FROM probs WHERE source='consensus'"))
    assert cons["A"] == pytest.approx(0.6 * 0.25 + 0.2 * 0.30 + 0.2 * 0.20, abs=1e-4)
    assert cons["B"] == pytest.approx(0.55)   # poids 0,2 / 0,2 renormalisés
    assert cons["C"] == 0.45


@pytest.mark.parametrize("market, nick, code", [
    ("NY", "Rangers", "NYR"), ("NY", "Islanders", "NYI"), ("Montréal", "Canadiens", "MTL"),
    ("LA", "Kings", "LAK"), ("St. Louis", "Blues", "STL"), ("Utah", "Mammoth", "UTA"),
    ("TB", "Lightning", "TBL"), ("Vegas", "Golden Knights", "VGK"),
])
def test_team_code_short_markets(market, nick, code):
    assert cd.team_code({"Market": market, "Nickname": nick}) == code
