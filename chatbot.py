import sys

import engine


def main():
    db = engine.load_ingredients_db(engine.DATA_PATH)
    config = engine.load_config(engine.CONFIG_PATH)
    state = engine.new_chat_state()

    print(f"Let's build a dish! Add ingredients one at a time. (using {engine.resolve_provider(config)})")

    while True:
        if state["phase"] == "awaiting_ingredient":
            text = input("\nEnter an ingredient (e.g. 'chicken breast 200g'): ")
        else:
            question = "Generate the recipe now?" if state["phase"] == "awaiting_generate_confirm" else "Start a new dish?"
            text = input(f"{question} (y/n): ")

        if state["phase"] == "awaiting_generate_confirm" and engine.normalize(text) == "y":
            print("\nAsking the model for a recipe...")

        replies, state, session_over = engine.handle_message(state, text, db, config)
        for line in replies:
            print(line)

        if session_over:
            print("Goodbye!")
            sys.exit(0)


if __name__ == "__main__":
    main()
