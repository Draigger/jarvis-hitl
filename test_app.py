"""Offline UI tests: drive app.py with a stand-in for the agent. No API key needed.

Run: python test_app.py
"""
import os
import tempfile
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

import agent
import store
from test_offline import check

APP = os.path.join(store.HERE, "app.py")


def fake_run(instruction, verbose=False, user_name=""):
    store.add_pending("email", to="Priya", subject="Sync", body=f"Wed? {user_name}")
    return "Drafted."


def failing_run(*args, **kwargs):
    raise agent.JarvisError("Plain message.")


def click(app, label):
    return next(b for b in app.button if b.label.endswith(label)).click().run()


def sandbox(app):
    store.use(store.session_path(app.session_state.session_id))
    return store


def open_app():
    app = AppTest.from_file(APP, default_timeout=30).run()
    assert not app.exception, app.exception
    return app


def main():
    print("Offline tests — approval UI")
    with tempfile.TemporaryDirectory() as folder, \
            patch.object(store, "SESSION_DIR", folder), \
            patch.object(agent, "run_jarvis", fake_run):
        app, other = open_app(), open_app()
        app.text_input(key="user_name").set_value("Asha")
        click(app, "Run Jarvis")
        check("a run shows a draft using the visitor's name", app.text_area(key="body_p1").value == "Wed? Asha")
        other.run()
        check("another visitor does not see it", not sandbox(other).pending())

        app.text_input(key="to_p1").set_value(" ")
        click(app, "Approve")
        check("an empty field blocks approval", app.error and not sandbox(app).outbox())
        app.text_input(key="to_p1").set_value("Priya")
        app.text_area(key="body_p1").set_value("Thu?")
        click(app, "Approve")
        check("approving sends the edited text", sandbox(app).outbox()[0]["body"] == "Thu?")

        click(app, "Run Jarvis")
        click(app, "Ask for a revision")
        check("a revision needs feedback", app.error and app.session_state.runs == 2)
        app.text_input(key="feedback_p2").set_value("Shorter")
        click(app, "Ask for a revision")
        check("a revision replaces the draft and counts as a run",
              [p["id"] for p in sandbox(app).pending()] == ["p3"] and app.session_state.runs == 3)
        click(app, "Reject")
        check("reject discards the draft", not sandbox(app).pending())
        check("no page errors so far", not app.exception)

        with patch.object(agent, "run_jarvis", failing_run):
            click(app, "Run Jarvis")
        check("a failure shows its plain message", app.error[0].value == "Plain message.")

        app.session_state.runs = 9
        click(app, "Run Jarvis")
        run_button = next(b for b in app.button if b.label == "Run Jarvis")
        check("the run limit disables the button", run_button.disabled)
        app.text_input(key="feedback_p4").set_value("Shorter")
        click(app, "Ask for a revision")
        check("the limit covers revisions and keeps the draft",
              app.session_state.runs == 10 and len(sandbox(app).pending()) == 1 and app.error)
    print("\n✅ All UI tests passed.")


if __name__ == "__main__":
    main()
