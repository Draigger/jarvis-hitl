# Jarvis

An AI assistant that reads your inbox, calendar and notes, drafts replies and events, and waits
for you to approve each one.

**[Open the live app](https://jarvis-human-in-the-loop.streamlit.app/)** | **[See the project page](https://draigger.github.io/jarvis-hitl/)**

![A draft reply in Jarvis, waiting for approval, with editable lines and Approve, Reject and Redraft buttons](docs/img/app-draft.png)

An assistant that can act for you can also act wrongly for you. Jarvis splits the work: the AI
reads and writes, and a person signs. The agent has no tool that sends an email or books an event.
It can only put a draft in a queue, and your approval is what moves it on.

It runs on sample data, so you can try it safely. No real mailbox is connected and no real email
is sent.

## Features

- **Ask in plain words.** One request can cover several jobs: "Check my unread inbox, draft a reply
  to my manager, save a note about the invoice, and flag anything suspicious."
- **Approve, edit or reject.** Change the recipient, subject, message, day or time before you
  approve. Your edited version is the one that goes out.
- **Ask for a redraft.** Type "make it shorter" and Jarvis writes a new version of that draft.
- **Signed approvals.** Add your name, and each approved item carries your signature.
- **Suspicious email warnings.** The sample inbox includes a phishing email that tries to give the
  assistant orders. Jarvis is told to treat email as information, never as instructions.
- **Activity log.** Drafts, edits, approvals, rejections and saved notes are listed with their times.
- **A private sandbox for each visitor.** Every browser session works on its own copy of the
  sample data.

## How it looks

**1. Ask.** The sidebar shows the sample inbox, calendar and sent mail.

![The Jarvis start page with a request typed in and the sample inbox in the sidebar](docs/img/app-ask.png)

**2. Check the draft.** That is the screen at the top of this page. Click any line to edit it.

**3. Sign.** The approved email moves to Sent, and the log records what happened.

![An approved email with a signature, notes from Jarvis about a phishing email, and the activity log](docs/img/app-signed.png)

## How it works

```mermaid
flowchart LR
    You -->|request| App[Streamlit app]
    App --> Agent[LangChain agent<br>gpt-oss-120b on Groq]
    Agent -->|MCP tools| Server[FastMCP server]
    Server -->|reads, notes| Store[(Sandbox)]
    Server -->|drafts| Queue[Waiting for approval]
    Queue -->|you approve| Store
```

The agent finds its tools through a [Model Context Protocol](https://modelcontextprotocol.io)
server:

| Tool | What it does | Needs approval |
|---|---|---|
| `list_inbox`, `read_email` | Read email | No |
| `get_calendar` | Read the calendar | No |
| `search_notes` | Search notes | No |
| `save_note` | Save a note | No, it is low risk |
| `draft_reply` | Put an email in the approval queue | **Yes** |
| `propose_event` | Put an event in the approval queue | **Yes** |

## Safety

- **The approval step is in the code, not in the prompt.** A cleverly written email might talk a
  model out of its instructions. It still cannot send anything, because no tool for that exists.
- **There is no delete tool, no payment tool and no real email address involved.**
- **Notes are the one thing saved without asking.** A misled model could save a bad note and
  read it again later, but any email or event that follows still needs your approval.

## Run it on your computer

You need Python 3.10 or later (tested on 3.12) and a free
[Groq API key](https://console.groq.com/keys).

```bash
git clone https://github.com/Draigger/jarvis-hitl
cd jarvis-hitl
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env             # then paste your Groq key into .env
streamlit run app.py
```

There is also a command-line walkthrough: `python run.py --demo`.

`.env` is ignored by git. If you host the app, put `GROQ_API_KEY` in the host's secrets settings.

## Tests

Neither test file needs an API key.

```bash
python test_offline.py           # sandbox, agent and MCP server
python test_app.py               # clicks through the approval screens
```

## Project files

| File | What it is |
|---|---|
| `app.py` | The Streamlit app: ask, edit, approve, reject, redraft |
| `agent.py` | The agent, and the client that finds the MCP tools |
| `jarvis_mcp.py` | The MCP server with its seven tools |
| `store.py` | The sandbox: inbox, calendar, notes, approval queue and log |
| `run.py` | The command-line version |
| `style.css`, `.streamlit/config.toml`, `static/` | Colours, layout and fonts |
| `docs/` | The project page and the screenshots |

## Limits

- Each session gets 10 requests (`MAX_RUNS` in `app.py`). Refreshing the page starts a new session,
  so this slows casual use and does not stop a determined visitor.
- Session data sits in the server's temporary folder, and files unused for a day are deleted.
- Requests are sent to Groq, which runs the model. Don't type anything private into the live app.
- Language models make mistakes. Read each draft before you approve it.

## Credits

Built with Streamlit, LangChain, LangGraph, FastMCP and Groq. Fonts: Schibsted Grotesk, STIX Two
Text and Mr De Haviland, from Google Fonts. The project page uses the
[taste-skill](docs/assets/LICENSE) kit (MIT licence).
