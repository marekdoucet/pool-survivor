"""
Source supplémentaire : prédictions Dimers (probabilité de victoire, prolongation incluse).

On lit uniquement la page publique https://www.dimers.com/nhl/predictions,
autorisée par leur robots.txt. Elle couvre la prochaine journée de matchs ;
avec une collecte quotidienne, chaque match reçoit sa prédiction Dimers avant
d'être joué. On n'utilise pas l'API interne du site.

Fin novembre 2026, Dimers a refait son site : l'ancienne page
/bet-hub/nhl/schedule (JSON « ng-state ») redirige ici. Les prédictions sont
maintenant des cartes HTML, une par match :
    <a class="prediction-card" href="/nhl/predictions/2026_66_tor_fla">
      <time datetime="2026-12-04T00:00:00Z">     début du match (UTC)
      deux blocs équipe, VISITEUR PUIS LOCAL :  logo …/official/FLA.svg,
        <span>Panthers</span>, <span class="prediction-card__probability">55.9%
Le lien finit par « local_visiteur » : on s'en sert pour vérifier l'ordre.
"""

import re
import html as _html
import sqlite3
import datetime as dt

import requests

import collect_moneypuck as cm
import collect_odds as co

URL = "https://www.dimers.com/nhl/predictions"
SOURCE = "dimers"
RE_CARTE = re.compile(r'<a class="prediction-card\b[^>]*href="([^"]*)"(.*?)</a>', re.S)
RE_DEBUT = re.compile(r'<time datetime="([^"]+)"')
RE_EQUIPE = re.compile(r'prediction-card__name">.*?official/([A-Za-z]+)\.svg.*?<span>(.*?)</span>'
                       r'.*?prediction-card__probability">\s*([\d.]+)\s*%', re.S)
RE_COMMENTAIRE = re.compile(r"<!--.*?-->", re.S)


class DimersError(Exception):
    pass


def team_code(team):
    """{Market: 'NY', Nickname: 'Rangers'} → NYR. Le surnom est unique dans la LNH."""
    code = co.team_code(f"{team['Market']} {team['Nickname']}")
    if code:
        return code
    nick = co.team_code(team["Nickname"]) or " " + team["Nickname"].lower()
    matches = {c for name, c in co.TEAM_CODES.items() if name.endswith(nick)}
    return matches.pop() if len(matches) == 1 else None


def parse_page(html, now=None):
    """→ {(game_date, away, home): (p_away, p_home)} pour les matchs pas encore commencés."""
    # Pas de section « predictions » = page refaite ou en maintenance. Une
    # section sans carte, par contre, est normale (journée sans match).
    if 'class="predictions"' not in html:
        raise DimersError("section « predictions » absente (la page a changé ?)")

    now = now or dt.datetime.now(dt.timezone.utc)
    games = {}
    for lien, carte in RE_CARTE.findall(html):
        debut, equipes = RE_DEBUT.search(carte), RE_EQUIPE.findall(carte)
        if not debut or len(equipes) != 2:
            continue   # carte sans probabilités (match reporté, etc.)
        start = dt.datetime.fromisoformat(debut.group(1).replace("Z", "+00:00"))
        if start <= now:
            continue
        (logo_a, nom_a, pa), (logo_h, nom_h, ph) = [
            (logo, _html.unescape(RE_COMMENTAIRE.sub("", nom)).strip(), float(p))
            for logo, nom, p in equipes]
        # Si Dimers inverse un jour l'ordre des blocs, on échoue plutôt que
        # d'enregistrer des probabilités à l'envers.
        if not lien.lower().endswith(f"_{logo_h}_{logo_a}".lower()):
            raise DimersError(f"ordre visiteur/local incertain : {nom_a} / {nom_h} ({lien})")
        away = team_code({"Market": "", "Nickname": nom_a})
        home = team_code({"Market": "", "Nickname": nom_h})
        if not away or not home:
            raise DimersError(f"équipe inconnue : {nom_a} / {nom_h}")
        s = pa + ph   # arrondis au dixième : la somme vaut 99,9 ou 100,1
        games[(start.astimezone(cm.TZ).date().isoformat(), away, home)] = (pa / s, ph / s)
    return games


def collect_dimers(db_path=cm.DB_PATH, today=None, session=None, now=None):
    """Ajoute/remplace les prédictions Dimers de l'instantané du jour.

    Contrairement aux casinos, on ne remplace que les matchs présents dans la
    page : ceux collectés plus tôt dans la journée restent.
    """
    snapshot = (today or dt.datetime.now(cm.TZ).date()).isoformat()
    collected_at = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
    session = session or requests.Session()
    r = session.get(URL, headers=cm.HEADERS, timeout=30)
    r.raise_for_status()
    games = parse_page(r.text, now)

    conn = sqlite3.connect(db_path)
    cm.init_db(conn)
    with conn:
        cm.ecrire_probs(conn, snapshot, SOURCE,
                        [(collected_at, g, a, h, round(pa, 4), round(ph, 4))
                         for (g, a, h), (pa, ph) in games.items()])
    conn.close()
    return games


if __name__ == "__main__":
    for (g, a, h), (pa, ph) in sorted(collect_dimers().items()):
        print(f"{g}  {a} @ {h}  {pa:.1%} / {ph:.1%}")
