import json
import os
import sys

import requests

DATA_PATH = os.path.join(os.path.dirname(__file__), "data", "ingredients.json")
OLLAMA_HOST = "http://localhost:11434"
OLLAMA_MODEL = "llama3.1"
DEFAULT_GRAMS = 100.0
STAPLES = ["salt", "pepper", "oil", "water"]

# Ingredients whose primary macro contribution is protein. Used only to decide
# whether to nudge the LLM toward suggesting a protein substitution — not part
# of the macro math.
PROTEIN_SOURCES = {
    "chicken breast", "ground beef", "salmon", "tofu", "egg", "shrimp",
    "black beans", "chickpeas", "lentils", "greek yogurt", "cheddar cheese",
    "peanut butter", "almonds",
}


def load_ingredients_db(path):
    with open(path, "r") as f:
        return json.load(f)


def normalize(text):
    return text.strip().lower()


def match_ingredient(user_input, db):
    """Match normalized user input against a KB key or any of its aliases."""
    normalized = normalize(user_input)
    if normalized in db:
        return normalized
    for key, entry in db.items():
        if normalized in [normalize(alias) for alias in entry.get("aliases", [])]:
            return key
    return None


def prompt_ingredients():
    raw = input("What ingredients do you have? (comma-separated): ")
    items = [normalize(item) for item in raw.split(",") if normalize(item)]
    return items


def prompt_grams(name):
    raw = input(f"  How many grams of {name}? [default {int(DEFAULT_GRAMS)}g]: ").strip()
    if not raw:
        return DEFAULT_GRAMS
    try:
        grams = float(raw)
        return grams if grams > 0 else DEFAULT_GRAMS
    except ValueError:
        print(f"  Couldn't parse that, using default {int(DEFAULT_GRAMS)}g.")
        return DEFAULT_GRAMS


def calculate_macros(entries, db):
    """entries: list of (kb_key, grams). KB values are per 100g, so scale
    each by grams / 100 before summing."""
    totals = {"calories": 0.0, "protein": 0.0, "carbs": 0.0, "fat": 0.0}
    for kb_key, grams in entries:
        macros = db[kb_key]
        scale = grams / 100.0
        for field in totals:
            totals[field] += macros[field] * scale
    return totals


def has_protein_source(matched_names):
    return any(name in PROTEIN_SOURCES for name in matched_names)


def build_prompt(matched_names, unmatched_names, needs_substitution_hint):
    all_ingredients = matched_names + unmatched_names
    ingredient_list = ", ".join(all_ingredients) if all_ingredients else "no specific ingredients"

    prompt = (
        "You are a recipe-writing assistant. Invent one ORIGINAL recipe from scratch — "
        "do not reproduce, paraphrase, or closely imitate any real/known recipe you may "
        "have learned during training.\n\n"
        f"Available ingredients: {ingredient_list}.\n"
        f"Always-available pantry staples: {', '.join(STAPLES)}.\n\n"
        "Use only the ingredients and staples listed above. Give the recipe a name, "
        "a short ingredient list with quantities, and numbered steps.\n"
    )

    if needs_substitution_hint:
        prompt += (
            "\nNote: this ingredient list is missing a clear protein source (or has very "
            "few usable ingredients). Briefly suggest one common pantry substitution the "
            "user could add to round out the meal.\n"
        )

    return prompt


def call_ollama(prompt, model=OLLAMA_MODEL, host=OLLAMA_HOST):
    try:
        response = requests.post(
            f"{host}/api/generate",
            json={"model": model, "prompt": prompt, "stream": False},
            # Generous timeout: the model may need to load into memory from a
            # cold start (first request, or after Ollama's idle-unload) before
            # it can even begin generating.
            timeout=300,
        )
    except requests.exceptions.ConnectionError:
        raise RuntimeError(
            "Couldn't reach Ollama at "
            f"{host}. Is it running? Start it with `ollama serve` "
            "(or open the Ollama app), then try again."
        )
    except requests.exceptions.Timeout:
        raise RuntimeError(
            "Ollama took too long to respond. It may still be loading the model into "
            "memory — try again in a moment."
        )

    if response.status_code == 404:
        raise RuntimeError(
            f"Model '{model}' isn't available. Pull it first with `ollama pull {model}`."
        )
    if response.status_code != 200:
        raise RuntimeError(f"Ollama returned an error (status {response.status_code}): {response.text}")

    return response.json()["response"].strip()


def format_macro_summary(totals, matched_names, unmatched_names):
    lines = ["\n--- Macro Summary (matched ingredients only) ---"]
    for name in matched_names:
        lines.append(f"  included: {name}")
    lines.append(f"  Calories: {totals['calories']:.1f} kcal")
    lines.append(f"  Protein:  {totals['protein']:.1f} g")
    lines.append(f"  Carbs:    {totals['carbs']:.1f} g")
    lines.append(f"  Fat:      {totals['fat']:.1f} g")
    if unmatched_names:
        lines.append(
            "\n  Not in knowledge base (excluded from macros, still used in recipe): "
            + ", ".join(unmatched_names)
        )
    return "\n".join(lines)


def main():
    db = load_ingredients_db(DATA_PATH)

    while True:
        user_items = prompt_ingredients()
        if not user_items:
            print("No ingredients entered — exiting.")
            sys.exit(0)

        matched_entries = []  # (kb_key, grams)
        matched_names = []
        unmatched_names = []

        for item in user_items:
            kb_key = match_ingredient(item, db)
            if kb_key is None:
                print(f"'{item}' isn't in the knowledge base — it'll be used in the recipe but not counted in macros.")
                unmatched_names.append(item)
                continue
            grams = prompt_grams(kb_key)
            matched_entries.append((kb_key, grams))
            matched_names.append(kb_key)

        needs_hint = not matched_names or not has_protein_source(matched_names)
        prompt = build_prompt(matched_names, unmatched_names, needs_hint)

        print("\nAsking the local model for a recipe...")
        try:
            recipe = call_ollama(prompt)
        except RuntimeError as e:
            print(f"\nError: {e}")
            sys.exit(1)

        totals = calculate_macros(matched_entries, db)

        print("\n=== Recipe ===")
        print(recipe)
        print(format_macro_summary(totals, matched_names, unmatched_names))

        # Each loop iteration re-declares matched/unmatched state above, so a
        # new dish never carries over the previous one's ingredients or macros.
        again = input("\nWant to make another dish? (y/n): ").strip().lower()
        if again != "y":
            print("Goodbye!")
            break


if __name__ == "__main__":
    main()
