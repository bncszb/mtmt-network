# Biochemistry institutes at Semmelweis University (SOTE / SE)

Same question as [anatomy-institutes.md](anatomy-institutes.md): are the
institutional splits and merges visible in the co-authorship network?

## History

The biochemistry line is a split followed by a merger:

- one institute until 1949
- two parallel institutes from 1949 to 2020
- one institute again from 2020, with two departments inside it

Unlike anatomy, the old institutes survive as **departments** of the merged
institute. That makes the merger a good test of whether a formal merger
changes collaboration at all.

### Before the split

| Year | Event |
|---|---|
| 1871 | *Élet- és Kórvegytani Tanszék/Intézet* founded (the two pages disagree on Tanszék vs Intézet). Directors: Plósz Pál 1871–1902, Tangl Ferenc 1903–1914, Hári Pál 1915–1933, Farkas Géza 1933–1934. |
| 1945 | Szent-Györgyi Albert reorganises it as the **Biokémiai Intézet** (director 1945–1947). In Sept 1945 the faculty council also proposes a separate medical chemistry (*orvosvegytani*) institute. |
| 1947–49 | Straub F. Brunó directs the Biokémiai Intézet. |
| 1949 | **Split.** The *Orvosi Vegytani Intézet* starts teaching medical chemistry in Sept 1949 under Straub. From then until 2020 there are two separate institutes. |

### Line A: biochemistry, which becomes the Biokémiai Tanszék

| Year | Name / event |
|---|---|
| 1945 | Biokémiai Intézet |
| 1973 | **II. sz. Kémiai–Biokémiai Intézet** |
| ~1996 | **Orvosi Biokémiai Intézet**. The year comes from the university's 250-year timeline; the institute's page gives no date. |
| 2020 | Becomes the **Biokémiai Tanszék** of the merged institute |

Directors: Szörényi Imre 1950–1953 (Straub acted as interim head until
1954, per the molecular biology page), Székessyné Hermann Vilma 1954–1973,
Horváth István 1973–1990, Ádám Veronika 1990–2014, Tretter László 2014–2019,
Csanády László 2019–.

### Line B: medical chemistry, which becomes the Molekuláris Biológiai Tanszék

| Year | Name / event |
|---|---|
| 1949 | **Orvosi Vegytani Intézet** (Straub F. Brunó, until ~1970) |
| 1970 | Antoni Ferenc takes over after Straub has to resign his chair (director until his death in 1991) |
| 1973 | **I. sz. Kémiai–Biokémiai Intézet**. It also teaches biochemistry again. |
| 1991 | Mandl József becomes director |
| 1995 | The Pathobiochemistry PhD programme starts, based mainly in the institute |
| ~1995–2000 | Takes back the historical name, expanded: **Orvosi Vegytani, Molekuláris Biológiai és Pathobiokémiai Intézet** (the department's page doesn't give the year) |
| 2007 | The MTA Patobiokémiai Kutatócsoport (research group) starts working in the institute |
| 2008 | Moves to Tűzoltó utca |
| 2020 | Becomes the **Molekuláris Biológiai Tanszék** of the merged institute (current head: Csala Miklós) |

### Merger (2020)

- Faculty council approval: 14 April 2020 (35/2020 KT).
- Senate decision **65/2020 (V.05)**, i.e. 5 May 2020, merging the
  Orvosi Biokémiai Intézet and the Orvosi Vegytani, Molekuláris Biológiai és
  Patobiokémiai Intézet into the **Biokémiai és Molekuláris Biológiai
  Intézet (BMBI)**. The stated aims: coordinate the two institutes'
  work, remove overlaps, and make teaching and research more efficient.
- Effective **1 July 2020**, according to the Senate meeting report. The
  institute's own pages give only the decision number. The organisational
  rules PDF (`SE_BMBI_SZR_2021_01_05_…`) probably has the date but was too
  large to fetch.
- Director: Csanády László (acting from June 2020, appointed November 2020).
- Two departments: **Biokémiai Tanszék** (line A) and **Molekuláris
  Biológiai Tanszék** (line B). No source states this mapping in one
  sentence. It comes from each department's own history page, and MTMT
  shows the same thing: the research groups move to the matching department
  (see below).

The 1973 and ~1996 changes are renames. The 1949 split predates MTMT's unit
records, so the **2020 merger is the event to test**.

## MTMT unit ids

| mtid | Unit | Valid |
|---|---|---|
| `10393` | Orvosi Biokémiai Intézet (OBI), line A | 2000–2020 |
| `10395` | Orvosi Vegytani, Molekuláris Biológiai és Patobiokémiai Intézet (OVMBPI), line B | 2000–2020 |
| `21649` | Biokémiai és Molekuláris Biológiai Intézet (BMBI), the merged institute | 2020– |
| `21650` | Biokémiai Tanszék (BMBI / BT), line A | 2020– |
| `21651` | Molekuláris Biológiai Tanszék (BMBI / MBT), line B | 2020– |

Research groups, and where MTMT stores them. The column of interest is
where each group was **moved** in 2020:

| mtid | Group | Parent(s) | Valid |
|---|---|---|---|
| `14599` | MTA-SE Neurobiokémiai Kutatócsoport | OBI | 2003–2006 |
| `14397` | Neurobiokémiai és Molekuláris Élettani Kutatócsoport | OBI | 2007–2013 |
| `12853` | MTA-SE Lendület Neurobiokémiai Munkacsoport | OBI | 2012–2018 |
| `13122` | MTA-SE Neurobiokémiai Kutatócsoport | OBI | 2013–2018 |
| `12852` | MTA-SE Lendület Ioncsatorna Kutatócsoport | OBI **and** BT | 2012–2022 |
| `23577` | HCEMM-SE Molekuláris Csatornabetegségek Kutatócsoport | OBI **and** BT | 2019– |
| `23582` | HCEMM-SE Trombózis és Hemosztázis Kutatócsoport | BT | 2021– |
| `22997` | ELKH-SE Ioncsatorna Kutatócsoport | BT | 2022–2023 |
| `23351` | HUN-REN-SE Ioncsatorna Kutatócsoport | BT | 2023– |
| `14399` | MTA-SE Peptid-Biokémiai Kutatócsoport | OVMBPI | 2003–2006 |
| `10063` | MTA-SE Patobiokémiai Kutatócsoport | OVMBPI **and** MBT | 2006–2022 |

The ion channel group is the Csanády group. It goes OBI → BT and is renamed
with its funder (MTA → ELKH → HUN-REN), so the id changes without any
structural change. Funder renames like this are noise to filter out.

Anything spanning 2020 has to treat `10393 ∪ 10395` (before) and
`21649 ∪ 21650 ∪ 21651` (after) as the same thing. To follow the two
lines separately, use `10393 → 21650` and `10395 → 21651`.

## What we have in the database

`data/mtmt_v1.sqlite` covers SE 2010–2011 only:

| Unit | 2010 | 2011 |
|---|---|---|
| OBI `10393` | 27 papers / 23 authors | 21 / 18 |
| OVMBPI `10395` | 42 / 32 | 39 / 26 |

To cover the merger, download e.g. 2014–2024, plus `institutes crawl 252`.
A single download from 2008 to 2024 covers both case studies.

## Hypotheses

1. **Before 2020, two communities** with limited OBI–OVMBPI co-authorship.
2. **The merger keeps the old boundary.** The old institutes live on as
   departments, so the BT/MBT split should look like the OBI/OVMBPI split.
   If cross-department co-authorship rises after 2020, the merger changed
   collaboration. If it doesn't, the merger was mainly administrative.
3. **Comparison with anatomy.** Anatomy merged with no departments inside
   (2016). Biochemistry kept its departments (2020). If anatomy integrates
   and biochemistry doesn't, the internal structure matters.

## Measurements

The same measurements as the anatomy doc, plus:

- **Line labels that carry through the merger.** Line A = `10393` before
  and `21650` after; line B = `10395` before and `21651` after. Authors
  listed only under `21649` (the institute without a department) are
  ambiguous. Label them by their pre-2020 unit, or count them separately.
- **Cross-line edge share by year**, A–B weight / total weight among
  labelled authors, plotted 2014–2024 with markers at 2016 (anatomy) and
  2020 (biochemistry).
- **Lag.** Papers appear 1–3 years after the work, so effects of a mid-2020
  merger are not expected before 2021–2022. The windows after the merger
  need enough years.

## Data caveats

- **Affiliations can be anachronistic.** As with anatomy, check how many
  papers carry a unit outside its validity years before relying on unit
  ids by year.
- **Groups can have two parents.** `12852`, `23577` and `10063` are listed
  under both the old institute and the new department. Rolling units up
  with `--unit-depth` takes the shortest path from the root, so check that
  the group lands where you expect.
- **Funder renames.** MTA → ELKH → HUN-REN groups change ids without any
  structural change. Map them to one lineage before measuring.

## Sources

- [Senate decisions, 5 May 2020](https://semmelweis.hu/jogigfoig/testuletek/szenatus/2020-evi-szenatusi-hatarozatok/2020-majus-5/)
- [Report on the Senate's April 2020 meeting](https://semmelweis.hu/hirek/2020/05/08/beszamolo-a-szenatus-aprilisi-uleserol-2020/)
- [ÁOK faculty council decisions, 14 April 2020](https://semmelweis.hu/aok/a-karrol/kari-tanacs/a-kari-tanacs-hatarozatai/2020-aprilis-14-i-hatarozatok/)
- [Biokémiai Tanszék – Történetünk](https://semmelweis.hu/biokemia/rolunk/tortenetunk/)
- [Molekuláris Biológiai Tanszék – Történet](https://semmelweis.hu/molekularis-biologia/a-tanszekrol/tortenet/)
- [Biokémiai és Molekuláris Biológiai Intézet](https://semmelweis.hu/bmbi/)
- [Semmelweis 250 timeline](https://semmelweis.hu/250/timeline/)
- [Interview with Csanády László (Dec 2020)](https://semmelweis.hu/hirek/2020/12/18/dr-csanady-laszlo-minel-tobb-fiatal-oktatora-kutatora-volna-szuksegunk/)
