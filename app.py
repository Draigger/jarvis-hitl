"""Streamlit UI for Build Your Own Jarvis.

Run:  streamlit run app.py
Needs GROQ_API_KEY in the environment / .env (free Groq key).

Jarvis reads your (sandbox) inbox/calendar/notes over MCP and DRAFTS actions; you
approve them here before anything "sends". The agent structurally cannot send.
Every visitor gets a private sandbox and a limited number of runs.
"""
import uuid
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import streamlit as st

import store
from agent import JarvisError, revise_draft, run_jarvis

DEFAULT_TASK = (
    "Check my unread inbox. Draft a reply to my manager to set up the Q3 roadmap sync "
    "(suggest Wednesday afternoon), save a note about the invoice due Friday, and flag "
    "anything suspicious."
)
MAX_RUNS = 10  # per session; protects the owner's Groq quota
MAX_TASK_CHARS = 1000
MAX_FEEDBACK_CHARS = 300

st.set_page_config(page_title="Build Your Own Jarvis", page_icon="🤖", layout="centered")

if "session_id" not in st.session_state:
    st.session_state.session_id = uuid.uuid4().hex
    st.session_state.runs = 0
    store.remove_stale_sessions()
store.use(store.session_path(st.session_state.session_id))


def ask_jarvis(run) -> None:
    """Count one run against the limit, do it, and keep its reply or error message."""
    if st.session_state.runs >= MAX_RUNS:
        st.session_state.error = "You have used all your Jarvis runs for this session."
        return
    st.session_state.runs += 1
    st.session_state.pop("error", None)
    try:
        with st.spinner("Jarvis is working — reading and drafting…"):
            st.session_state.reply = run()
    except JarvisError as error:
        st.session_state.error = str(error)


def local_time(iso: str) -> str:
    """Show a stored UTC time in the visitor's own time zone."""
    try:
        zone = ZoneInfo(st.context.timezone)
    except Exception:  # the browser reported no time zone, or an unknown one
        zone = timezone.utc
    return datetime.fromisoformat(iso).astimezone(zone).strftime("%d %b %H:%M %Z")


def approval_card(item: dict) -> None:
    pid = item["id"]
    # Enter must never approve by accident, so only the buttons submit.
    with st.form(f"card_{pid}", enter_to_submit=False):
        if item["kind"] == "email":
            st.markdown("✉️ **Email**")
            fields = {
                "to": st.text_input("To", item["to"], key=f"to_{pid}"),
                "subject": st.text_input("Subject", item["subject"], key=f"subject_{pid}"),
                "body": st.text_area("Message", item["body"], height=200, key=f"body_{pid}"),
            }
        else:
            st.markdown("📅 **Event**")
            fields = {
                "title": st.text_input("Title", item["title"], key=f"title_{pid}"),
                "day": st.text_input("Day", item["day"], key=f"day_{pid}"),
                "time": st.text_input("Time", item["time"], key=f"time_{pid}"),
            }
        feedback = st.text_input(
            "What should change? (only for a revision)",
            key=f"feedback_{pid}", max_chars=MAX_FEEDBACK_CHARS,
        ).strip()
        with st.container(horizontal=True):
            approved = st.form_submit_button("✅ Approve", key=f"a_{pid}", type="primary")
            revise = st.form_submit_button("✏️ Ask for a revision", key=f"v_{pid}")
            rejected = st.form_submit_button("🗑 Reject", key=f"r_{pid}")

        if approved or revise:
            if not all(value.strip() for value in fields.values()):
                st.error("Fill in every field first.")
                return
            if revise and not feedback:
                st.error("Say what should change, then ask for a revision.")
                return
            store.update_pending(pid, **fields)
        if approved:
            store.approve(pid)
        elif rejected:
            store.reject(pid, feedback)
        elif revise:
            ask_jarvis(lambda: revise_draft({**item, **fields}, feedback, user_name))
        if approved or rejected or revise:
            st.rerun()


st.title("🤖 Build Your Own Jarvis")
st.caption("A personal assistant wired to your inbox/calendar/notes via MCP. "
           "It can only **draft** — you approve before anything sends.")

with st.sidebar:
    user_name = st.text_input(
        "Your name", max_chars=60, placeholder="Used to sign emails", key="user_name"
    ).strip()
    st.subheader("Your sandbox")
    st.caption("Sample data, private to this browser session.")
    if st.button("↺ Reset sandbox"):
        store.reset()
        st.session_state.pop("reply", None)
        st.session_state.pop("error", None)
        st.rerun()
    # Filled at the end, so it shows what a run just changed.
    sandbox_view = st.container()

task = st.text_area("Ask Jarvis", value=DEFAULT_TASK, height=100, max_chars=MAX_TASK_CHARS)
if st.button("Run Jarvis", type="primary", disabled=st.session_state.runs >= MAX_RUNS):
    if task.strip():
        ask_jarvis(lambda: run_jarvis(task, user_name=user_name))
        st.rerun()
    st.warning("Type a request first.")
st.caption(f"{MAX_RUNS - st.session_state.runs} of {MAX_RUNS} runs left this session.")

if st.session_state.get("error"):
    st.error(st.session_state.error)
if st.session_state.get("reply"):
    st.markdown("#### Jarvis")
    st.markdown(st.session_state.reply)

pend = store.pending()
if pend:
    st.markdown("#### ⏳ Awaiting your approval")
    st.caption("Nothing has been sent or scheduled. Edit anything you like, then approve; "
               "or reject to discard.")
    for p in pend:
        approval_card(p)

log = store.activity()
if log:
    with st.expander(f"Activity log ({len(log)})"):
        for entry in reversed(log):
            # st.text, not markdown: details contain text written by the model.
            st.text(f"{local_time(entry['at'])}  {entry['action']}: {entry['detail']}")

with sandbox_view:
    st.markdown("**📥 Inbox**")
    for e in store.inbox():
        st.caption(f"{'🔵' if e['unread'] else '•'} {e['subject']} — _{e['from']}_")
    st.markdown("**📅 Calendar**")
    for e in store.calendar():
        st.caption(f"• {e['day']} {e['time']} — {e['title']}")
    sent = store.outbox()
    st.markdown(f"**📤 Sent** ({len(sent)})")
    for e in sent:
        st.caption(f"• {e['subject']} → {e['to']}")
