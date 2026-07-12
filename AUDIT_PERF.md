# AUDIT_PERF.md — L'analyse statique de perf est-elle un vrai levier sur du code IA ?

**Date :** 2026-06-17 · **Corpus :** Bridge (`bridge_poc/`, 54 fichiers, 822 fonctions, code
100% généré/compacté par l'IA) · **Outils :** `audit_perf_probe.py` (détecteur AST jetable) +
`cProfile` sur la suite de tests Bridge.

## Question

Avant de construire une passe « perf » dans compact-code, mesurer si le code réellement écrit par
l'IA contient assez d'anti-patterns de perf **détectables statiquement** ET **sur le chemin chaud**
pour que ça vaille le coup. Seuil GO/NO-GO fixé par le stratège : ~0,3 finding réel/fichier.

## Résultat 1 — Détection statique : presque que du bruit

160 findings bruts sur 54 fichiers (2,96/fichier) — trompeur. Ventilation :

| Règle | Count | Valeur perf réelle |
|---|---|---|
| `membership-on-tuple-literal` (hors boucle) | 120 | **nulle** — `x in ('a','b','c')` : CPython compile le tuple constant en `LOAD_CONST` |
| `membership-on-tuple-literal-in-loop` | 34 | négligeable — quelques ns/itération, jamais sur le chemin chaud (voir §2) |
| `module-attr-call-in-loop` | 3 | faible |
| `str-concat-in-loop` | 2 | potentiellement réelle |
| `membership-on-list-const-in-loop` | 1 | faible-réelle |
| **membership sur *liste* littérale** | **0** | (le seul cas réellement reconstruit à chaque éval — absent du code) |

**Findings réellement actionnables : 6 / 54 fichiers = 0,11/fichier.** Sous le seuil. Et ils sont
dans le code d'enchères « froid » (`anastasia.py`, `huguette.py`), pas dans le code chaud.

## Résultat 2 — Profiling : les vrais hotspots sont invisibles au statique

Suite de tests sous cProfile : **158 s, 382 M d'appels.** Top tottime, intégralement dans la lib
tierce `endplay` (extension C + wrappers Python), **zéro dans le code Bridge** :

```
15 040 532  hand.add            57 s cum
15 040 532  hand.__contains__   27 s cum
15 411 411  suitholding.__contains__
 4 114 880  evaluate.hcp        68 s cum   <- ~44% du runtime
```

Côté code Bridge, les fonctions « chaudes » par *cumtime* (`generate_scenario_deal` 151 s,
`deal_matches` 73 s/289k appels, `is_1M_opener_for_excl_BW` 50 s/200k appels) ont un *tottime* propre
ridicule (0,2–0,4 s). **Tout leur coût = appeler `hcp()`/itérer des mains des millions de fois.**

→ **Zéro recoupement** entre les 6 findings statiques et le moindre hotspot réel.

## Verdict

**NO-GO** pour une passe de perf **statique** façon « lint auto » dans compact-code : sur du code IA,
elle produit ~0,1 finding réel/fichier, tous hors du chemin chaud, et passe à côté de 100% du temps
d'exécution réel. Construire ça = livrer un gadget. Ceci **confirme empiriquement** la mise en garde
du stratège : *les vrais goulots sont runtime (I/O, extensions C, appels répétés, algos métier), pas
des micro-patterns sur une ligne.*

## Le vrai levier (et la réorientation)

Le gain massif sur ce codebase est **algorithmique et révélé par le profiling** : `hcp()` est appelé
4,1 M de fois (~44% du temps), en grande partie sur des mains identiques réévaluées. **Mémoïser
l'évaluation des mains** (cache sur fonction pure) couperait des dizaines de secondes. Ce levier :

1. est **invisible** à toute analyse AST — il faut des **données de profil runtime** (qui est appelé
   combien de fois) ;
2. n'est **pas auto-applicable sans risque** (correction du cache si l'objet est mutable) → reste
   **advisory**, conformément à la décision « perf = advisory only ».

**Direction validée pour la perf** (≠ lint statique) : exploiter le fait que **le hook compact-code
voit déjà chaque exécution de tests/script de l'agent**. Capturer un profil passif (cProfile léger,
opt-in), stocker les top hotspots dans le manifest, et **suggérer** la mémoïsation des fonctions
pures les plus chaudes + afficher « X s de CI économisées ». C'est l'idée #9+#14+#26 du brainstorm :
simple, ciblée sur le code réellement chaud, et c'est « ce que les gens n'auraient pas pensé »
(le profil est gratuit, déjà à portée du hook) — contrairement au lint statique que tout le monde
imagine et qui ne sert à rien ici.

## Mesure — mémoïser le hotspot #1 rend Bridge PLUS LENT (18/06/2026)

Test direct de la direction « profiling-guided advisory » sur le hotspot que le profil désigne
(`hcp`, ~44% du cumtime). Benchmark `bench_hcp_memo.py` : générer 6 scénarios × N deals via le vrai
`generate_scenario_deal`, en instrumentant `hcp` (appels vs clés uniques) puis en le mémoïsant
(clé = `bytes(hand._data)`). Patch limité aux 11 sites d'appel côté Bridge (récursion interne
d'endplay laissée intacte).

| N deals | appels hcp | mains uniques | redondance | baseline | mémoïsé | speedup |
|---|---|---|---|---|---|---|
| 90  | 13 598 | 13 008 | **4,3%** | 5,79 s | 10,88 s | **0,53x** |
| 180 | 24 635 | 23 427 | **4,9%** | 17,36 s | 23,18 s | **0,75x** |

**Verdict : mémoïser le hotspot le plus chaud dégrade les perfs de 25–88%.** Raison : le workload est
du *rejection sampling* de deals **aléatoires** → ~95% des appels `hcp` portent sur une main jamais
revue. À 4–5% de hits, le coût (clé bytes + lookup dict) dépasse le calcul économisé.

### L'enseignement produit (qui affine la direction advisory)

Un advisor naïf « hcp = 44% du runtime → ajoute `@lru_cache` » aurait **ralenti** le code. La bonne
heuristique n'est pas la chaleur seule, c'est **chaleur × redondance des arguments** :

- Le hook exécute déjà le code → il peut, en plus du profil, **échantillonner la redondance** des
  arguments des fonctions pures chaudes (nb d'appels vs nb de clés distinctes). C'est l'idée simple et
  hors-radar : *la donnée qui décide si un cache aide est gratuite et déjà à portée du hook.*
- Suggérer la mémoïsation **uniquement si redondance haute**. Sinon → la fonction est chaude mais son
  coût est **irréductible par cache** : signaler pour revue **algorithmique** (réduire le NOMBRE
  d'appels), pas pour caching.

Sur Bridge, le vrai levier reste algorithmique : `generate_scenario_deal` fait du rejection sampling
pur-Python (`generate_deal(lambda d: deal_matches(...), max_attempts=50000)`) ; pousser les contraintes
de points/distribution dans le **dealer natif** d'endplay (DSL C, déjà utilisé par `mc_engine`)
éviterait de construire/évaluer des millions de mains rejetées. Gros gain potentiel, mais ingénierie
spécifique Bridge — hors périmètre d'un advisor générique.

**Conclusion renforcée :** la valeur d'un advisor de perf n'est pas de proposer des optimisations, mais
de **mesurer (chaleur × redondance) pour éviter les fausses bonnes idées** — y compris celle que le
profil seul suggère. C'est honnête, simple, et ça distingue l'outil des linters de perf statiques.

### Automatisé : `compact-code perf --profile` (21/06/2026)

L'enseignement ci-dessus est désormais **mécanisé** (`src/compact_code/perf_profile.py`, via
`sys.setprofile` → accès aux args par la frame). `perf --profile "<args après python>"` lance la
commande, classe les fonctions chaudes **du projet** et score chacune par chaleur × redondance.
Validé sur Bridge (driver 45 deals) — le tool retrouve **tout seul** la conclusion manuelle :

```
29.8s  5 787 calls  scenarios.py:545 deal_matches()
   [don't-memoize] hot but inputs rarely repeat (0% redundant) -> reduce the call count...
12.4s  4 959 calls  builders_generic_responses.py:536 is_1NT_opener()   [don't-memoize] 0%
```

Les hotspots Bridge sortent en **don't-memoize, 0% redondant** (mains uniques) → le bon conseil
(« réduis le nombre d'appels » = pousser les contraintes dans le dealer natif, pas cacher).
`generate_scenario_deal` (93% d'args répétés mais générateur *aléatoire*) est protégé par le caveat
déterminisme du verdict `memoize?`. C'est exactement le garde-fou qui manque aux conseils naïfs.

## PDF/Excel — validé sur corpus réel (PowerZ), gains réels et mesurés (18/06/2026)

Bridge n'a aucune charge Excel. Mais Em génère « plein » de classeurs dans **PowerZ**
(`planning-8.28/` + `fundraise/`, ~40 scripts). Détecteur lancé dessus :

**8,97 findings/fichier** (vs 0,11 sur Bridge) — l'axe Excel est **réel** ici. Ventilation :

| Règle | Count | Vrai positif ? |
|---|---|---|
| `style-object-in-loop` (Font/PatternFill/Alignment créés par cellule en boucle) | 281 | oui (vérifié `gen_roas_cohortes_colore.py:404-520`) |
| `module-attr-call-in-loop` | 30 | faible |
| `xlsxwriter-workbook-check` (add_format non caché / Workbook sans options) | 17 | oui |
| `openpyxl-read` (`load_workbook` → calamine possible) | 16 | oui |

### Mesure contrôlée (`bench_excel_styles.py`, openpyxl 3.1.5 / xlsxwriter 3.2.9)

Grille R×C, styles créés par cellule (anti-pattern réel) vs une fois / format caché :

| Taille | openpyxl par cellule | openpyxl partagé | xlsxwriter non-caché | xlsxwriter caché |
|---|---|---|---|---|
| 24k cellules (réaliste) | 3,29 s | 3,33 s (**0,99x**) | 2,81 s | 0,70 s (**4,0x**) |
| 96k cellules (gros) | 34,07 s | 12,28 s (**2,77x**) | 11,75 s | 3,09 s (**3,8x**) |

Pire openpyxl → meilleur xlsxwriter : **4,7x (24k) à 11x (96k)**.

### Enseignements (opposés à Bridge — d'où l'intérêt de mesurer cas par cas)

1. **Cacher `add_format` (xlsxwriter) = ~4x, robuste à toute taille.** Gain franc, sûr (la réutilisation
   d'un format identique est sémantiquement neutre). Le meilleur candidat advisory.
2. **Partager les objets de style (openpyxl) = jusqu'à 2,8x — mais size-dependent** : ~0% sous 25k
   cellules, gros au-delà de 100k. L'advisor doit pondérer par la taille des données et être honnête :
   sur les petits classeurs (la plupart du planning), le gain est nul.
3. **Migrer openpyxl→xlsxwriter = 4,7–11x**, mais c'est un changement de code/API → advisory, pas auto.
4. Contrairement au hotspot Bridge (où la « bonne idée » ralentissait de 88%), ici les anti-patterns
   donnent de **vrais gros gains reproductibles**. Même framework advisory (mesurer avant d'affirmer),
   conclusions opposées : c'est exactement ce qui rend l'outil crédible.

**PDF** : non re-mesuré (fpdf2 + reportlab côté fundraise, déjà streamés/raisonnables). Pas prioritaire.

## Décisions

1. **Abandonner** la passe de perf statique auto/advisory générique (gadget prouvé).
2. **Garder** la perf en option *profiling-guided advisory* — prochaine itération si Em veut creuser
   la perf ; sinon, la valeur sûre est ailleurs (tokens).
3. **Prioriser le gain tokens garanti** : brancher le compact-on-write manquant (l'outil mesure mais
   n'agit pas) + passe tests. ROI prouvé, risque nul.
