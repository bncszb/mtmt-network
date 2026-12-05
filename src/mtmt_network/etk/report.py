"""Build the slide deck (Hungarian HTML) and export every figure in three sizes.

    uv run python -m mtmt_network.etk.report            # -> reports/etk/

Writes ``index.html`` (the deck; arrow keys or click to move, print to PDF
for one slide per page), ``figures/{s,m,l}/*.png`` and ``numbers.json`` (the
values quoted on the slides).
"""

from __future__ import annotations

import argparse
import html
import json
import math
from dataclasses import asdict
from functools import partial
from pathlib import Path

import matplotlib as mpl
import networkx as nx
import pandas as pd
import segno

from mtmt_network.etk import analysis as A
from mtmt_network.etk import plots as P

REPO = "bncszb/mtmt-network"
NOTEBOOK_URL = f"https://colab.research.google.com/github/{REPO}/blob/main/notebooks/etk_deck.ipynb"
"""The notebook that follows the deck step by step."""

FACULTY_NAMES = {
    "PTE": "Pécsi Tudományegyetem, Egészségtudományi Kar",
    "SE": "Semmelweis Egyetem, Egészségtudományi Kar",
    "SZTE": "Szegedi Tudományegyetem, Egészségtudományi és Szociális Képzési Kar",
    "DE": "Debreceni Egyetem, Egészségügyi és Népegészségügyi Kar (2022-től ETK)",
}

FIGURES = {
    "01_adatszures": "Adatszűrés lépései: cikkek és szerzők száma",
    "02_cikkek_evente": "Tudományos cikkek évente karonként, és a közös cikkek",
    "03_kozos_halozat": "A négy kar közös társszerzői hálózata (legnagyobb komponens)",
    "04_louvain_karonkent": "Karonkénti hálózatok (legnagyobb komponens) Louvain-közösségekkel",
    "05_fokszameloszlas": "Fokszámeloszlás és Barabási–Albert összehasonlítás",
    "06_cpm_kozossegek": "CPM átfedő közösségek és többes tagság",
    "07_idobeli_valtozas": "Hálózati mutatók hároméves mozgóablakban",
    "08_karparok": "Közös cikkek karpáronként",
    "09_brokerek": "A legnagyobb közöttiségű szerzők",
    "10_brokerek_halozaton": "A brókerek helye a közös hálózatban",
    "11_brokerek_kiesese": "Brókerek eltávolításának szimulációja",
    "12_kvartilisek": "Cikkek folyóirat-kvartilis szerint",
    "13_sajat_folyoirat": "A leggyakoribb folyóirat részesedése és hivatkozottsága",
    "14_halozat_minoseg": "Hálózati és tudományos mutatók karonként",
    "15_atfedes_koteserosseg": "Szomszédsági átfedés a kötéserő függvényében",
    "16_koteserosseg_h_index": "Átlagos kötéserő és h-index",
}


# --- Formatting -----------------------------------------------------------------


def num(x: float, digits: int = 0) -> str:
    """Hungarian number format: decimal comma, thin space thousands."""
    if x is None or (isinstance(x, float) and math.isnan(x)):
        return "–"
    s = f"{x:,.{digits}f}"
    return s.replace(",", " ").replace(".", ",").replace("-", "−")


def pct(x: float, digits: int = 0) -> str:
    return f"{num(100 * x, digits)}%"


def pval(p: float) -> str:
    return "p < 0,001" if p < 0.001 else f"p = {num(p, 3)}"


def esc(s: object) -> str:
    return html.escape(str(s))


# --- Analysis -------------------------------------------------------------------


def run(authorships: Path, authors: Path, out: Path) -> None:
    figures = out / "figures"
    data = A.load(authorships, authors)
    g = A.build_network(data.articles, data.people)
    h = A.largest(g)
    table = A.faculty_table(g)
    check = A.affiliation_check(data)
    per_year = A.per_year(data)
    shared = A.shared_matrix(data)
    pairs = A.cross_pairs(g)
    fit, degrees, ba_degrees = A.degree_fit(g)
    cpm = A.cpm(g)
    time_table = A.over_time(data)
    brokers = A.brokers(g, 10)
    removal = A.removal(g, 30, 20)
    ties = A.tie_table(g)
    author_ties = A.author_ties(g, ties, data)
    quality = A.quality_table(data, g)
    quartiles = A.quartile_shares(data)
    journals = A.journal_concentration(data)

    asym = A.binned(ties["v"], ties["Q"])
    sym = A.by_value(ties["w"], ties["O"])
    tie_bins = A.binned(author_ties["v"], author_ties["h_index"])
    corr = {
        "Q_v": A.spearman(ties["v"], ties["Q"]),
        "O_w": A.spearman(ties["w"], ties["O"]),
        "O_newman": A.spearman(ties["newman"], ties["O"]),
    }
    success = {}
    for col in ("v", "weak_share", "cross_share", "Q"):
        for target in ("h_index", "citations_independent"):
            success[(col, target)] = (
                A.spearman(author_ties[col], author_ties[target]),
                A.partial_spearman(
                    author_ties[col], author_ties[target], author_ties["papers"]
                ),
            )

    # --- Figures ---
    print("Figures ->", figures)
    pos = P.layout_combined(h)
    broker_ids = {n for n in h if h.nodes[n]["name"] in set(brokers["name"].head(8))}
    faculty_nets = {}
    for f in A.FACULTIES:
        fg = A.largest(A.faculty_network(g, f))
        faculty_nets[f] = (fg, A.louvain(fg), nx.spring_layout(fg, seed=1))
    faculty_of = {n: g.nodes[n]["faculty"] for n in g}

    draws = {
        "01_adatszures": partial(P.draw_funnel, funnel=data.funnel),
        "02_cikkek_evente": partial(P.draw_articles_per_year, per_year=per_year),
        "03_kozos_halozat": partial(P.draw_network, h=h, pos=pos, labels=12),
        "04_louvain_karonkent": partial(
            P.draw_faculty_communities, networks=faculty_nets
        ),
        "05_fokszameloszlas": partial(
            P.draw_degree, degrees=degrees, ba_degrees=ba_degrees, fit=fit
        ),
        "06_cpm_kozossegek": partial(P.draw_cpm, result=cpm, faculty_of=faculty_of),
        "07_idobeli_valtozas": partial(P.draw_over_time, table=time_table),
        "08_karparok": partial(P.draw_shared_heatmap, matrix=shared),
        "09_brokerek": partial(P.draw_brokers, table=brokers),
        "10_brokerek_halozaton": partial(
            P.draw_network, h=h, pos=pos, highlight=broker_ids
        ),
        "11_brokerek_kiesese": partial(P.draw_removal, table=removal),
        "12_kvartilisek": partial(P.draw_quartiles, shares=quartiles),
        "13_sajat_folyoirat": partial(P.draw_journals, concentration=journals),
        "14_halozat_minoseg": partial(P.draw_network_vs_quality, quality=quality),
        "15_atfedes_koteserosseg": partial(P.draw_overlap, asym=asym, sym=sym),
        "16_koteserosseg_h_index": partial(
            P.draw_ties_vs_h, authors=author_ties, bins=tie_bins
        ),
    }
    assert set(draws) == set(FIGURES)
    for name, draw in draws.items():
        P.export(name, draw, figures)
        print("  ", name)
    (figures / "README.md").write_text(_figure_index(), encoding="utf-8")

    # --- Numbers ---
    pp = data.per_paper
    members_n = len(A.members(data))
    in_network = sum(1 for n in g if g.degree(n) > 0)
    targeted = removal[removal["strategy"] == "targeted"].set_index("removed")
    random_ = removal[removal["strategy"] == "random"].set_index("removed")
    numbers = {
        "period": f"{A.YEAR_FROM}–{A.YEAR_TO}",
        "funnel": [asdict(s) for s in data.funnel],
        "members": members_n,
        "in_network": in_network,
        "links": g.number_of_edges(),
        "largest": len(h),
        "affiliation": {
            "multi": check.multi,
            "multi_share": check.multi_share,
            "rows_multi": check.rows_multi,
        },
        "shared_articles": int(pp["shared"].sum()),
        "articles": len(pp),
        "cross_links": len(pairs),
        "faculty_table": table.to_dict(),
        "shared_matrix": shared.to_dict(),
        "degree_fit": asdict(fit),
        "cpm": {
            "k": cpm.k,
            "communities": len(cpm.communities),
            "covered": cpm.covered,
            "overlapping": cpm.overlapping,
            "mixed": cpm.mixed,
            "sizes": cpm.sizes[:10],
        },
        "brokers": brokers.to_dict(orient="records"),
        "removal_30": {
            "targeted_cross": float(targeted.loc[30, "cross_links"]),
            "random_cross": float(random_.loc[30, "cross_links"]),
            "targeted_largest": float(targeted.loc[30, "largest"]),
            "random_largest": float(random_.loc[30, "largest"]),
            "start_largest": float(targeted.loc[0, "largest"]),
        },
        "tie_correlations": {k: asdict(v) for k, v in corr.items()},
        "success": {
            f"{c}~{t}": {"raw": asdict(r), "partial_papers": asdict(p)}
            for (c, t), (r, p) in success.items()
        },
        "quality": quality.to_dict(),
        "quartiles": quartiles.to_dict(),
        "journals": [asdict(j) for j in journals],
    }
    (out / "numbers.json").write_text(
        json.dumps(numbers, ensure_ascii=False, indent=1, default=float),
        encoding="utf-8",
    )

    deck = _deck(
        data=data,
        numbers=numbers,
        table=table,
        check=check,
        pairs=pairs,
        fit=fit,
        cpm=cpm,
        brokers=brokers,
        corr=corr,
        success=success,
        quality=quality,
        journals=journals,
    )
    (out / "index.html").write_text(deck, encoding="utf-8")
    print("Deck ->", out / "index.html")


def _figure_index() -> str:
    lines = [
        "# Ábrák",
        "",
        "Minden ábra három méretben, 16:9 arányban, 200 dpi:",
        "",
        "| mappa | méret | képpont | mire |",
        "|---|---|---|---|",
        "| `s/` | 6,4 × 3,6 hüvelyk | 1280 × 720 | negyed/fél dia, nagyobb betűk |",
        "| `m/` | 9,6 × 5,4 hüvelyk | 1920 × 1080 | fél–teljes dia |",
        "| `l/` | 13,33 × 7,5 hüvelyk | 2666 × 1500 | teljes dia (PowerPoint 16:9) |",
        "",
        "Újragenerálás: `uv run python -m mtmt_network.etk.report`",
        "",
        "| fájl | tartalom |",
        "|---|---|",
    ]
    lines += [f"| `{name}.png` | {desc} |" for name, desc in FIGURES.items()]
    return "\n".join(lines) + "\n"


# --- Deck -----------------------------------------------------------------------


def _fig(name: str, alt: str | None = None, size: str = "l") -> str:
    """Full-width figures use the large export, figures in a column the small
    one (relatively larger text)."""
    return (
        f'<img class="fig" src="figures/{size}/{name}.png" '
        f'alt="{esc(alt or FIGURES[name])}">'
    )


def _notebook_box() -> str:
    """QR code and link of the follow-along notebook."""
    qr = segno.make(NOTEBOOK_URL, error="m").svg_inline(
        dark="#1d1d1f", border=1, omitsize=True
    )
    return (
        '<a class="notebook" href="'
        + esc(NOTEBOOK_URL)
        + '" target="_blank">'
        + qr
        + "<span><b>Kövesd a notebookban</b><br>Ugyanezek a lépések és ábrák, "
        "Google Colabban futtatható<br><small>notebooks/etk_deck.ipynb</small></span>"
        "</a>"
    )


def _slide(title: str, body: str, *, kicker: str = "", cls: str = "") -> str:
    k = f'<div class="kicker">{esc(kicker)}</div>' if kicker else ""
    return (
        f'<section class="slide {cls}">{k}<h2>{esc(title)}</h2>'
        f'<div class="body">{body}</div></section>'
    )


def _table(head: list[str], rows: list[list[str]], cls: str = "") -> str:
    th = "".join(f"<th>{h}</th>" for h in head)
    tr = "".join("<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>" for r in rows)
    return (
        f'<table class="{cls}"><thead><tr>{th}</tr></thead><tbody>{tr}</tbody></table>'
    )


def _fac(f: str) -> str:
    return f'<span class="fac" style="--c:{P.COLORS[f]}">{f}</span>'


def _corr_cell(c: A.Correlation) -> str:
    return f"ρ = {num(c.rho, 2)}<br><small>{pval(c.p)}</small>"


def _deck(
    *,
    data: A.Data,
    numbers: dict,
    table: pd.DataFrame,
    check: A.AffiliationCheck,
    pairs: pd.DataFrame,
    fit: A.PowerLawFit,
    cpm: A.CpmResult,
    brokers: pd.DataFrame,
    corr: dict[str, A.Correlation],
    success: dict,
    quality: pd.DataFrame,
    journals: list[A.JournalConcentration],
) -> str:
    F = A.FACULTIES
    n = numbers
    period = n["period"]
    rem = n["removal_30"]
    best_connected = max(F, key=lambda f: table.loc["largest_share", f])
    least_connected = min(F, key=lambda f: table.loc["largest_share", f])
    top_pair = max(
        ((a, b) for i, a in enumerate(F) for b in F[i + 1 :]),
        key=lambda p: n["shared_matrix"][p[0]][p[1]],
    )
    best_h = max(F, key=lambda f: quality.loc["h_mean", f])
    best_q1 = max(F, key=lambda f: quality.loc["q1_share", f])
    v_h_raw, v_h_partial = success[("v", "h_index")]
    weak_raw, weak_partial = success[("weak_share", "h_index")]
    cross_raw, cross_partial = success[("cross_share", "h_index")]
    own = [j for j in journals if j.cites_in < j.cites_out]

    slides: list[str] = []

    # 1. Title
    slides.append(
        '<section class="slide title">'
        '<div class="stripe">'
        + "".join(f'<i style="background:{P.COLORS[f]}"></i>' for f in F)
        + "</div>"
        "<h1>Egészségtudományi karok társszerzői hálózatai</h1>"
        "<p class='sub'>Összehasonlító elemzés a Granovetter-hipotézis és a komplex "
        "hálózatelmélet kontextusában</p>"
        f"<p class='meta'>PTE · SE · SZTE · DE — tudományos folyóiratcikkek, {period}<br>"
        "Adatforrás: Magyar Tudományos Művek Tára (MTMT2)</p>"
        + _notebook_box()
        + "</section>"
    )

    # 2. Questions
    slides.append(
        _slide(
            "Kutatási kérdések",
            '<div class="cards">'
            "<div><b>1. Hálózati architektúra</b><p>Elszigetelt „külön világok” a karok, "
            "vagy egy központi intézmény köré szerveződő csillagstruktúra?</p></div>"
            "<div><b>2. Hídemberek</b><p>Kik kötik össze a karokat, és szétesne-e az "
            "együttműködés a kiesésükkel?</p></div>"
            "<div><b>3. Tudományos minőség</b><p>A legjobb együttműködési hálózat "
            "tudománymetriailag is erősebb kart jelent? Mit mutat a saját lapban "
            "publikálás?</p></div>"
            "<div><b>4. Granovetter-hipotézis</b><p>Magasabb h-indexet érnek-e el a "
            "gyengébb, alkalmi kötésekkel rendelkező kutatók?</p></div>"
            "</div>",
            kicker="Bevezetés",
        )
    )

    # 3. Sample
    rows = [[_fac(f), esc(FACULTY_NAMES[f])] for f in F]
    slides.append(
        _slide(
            "Minta és módszer",
            '<div class="cols"><div>'
            + _table(["", "Kar"], rows, "compact left")
            + "</div><div class='notes'><ul>"
            f"<li><b>Időszak:</b> {period}, 15 teljes év (2026 még hiányos)</li>"
            "<li><b>Csomópont:</b> kutató (MTMT-szerzőazonosító)</li>"
            "<li><b>Él:</b> közös tudományos cikk; súly = közös cikkek száma, "
            "illetve Newman-súly Σ 1/(nₚ − 1)</li>"
            "<li><b>Eszközök:</b> Python, NetworkX, pandas</li>"
            "<li><b>Teljesítmény:</b> h-index és hivatkozások a szerzők MTMT "
            "összefoglaló táblázatából (teljes pálya)</li>"
            "</ul></div></div>",
            kicker="Adatok",
        )
    )

    # 4. Funnel
    last = data.funnel[-1]
    slides.append(
        _slide(
            "Adatgyűjtés és szűrés",
            '<div class="cols wide-left"><div>'
            + _fig("01_adatszures", size="s")
            + "</div><div class='notes'><ul>"
            "<li>A négy kar (és minden alegysége) összes MTMT-folyóiratcikke</li>"
            "<li>Absztraktok és egyéb nem teljes cikkek kizárva (<i>Article</i> altípus)</li>"
            f"<li>{A.MAX_AUTHORS} szerzőnél többes cikkek kizárva (mindenkit összekötnének)</li>"
            f"<li><b>{num(last.people)}</b> kari kutató, <b>{num(last.papers)}</b> cikk; "
            f"közülük {num(n['in_network'])} főnek van kari társszerzője</li>"
            "<li>Külső társszerzők kimaradnak a hálózatból</li>"
            "</ul></div></div>",
            kicker="Adatok",
        )
    )

    # 5. Affiliation check
    slides.append(
        _slide(
            "Kari besorolás ellenőrzése",
            '<div class="cols"><div class="notes"><p>Az MTMT cikkenként tárolja, melyik '
            "kart adta meg a szerző. Minden kutatót ahhoz a karhoz soroltunk, amelyet a "
            "legtöbb cikkén megadott.</p>"
            f'<div class="big">{num(check.multi)} / {num(check.members)}</div>'
            f"<p>kutató adott meg valaha egynél több vizsgált kart "
            f"({pct(check.multi_share, 1)}); egy cikken belül két kart "
            f"{num(check.rows_multi)} esetben.</p>"
            "<p><b>Következmény:</b> a „leggyakoribb kar” szabály gyakorlatilag "
            "egyértelmű, a többes affiliáció nem torzítja az eredményeket.</p></div><div>"
            + _table(
                ["Kutató", "Besorolás", *F],
                [
                    [esc(r["name"]), _fac(r["faculty"]), *[num(r[f]) for f in F]]
                    for _, r in check.examples.iterrows()
                ],
                "compact",
            )
            + "<p class='caption'>Cikkek száma karonként, amelyen az adott kart "
            "megadta.</p></div></div>",
            kicker="Adatok",
        )
    )

    # 6. Per year
    slides.append(
        _slide(
            "Publikációs aktivitás évente",
            _fig("02_cikkek_evente")
            + f"<p class='takeaway'>Az {num(n['articles'])} cikkből csak "
            f"<b>{num(n['shared_articles'])}</b> ({pct(n['shared_articles'] / n['articles'], 1)}) "
            "készült két vagy több kar szerzőivel.</p>",
            kicker="Makroszint",
        )
    )

    # 7. Combined network
    slides.append(
        _slide(
            "A négy kar közös hálózata",
            '<div class="cols wide-left"><div>'
            + _fig("03_kozos_halozat", size="s")
            + "</div><div class='notes'><ul>"
            f"<li>{num(n['members'])} kutató, {num(n['links'])} társszerzői kapcsolat</li>"
            f"<li>Legnagyobb összefüggő komponens: <b>{num(n['largest'])}</b> fő</li>"
            f"<li>Karközi kapcsolat: <b>{num(n['cross_links'])}</b> "
            f"({pct(n['cross_links'] / n['links'], 1)})</li>"
            "<li>Szín: kar · méret: cikkek száma · fekete él: karközi kapcsolat</li>"
            "</ul><p class='takeaway'>Négy jól elkülönülő tömb, vékony hidakkal.</p>"
            "</div></div>",
            kicker="Makroszint",
        )
    )

    # 8. Faculty metrics table
    metric_rows = [
        ("Kutatók", "people", 0),
        ("Kapcsolatok", "links", 0),
        ("Sűrűség", "density", 3),
        ("Átlagos fokszám", "avg_degree", 1),
        ("Legnagyobb komponens aránya", "largest_share", 2),
        ("Klaszterezettség", "clustering", 2),
        ("Louvain-közösségek", "communities", 0),
        ("Modularitás (Q)", "modularity", 2),
    ]
    slides.append(
        _slide(
            "Kari hálózatok alapmutatói",
            _table(
                ["", *[_fac(f) for f in F]],
                [
                    [label, *[num(table.loc[key, f], d) for f in F]]
                    for label, key, d in metric_rows
                ],
                "metrics",
            )
            + f"<p class='takeaway'>A {_fac(best_connected)} hálózata a legösszefüggőbb "
            f"({pct(table.loc['largest_share', best_connected])} egy komponensben), a "
            f"{_fac(least_connected)} a legszétszabdaltabb "
            f"({pct(table.loc['largest_share', least_connected])}). A magas modularitás "
            "(≈0,6–0,7) mindenhol erős belső csoportokra utal.</p>",
            kicker="Makroszint",
        )
    )

    # 9. Degree distribution
    verdict = (
        "a log-normális eloszlás sem illeszkedik szignifikánsan jobban"
        if not fit.lognormal_better
        else "a log-normális eloszlás szignifikánsan jobban illeszkedik"
    )
    slides.append(
        _slide(
            "Skálafüggetlen-e a hálózat?",
            '<div class="cols wide-left"><div>'
            + _fig("05_fokszameloszlas", size="s")
            + "</div><div class='notes'><ul>"
            f"<li>Hatványfüggvény csak a farokra illeszthető: k ≥ {fit.k_min}, "
            f"{fit.tail} kutató</li>"
            f"<li><b>γ ≈ {num(fit.gamma, 1)}</b> (a várt ≈2,5 helyett); azonos méretű "
            f"BA-modellnél γ ≈ {num(fit.ba_gamma, 1)}</li>"
            f"<li>Likelihood-hányados teszt: {verdict} ({pval(fit.ratio_p)})</li>"
            "</ul><p class='takeaway'>Kis, intézményileg zárt hálózat: nincsenek "
            "„szuperhubok”, a skálafüggetlen modell csak korlátozottan érvényes.</p>"
            "</div></div>",
            kicker="Modellilleszkedés",
        )
    )

    # 10. Louvain
    slides.append(
        _slide(
            "Közösségek karonként (Louvain)",
            _fig("04_louvain_karonkent")
            + "<p class='takeaway'>Modularitás: "
            + " · ".join(f"{_fac(f)} {num(table.loc['modularity', f], 2)}" for f in F)
            + ". A karokon belül is elkülönülő kutatócsoportok (tanszékek, témák) "
            "rajzolódnak ki. Az ábra a karok legnagyobb összefüggő komponensét mutatja, "
            "ezért kevesebb a közösség, mint a táblázatban.</p>",
            kicker="Mezoszint",
        )
    )

    # 11. CPM
    slides.append(
        _slide(
            "Átfedő közösségek (CPM, k-klikk perkoláció)",
            '<div class="cols wide-left"><div>'
            + _fig("06_cpm_kozossegek", size="s")
            + "</div><div class='notes'><ul>"
            f"<li>k = {cpm.k}: négy fős klikkek láncolata (Palla és mtsai, 2005)</li>"
            f"<li><b>{len(cpm.communities)}</b> közösség, {num(cpm.covered)} kutatót "
            "fednek le</li>"
            f"<li><b>{num(cpm.overlapping)}</b> kutató több közösség tagja (mᵢ ≥ 2)</li>"
            f"<li>{cpm.mixed} közösségben van több kar kutatója</li>"
            f"<li>A legnagyobb közösség {num(cpm.sizes[0])} fős</li>"
            "</ul></div></div>",
            kicker="Mezoszint",
        )
    )

    # 12. Over time
    slides.append(
        _slide(
            "Időbeli változás, hároméves ablakok",
            _fig("07_idobeli_valtozas"),
            kicker="Dinamika",
        )
    )

    # 13. Between faculties
    top_pairs = pairs.head(6)
    slides.append(
        _slide(
            "Karok közötti társszerzőség",
            '<div class="cols"><div>'
            + _fig("08_karparok", size="s")
            + "</div><div>"
            + _table(
                ["Kutató", "", "Kutató", "", "Közös cikk"],
                [
                    [
                        esc(r["a"]),
                        _fac(r["fa"]),
                        esc(r["b"]),
                        _fac(r["fb"]),
                        num(r["weight"]),
                    ]
                    for _, r in top_pairs.iterrows()
                ],
                "compact",
            )
            + f"<p class='takeaway'>Nincs központi kar: a legerősebb pár "
            f"{_fac(top_pair[0])}–{_fac(top_pair[1])} "
            f"({n['shared_matrix'][top_pair[0]][top_pair[1]]} közös cikk). Inkább "
            "egyéni kapcsolatok, mint intézményi csillag.</p></div></div>",
            kicker="1. kérdés",
        )
    )

    # 14. Brokers
    slides.append(
        _slide(
            "Hídemberek (brókerek)",
            '<div class="cols"><div>'
            + _fig("09_brokerek", size="s")
            + "</div><div>"
            + _fig("10_brokerek_halozaton", size="s")
            + "</div></div><p class='takeaway'>Közöttiségi centralitás (Newman, 2001; "
            "Burt-féle szerkezeti lyukak): ők kötik össze a karok és csoportok "
            "kutatóit.</p>",
            kicker="2. kérdés",
        )
    )

    # 15. Removal
    slides.append(
        _slide(
            "Mi történik, ha a brókerek kiesnek?",
            '<div class="cols wide-left"><div>'
            + _fig("11_brokerek_kiesese", size="s")
            + "</div><div class='notes'>"
            f'<div class="big">−{pct(1 - rem["targeted_cross"])}</div>'
            "<p>karközi kapcsolat tűnik el a 30 legnagyobb közöttiségű kutató "
            f"(a szerzők ~{pct(30 / n['members'])}-a) kiesésével; véletlen eltávolításnál "
            f"csak −{pct(1 - rem['random_cross'])}.</p>"
            f"<p>A legnagyobb komponens {pct(rem['start_largest'])} → "
            f"{pct(rem['targeted_largest'])}: a karokon belüli hálózatok egyben maradnak, "
            "a <b>karok közötti híd</b> törékeny.</p></div></div>",
            kicker="2. kérdés",
        )
    )

    # 16. Quality: quartiles
    q_rows = [
        ("Cikkek", "articles", 0, False),
        ("D1+Q1 arány", "q1_share", 0, True),
        ("Kvartilis nélküli lap", "no_quartile_share", 0, True),
        ("Átlagos hivatkozás / cikk", "citations_mean", 1, False),
        ("Független hivatkozások aránya", "independent_share", 0, True),
        ("Tagok átlagos h-indexe", "h_mean", 1, False),
        ("… független hivatkozásokból", "h_indep_mean", 1, False),
    ]
    slides.append(
        _slide(
            "Tudományos minőség karonként",
            '<div class="cols"><div>'
            + _fig("12_kvartilisek", size="s")
            + "</div><div>"
            + _table(
                ["", *[_fac(f) for f in F]],
                [
                    [
                        label,
                        *[
                            (
                                pct(quality.loc[k, f])
                                if is_pct
                                else num(quality.loc[k, f], d)
                            )
                            for f in F
                        ],
                    ]
                    for label, k, d, is_pct in q_rows
                ],
                "metrics compact",
            )
            + "<p class='caption'>Impakt faktor nem nyilvános az MTMT-ben; helyette "
            "SJR-kvartilis.</p></div></div>",
            kicker="3. kérdés",
        )
    )

    # 17. Own journal
    slides.append(
        _slide(
            "Publikálás a „saját” lapban",
            _fig("13_sajat_folyoirat")
            + "<p class='takeaway'>"
            + (
                "Minden karnál a leggyakoribb (jellemzően hazai, kvartilis nélküli) lap "
                "cikkei kevesebb hivatkozást kapnak, mint a többi folyóiratban megjelentek. "
                if len(own) == len(journals)
                else ""
            )
            + "A sok publikáció egy hazai lapban nem jár tudománymetriai haszonnal.</p>",
            kicker="3. kérdés",
        )
    )

    # 18. Network vs quality
    slides.append(
        _slide(
            "Jobb hálózat = jobb tudomány?",
            _fig("14_halozat_minoseg")
            + f"<p class='takeaway'>A legmagasabb átlagos h-index: {_fac(best_h)}; a "
            f"legtöbb D1+Q1 cikk: {_fac(best_q1)}; a legsűrűbb belső hálózat: "
            f"{_fac(best_connected)}. Négy karból nem lehet statisztikai következtetést "
            "levonni, ezért a következő diákon egyéni szinten vizsgáljuk a hálózati "
            "pozíció és a teljesítmény kapcsolatát.</p>",
            kicker="3. kérdés",
        )
    )

    # 19. Granovetter I
    slides.append(
        _slide(
            "Granovetter I: kötéserő és szomszédsági átfedés",
            _fig("15_atfedes_koteserosseg") + "<p class='takeaway'>"
            f"Egyéni nézőpontból az erősebb kötés nagyobb átfedéssel jár "
            f"(Spearman {_corr_cell(corr['Q_v']).replace('<br>', ', ')}): a gyenge kötések "
            "a saját körön kívülre vezetnek, ahogy Granovetter jósolja. Szimmetrikus "
            f"mérésnél is pozitív a kapcsolat (ρ = {num(corr['O_w'].rho, 2)}), a "
            "„tudományos paradoxon” itt nem jelenik meg.</p>",
            kicker="4. kérdés",
        )
    )

    # 20. Granovetter II
    rows = [
        ["Átlagos kötéserő ⟨v⟩", _corr_cell(v_h_raw), _corr_cell(v_h_partial)],
        ["Gyenge kötések aránya", _corr_cell(weak_raw), _corr_cell(weak_partial)],
        [
            "Karközi kapcsolatok aránya",
            _corr_cell(cross_raw),
            _corr_cell(cross_partial),
        ],
    ]
    slides.append(
        _slide(
            "Granovetter II: gyenge kötések és h-index",
            '<div class="cols wide-left"><div>'
            + _fig("16_koteserosseg_h_index", size="s")
            + "</div><div>"
            + _table(["Mutató", "h-index", "cikkszámra kontrollálva"], rows, "compact")
            + f"<p class='caption'>Spearman-korreláció, n = {num(v_h_raw.n)} kutató.</p>"
            "<p class='takeaway'>A gyengébb kötésű kutatók h-indexe magasabb. A hatás "
            "nagy része a termékenységből fakad, de a cikkszám kiszűrése után is "
            "szignifikáns marad. A karközi kapcsolatok önmagukban nem járnak magasabb "
            "h-indexszel.</p></div></div>",
            kicker="4. kérdés",
        )
    )

    # 21. Conclusions
    slides.append(
        _slide(
            "Következtetések",
            '<div class="cards">'
            f"<div><b>1. Külön világok</b><p>A cikkek {pct(n['shared_articles'] / n['articles'], 1)}-a "
            f"közös; a kapcsolatok {pct(n['cross_links'] / n['links'], 1)}-a karközi. Nincs "
            "csillagstruktúra, a karok önálló modulok.</p></div>"
            f"<div><b>2. Törékeny hidak</b><p>30 bróker kiesése a karközi kapcsolatok "
            f"{pct(1 - rem['targeted_cross'])}-át szünteti meg (véletlenül: "
            f"{pct(1 - rem['random_cross'])}).</p></div>"
            f"<div><b>3. Minőség</b><p>A legsűrűbb hálózat ({_fac(best_connected)}) nem "
            f"jár a legjobb mutatókkal ({', '.join(_fac(f) for f in dict.fromkeys([best_h, best_q1]))}). A saját lapban "
            "publikálás alacsony hivatkozottsággal jár.</p></div>"
            f"<div><b>4. Granovetter</b><p>Igazolható: az erős kötések átfedőbbek, és a "
            f"gyengébb kötésű kutatók h-indexe magasabb (cikkszámra kontrollálva is, "
            f"ρ = {num(v_h_partial.rho, 2)}).</p></div>"
            "</div>",
            kicker="Összegzés",
        )
    )

    # 22. Limitations
    slides.append(
        _slide(
            "Korlátok és további lépések",
            '<div class="cols"><div class="notes"><b>Korlátok</b><ul>'
            "<li>Csak a négy kar kutatói: a külső társszerzők (más karok, klinikák, "
            "külföld) kimaradnak, így a „gyenge kötések” egy része láthatatlan</li>"
            "<li>A h-index a teljes pályát fedi, a hálózat csak 2011–2025-öt</li>"
            "<li>Impakt faktor nem érhető el nyilvánosan; SJR-kvartilis helyette</li>"
            "<li>Kari szintű összevetés: n = 4</li>"
            "<li>Keresztmetszeti korreláció, nem ok-okozat</li>"
            "</ul></div><div class='notes'><b>További lépések</b><ul>"
            "<li>Külső társszerzők bevonása (teljes ego-hálózatok)</li>"
            "<li>Időben eltolt elemzés: a mai kötések → későbbi h-index</li>"
            "<li>Regresszió több kontrollal (pályakor, tudományterület)</li>"
            "<li>CPM k érzékenységvizsgálata</li>"
            "</ul></div></div>",
            kicker="Összegzés",
        )
    )

    return TEMPLATE.replace("{{SLIDES}}", "\n".join(slides)).replace(
        "{{COUNT}}", str(len(slides))
    )


TEMPLATE = """<!DOCTYPE html>
<html lang="hu">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Egészségtudományi karok társszerzői hálózatai</title>
<style>
:root {
  --ink: #1d1d1f; --muted: #6e6e73; --line: #e6e4df; --bg: #f4f3f0;
  --accent: #2a78d6;
  --w: 1280px; --h: 720px;
}
* { box-sizing: border-box; }
html, body { margin: 0; height: 100%; background: #2b2b2e; }
body { font-family: "Inter", "Segoe UI", system-ui, -apple-system, sans-serif; color: var(--ink); }
.deck { position: fixed; inset: 0; display: grid; place-items: center; }
.slide {
  position: absolute; width: var(--w); height: var(--h); background: #fff;
  padding: 44px 60px 40px; display: none; flex-direction: column;
  transform-origin: center center; overflow: hidden;
}
.slide.active { display: flex; }
.kicker { font-size: 14px; letter-spacing: .08em; text-transform: uppercase; color: var(--accent); font-weight: 600; margin-bottom: 6px; }
h2 { font-size: 34px; margin: 0 0 18px; font-weight: 700; letter-spacing: -.01em; }
.body { flex: 1; min-height: 0; display: flex; flex-direction: column; gap: 12px; font-size: 20px; line-height: 1.4; }
.fig { display: block; max-width: 100%; max-height: 100%; min-height: 0; object-fit: contain; margin: 0 auto; flex: 1 1 auto; }
.cols { display: grid; grid-template-columns: 1fr 1fr; gap: 32px; flex: 1; min-height: 0; align-items: center; }
.cols > div { min-height: 0; max-height: 100%; display: flex; flex-direction: column; gap: 10px; }
.cols.wide-left { grid-template-columns: 1.6fr 1fr; }
table.left td, table.left th { text-align: left; }
td { white-space: nowrap; }
td:first-child { white-space: normal; }
.notes ul { margin: 0; padding-left: 1.1em; }
.notes li { margin: 0 0 8px; }
.takeaway { margin: 0; padding: 10px 16px; background: var(--bg); border-left: 4px solid var(--ink); border-radius: 4px; font-size: 18px; }
.caption { margin: 0; color: var(--muted); font-size: 14px; }
.big { font-size: 64px; font-weight: 800; letter-spacing: -.02em; line-height: 1; }
table { border-collapse: collapse; width: 100%; font-size: 18px; }
th, td { padding: 7px 10px; border-bottom: 1px solid var(--line); text-align: right; }
th:first-child, td:first-child { text-align: left; }
thead th { border-bottom: 2px solid var(--ink); }
table.compact { font-size: 15px; }
table.compact td, table.compact th { padding: 5px 8px; }
table.metrics td:first-child { color: var(--muted); }
td small { color: var(--muted); }
.fac { display: inline-block; padding: 0 7px; border-radius: 4px; background: var(--c); color: #fff; font-weight: 700; font-size: .85em; line-height: 1.5; }
.cards { display: grid; grid-template-columns: 1fr 1fr; gap: 18px; flex: 1; }
.cards > div { background: var(--bg); border-radius: 8px; padding: 18px 22px; }
.cards b { font-size: 21px; }
.cards p { margin: 8px 0 0; font-size: 18px; }
.title { justify-content: flex-start; padding: 90px 90px; }
.title h1 { font-size: 52px; line-height: 1.1; margin: 28px 0 16px; letter-spacing: -.02em; }
.title .sub { font-size: 24px; color: var(--muted); margin: 0 0 40px; max-width: 900px; }
.title .meta { font-size: 18px; color: var(--muted); margin: 0; }
.stripe { display: flex; gap: 6px; }
.title { position: relative; }
.notebook { position: absolute; right: 70px; bottom: 50px; display: flex; align-items: center; gap: 18px;
  text-decoration: none; color: var(--ink); background: var(--bg); border-radius: 10px; padding: 14px 20px 14px 14px; font-size: 16px; line-height: 1.45; }
.notebook svg { width: 150px; height: 150px; background: #fff; border-radius: 6px; }
.notebook small { color: var(--muted); }
.stripe i { display: block; width: 64px; height: 8px; border-radius: 4px; }
.counter { position: fixed; right: 18px; bottom: 12px; color: #aaa; font: 13px system-ui; }
.hint { position: fixed; left: 18px; bottom: 12px; color: #777; font: 13px system-ui; transition: opacity .6s; }
.hint.gone { opacity: 0; }
@media print {
  @page { size: 1280px 720px; margin: 0; }
  html, body { background: #fff; }
  .deck { position: static; display: block; }
  .slide { display: flex !important; position: relative; transform: none !important; page-break-after: always; }
  .counter, .hint { display: none; }
}
</style>
</head>
<body>
<div class="deck">
{{SLIDES}}
</div>
<div class="counter"><span id="n">1</span> / {{COUNT}}</div>
<div class="hint">← → / kattintás · F: teljes képernyő · nyomtatás: PDF</div>
<script>
const slides = [...document.querySelectorAll('.slide')];
let i = Math.max(0, Math.min(slides.length - 1, (parseInt(location.hash.slice(1)) || 1) - 1));
function fit() {
  const s = Math.min(innerWidth / 1280, innerHeight / 720) * 0.96;
  slides.forEach(el => el.style.transform = `scale(${s})`);
}
function show(k) {
  i = Math.max(0, Math.min(slides.length - 1, k));
  slides.forEach((el, j) => el.classList.toggle('active', j === i));
  document.getElementById('n').textContent = i + 1;
  history.replaceState(null, '', '#' + (i + 1));
}
addEventListener('keydown', e => {
  if (['ArrowRight', 'PageDown', ' '].includes(e.key)) show(i + 1);
  else if (['ArrowLeft', 'PageUp'].includes(e.key)) show(i - 1);
  else if (e.key === 'Home') show(0);
  else if (e.key === 'End') show(slides.length - 1);
  else if (e.key === 'f' || e.key === 'F') document.documentElement.requestFullscreen?.();
});
addEventListener('click', e => show(e.clientX > innerWidth / 3 ? i + 1 : i - 1));
addEventListener('resize', fit);
fit(); show(i);
setTimeout(() => document.querySelector('.hint').classList.add('gone'), 4000);
</script>
</body>
</html>
"""


def main() -> None:
    mpl.use("Agg")
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--authorships", type=Path, default=Path("out/etk_authorships.csv")
    )
    parser.add_argument("--authors", type=Path, default=Path("out/etk_authors.csv"))
    parser.add_argument("--out", type=Path, default=Path("reports/etk"))
    args = parser.parse_args()
    run(args.authorships, args.authors, args.out)


if __name__ == "__main__":
    main()
