# Anatomy institutes at Semmelweis University (SOTE / SE)

Goal: see whether the institutional splits and merges of the anatomy
institutes are visible in the co-authorship network. A second case is
covered in [biochemistry-institutes.md](biochemistry-institutes.md).

## History

Semmelweis has had two parallel anatomy institutes for most of its
history. There was no split in recent decades. The second institute was
renamed several times and became Humánmorfológia (human morphology). In 2016
the two merged.

| Year | Event |
|---|---|
| 1875 | Separate embryology institute (*Fejlődéstani Intézet*) founded under Mihalkovics Géza. |
| 1878 | It becomes the **II. sz. Bonctani Intézet**, alongside the I. sz. (first) anatomy institute. |
| 1933–34 | Reorganisation. The I. covers anatomy and regional anatomy (Kiss Ferenc). The II. covers biology, histology and embryology (Huzella Tivadar). |
| 1945–50 | **II. sz. Anatómiai Intézet**. From 1950 it is called *Szövet- és Fejlődéstani Intézet*. |
| 1971 | Renamed **II. sz. Anatómiai, Szövet- és Fejlődéstani Intézet**. Biology teaching moves to a separate department. |
| ~1996 | Renamed **Humánmorfológiai és Fejlődésbiológiai Intézet** under Oláh Imre (director 1995–2003). Hungarian Wikipedia gives 1996; the official decision wasn't found. |
| 2016-01-01 | The I. sz. **Anatómiai, Szövet- és Fejlődéstani Intézet** and **Humánmorfológia** merge into today's **Anatómiai, Szövet- és Fejlődéstani Intézet** (director: Alpár Alán). Some sources say 2015, likely the year of the decision. |

The 1971 and ~1996 events are renames. They aren't expected to change the
network. **The 2016 merger is the event to test.**

## MTMT unit ids

MTMT's unit records only start in 2000, so `[2000-…]` means "since the start
of the records", not the founding date.

| mtid | Unit | Valid |
|---|---|---|
| `10377` | Anatómiai, Szövet- és Fejlődéstani Intézet (ASZFI), the I. institute | 2000–2015 |
| `10383` | Humánmorfológiai és Fejlődésbiológiai Intézet (HFI), the II. institute | 2000–2015 |
| `16680` | Anatómiai, Szövet- és Fejlődéstani Intézet (ASZFI_2016), the merged institute | 2016– |

Sub-units stored under them in MTMT:

| mtid | Sub-unit | Parent | Valid |
|---|---|---|---|
| `14377` | MTA-SE Neuromorfológiai Kutatócsoport | ASZFI | 2000–2006 |
| `14378` | MTA-SE Neuromorfológiai és Neuroendokrin Kutatócsoport | ASZFI | 2007–2011 |
| `14379` | MTA-SE Neurobiológiai Kutatócsoport | ASZFI | 2000–2004 |
| `14380` | MTA-SE-TKI Neurobiológiai Kutatócsoport | ASZFI | 2005–2006 |
| `14381` | MTA-PPKE-SE Neuro-Infobionika Kutatócsoport | ASZFI | 2007–2011 |
| `14027` | Humán Agyminta Bank | ASZFI | 2012–2015 |
| `16681` | Humán Agyminta Bank | ASZFI_2016 | 2016– |
| `16067` | MTA-SE-NAP B Kísérletes neuroanatómiai és fejlődésbiológiai csoport | ASZFI | 2014–2015 |
| `16683` | MTA-SE-NAP B Kísérletes neuroanatómiai és fejlődésbiológiai csoport | ASZFI_2016 | 2016– |

Anything about "anatomy" across 2016 has to treat `10377 ∪ 10383` (before)
and `16680` (after) as the same thing.

## What we have in the database

`data/mtmt_v1.sqlite` holds SE publications (`-i 252`) for **2010–2011 only**
(7,562 publications, all with affiliations). Papers per unit:

| Unit | 2010 | 2011 |
|---|---|---|
| ASZFI `10377` | 72 papers / 29 authors | 52 / 28 |
| HFI `10383` | 24 / 14 | 20 / 19 |
| ASZFI_2016 `16680` | 3 / 2 | 1 / 1 |

**Caveat:** `16680` already appears on 2010–2011 papers. MTMT affiliations
are not always the unit that existed in the publication year: authors or
administrators can attach the current unit to older papers. Before counting
on unit ids, check how often affiliations fall outside the unit's validity
years.

To see the merger, download a window around it, e.g. 2008–2024:

```sh
uv run mtmt-network download -i 252 --from 2008 --to 2024
uv run mtmt-network institutes crawl 252     # so sub-units roll up correctly
```

## Hypotheses

1. **Before 2016 the two institutes are separate communities.** Few
   ASZFI–HFI co-authorship edges compared with edges inside each institute.
2. **After 2016 they converge.** The share of papers combining former-ASZFI
   and former-HFI people grows over the following years. Integration is
   expected to be gradual, not immediate.
3. **People carry over.** Most HFI authors active before 2016 appear under
   `16680` afterwards. If they don't, the merger also coincided with people
   leaving.
4. **Renames are invisible.** No structural change at ~1996, if older data
   is ever added.

## Measurements

For each year (or rolling 3-year window), build the SE author network
restricted to the anatomy units:

- **Label authors by their pre-merger home.** Use each author's most
  frequent unit before 2016: ASZFI, HFI or neither. After 2016 everyone is
  `16680`, so the pre-merger label is what reveals integration.
- **Cross-edge share.** Of the co-authorship weight between labelled
  authors, the fraction that is ASZFI–HFI.
- **Modularity of the ASZFI/HFI partition.** It should drop after 2016 if
  the merger is real in collaboration terms.
- **Community detection** (e.g. Louvain). Check whether detected communities
  match the institute labels before 2016 and mix after.
- **Institute-level network** (`--level institute`). The `10377`–`10383`
  edge weight before 2016, and how it compares with each one's link to
  `16680` around the transition.
- **Continuity.** Authors present in both periods, and who appears or
  disappears around 2016.

## Commands with the current CLI

The `graph` command's `-a` option keeps only authorships under one unit and
its sub-units. SE (`252`) covers all three institutes, so filter by SE and
select the anatomy units afterwards:

```sh
# Author network per year; node attribute `unit` = most frequent unit
uv run mtmt-network graph -i 252 -a 252 --from 2014 --to 2014 -o out/se_2014.graphml

# Unit-level network: nodes are units, so the 10377-10383 edge is directly visible
uv run mtmt-network graph -i 252 -a 252 --level institute --from 2010 --to 2015 -o out/se_units_pre.csv
uv run mtmt-network graph -i 252 -a 252 --level institute --from 2016 --to 2021 -o out/se_units_post.csv
```

Possible additions to the code for this analysis:

- Filter by **several** units (e.g. `-a 10377 -a 10383 -a 16680`), so the
  network is anatomy-only.
- **Unit aliases / succession.** Map `10377`, `10383` → `16680`, or label
  authors by pre-merger unit, as a reusable "unit lineage" table rather than
  ad-hoc ids.
- A per-year loop that writes the metrics above to a table, for plotting.

## Sources

- [Semmelweis Anatomy – Department (EN)](https://semmelweis.hu/anatomia/en/department/): "from January 2016 includes both former anatomy departments".
- [Intézetünk története](https://semmelweis.hu/anatomia/az-intezet/intezetunk-tortenete/)
- [Wikipedia: SE ÁOK Anatómiai, Szövet- és Fejlődéstani Intézet](https://hu.wikipedia.org/wiki/Semmelweis_Egyetem_Anat%C3%B3miai,_Sz%C3%B6vet-_%C3%A9s_Fejl%C5%91d%C3%A9stani_Int%C3%A9zet)
- [Wikipedia: Szél Ágoston](https://hu.wikipedia.org/wiki/Sz%C3%A9l_%C3%81goston)
- [Humánmorfológiai és Fejlődésbiológiai Intézet (old site)](http://anatomia.sote.hu/)
- [HFI institute document (docplayer)](https://docplayer.hu/955121-A-semmelweis-egyetem-altalanos-orvostudomanyi-kara-humanmorfologiai-es-fejlodesbiologiai-intezete.html)
- [Valóság 2020/12](https://epa.oszk.hu/02900/02924/00095/pdf/EPA02924_valosag_2020_12_113-114.pdf)
