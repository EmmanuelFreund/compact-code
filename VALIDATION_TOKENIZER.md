# Validation — les chiffres tiennent-ils avec le VRAI tokenizer Claude ?

**Date :** 2026-06-21 · **Méthode :** `validate_tokenizer.py` — compacter N fichiers Python normaux,
compter normal et compact avec (a) tiktoken o200k (ce que l'outil utilise par défaut) et (b) l'endpoint
`count_tokens` de Claude (`claude-opus-4-8`), comparer le **% de réduction** et le **gap absolu**.

## Le risque

compact-code mesure par défaut avec tiktoken o200k, **pas le tokenizer de Claude**. Le doc officiel de
l'API prévient : *« tiktoken sous-compte les tokens Claude de ~15-20% sur du texte, bien plus sur du
code. »* Donc les chiffres phares (-X%) pourraient être un artefact du mauvais tokenizer — c'est le
premier point qu'un sceptique attaque.

## Résultats (n = 31 : 25 fichiers stdlib variés + 6 scripts PowerZ réels)

| Mesure | tiktoken | Claude réel | rapport |
|---|---|---|---|
| **Densité agrégée** | **-33,4%** | **-31,0%** | **0,93x** |
| Ratio %-par-fichier (gain>1%) | — | — | médiane **0,92x**, moyenne 0,89x (0,59–1,03) |
| Comptes absolus | référence | **1,51x** (médiane 1,53x) | proxy sous-compte le code |

Exemples : `statistics.py` -58% (Claude) ·  `textwrap.py` -56% ·  `argparse.py` -27% ·  `calendar.py`
-21%. Les seuls ratios bas (0,59–0,69x) sont les fichiers PowerZ à gain quasi nul (~2-5%, code Excel
déjà terse) → sans conséquence.

## Verdict (deux conclusions, toutes deux bonnes pour le produit)

1. **Le % de réduction TIENT au vrai tokenizer.** -33,4% tiktoken → **-31,0% Claude** (0,93x), ratio
   par-fichier médian 0,92x, distribution serrée sur les fichiers à vrai gain. **Pas un artefact.** La
   thèse densité survit au tokenizer réel.
2. **Les comptes ABSOLUS (et le compteur $) sont SOUS-estimés par l'outil** : Claude compte **~1,5x**
   plus de tokens. Le compteur viral basé sur tiktoken est donc **conservateur** — la vraie économie en
   valeur absolue est ~1,5x plus grande. Un argument, pas une faille.

## Facteurs de calibration (pour recaler les anciens chiffres tiktoken)

- **% de réduction** : ×0,92 (médiane). Les chiffres de session mesurés à tiktoken se recalent ainsi :
  maintenance -31% → **~-28%**, exploration -56% → **~-52%** (calibré, à re-mesurer proprement au
  tokenizer Claude pour le rapport public final).
- **Comptes absolus / $** : ×1,5 (le tool sous-estime → la valeur réelle est plus grande).

## Ce qui a été branché (v0.6.0)

- `compact-code/src/compact_code/tokens.py` : `count_claude()` (endpoint Claude, import paresseux).
- `compact-code compact --exact` : mesure au vrai tokenizer Claude (nécessite `anthropic` +
  `ANTHROPIC_API_KEY`) ; le manifest stocke alors des comptes exacts. Extra `compact-code[exact-claude]`.
- Sans `--exact`, l'affichage est désormais étiqueté « tiktoken o200k proxy ; --exact for Claude's
  tokenizer » (honnête par défaut).

**Limite :** n=31, code stdlib + Excel. Représentatif mais à compléter (prose-heavy, autres repos, et
re-mesure des sessions) avant le rapport public.
