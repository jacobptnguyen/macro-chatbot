# Macro Chef Bot

A CLI chatbot that suggests an original recipe from ingredients you already have, and calculates its total macros (calories, protein, carbs, fat) — so the suggestion is actually useful for someone tracking nutrition, not just "what can I cook."

## Problem Statement

Macro Chef Bot turns "I have random ingredients on hand" into a novel recipe *and* an exact macro count — for home cooks tracking macros without a nutritionist. It generates one original recipe per request (never a known dish) and computes calories/protein/carbs/fat from a real lookup table, flagging rather than faking numbers it can't find.

> This problem statement and chatbot concept are claimed — please don't duplicate either.

## Tools & Frameworks Selection

| Tool | Why |
|---|---|
| Python 3.10+ stdlib (`json`, `os`, `sys`) | Covers config/path/control-flow needs — no dependency required |
| `requests` (2.x) | Lightweight client for the one synchronous call to Ollama's REST API |
| [Ollama](https://ollama.com) (`llama3.1`) | Local recipe generation — no API key, no cost, no data leaving the device |
| `data/ingredients.json` | Hand-curated flat lookup — deterministic macros for ~30 ingredients, no vector DB needed |

## How it works (RAG design)

The macro numbers **never come from the LLM** — they come from a real lookup against a local nutrition knowledge base (`data/ingredients.json`). The model's only job is to invent an original recipe using the ingredients you give it (plus common pantry staples: salt, pepper, oil, water) and to phrase a substitution suggestion when something useful is missing. This keeps the numbers trustworthy instead of hallucinated.

**Unknown-ingredient fallback:** if you enter something not in the knowledge base, the bot tells you explicitly, excludes it from the macro calculation, but still passes it along to the recipe step — the LLM can still cook with it, it just won't be counted nutritionally. The bot "knows what it doesn't know" rather than guessing a number for it.

## Project structure

```
macro-chatbot/
├── chatbot.py           # CLI entry point and core logic
├── data/
│   └── ingredients.json # Local nutrition knowledge base (per-100g macros + aliases)
├── requirements.txt
└── README.md
```

## Prerequisites

- Python 3.10+
- [Ollama](https://ollama.com) installed and running locally, with a model pulled:
  ```bash
  ollama pull llama3.1
  ```
  (`qwen2.5:7b-instruct` also works if you'd rather use a smaller model — just pass `model="qwen2.5:7b-instruct"` to `call_ollama` in `chatbot.py`, or edit `OLLAMA_MODEL` at the top of the file.)

## Installation

1. Clone the repository and enter the project directory:
   ```bash
   git clone https://github.com/jacobptnguyen/macro-chatbot.git
   cd macro-chatbot
   ```
2. (Optional but recommended) create and activate a virtual environment:
   ```bash
   python3 -m venv .venv
   source .venv/bin/activate   # Windows: .venv\Scripts\activate
   ```
3. Install the Python dependency:
   ```bash
   pip install -r requirements.txt
   ```
   Only dependency: `requests`, used to call the local Ollama REST API — no dedicated `ollama` package needed, and no API keys since everything runs on your machine.
4. Make sure Ollama is running (`ollama serve`, or open the Ollama app) and that you've pulled a model as described in [Prerequisites](#prerequisites).

## Run

```bash
python3 chatbot.py
```

(On Windows, or if `python3` isn't on your PATH, use `python chatbot.py` instead.)

You'll be asked what ingredients you have (comma-separated), then a quantity in grams for each one recognized from the knowledge base (hit enter for a 100g default). The bot then calls your local Ollama server once to generate a recipe, and prints it alongside the macro summary.

### Example session

```
What ingredients do you have? (comma-separated): chicken, rice, broccoli
  How many grams of chicken breast? [default 100g]:
  How many grams of rice? [default 100g]: 150
  How many grams of broccoli? [default 100g]:

Asking the local model for a recipe...

=== Recipe ===
... (recipe text from the model) ...

--- Macro Summary (matched ingredients only) ---
  included: chicken breast
  included: rice
  included: broccoli
  Calories: 421.0 kcal
  Protein:  38.2 g
  Carbs:    52.1 g
  Fat:      6.9 g

Want to make another dish? (y/n): n
Goodbye!
```

## Troubleshooting

- **Connection error / "Couldn't reach Ollama"** — make sure Ollama is running (`ollama serve`, or open the Ollama app).
- **"Model isn't available"** — pull it first: `ollama pull llama3.1` (or whichever model you set in `OLLAMA_MODEL`).
- **Response is slow on first request** — Ollama loads the model into memory on first use (or after it idles out); subsequent requests are faster.
