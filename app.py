import uuid

from flask import Flask, redirect, render_template, request, url_for

import engine

app = Flask(__name__)

db = engine.load_ingredients_db(engine.DATA_PATH)
config = engine.load_config(engine.CONFIG_PATH)

CHATS = {}


def create_chat():
    chat_id = uuid.uuid4().hex[:8]
    title = f"Dish {len(CHATS) + 1}"
    greeting = "Let's build a dish! Add ingredients one at a time."
    CHATS[chat_id] = {
        "title": title,
        "history": [{"role": "bot", "text": greeting}],
        "state": engine.new_chat_state(),
    }
    return chat_id


@app.route("/")
def index():
    if not CHATS:
        create_chat()

    chat_id = request.args.get("chat")
    if chat_id not in CHATS:
        chat_id = next(reversed(CHATS))
    chat = CHATS[chat_id]

    return render_template(
        "index.html",
        chats=CHATS,
        active_id=chat_id,
        chat=chat,
    )


@app.route("/chats/new", methods=["POST"])
def new_chat():
    chat_id = create_chat()
    return redirect(url_for("index", chat=chat_id))


@app.route("/chats/<chat_id>/message", methods=["POST"])
def send_message(chat_id):
    chat = CHATS.get(chat_id)
    if chat is None:
        return redirect(url_for("index"))

    text = request.form.get("text", "")
    chat["history"].append({"role": "user", "text": text})

    replies, new_state, _session_over = engine.handle_message(chat["state"], text, db, config)
    chat["state"] = new_state
    for line in replies:
        chat["history"].append({"role": "bot", "text": line})

    return redirect(url_for("index", chat=chat_id))


if __name__ == "__main__":
    app.run(debug=True, port=5183)
