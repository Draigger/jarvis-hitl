"""Streamlit UI for Build Your Own Jarvis.

Run:  streamlit run app.py
Needs GROQ_API_KEY in the environment / .env (free Groq key).

Jarvis reads your (sandbox) inbox/calendar/notes over MCP and DRAFTS actions; you
approve them here before anything "sends". The agent structurally cannot send.
Every visitor gets a private sandbox and a limited number of runs.
"""
import uuid
from datetime import datetime, timezone
from html import escape
from pathlib import Path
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

st.set_page_config(page_title="Jarvis", page_icon=":material/signature:", layout="centered")
st.html(Path(store.HERE) / "style.css")

if "session_id" not in st.session_state:
    st.session_state.session_id = uuid.uuid4().hex
    st.session_state.runs = 0
    store.remove_stale_sessions()
store.use(store.session_path(st.session_state.session_id))


def ask_jarvis(run) -> None:
    """Count one run against the limit, do it, and keep its reply or error message."""
    if st.session_state.runs >= MAX_RUNS:
        st.session_state.error = "You have used all your requests for this session."
        return
    st.session_state.runs += 1
    st.session_state.pop("error", None)
    st.session_state.pop("signed", None)
    try:
        with st.spinner("Jarvis is reading and drafting…"):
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


def signature(name: str, printed: str) -> str:
    """The signature line. `name` appears in ink, so pass it only once a person approved."""
    return (f'<div class="signature"><div class="ink"><span>{escape(name)}</span></div>'
            f'<div class="printed">{escape(printed)}</div></div>')


def signed_copy(item: dict, name: str) -> None:
    """Confirm what was just approved."""
    if item["kind"] == "email":
        done, detail = f"Approved and sent to {item['to']}", item["subject"]
        ink = signature(name, name) if name else ""
    else:
        done, detail = "Approved and scheduled", f"{item['title']}, {item['day']} {item['time']}"
        ink = ""
    st.html(f'<div class="signed" role="status"><strong>{escape(done)}</strong>'
            f"<p>{escape(detail)}</p>{ink}</div>")


def ledger(rows: list[tuple[str, str, bool]]) -> str:
    """A sidebar list of (main text, detail, is unread)."""
    items = "".join(
        f'<li><span class="{"unread" if unread else ""}">{escape(text)}</span>'
        f'<span class="sub">{escape(detail)}{" (unread)" if unread else ""}</span></li>'
        for text, detail, unread in rows
    )
    return f'<ul class="ledger">{items}</ul>'


def approval_card(item: dict) -> None:
    pid = item["id"]
    is_email = item["kind"] == "email"
    # Enter must never approve by accident, so only the buttons submit.
    with st.container(key=f"sheet_{pid}"), st.form(f"card_{pid}", enter_to_submit=False):
        with st.container(key=f"line_{pid}", gap="xsmall"):
            names = ("to", "subject") if is_email else ("title", "day", "time")
            fields = {n: st.text_input(n.capitalize(), item[n], key=f"{n}_{pid}") for n in names}
        if is_email:
            fields["body"] = st.text_area("Message", item["body"], height="content",
                                          key=f"body_{pid}", label_visibility="collapsed")
            st.html(signature("", f"{user_name}, not signed yet" if user_name
                              else "Not signed yet. Add your name in the sidebar to sign."))
        with st.container(horizontal=True):
            approved = st.form_submit_button(
                "Approve and send" if is_email else "Approve and schedule",
                key=f"a_{pid}", type="primary")
            rejected = st.form_submit_button("Reject", key=f"r_{pid}")
        with st.container(horizontal=True, vertical_alignment="bottom"):
            feedback = st.text_input(
                "Or tell Jarvis what to change", key=f"feedback_{pid}",
                max_chars=MAX_FEEDBACK_CHARS,
                placeholder="Make it shorter" if is_email else "Move it to Thursday",
            ).strip()
            revise = st.form_submit_button("Redraft", key=f"v_{pid}")

        if approved or revise:
            if not all(value.strip() for value in fields.values()):
                st.error("Fill in every field first.")
                return
            if revise and not feedback:
                st.error("Say what should change, then choose Redraft.")
                return
            store.update_pending(pid, **fields)
        if approved:
            store.approve(pid)
            st.session_state.signed = ({**item, **fields}, user_name)
        elif rejected:
            store.reject(pid, feedback)
            st.session_state.pop("signed", None)
        elif revise:
            ask_jarvis(lambda: revise_draft({**item, **fields}, feedback, user_name))
        if approved or rejected or revise:
            st.rerun()


st.title("Jarvis writes. You sign.", anchor=False)
st.markdown("Jarvis reads the sample inbox, calendar and notes, then drafts replies and events. "
            "Nothing is sent or scheduled until you approve it.")

with st.sidebar:
    user_name = st.text_input(
        "Your name", max_chars=60, placeholder="Used to sign emails", key="user_name"
    ).strip()
    # Filled at the end, so it shows what a run just changed.
    sandbox_view = st.container()
    st.caption("Sample data, private to this browser session.")
    if st.button("Reset sample data"):
        store.reset()
        for key in ("reply", "error", "signed"):
            st.session_state.pop(key, None)
        st.rerun()

task = st.text_area("What should Jarvis do?", value=DEFAULT_TASK, height="content",
                    max_chars=MAX_TASK_CHARS)
with st.container(horizontal=True, vertical_alignment="center"):
    asked = st.button("Ask Jarvis", type="primary", disabled=st.session_state.runs >= MAX_RUNS)
    st.caption(f"{MAX_RUNS - st.session_state.runs} of {MAX_RUNS} requests left this session")
if asked:
    if task.strip():
        ask_jarvis(lambda: run_jarvis(task, user_name=user_name))
        st.rerun()
    st.warning("Type a request first.")

if st.session_state.get("error"):
    st.error(st.session_state.error)
if st.session_state.get("signed"):
    signed_copy(*st.session_state.signed)

pend = store.pending()
if pend:
    st.header("Waiting for your approval", anchor=False)
    st.markdown("Click any line to edit it before you approve.")
    for p in pend:
        approval_card(p)

if st.session_state.get("reply"):
    st.header("Notes from Jarvis", anchor=False)
    st.markdown(st.session_state.reply)

log = store.activity()
if log:
    with st.expander(f"Activity log ({len(log)})"):
        for entry in reversed(log):
            # st.text, not markdown: details contain text written by the model.
            st.text(f"{local_time(entry['at'])}  {entry['action']}: {entry['detail']}")

with sandbox_view:
    st.subheader("Inbox", anchor=False)
    st.html(ledger([(e["subject"], e["from"], e["unread"]) for e in store.inbox()]))
    st.subheader("Calendar", anchor=False)
    st.html(ledger([(e["title"], f"{e['day']} {e['time']}", False) for e in store.calendar()]))
    st.subheader("Sent", anchor=False)
    sent = store.outbox()
    if sent:
        st.html(ledger([(e["subject"], f"To {e['to']}", False) for e in sent]))
    else:
        st.caption("Emails you approve appear here.")
