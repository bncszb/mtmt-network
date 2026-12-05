# Ábrák

Minden ábra három méretben, 16:9 arányban, 200 dpi:

| mappa | méret | képpont | mire |
|---|---|---|---|
| `s/` | 6,4 × 3,6 hüvelyk | 1280 × 720 | negyed/fél dia, nagyobb betűk |
| `m/` | 9,6 × 5,4 hüvelyk | 1920 × 1080 | fél–teljes dia |
| `l/` | 13,33 × 7,5 hüvelyk | 2666 × 1500 | teljes dia (PowerPoint 16:9) |

Újragenerálás: `uv run python -m mtmt_network.etk.report`

| fájl | tartalom |
|---|---|
| `01_adatszures.png` | Adatszűrés lépései: cikkek és szerzők száma |
| `02_cikkek_evente.png` | Tudományos cikkek évente karonként, és a közös cikkek |
| `03_kozos_halozat.png` | A négy kar közös társszerzői hálózata (legnagyobb komponens) |
| `04_louvain_karonkent.png` | Karonkénti hálózatok (legnagyobb komponens) Louvain-közösségekkel |
| `05_fokszameloszlas.png` | Fokszámeloszlás és Barabási–Albert összehasonlítás |
| `06_cpm_kozossegek.png` | CPM átfedő közösségek és többes tagság |
| `07_idobeli_valtozas.png` | Hálózati mutatók hároméves mozgóablakban |
| `08_karparok.png` | Közös cikkek karpáronként |
| `09_brokerek.png` | A legnagyobb közöttiségű szerzők |
| `10_brokerek_halozaton.png` | A brókerek helye a közös hálózatban |
| `11_brokerek_kiesese.png` | Brókerek eltávolításának szimulációja |
| `12_kvartilisek.png` | Cikkek folyóirat-kvartilis szerint |
| `13_sajat_folyoirat.png` | A leggyakoribb folyóirat részesedése és hivatkozottsága |
| `14_halozat_minoseg.png` | Hálózati és tudományos mutatók karonként |
| `15_atfedes_koteserosseg.png` | Szomszédsági átfedés a kötéserő függvényében |
| `16_koteserosseg_h_index.png` | Átlagos kötéserő és h-index |
