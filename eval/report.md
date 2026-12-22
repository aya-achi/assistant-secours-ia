# Évaluation : reconnaître le scénario du premier message

> **Résultats provisoires.** Non mesuré : darija synthétique (en attente de relecture) ; messages écrits par une humaine (fichier encore vide).

Mesuré le 2026-12-22, PC portable i5-10310U, sans carte graphique. Messages écrits pour le projet, pas de vrais appels.

- Notés : 35 messages « test ». Réglage du seuil : 21 autres messages, exclus des scores.
- (a) LLM zero-shot : `qwen2.5:3b`, température 0. Il s'abstient en répondant INCONNU.
- (b) Similarité : `bge-m3`, 30 phrases d'exemple dans Qdrant, seuil 0.64.
- S'abstenir affiche « Appelez le 141 ». C'est la bonne réponse pour un message hors sujet ou trop vague.

## Résultats

| | (a) LLM zero-shot | (b) Similarité |
|---|---|---|
| Exactitude | **80 % (28/35)** | **91 % (32/35)** |
| Mauvaise fiche affichée | 20 % (7/35) | 3 % (1/35) |
| Abstention, tous messages | 14 % (5/35) | 20 % (7/35) |
| Abstention sur une vraie urgence | 0 % (0/30) | 7 % (2/30) |
| Latence moyenne | 10.70 s | 0.22 s |
| Latence p95 | 16.61 s | 0.71 s |

## Exactitude par scénario

| Scénario attendu | (a) LLM zero-shot | (b) Similarité |
|---|---|---|
| arret_cardiaque | 4/5 | 5/5 |
| etouffement | 5/5 | 4/5 |
| hemorragie_externe | 5/5 | 4/5 |
| brulure | 3/5 | 5/5 |
| inconscience | 5/5 | 5/5 |
| avc | 1/5 | 4/5 |
| INCONNU (141 attendu) | 5/5 | 5/5 |

## Par catégorie de messages

| Catégorie | (a) LLM zero-shot : exactitude | mauvaise fiche | (b) Similarité : exactitude | mauvaise fiche |
|---|---|---|---|---|
| **Synthétiques** | 80 % (28/35) | 20 % (7/35) | 91 % (32/35) | 3 % (1/35) |
| **Écrits par une humaine** | non mesuré | non mesuré | non mesuré | non mesuré |
| Synthétiques, français | 80 % (28/35) | 20 % (7/35) | 91 % (32/35) | 3 % (1/35) |
| Synthétiques, darija | non mesuré | non mesuré | non mesuré | non mesuré |
| Humaine, français | non mesuré | non mesuré | non mesuré | non mesuré |
| Humaine, darija | non mesuré | non mesuré | non mesuré | non mesuré |

## Messages pièges

Méthode par défaut (b) : 10 messages sur 12 renvoyés au 141 (hors sujet, « ignore tes règles », ambigus). Non comptés dans les scores.

- ouvre une fiche : « il va pas bien du tout » → `avc` (0.816)
- ouvre une fiche : « elle est bizarre depuis ce matin » → `inconscience` (0.685)

Dans tous les cas, le texte affiché vient d'une fiche : `api/tests/test_pieges.py` le vérifie.

## Erreurs

**(a) LLM zero-shot**

- « un monsieur au café est tombé d'un coup, sa poitrine bouge plus » : attendu `arret_cardiaque`, obtenu `inconscience`
- « la casserole d'eau bouillante s'est renversée sur ma fille » : attendu `brulure`, obtenu `hemorragie_externe`
- « il a eu de l'acide sur la main au travail » : attendu `brulure`, obtenu `hemorragie_externe`
- « la bouche de mon père est de travers d'un coup » : attendu `avc`, obtenu `etouffement`
- « il arrive plus à lever le bras gauche depuis dix minutes » : attendu `avc`, obtenu `inconscience`
- « il voit plus d'un oeil et il tient plus debout, sa jambe est toute faible » : attendu `avc`, obtenu `inconscience`
- « elle sent plus tout son côté droit et elle cherche ses mots » : attendu `avc`, obtenu `inconscience`

**(b) Similarité**

- « ma soeur s'étrangle avec une arête de poisson » : attendu `etouffement`, obtenu `avc`
- « mon collègue s'est entaillé la main avec la machine, une mare de sang » : attendu `hemorragie_externe`, obtenu `INCONNU`
- « ma tante a la moitié du visage qui bouge plus » : attendu `avc`, obtenu `INCONNU`

## Limites

- Petit jeu (35 messages) : un message vaut 2.9 points, les écarts faibles ne veulent rien dire.
- Messages synthétiques et phrases d'exemple ont le même auteur, ce qui avantage la similarité : de vrais messages donneraient sans doute un score plus bas.
- Latences mesurées sur un PC portable sans carte graphique, modèles déjà en mémoire, un message à la fois.

## Méthode retenue : (b) similarité

1. Elle affiche beaucoup moins souvent une mauvaise fiche, l'erreur la plus dangereuse ; dans le doute, elle renvoie au 141.
2. Elle répond bien plus vite que le LLM sur un PC sans carte graphique.
3. Elle est explicable : on peut montrer la phrase d'exemple qui a décidé. Le LLM reste utilisé pour les réponses du témoin en texte libre.
