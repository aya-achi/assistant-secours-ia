# Assistant Secours IA

Chatbot agentique de TALN pour les premiers secours au Maroc (Tanger, repère : ENSA Tanger).
Démarré par l'Équipe 14 (ENSA Tanger), continué par Aya Achi comme projet portfolio.
Prototype : ce n'est pas un dispositif médical.

Version portfolio : projet simple, en français, 6 scénarios. Le cahier des charges du cours ne s'applique plus.
Hors périmètre (pistes futures) : voix, amazigh, traductions, hors ligne, supervision, modèle fine-tuné.

## Règle absolue

**Le LLM ne génère JAMAIS de consigne médicale.** Il sert uniquement à :
1. en option (`METHODE_SCENARIO=llm`), classifier le scénario et extraire les entités (NER : mécanisme, localisation, symptômes) ;
2. classifier la réponse du témoin : `OUI`, `NON`, `RESPIRE`, `NE_RESPIRE_PAS`, `SAIGNE`, `INCONNU`.

- Le texte des consignes vient mot pour mot des fiches stockées dans Qdrant.
- Ne jamais écrire de contenu médical de mémoire : ni dans les fiches, ni dans le code, les prompts,
  les tests ou la documentation.
- Toute fiche créée ici est un modèle : `status: NON_VALIDE` et
  `[À COPIER depuis la source officielle, page X]`.
- Seule l'équipe remplit les textes, depuis les PDF officiels (Croix-Rouge, Croissant-Rouge, ERC),
  et passe une fiche à `VALIDE`.
- Scénario du premier message : similarité avec `data/protocoles/exemples/` (bge-m3 + Qdrant), sous le seuil : 141.
  Méthode choisie par la mesure (`eval/report.md`) ; `METHODE_SCENARIO=llm` revient au zero-shot.
- Ne jamais ajouter d'exemple ni régler le seuil d'après les messages « test » de `eval/`.
- Seuil de l'app (0.64) réglé sur le français seul ; celui du rapport peut différer : voir la fin de `eval/report.md`.
- Sortie du LLM invalide ou hors énumération : traitée comme `INCONNU`, sans exception visible.
- `INCONNU`, à n'importe quelle étape : repli « Appelez le 141 ».
- Point absent des sources : la branche mène à `repli`, jamais à un texte inventé.

## Architecture

| Service | Rôle | Réseau |
|---|---|---|
| `caddy` | HTTPS (`tls internal`), en-têtes de sécurité, frontend statique, `/api/*` vers l'API | public + privé |
| `api` | FastAPI + LangGraph, Python 3.11 | privé |
| `ollama` | LLM (`LLM_MODEL`) et embeddings `bge-m3` | privé |
| `qdrant` | un point par étape et par langue | privé |
| `models` | profil `setup`, télécharge les modèles une seule fois | Internet |

- Le réseau privé est `internal: true` : aucun accès à Internet au runtime.
- Tout ce que l'API utilise (dont le modèle spaCy) est installé à la construction de l'image.
- Le frontend ne charge rien depuis un CDN : les polices sont servies localement.

### API
- `POST /session` renvoie un JWT (PyJWT, HS256, `JWT_SECRET` dans `.env`), exigé en Bearer sur
  `/message` et `/bilan`. `/health` sert au contrôle de santé.
- Limitation de débit par IP dans l'API.
- Garde-fous : Presidio en entrée (repli regex si le modèle spaCy est absent), Pydantic en sortie,
  puis vérification que le texte envoyé est identique à celui de la fiche.

### Qdrant
- Métadonnées : `scenario`, `step_id`, `lang`, `texte`, `source`, `page`, `version`, `status`.
- Vecteur dense (bge-m3) + vecteur creux pour la recherche hybride.
- Au runtime, l'étape est récupérée par filtre exact `scenario + step_id + lang`,
  jamais par similarité.

### Graphe LangGraph (nœuds fixes)
- État par session (`MemorySaver`, `thread_id` = session) : langue, scénario, étape courante,
  entités NER, champs du bilan, historique.
- Premier message : `classify_scenario`, puis étape 1, ou repli 141 si `INCONNU`.
- Messages suivants : `classify_answer`, puis transition définie par la fiche.
- Les boutons envoient directement l'étiquette, sans appel au LLM.
- `GET /bilan` : template fixe (conscience, respiration, mécanisme, localisation, GPS, heure de début),
  jamais le LLM.

## Format d'une fiche (YAML)

- `id`, `version`, `status` (`NON_VALIDE` | `VALIDE`), `source` (`organisme`, `document`, `url`, `page`)
- `steps`, liste d'étapes :
  - `id`, `texte` (`fr`, `ar`, `darija`, `ber`), `question` (bool)
  - `reponses` (`{OUI: id_etape, NON: id_etape}`) ou `next`
  - cible d'une réponse ou de `next` : `etape`, `autre_fiche/etape` ou `repli` (141)
  - `texte_source` (phrase anglaise d'origine), `source` (document + page), `libelles` des boutons
  - `bilan` (champ rempli par la réponse), `fin` (bool)

## Frontend (PWA, JavaScript sans framework)

- Dès l'ouverture : 141 (SAMU), 15 (Protection Civile), 112 en liens `tel:`, invite à appeler
  en haut-parleur, coordonnées GPS en grand.
- Une seule consigne à la fois, gros caractères, gros boutons, champ texte, bouton « Bilan ».
- Langues : fr, ar (RTL), darija, ber (tifinagh).
- Couleurs : rouge `#A8352B` (réservé à l'urgence), encre `#1F1B17`, crème `#F4EEE3`,
  sable `#EDE5D6`, taupe `#6E655B`.
- Polices : Fraunces (titres), IBM Plex Sans (texte).
- Pas de dégradés, pas d'emojis, pas d'ombres.

## Arborescence

```
assistant-secours-ia/
  docker-compose.yml, Caddyfile, .env.example, README.md, CLAUDE.md
  api/        Dockerfile, requirements.txt, main.py,
              app/ (config, schemas, llm, fiches, store, graph, guardrails, bilan),
              scripts/ingest.py, tests/
  frontend/   index.html, style.css, app.js, manifest.webmanifest, sw.js
  data/protocoles/   PDF officiels (hors Git) + fiches/*.yaml + exemples/*.yaml
  eval/       messages*.csv, run_eval.py, report.md
  docs/       capture, interview-notes.md
```

## Choix du LLM

Variable `LLM_MODEL` :
- GPU de 16 Go ou plus : `mistral-small:24b` ou `qwen2.5:14b` (cible du sujet) ;
- valeur par défaut du projet : `qwen2.5:7b` ;
- PC sans GPU et 16 Go de RAM : `qwen2.5:3b` (proposition de l'étape 0, à valider par l'équipe).

Objectif du rapport : moins de 3 s entre la réponse du témoin et la consigne suivante, à mesurer.

## Méthode de travail

- Un lot à la fois : tests verts, commit, push sur `main`, résumé chiffré.
- Après une nouvelle évaluation : mettre à jour les chiffres de `README.md` et `docs/interview-notes.md`.
- Un résultat non mesuré s'écrit « non mesuré ».
- Les tests pytest tournent sans Ollama ni Docker (LLM simulé, Qdrant en mémoire).
- Ne jamais committer `.env`.
