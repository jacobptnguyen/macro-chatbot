# Macro Chatbot

![Screenshot](docs/screenshot.png)

A chatbot that builds a dish with you one ingredient at a time, then invents an original recipe and calculates its total macros (calories, protein, carbs, fat) — for home cooks tracking macros who want an actual recipe idea instead of guessing what to make with what's in the fridge.

## Overview

You add ingredients to a dish one message at a time, deciding after each one whether to keep building or generate the recipe now. Ingredients are looked up against the USDA FoodData Central database for real nutrition data; anything USDA can't match gets an LLM-estimated macro breakdown instead, or is rejected outright if it isn't a real ingredient at all. Recipe generation runs on Claude by default and automatically falls back to a local Ollama model if no API key is set or a request fails.

## Prerequisites

- Python 3.10+
- At least one LLM backend:
  - An [Anthropic API key](https://platform.claude.com/settings/keys) (recommended), and/or
  - [Ollama](https://ollama.com) installed and running locally, with a model pulled:
    ```bash
    ollama pull llama3.1
    ```
- A [USDA FoodData Central API key](https://api.data.gov/signup/) (optional, free, recommended) — without one, every ingredient falls back to an LLM-estimated macro breakdown instead of real USDA data.

## Installation

1. Clone the repository
   ```bash
   git clone https://github.com/jacobptnguyen/macro-chatbot.git
   cd macro-chatbot
   ```

2. Create and activate a virtual environment
   ```bash
   python3 -m venv .venv
   source .venv/bin/activate  # Windows: .venv\Scripts\activate
   ```

3. Install dependencies
   ```bash
   pip install -r requirements.txt
   ```

4. Set up environment variables
   ```bash
   cp .env.example .env
   # then edit .env and add your ANTHROPIC_API_KEY and USDA_API_KEY
   ```

## Usage

Run the web UI:
```bash
python3 app.py
```
Then open `http://localhost:5173`.

Or run the CLI:
```bash
python3 chatbot.py
```

Both share the same conversation logic and behave identically — pick whichever fits.
