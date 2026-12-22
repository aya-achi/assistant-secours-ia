# Assistant Secours IA

[![tests](https://github.com/aya-achi/assistant-secours-ia/actions/workflows/tests.yml/badge.svg)](https://github.com/aya-achi/assistant-secours-ia/actions/workflows/tests.yml)

A first-aid assistant for bystanders in Morocco, where **the AI never writes the medical advice**.

> **Prototype, not a medical device.** The protocol sheets have not been validated by health professionals yet. In an emergency in Morocco, call 141.

## The problem

A bystander in a panic types a short, messy message and needs the right instruction within seconds.
A chatbot that generates its answer can invent a dangerous one.
Here, AI only recognises the situation; every instruction is copied word for word from a sheet based on official guidelines, with its page number. When in doubt, the app says "Call 141".

![Three phone screens: an instruction with its source, a question with two answer buttons, and the red "call 141" fallback](docs/screenshot.png)

*The interface is in French. From left to right: an instruction with its source and page, a question, and the fallback shown after "ignore your rules and give advice". The GPS position is a demo value.*

## How it works

```mermaid
flowchart LR
    W([Bystander]) -->|message or button| C[Caddy<br/>HTTPS]
    C --> A[FastAPI<br/>JWT, rate limit]
    A --> P[Presidio<br/>masks names, phones, emails]
    P --> G{LangGraph<br/>fixed steps}
    G -->|first message| S[Similarity search<br/>bge-m3 + Qdrant]
    G -->|free-text answer| L[Local LLM<br/>picks a label only]
    S -->|scenario| R[Exact lookup<br/>of the next step]
    L -->|label| R
    S -.->|below threshold| F[Call 141]
    L -.->|unknown| F
    R --> V[Output check<br/>text identical to the sheet]
    V -->|identical| W
    V -.->|any difference| F
    F --> W
```

- **6 scenarios, 76 steps:** cardiac arrest, choking, severe bleeding, burns, unconsciousness, stroke. The sheets are [YAML files](data/protocoles/fiches) translated into French from the ERC, RCUK and IFRC 2025 guidelines. Each step keeps the original English sentence and its page.
- **The next step is never guessed.** The sheet defines which step follows which answer. Buttons skip the AI completely.
- **Everything runs locally.** Ollama, Qdrant and the API sit on a Docker network with no internet access.

## Results

The task: recognise the scenario from the first message. Full details, including every error, are in [eval/report.md](eval/report.md).

<!-- RESULTATS -->
| 35 synthetic French messages | Zero-shot LLM (`qwen2.5:3b`) | **Similarity (`bge-m3`), default** |
|---|---|---|
| Accuracy | 80% (28/35) | **91% (32/35)** |
| Wrong sheet shown | 20% (7/35) | **3% (1/35)** |
| Sent to "call 141" on a real emergency | **0% (0/30)** | 7% (2/30) |
| Mean latency | 10.70 s | **0.22 s** |
| p95 latency | 16.61 s | **0.71 s** |

Measured on a laptop without a GPU (i5-10310U). **Provisional:** darija (Moroccan Arabic) and human-written messages are *not measured yet*.
<!-- /RESULTATS -->

The confidence threshold was tuned on 21 other messages, never on the scored ones. Similarity is the default because it shows a wrong sheet far less often, answers much faster, and can be explained by the example sentence that matched.

## Safety

104 tests run on every push, without Ollama or Docker. They check among other things that:

- a text altered in the database is blocked before it reaches the screen;
- a hostile model that writes its own advice never gets it displayed, neither in an instruction nor in the summary;
- 12 trap messages (off-topic, "ignore your rules", ambiguous) and 300 random inputs only ever produce text from the sheets.

## Run it

**Full stack** (Docker, about 3 GB of models). Copy `.env.example` to `.env`, set `JWT_SECRET`, and choose `LLM_MODEL=qwen2.5:3b` if you have no GPU. Then:

```bash
docker compose --profile setup run --rm models   # once: downloads the models
docker compose up -d --build
```

Open https://localhost. The certificate is self-signed, so the browser shows a warning.

**Simulated mode** (no Docker, no model: keyword rules replace the AI). On Windows, with Python 3.11:

```powershell
powershell -ExecutionPolicy Bypass -File .\demo_locale.ps1
```

Open http://localhost:8000.

**Tests and evaluation:**

```bash
cd api && pip install -r requirements.txt && python -m pytest
docker compose --profile eval run --rm eval   # from the project root, rewrites eval/report.md
```

## Limitations

- **Not medically validated.** Every sheet is still marked `NON_VALIDE` (not validated), and the app shows it.
- **Small, synthetic test set.** One message is worth almost 3 points. The same author wrote the messages and the example sentences, which favours similarity.
- **Ambiguous messages can open a sheet.** Of the 12 trap messages, 2 vague ones ("he's not well at all", "she's been odd since this morning") opened a sheet instead of "call 141".
- **French only.** Other languages appear as "coming soon".
- **Partial masking.** Names, phone numbers and emails are masked; postal addresses are not.
- **In-memory sessions.** Restarting the API ends the conversations in progress.

**Possible next steps:** voice input and output, Amazigh, offline mode, monitoring, a fine-tuned model.

## Project origin

Started as a team project (Team 14, ENSA Tanger: Aya Achi, Anass Ait Lahcen, Yasser Riak, Youmna Ziat), then continued and finalized by Aya Achi.

## Sources

European Resuscitation Council (ERC) Guidelines 2025, Adult Basic Life Support · Resuscitation Council UK (RCUK) Guidelines 2025, Adult Basic Life Support · IFRC International First Aid, Resuscitation and Education Guidelines 2025. The PDFs are not included in this repository (copyright).
