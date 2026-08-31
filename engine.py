import json
import os
import re

import requests
from dotenv import load_dotenv

load_dotenv(os.path.join(os.path.dirname(__file__), ".env"))

CONFIG_PATH = os.path.join(os.path.dirname(__file__), "config.json")
OLLAMA_HOST = "http://localhost:11434"
OLLAMA_MODEL = "llama3.1"
USDA_BASE_URL = "https://api.nal.usda.gov/fdc/v1/foods/search"
DEFAULT_GRAMS = 100.0
STAPLES = ["salt", "pepper", "oil", "water"]
PROTEIN_SOURCE_THRESHOLD = 8.0  # grams of protein per 100g to count as a protein source

DEFAULT_CONFIG = {
    "provider": "auto",  # "auto" | "anthropic" | "ollama"
    "anthropic_model": "claude-opus-5",
    "ollama_model": OLLAMA_MODEL,
    "ollama_host": OLLAMA_HOST,
}

_USDA_CACHE = {}


def load_config(path):
    if not os.path.exists(path):
        return dict(DEFAULT_CONFIG)
    with open(path, "r") as f:
        return {**DEFAULT_CONFIG, **json.load(f)}


def resolve_provider(config):
    """'auto' picks Anthropic when an API key is present, otherwise Ollama."""
    provider = config.get("provider", "auto")
    if provider in ("anthropic", "ollama"):
        return provider
    return "anthropic" if os.environ.get("ANTHROPIC_API_KEY") else "ollama"


def normalize(text):
    return text.strip().lower()


USDA_NUTRIENT_FIELDS = {
    "Energy": "calories",
    "Protein": "protein",
    "Carbohydrate, by difference": "carbs",
    "Total lipid (fat)": "fat",
}


def _extract_usda_macros(food):
    macros = {}
    for nutrient in food.get("foodNutrients", []):
        field = USDA_NUTRIENT_FIELDS.get(nutrient.get("nutrientName"))
        if field and field not in macros:
            macros[field] = float(nutrient["value"])
    if set(macros) == set(USDA_NUTRIENT_FIELDS.values()):
        return macros
    return None


def search_usda(name):
    """Look up an ingredient's per-100g macros via the USDA FoodData Central
    search API. Returns (macros, display_name), or None if there's no
    USDA_API_KEY configured or no usable match. Raises RuntimeError on a
    network/API failure so the caller can fall back to the LLM estimate."""
    api_key = os.environ.get("USDA_API_KEY")
    if not api_key:
        return None

    normalized = normalize(name)
    if normalized in _USDA_CACHE:
        return _USDA_CACHE[normalized]

    try:
        response = requests.get(
            USDA_BASE_URL,
            params={
                "query": name,
                "api_key": api_key,
                "dataType": "Foundation,SR Legacy",
                "pageSize": 5,
            },
            timeout=10,
        )
    except requests.exceptions.ConnectionError:
        raise RuntimeError("Couldn't reach the USDA FoodData Central API. Check your network connection.")
    except requests.exceptions.Timeout:
        raise RuntimeError("The USDA API took too long to respond.")

    if response.status_code in (401, 403):
        raise RuntimeError("USDA API key is missing or invalid (check USDA_API_KEY).")
    if response.status_code == 429:
        raise RuntimeError("USDA API rate limit hit — try again in a moment.")
    if response.status_code != 200:
        raise RuntimeError(f"USDA API returned an error (status {response.status_code}): {response.text}")

    foods = response.json().get("foods", [])
    for food in foods:
        macros = _extract_usda_macros(food)
        if macros is not None:
            result = (macros, food["description"])
            _USDA_CACHE[normalized] = result
            return result

    return None


QUANTITY_RE = re.compile(
    r"^(?:(?P<lead_qty>\d+(?:\.\d+)?)\s*(?:g|grams?)?\s+)?"
    r"(?P<name>.+?)"
    r"(?:\s+(?P<trail_qty>\d+(?:\.\d+)?)\s*(?:g|grams?)?)?$"
)


def parse_ingredient_input(raw):
    """Parse a combined ingredient+quantity message like 'chicken breast 200g',
    '200g chicken breast', or just 'chicken breast' (defaults to DEFAULT_GRAMS)."""
    match = QUANTITY_RE.match(raw.strip())
    if not match:
        return normalize(raw), DEFAULT_GRAMS

    name = match.group("name").strip()
    qty = match.group("lead_qty") or match.group("trail_qty")
    if not name:
        return normalize(raw), DEFAULT_GRAMS

    grams = float(qty) if qty else DEFAULT_GRAMS
    return normalize(name), grams if grams > 0 else DEFAULT_GRAMS


def calculate_macros(entries):
    """entries: list of (name, grams, macros_per_100g). Macro values are per
    100g, so scale each by grams / 100 before summing."""
    totals = {"calories": 0.0, "protein": 0.0, "carbs": 0.0, "fat": 0.0}
    for _name, grams, macros in entries:
        scale = grams / 100.0
        for field in totals:
            totals[field] += macros[field] * scale
    return totals


def has_protein_source(dish_entries):
    return any(macros["protein"] >= PROTEIN_SOURCE_THRESHOLD for _name, _grams, macros in dish_entries)


def build_prompt(names, needs_substitution_hint):
    ingredient_list = ", ".join(names) if names else "no specific ingredients"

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


def call_anthropic(prompt, model, max_tokens=1024):
    try:
        import anthropic
    except ImportError:
        raise RuntimeError("The 'anthropic' package isn't installed. Run `pip install anthropic`.")

    try:
        client = anthropic.Anthropic()
        response = client.messages.create(
            model=model,
            max_tokens=max_tokens,
            messages=[{"role": "user", "content": prompt}],
        )
    except anthropic.AuthenticationError:
        raise RuntimeError("Anthropic API key is missing or invalid (check ANTHROPIC_API_KEY).")
    except anthropic.APIConnectionError:
        raise RuntimeError("Couldn't reach the Anthropic API. Check your network connection.")
    except anthropic.RateLimitError:
        raise RuntimeError("Anthropic API rate limit hit — try again in a moment.")
    except anthropic.APIStatusError as e:
        raise RuntimeError(f"Anthropic API returned an error (status {e.status_code}): {e.message}")

    text = next((block.text for block in response.content if block.type == "text"), "")
    return text.strip()


def call_llm(prompt, config, max_tokens=1024):
    """Dispatch to the configured provider, falling back to the other one if
    the primary call fails (e.g. missing key, network issue, Ollama not running)."""
    primary = resolve_provider(config)
    backup = "ollama" if primary == "anthropic" else "anthropic"

    def _call(provider):
        if provider == "anthropic":
            return call_anthropic(prompt, model=config["anthropic_model"], max_tokens=max_tokens)
        return call_ollama(prompt, model=config["ollama_model"], host=config["ollama_host"])

    try:
        return _call(primary)
    except RuntimeError as e:
        print(f"\n[{primary}] {e}\nFalling back to {backup}...")
        return _call(backup)


class InvalidIngredientError(Exception):
    """Raised when the model determines the input isn't a real food ingredient."""


def build_macro_estimate_prompt(ingredient_name):
    return (
        f'Is "{ingredient_name}" a real, edible food ingredient?\n'
        "Respond with ONLY a JSON object, no other text.\n"
        "If it IS a real food ingredient, respond in exactly this shape with your "
        "best estimate of its nutrition facts per 100g: "
        '{"valid": true, "calories": <number>, "protein": <number>, "carbs": <number>, "fat": <number>}\n'
        'If it is NOT a real, edible food ingredient, respond with exactly: {"valid": false}'
    )


def estimate_macros_llm(ingredient_name, config):
    """Ask the LLM to estimate per-100g macros for an ingredient that isn't in
    the curated knowledge base. Raises InvalidIngredientError if the model
    determines it isn't a real food ingredient, or RuntimeError if the
    response can't be parsed at all."""
    prompt = build_macro_estimate_prompt(ingredient_name)
    raw = call_llm(prompt, config, max_tokens=256)

    start, end = raw.find("{"), raw.rfind("}")
    if start == -1 or end == -1 or end < start:
        raise RuntimeError(f"Couldn't parse a macro estimate for '{ingredient_name}' from the model.")

    try:
        data = json.loads(raw[start : end + 1])
    except json.JSONDecodeError:
        raise RuntimeError(f"Couldn't parse a macro estimate for '{ingredient_name}' from the model.")

    if data.get("valid") is False:
        raise InvalidIngredientError(ingredient_name)

    try:
        return {field: float(data[field]) for field in ("calories", "protein", "carbs", "fat")}
    except (KeyError, TypeError, ValueError):
        raise RuntimeError(f"Couldn't parse a macro estimate for '{ingredient_name}' from the model.")


def format_macro_summary(totals, names):
    lines = ["\n--- Macro Summary ---"]
    for name in names:
        lines.append(f"  included: {name}")
    lines.append(f"  Calories: {totals['calories']:.1f} kcal")
    lines.append(f"  Protein:  {totals['protein']:.1f} g")
    lines.append(f"  Carbs:    {totals['carbs']:.1f} g")
    lines.append(f"  Fat:      {totals['fat']:.1f} g")
    return "\n".join(lines)


def new_chat_state():
    return {"phase": "awaiting_ingredient", "dish_entries": [], "display_names": []}


def handle_message(state, text, config):
    """Advance the conversation by one user message.
    Returns (bot_reply_lines: list[str], new_state, session_over: bool)."""
    phase = state["phase"]
    dish_entries = state["dish_entries"]
    display_names = state["display_names"]

    if phase == "awaiting_ingredient":
        raw = text.strip()
        if not raw:
            return (["Please enter an ingredient."], state, False)

        name, grams = parse_ingredient_input(raw)

        try:
            usda_result = search_usda(name)
        except RuntimeError as e:
            print(f"[usda] {e}")
            usda_result = None

        if usda_result is not None:
            macros, display_name = usda_result
        else:
            try:
                macros = estimate_macros_llm(name, config)
            except InvalidIngredientError:
                return ([f"'{name}' isn't a USDA match — asking the model to estimate its macros...",
                         f"'{name}' doesn't look like a real ingredient — ignoring it. "
                         "Enter another ingredient whenever you're ready."], state, False)
            except RuntimeError as e:
                return ([f"'{name}' isn't a USDA match — asking the model to estimate its macros...",
                         f"Error: {e}"], state, False)
            display_name = name

        dish_entries = dish_entries + [(display_name, grams, macros)]
        display_names = display_names + [display_name]
        new_state = {"phase": "awaiting_generate_confirm", "dish_entries": dish_entries, "display_names": display_names}

        replies = []
        if usda_result is None:
            replies.append(f"'{name}' isn't a USDA match — asking the model to estimate its macros...")
        replies.append(f"Added {display_name} ({grams:g}g). Generate the recipe now? (y/n)")
        return (replies, new_state, False)

    if phase == "awaiting_generate_confirm":
        if normalize(text) == "y":
            needs_hint = not has_protein_source(dish_entries)
            prompt = build_prompt(display_names, needs_hint)
            try:
                recipe = call_llm(prompt, config, max_tokens=1500)
            except RuntimeError as e:
                return ([f"Error: {e}"], state, False)

            totals = calculate_macros(dish_entries)
            replies = [
                "=== Recipe ===",
                recipe,
                format_macro_summary(totals, display_names),
                "Start a new dish? (y/n)",
            ]
            new_state = {"phase": "awaiting_new_dish_confirm", "dish_entries": dish_entries, "display_names": display_names}
            return (replies, new_state, False)

        new_state = {"phase": "awaiting_ingredient", "dish_entries": dish_entries, "display_names": display_names}
        return (["Okay, add another ingredient."], new_state, False)

    if phase == "awaiting_new_dish_confirm":
        fresh_state = new_chat_state()
        if normalize(text) == "y":
            return (["Let's build a new dish! Add ingredients one at a time."], fresh_state, False)
        return (["Okay! You can keep adding ingredients whenever you're ready."], fresh_state, True)

    raise ValueError(f"Unknown phase: {phase}")
