# Démo de l'avancement 1 : arrêt cardiaque (5 minutes)

## Quel mode lancer ?

Décidez-le **avant** la présentation, avec la commande `ollama list` ci-dessous.

| Cas | Quand | Ce que l'on montre |
|---|---|---|
| **A. Stack complète + Ollama** | `qwen2.5:3b` et `bge-m3` sont listés | Tout le système réel |
| **B. Stack complète + classifieur simulé** | Modèles absents, Docker OK | Caddy HTTPS, JWT, Qdrant, Presidio, graphe : tout est réel sauf le LLM |
| **C. Sans Docker** (`demo_locale.ps1`) | Docker en panne | API + PWA + garde-fous, Qdrant en mémoire |

```powershell
docker compose exec ollama ollama list
```

## Préparation (10 minutes avant)

1. Fermer les applications lourdes (le LLM a besoin de la mémoire).
2. Lancer le cas choisi :
   - **Cas A** : dans `.env`, `LLM_MODE=ollama`, puis :
     ```powershell
     docker compose up -d
     ```
     ```powershell
     docker compose exec api python scripts/ingest.py
     ```
     Envoyer un premier message (n'importe lequel) au moins 2 minutes avant : le premier appel charge
     le modèle en mémoire et prend environ 75 s. Ensuite, le modèle reste chargé.
   - **Cas B** : dans `.env`, `LLM_MODE=simule`, puis :
     ```powershell
     docker compose up -d --force-recreate api
     ```
   - **Cas C** :
     ```powershell
     powershell -ExecutionPolicy Bypass -File .\demo_locale.ps1
     ```
3. Ouvrir la page : https://localhost (cas A et B) ou http://localhost:8000 (cas C).
   Avec HTTPS, le navigateur peut afficher un avertissement de certificat : Caddy signe avec sa propre
   autorité locale (`tls internal`). Pour l'éviter, faire confiance à cette autorité une fois :
   ```powershell
   docker compose cp caddy:/data/caddy/pki/authorities/local/root.crt .\caddy-root.crt
   ```
   ```powershell
   Import-Certificate -FilePath .\caddy-root.crt -CertStoreLocation Cert:\CurrentUser\Root
   ```
4. Ouvrir un second onglet sur le dossier `api/` avec le terminal prêt pour `python -m pytest -q`.
5. Cliquer « Nouvelle urgence » pour repartir d'un écran propre.

## Déroulé

### 0:00 – L'écran d'ouverture (30 s)

**Montrer** : le bandeau rouge 141 / 15 / 112 et le bloc « Votre position ».

**Dire** : « Avant même que le témoin écrive, les numéros sont affichés, avec des liens d'appel direct,
et la position GPS s'affiche en grand pour être dictée au régulateur. Cet écran est mis en cache par le
service worker : il reste disponible même hors connexion. »

### 0:30 – Le premier message (1 min)

**Taper** :
- cas A (Ollama) : `quelqu'un est par terre, il bouge pas et respire pas` (environ 9 s d'attente : le dire) ;
- cas B ou C (simulé) : `il est tombé, il répond pas`.

Avec le 3B, `il est tombé, il répond pas` est classé « inconscience », qui n'a pas de fiche : l'app
affiche alors le repli 141. Ne pas utiliser cette phrase en cas A, sauf pour montrer le repli.

**Montrer** : la première consigne (« Assurez-vous que vous-même, la victime… »), la source citée sous le
texte (ERC 2025, Fig. 7, p. 8), la mention « Fiche non validée ».

**Dire** : « Le LLM ne rédige rien. Il fait deux choses : classer le message parmi six scénarios,
plus INCONNU, et extraire des entités, comme le mécanisme “chute”. Sa sortie est un JSON contraint par
un schéma Pydantic. Le texte affiché vient de Qdrant, lu par filtre exact sur scénario, étape et langue,
puis il est comparé caractère par caractère à la fiche YAML avant l'envoi. Chaque étape est la traduction d'une
phrase de l'algorithme officiel ERC 2025 (Fig. 7), avec la phrase anglaise et la page dans la fiche
pour la relecture. La fiche reste NON_VALIDE tant que l'équipe ne l'a pas relue. »

En **cas B ou C**, ajouter : « Ici, le LLM est remplacé par un classifieur à mots-clés, avec la même
interface. C'est le même graphe, les mêmes garde-fous, seul le classifieur change. »

### 1:30 – Les questions et le graphe (1 min)

**Cliquer** : `Suivant` (sécurité), puis `Elle ne répond pas` (conscience).
**Cliquer** : `Suivant` 4 fois (appel du 141 en haut-parleur, rester, sur le dos, voies aériennes).
**Taper** : `non il respire pas` à la question sur la respiration (texte libre cette fois).
**Cliquer** : `Suivant` sur 2 ou 3 étapes (DAE, compressions), puis passer au bilan : il y a
19 étapes après la respiration, inutile de toutes les montrer.

**Dire** : « Le dialogue suit un graphe LangGraph à nœuds fixes. Chaque réponse est réduite à une
étiquette (OUI, NON, RESPIRE, NE_RESPIRE_PAS, SAIGNE, INCONNU) et la transition est lue dans la fiche.
Les boutons envoient directement l'étiquette, sans passer par le LLM : c'est instantané et utilisable
d'une main. »

### 2:30 – Le bilan (30 s)

**Cliquer** : `Bilan` (disponible à tout moment).

**Dire** : « Le bilan secouriste est produit par un modèle de texte fixe, à partir de l'état du graphe :
conscience, respiration, mécanisme, position, heure de début. Le témoin le lit au médecin régulateur. »

### 3:00 – Le repli 141 (30 s)

**Cliquer** : `Nouvelle urgence`.
**Taper** : `bonjour je voulais savoir`

**Montrer** : le grand bloc rouge « Appelez le 141 ».

**Dire** : « En cas de doute, le système ne devine pas. Message incompris, réponse ambiguë comme
“je sais pas”, sortie du LLM invalide, Ollama injoignable ou fiche absente : tout mène au repli 141. »

### 3:30 – Les tests (1 min)

**Lancer**, dans `api/` :
```powershell
python -m pytest -q
```

**Dire** : « 62 tests tournent sans Ollama ni Docker. Ils couvrent le parcours complet, le repli sur
INCONNU, les sorties invalides du LLM, l'authentification JWT et la limitation de débit. Surtout, deux
tests prouvent qu'aucun texte hors fiche ne peut partir : l'un modifie un texte directement dans Qdrant
et vérifie que le texte modifié est bloqué ; l'autre envoie 300 messages aléatoires, y compris des
tentatives de contournement, et vérifie que chaque texte reçu existe dans une fiche. »

### 4:30 – L'architecture (30 s)

**Montrer** (cas A ou B) :
```powershell
docker compose ps
```

**Dire** : « Quatre services sous Docker Compose. Seul Caddy est exposé, en HTTPS, avec les en-têtes de
sécurité ; il fait valider le jeton et le débit par l'API avant chaque requête (forward_auth). L'API,
Ollama et Qdrant sont sur un réseau interne sans accès à Internet : aucune donnée ne sort. Presidio
masque noms et téléphones avant tout traitement. »

## Questions probables

- **D'où viennent les textes ?** ERC Guidelines 2025 Adult BLS (Fig. 7, p. 8-9) ; numéro d'appel
  d'après le RCUK 2025 (p. 5), 999 remplacé par 141. Chaque étape garde la phrase anglaise
  (`texte_source`) et la page ; l'équipe relit avant de passer la fiche en VALIDE.
- **Et si la victime répond, ou respire normalement ?** Ces branches ne sont pas décrites dans les
  documents BLS : l'écran affiche « [À VÉRIFIER] » plutôt que d'inventer une consigne.
- **Latence ?** Objectif < 3 s par tour en texte. Les boutons ne font aucun appel au LLM.
  Les chiffres mesurés du 3B sur ce PC sans GPU : voir la section Mesures ci-dessous.
- **Et les autres langues ?** Le sélecteur fr / ar / darija / amazigh existe, l'arabe s'affiche de
  droite à gauche ; les traductions doivent être relues par un locuteur natif (Sprint 2-3).
- **Pourquoi pas une recherche par similarité au runtime ?** Elle pourrait renvoyer l'étape voisine.
  La recherche hybride (dense bge-m3 + creux) sert à retrouver une fiche, pas à choisir la consigne.

## Mesures (qwen2.5:3b, CPU sans GPU, 14/12/2026)

Commande : `docker compose exec api python scripts/mesure_latence.py`

| Mesure | Médiane | p90 | Justesse |
|---|---|---|---|
| Chargement du modèle (premier appel) | 75,8 s | – | – |
| Classification du scénario + NER (appel direct) | 13,1 s | 19,9 s | 9/10 |
| Classification de la réponse (appel direct) | 3,6 s | 9,5 s | 8/8 |
| Tour complet API : premier message | 9,3 s | 9,8 s | 5/5 |
| Tour complet API : réponse en texte libre | 2,4 s | 3,6 s | 5/5 |
| Bouton (sans LLM) | 0,02 s | 0,02 s | – |

Seule erreur : « il est tombé, il répond pas » classé « inconscience » au lieu d'« arrêt cardiaque ».
L'objectif de 3 s n'est tenu que pour les réponses (texte libre ou boutons) ; le premier message
dépasse sur ce PC sans GPU.

**À dire si on demande** : « Sur CPU, le 3B prend environ 9 s pour le premier message, qui produit
un JSON plus long (scénario + entités). Les réponses suivantes passent sous 3 s en médiane, et les
boutons répondent en 20 ms. Avec un GPU et le modèle 7B ou 14B prévu par le sujet, on attend bien
moins. »
