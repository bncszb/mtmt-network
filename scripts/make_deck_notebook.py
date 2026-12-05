"""Write notebooks/etk_deck.ipynb (the follow-along notebook of the deck)."""

import sys
from pathlib import Path

import nbformat as nbf

out = Path(sys.argv[1])
cells = []


def md(text: str) -> None:
    cells.append(nbf.v4.new_markdown_cell(text.strip()))


def code(text: str) -> None:
    cells.append(nbf.v4.new_code_cell(text.strip()))


COLAB = "https://colab.research.google.com/github/bncszb/mtmt-network/blob/main/notebooks/etk_deck.ipynb"
DECK = "http://seraszabobence.hu/mtmt-network/reports/etk/"

md(f"""
# Egészségtudományi karok társszerzői hálózatai — a diák lépésről lépésre

[![Open In Colab](https://colab.research.google.com/assets/colab-badge.svg)]({COLAB})

Ez a notebook [a diasor]({DECK}) összes számát és ábráját előállítja, ugyanabban a
sorrendben. A számítások a repó `mtmt_network.etk` csomagjából jönnek, ugyanabból, amelyből a
diasor készül, így a kettő mindig szinkronban van.

* **Adatok:** a négy kar (PTE, SE, SZTE, DE) MTMT-folyóiratcikkei, 2011–2025
  (`out/etk_authorships.csv`), és a kutatók MTMT összefoglaló táblázata: h-index, hivatkozások
  (`out/etk_authors.csv`)
* **Futtatás:** felülről lefelé (Shift+Enter). A közös hálózat elrendezése 10–20 másodperc,
  a többi cella gyors.
* A címekben a zárójeles szám a dia sorszáma.
""")

md("## 1. Telepítés és betöltés")
code("""
# A repó csomagja: elemzések (analysis) és ábrák (plots).
# Colabban vagy új környezetben telepíti; ha már telepítve van (pl. a repóban), kihagyja.
import importlib.util

from IPython import get_ipython

if importlib.util.find_spec("mtmt_network") is None:
    get_ipython().run_line_magic(
        "pip", 'install -q "mtmt-network @ git+https://github.com/bncszb/mtmt-network.git"'
    )
""")
code("""
from functools import partial
from pathlib import Path

import networkx as nx
import pandas as pd

from mtmt_network.etk import analysis as A
from mtmt_network.etk import plots as P

pd.set_option("display.precision", 3)

# A repóból futtatva a helyi fájlokat használja, egyébként a GitHubról tölti le.
RAW = "https://raw.githubusercontent.com/bncszb/mtmt-network/main/out/"
LOCAL = Path("../out")
AUTHORSHIPS = LOCAL / "etk_authorships.csv" if (LOCAL / "etk_authorships.csv").exists() else RAW + "etk_authorships.csv"
AUTHORS = LOCAL / "etk_authors.csv" if (LOCAL / "etk_authors.csv").exists() else RAW + "etk_authors.csv"

data = A.load(AUTHORSHIPS, AUTHORS)
print("időszak:", A.YEAR_FROM, "–", A.YEAR_TO)
""")
md("""
Minden ábra a `P.show(...)` hívással jelenik meg. A `size` paraméter (`"s"`, `"m"`, `"l"`)
ugyanaz a három méret, amelyben a diasor ábrái exportálva vannak (`reports/etk/figures/`).
""")

md("""
## 2. Adatgyűjtés és szűrés (4. dia)

Az `articles` táblában egy sor = egy szerző egy cikken. A `people` táblában egy sor = egy
regisztrált MTMT-szerző: a karonkénti cikkszámai, a hozzárendelt kar (`faculty`) és a teljes
pályás mutatói az összefoglaló táblázatból.
""")
code("""
pd.DataFrame(data.funnel)
""")
code("""
P.show(partial(P.draw_funnel, funnel=data.funnel))
""")
code("""
members = A.members(data)
members[["name", "faculty", "papers", "h_index", "h_index_independent", "citations"]].sort_values(
    "h_index", ascending=False
).head(10)
""")

md("""
## 3. Kari besorolás ellenőrzése (5. dia)

Mindenki ahhoz a karhoz tartozik, amelyet a legtöbb cikkén megadott. Hány kutató adott meg
egynél több kart?
""")
code("""
check = A.affiliation_check(data)
print(f"{check.multi} / {check.members} kutató ({check.multi_share:.1%}) adott meg több kart;")
print(f"egy cikken belül két kart: {check.rows_multi} esetben")
check.examples
""")

md("## 4. Publikációs aktivitás évente (6. dia)")
code("""
per_year = A.per_year(data)
pp = data.per_paper
print(f"közös cikk (2+ kar): {pp['shared'].sum()} / {len(pp)} = {pp['shared'].mean():.1%}")
P.show(partial(P.draw_articles_per_year, per_year=per_year))
""")

md("""
## 5. A négy kar közös hálózata (7. dia)

Csomópont: kutató. Él: közös cikk. Az élek `weight` attribútuma a közös cikkek száma, a
`newman` attribútuma a Newman-súly, Σ 1/(nₚ − 1).
""")
code("""
G = A.build_network(data.articles, data.people)
H = A.largest(G)
cross = A.cross_pairs(G)
print(f"{G.number_of_nodes()} kutató, {G.number_of_edges()} kapcsolat")
print(f"legnagyobb komponens: {len(H)} fő")
print(f"karközi kapcsolat: {len(cross)} ({len(cross) / G.number_of_edges():.1%})")
""")
code("""
pos = P.layout_combined(H)  # ForceAtlas2, 10–20 s
P.show(partial(P.draw_network, h=H, pos=pos, labels=12), size="l")
""")

md("## 6. Kari hálózatok alapmutatói (8. dia)")
code("""
table = A.faculty_table(G)
table
""")

md("""
## 7. Skálafüggetlen-e a hálózat? (9. dia)

Diszkrét hatványfüggvény illesztése a fokszámeloszlás farkára (Clauset–Shalizi–Newman: a
k_min-t a legkisebb Kolmogorov–Szmirnov-távolság adja), összehasonlítva egy azonos méretű
Barabási–Albert hálózattal, és likelihood-hányados teszt a log-normális eloszlás ellen.
""")
code("""
fit, degrees, ba_degrees = A.degree_fit(G)
fit
""")
code("""
P.show(partial(P.draw_degree, degrees=degrees, ba_degrees=ba_degrees, fit=fit))
""")

md("""
## 8. Közösségek karonként, Louvain (10. dia)

Az ábra a karok legnagyobb összefüggő komponensét mutatja, ezért kevesebb a közösség, mint
a 6. pont táblázatában.
""")
code("""
faculty_nets = {}
for f in A.FACULTIES:
    fg = A.largest(A.faculty_network(G, f))
    faculty_nets[f] = (fg, A.louvain(fg), nx.spring_layout(fg, seed=1))
P.show(partial(P.draw_faculty_communities, networks=faculty_nets), size="l")
""")

md("""
## 9. Átfedő közösségek, CPM (11. dia)

k-klikk perkoláció (Palla és mtsai, 2005): a közösség k fős klikkek láncolata, amelyek k − 1
tagban osztoznak. Egy kutató több közösségnek is tagja lehet (mᵢ).
""")
code("""
cpm = A.cpm(G)  # k = A.CPM_K
print(f"k = {cpm.k}: {len(cpm.communities)} közösség, {cpm.covered} kutatót fednek le")
print(f"{cpm.overlapping} kutató több közösség tagja; {cpm.mixed} közösségben van több kar")
print("legnagyobb közösségek mérete:", cpm.sizes[:10])
faculty_of = {n: G.nodes[n]["faculty"] for n in G}
P.show(partial(P.draw_cpm, result=cpm, faculty_of=faculty_of))
""")

md("## 10. Időbeli változás, hároméves ablakok (12. dia)")
code("""
over_time = A.over_time(data)
P.show(partial(P.draw_over_time, table=over_time), size="l")
""")

md("## 11. Karok közötti társszerzőség (13. dia)")
code("""
shared = A.shared_matrix(data)
P.show(partial(P.draw_shared_heatmap, matrix=shared))
cross.head(10)
""")

md("""
## 12. Hídemberek, brókerek (14. dia)

Közöttiségi centralitás (betweenness): a kutató hány legrövidebb úton fekszik más kutatók
között.
""")
code("""
brokers = A.brokers(G, 10)
brokers
""")
code("""
P.show(partial(P.draw_brokers, table=brokers))
broker_ids = {n for n in H if H.nodes[n]["name"] in set(brokers["name"].head(8))}
P.show(partial(P.draw_network, h=H, pos=pos, highlight=broker_ids))
""")

md("""
## 13. Mi történik, ha a brókerek kiesnek? (15. dia)

Egyenként eltávolítjuk a legnagyobb közöttiségű kutatót (minden lépés után újraszámolva), és
összevetjük a véletlen eltávolítással (20 futás átlaga).
""")
code("""
removal = A.removal(G, steps=30, random_runs=20)
summary = removal[removal["removed"].isin([0, 10, 20, 30])].pivot(
    index="removed", columns="strategy", values=["cross_links", "largest"]
)
summary
""")
code("""
P.show(partial(P.draw_removal, table=removal))
""")

md("""
## 14. Tudományos minőség karonként (16. dia)

Impakt faktor nem érhető el nyilvánosan az MTMT-ben, helyette a folyóirat legjobb
SJR-kvartilise.
""")
code("""
quality = A.quality_table(data, G)
quality
""")
code("""
P.show(partial(P.draw_quartiles, shares=A.quartile_shares(data)))
""")

md("## 15. Publikálás a „saját” lapban (17. dia)")
code("""
journals = A.journal_concentration(data)
pd.DataFrame(journals)
""")
code("""
P.show(partial(P.draw_journals, concentration=journals))
""")

md("## 16. Jobb hálózat = jobb tudomány? (18. dia)")
code("""
P.show(partial(P.draw_network_vs_quality, quality=quality))
""")

md("""
## 17. Granovetter I: kötéserő és szomszédsági átfedés (19. dia)

Minden kapcsolat i → j irányból is:

* `w` = közös cikkek; `v = w / pᵢ` aszimmetrikus kötéserő (pᵢ = i cikkei)
* `Q = nᵢⱼ / (kᵢ − 1)` aszimmetrikus átfedés (nᵢⱼ = közös szomszédok)
* `O = nᵢⱼ / ((kᵢ − 1) + (kⱼ − 1) − nᵢⱼ)` szimmetrikus átfedés (Onnela; Pan és Saramäki)
""")
code("""
ties = A.tie_table(G)
print("Q ~ v:", A.spearman(ties["v"], ties["Q"]))
print("O ~ w:", A.spearman(ties["w"], ties["O"]))
print("O ~ Newman-súly:", A.spearman(ties["newman"], ties["O"]))
ties.head()
""")
code("""
P.show(partial(P.draw_overlap, asym=A.binned(ties["v"], ties["Q"]), sym=A.by_value(ties["w"], ties["O"])))
""")

md("""
## 18. Granovetter II: gyenge kötések és h-index (20. dia)

Kutatónként: átlagos kötéserő ⟨v⟩, a gyenge kötések aránya (a medián alatti v), a karközi
kapcsolatok aránya. Spearman-korreláció a h-indexszel, és parciális korreláció a cikkszámra
kontrollálva (a ⟨v⟩ = w / p képlet miatt a termékeny szerzőknél mechanikusan kisebb).
""")
code("""
author_ties = A.author_ties(G, ties, data)
rows = []
for col in ["v", "weak_share", "cross_share", "Q"]:
    for target in ["h_index", "h_index_independent", "citations_independent"]:
        raw = A.spearman(author_ties[col], author_ties[target])
        part = A.partial_spearman(author_ties[col], author_ties[target], author_ties["papers"])
        rows.append({"mutató": col, "cél": target, "rho": raw.rho, "p": raw.p,
                     "rho (cikkszám kontroll)": part.rho, "p (kontroll)": part.p, "n": raw.n})
pd.DataFrame(rows)
""")
code("""
tie_bins = A.binned(author_ties["v"], author_ties["h_index"])
P.show(partial(P.draw_ties_vs_h, authors=author_ties, bins=tie_bins))
""")

md("""
## 19. Próbáld ki

* **CPM más k-val:** `A.cpm(G, k=3)` vagy `k=5`. Hogyan változik a lefedettség és az átfedés?
* **Rövidebb vagy hosszabb ablak:** `A.WINDOW = 5`, majd futtasd újra a 10. pontot.
* **Független hivatkozásokból számolt h-index:** a 15. pontban az `h_index_independent` sor.
* **Csak egy kar:** `A.tie_table(A.faculty_network(G, "PTE"))`.
* **Ábrák mentése:** `P.export("nev", partial(P.draw_..., ...), Path("abrak"))` mindhárom
  méretben elmenti.
""")
code("""
cpm3 = A.cpm(G, k=3)
print(f"k = 3: {len(cpm3.communities)} közösség, {cpm3.covered} kutató, {cpm3.overlapping} átfedő")
""")


# --- Fő gondolatok: one bullet box at the end of each section, numbers from the deck ---
import json

N = json.loads(Path("reports/etk/numbers.json").read_text(encoding="utf-8"))


def f(x, d=0):
    s = f"{x:,.{d}f}".replace(",", " ").replace(".", ",")
    return s.replace("-", "−")


def p(x, d=0):
    return f(100 * x, d) + "%"


fun, ft, dfit, cpm, rem = (
    N["funnel"],
    N["faculty_table"],
    N["degree_fit"],
    N["cpm"],
    N["removal_30"],
)
tc, su, q, sm = N["tie_correlations"], N["success"], N["quality"], N["shared_matrix"]
F = ["PTE", "SE", "SZTE", "DE"]
pairs = sorted(
    ((sm[a][b], a, b) for i, a in enumerate(F) for b in F[i + 1 :]), reverse=True
)
best_h = max(F, key=lambda x: q[x]["h_mean"])
best_q1 = max(F, key=lambda x: q[x]["q1_share"])
dense = max(F, key=lambda x: q[x]["largest_share"])
br = N["brokers"]
top_deg = max(br, key=lambda b: b["degree"])
journal_lines = "\n".join(
    f"  * {j['faculty']}: *{j['journal']}*, {j['articles']} cikk ({p(j['share'])}), "
    f"{f(j['cites_in'], 2)} vs. {f(j['cites_out'], 2)} hivatkozás/cikk a többi lapban"
    for j in N["journals"]
)

TAKEAWAYS = {
    "2.": [
        f"{f(fun[0]['papers'])} folyóiratcikkből {f(fun[1]['papers'])} tudományos cikk marad (absztraktok, rövid közlemények nélkül).",
        "A legfeljebb 50 szerzős szűrő itt nem szűr ki semmit: nincsenek nagy konzorciumi cikkek.",
        f"A hálózat csúcsai a {N['members']} MTMT-azonosítóval rendelkező kari kutató; a külső társszerzők kimaradnak.",
        "A h-index és a hivatkozások a teljes pályát fedik, nem csak a vizsgált időszakot.",
    ],
    "3.": [
        f"Mindössze {N['affiliation']['multi']} kutató ({p(N['affiliation']['multi_share'], 1)}) adott meg egynél több kart.",
        "A kari besorolás tehát egyértelmű, a „legtöbbször megadott kar” szabály nem torzít.",
    ],
    "4.": [
        f"A {f(N['articles'])} cikkből csak {N['shared_articles']} ({p(N['shared_articles'] / N['articles'], 1)}) készült két vagy több kar szerzőivel.",
        "A karok szinte teljesen külön publikálnak, ez az 1. kérdés első bizonyítéka.",
    ],
    "5.": [
        f"{N['in_network']} kutatónak van legalább egy kapcsolata; {f(N['links'])} kapcsolat, a legnagyobb komponens {N['largest']} fős.",
        f"Ebből csak {N['cross_links']} kapcsolat ({p(N['cross_links'] / N['links'], 1)}) köt össze két kart.",
        "Az ábrán négy jól elkülönülő tömb látszik, vékony hidakkal.",
    ],
    "6.": [
        f"A PTE hálózata a legösszefüggőbb ({p(ft['PTE']['largest_share'])} egy komponensben, átlagos fokszám {f(ft['PTE']['avg_degree'], 1)}).",
        f"A SZTE a legszétszabdaltabb ({p(ft['SZTE']['largest_share'])}, átlagos fokszám {f(ft['SZTE']['avg_degree'], 1)}).",
        f"A modularitás mindenhol magas ({f(min(ft[x]['modularity'] for x in F), 2)}–{f(max(ft[x]['modularity'] for x in F), 2)}): erős belső csoportok.",
    ],
    "7.": [
        f"Hatványfüggvény csak a farokra illeszthető: k ≥ {dfit['k_min']} ({dfit['tail']} kutató), γ ≈ {f(dfit['gamma'], 1)}.",
        f"Ez meredekebb, mint a skálafüggetlen hálózatok tipikus 2–3 értéke és az azonos méretű BA-modell (γ ≈ {f(dfit['ba_gamma'], 1)}).",
        f"A log-normális eloszlás sem illeszkedik szignifikánsan jobban (p = {f(dfit['ratio_p'], 3)}).",
        "Kis, intézményileg zárt hálózat: nincsenek „szuperhubok”, a preferenciális kapcsolódás csak korlátozottan érvényes.",
    ],
    "8.": [
        "Louvain-közösségek: "
        + " · ".join(f"{x} {int(ft[x]['communities'])}" for x in F)
        + " (a teljes kari hálózaton).",
        "A karokon belül is jól elkülönülő kutatócsoportok (tanszékek, témák) rajzolódnak ki.",
    ],
    "9.": [
        f"k = {cpm['k']}: {cpm['communities']} közösség, {cpm['covered']} kutatót fednek le.",
        f"{cpm['overlapping']} kutató több közösség tagja: ők a csoportok közötti átfedések.",
        f"{cpm['mixed']} közösségben van több kar kutatója; a legnagyobb közösség {cpm['sizes'][0]} fős.",
        "A Louvain-nal szemben a CPM megengedi az átfedést, ezért jobban látszanak a hídszerepek.",
    ],
    "10.": [
        "A PTE hálózata sűrűsödött a legjobban: az átlagos fokszám a 2020–2022-es csúcsig több mint duplázódott, azóta kissé csökken.",
        "A DE lassabban, de folyamatosan erősödött; az SE stabil, laza hálózat.",
        "A SZTE végig kicsi és széttöredezett: a legnagyobb komponens egyik ablakban sem éri el a tagok felét.",
    ],
    "11.": [
        f"A legerősebb karpár {pairs[0][1]}–{pairs[0][2]} ({pairs[0][0]} közös cikk), utána {pairs[1][1]}–{pairs[1][2]} ({pairs[1][0]}) és {pairs[2][1]}–{pairs[2][2]} ({pairs[2][0]}).",
        "Nincs központi kar, amelyhez a többiek kapcsolódnának: nem csillagstruktúra.",
        "A karközi együttműködés inkább egyéni kapcsolatokon múlik, mint intézményi megállapodásokon.",
    ],
    "12.": [
        "A legnagyobb közöttiségű kutatók: "
        + ", ".join(f"{b['name']} ({b['faculty']})" for b in br[:3])
        + ".",
        f"A bróker nem feltétlenül a legtöbb kapcsolattal rendelkező kutató: {top_deg['name']} fokszáma a legnagyobb ({top_deg['degree']}), mégsem az első.",
        "A brókerek a szerkezeti lyukakat (Burt) hidalják át a karok és a csoportok között.",
    ],
    "13.": [
        f"A 30 legnagyobb közöttiségű kutató kiesése a karközi kapcsolatok {p(1 - rem['targeted_cross'])}-át szünteti meg; véletlen eltávolításnál csak {p(1 - rem['random_cross'])}-ot.",
        f"A legnagyobb komponens {p(rem['start_largest'])} → {p(rem['targeted_largest'])}: a karokon belüli hálózatok egyben maradnak.",
        "A karok közötti híd néhány emberen múlik, ezért törékeny (2. kérdés).",
    ],
    "14.": [
        "D1+Q1 arány: " + " · ".join(f"{x} {p(q[x]['q1_share'])}" for x in F) + ".",
        "Átlagos h-index: "
        + " · ".join(f"{x} {f(q[x]['h_mean'], 1)}" for x in F)
        + ".",
        f"A cikkek {f(100 * min(q[x]['no_quartile_share'] for x in F))}–{p(max(q[x]['no_quartile_share'] for x in F))}-a kvartilis nélküli (jellemzően hazai) lapban jelent meg.",
        "Impakt faktor nem nyilvános az MTMT-ben, ezért SJR-kvartilist használunk.",
    ],
    "15.": [
        "Karonként a leggyakoribb folyóirat:",
        journal_lines,
        "Minden karnál a „saját” lap cikkeit jóval kevesebben hivatkozzák: a sok publikáció egy hazai lapban nem jár tudománymetriai haszonnal.",
    ],
    "16.": [
        f"A legmagasabb átlagos h-index és a legtöbb D1+Q1 cikk: {best_h}"
        + ("" if best_h == best_q1 else f", illetve {best_q1}")
        + f"; a legösszefüggőbb hálózat: {dense}.",
        "A legjobb hálózat tehát nem jár automatikusan a legjobb tudománymetriai mutatókkal.",
        "Négy karból nem lehet statisztikai következtetést levonni, ezért a következő lépés egyéni szintű.",
    ],
    "17.": [
        f"Egyéni nézőpontból az erősebb kötés nagyobb szomszédsági átfedéssel jár (Q ~ v: ρ = {f(tc['Q_v']['rho'], 2)}).",
        "A gyenge kötések tehát a saját körön kívülre vezetnek, ahogy Granovetter jósolja.",
        f"Szimmetrikus mérésnél is pozitív a kapcsolat (O ~ w: ρ = {f(tc['O_w']['rho'], 2)}), a „tudományos paradoxon” itt nem jelenik meg.",
    ],
    "18.": [
        f"Az átlagos kötéserő és a h-index: ρ = {f(su['v~h_index']['raw']['rho'], 2)}; cikkszámra kontrollálva ρ = {f(su['v~h_index']['partial_papers']['rho'], 2)} (p < 0,001).",
        "A hatás nagy része a termékenységből fakad (a termékeny kutatóknak sok, egyenként gyengébb kötésük van), de a kontroll után is megmarad.",
        f"A gyenge kötések aránya a kontroll után is pozitív (ρ = {f(su['weak_share~h_index']['partial_papers']['rho'], 2)}), a karközi kapcsolatok aránya nem (ρ = {f(su['cross_share~h_index']['partial_papers']['rho'], 2)}).",
        "Keresztmetszeti korreláció: nem ok-okozat, és a h-index a teljes pályát fedi (4. kérdés).",
    ],
}

out_cells = []
for cell in cells:
    src = cell.source
    if cell.cell_type == "markdown" and src.startswith("## "):
        num = src[3:].split(" ", 1)[0]
        prev = str(int(num.rstrip(".")) - 1) + "."
        if prev in TAKEAWAYS:
            body = "\n".join(
                b if b.lstrip().startswith("* ") else f"* {b}"
                for b in TAKEAWAYS.pop(prev)
            )
            out_cells.append(
                nbf.v4.new_markdown_cell(
                    "> **Fő gondolatok**\n>\n"
                    + "\n".join("> " + l for l in body.splitlines())
                )
            )
    out_cells.append(cell)
assert not TAKEAWAYS, TAKEAWAYS.keys()
cells = out_cells

nb = nbf.v4.new_notebook()
nb.cells = cells
nb.metadata["kernelspec"] = {
    "display_name": "Python 3",
    "language": "python",
    "name": "python3",
}
nb.metadata["language_info"] = {"name": "python"}
nb.metadata["colab"] = {"provenance": []}
nbf.write(nb, out)
print("wrote", out)
