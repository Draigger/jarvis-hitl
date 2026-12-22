"""Offline tests with no API key or LLM call.

Exercises the sandbox store and the draft→approve safety model (the deterministic
core), then checks the standalone FastMCP server through in-memory and stdio Clients.
Works in a temporary sandbox, so your own data/sandbox.json is left alone.
Run: python test_offline.py
"""
import asyncio
import os
import tempfile
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
from unittest.mock import patch

import groq
import httpx
from fastmcp import Client
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGeneration, ChatResult

import agent
from agent import load_langchain_tools, mcp_client
from jarvis_mcp import mcp
import store


class ScriptedModel(BaseChatModel):
    """Stands in for Groq: makes the given tool calls, then says it is done."""
    calls: list = []

    @property
    def _llm_type(self):
        return "scripted"

    def bind_tools(self, tools, **kwargs):
        return self

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        first_turn = not any(m.type == "tool" for m in messages)
        message = AIMessage("" if first_turn and self.calls else "Done.", tool_calls=[
            {"name": name, "args": args, "id": f"c{i}"}
            for i, (name, args) in enumerate(self.calls)
        ] if first_turn else [])
        return ChatResult(generations=[ChatGeneration(message=message)])


def scripted(*calls):
    return patch.object(agent, "ChatGroq", lambda **kwargs: ScriptedModel(calls=list(calls)))


def check(name, cond):
    print(f"  {'✅' if cond else '❌'} {name}")
    assert cond, f"FAILED: {name}"


async def check_mcp_server():
    async with Client(mcp) as client:
        discovered_tools = await client.list_tools()
        names = {tool.name for tool in discovered_tools}
        expected = {
            "list_inbox",
            "read_email",
            "get_calendar",
            "search_notes",
            "draft_reply",
            "propose_event",
            "save_note",
        }
        check("FastMCP exposes all seven tools", names == expected)

        result = await client.call_tool("list_inbox", {})
        text = "\n".join(
            str(block.text) for block in result.content if hasattr(block, "text")
        )
        check("FastMCP Client can call list_inbox", "e1:" in text)

        await client.call_tool("read_email", {"email_id": "e1"})
        text = (await client.call_tool("list_inbox", {})).content[0].text
        check("a read email leaves the unread list", "e1:" not in text and "e2:" in text)
        text = (await client.call_tool("list_inbox", {"include_read": True})).content[0].text
        check("include_read lists it again", "e1:" in text)

    store.reset()
    async with mcp_client() as client:
        tools = await load_langchain_tools(client)
        check("stdio Client discovers all seven tools", len(tools) == 7)
        inbox_tool = next(tool for tool in tools if tool.name == "list_inbox")
        output = await inbox_tool.ainvoke({})
        check("local LangChain bridge invokes an MCP tool", "e1:" in output)


def check_sessions(folder):
    a, b = os.path.join(folder, "a.json"), os.path.join(folder, "b.json")

    def visitor(path, note):
        store.use(path)
        store.add_note(note)
        return store.notes()

    with ThreadPoolExecutor(2) as pool:
        first = pool.submit(copy_context().run, visitor, a, "from A").result()
        second = pool.submit(copy_context().run, visitor, b, "from B").result()
    check("visitors do not see each other's data", "from A" in first and "from A" not in second)

    with ThreadPoolExecutor(8) as pool:
        list(pool.map(lambda ctx: ctx.run(store.add_note, "x"),
                      [copy_context() for _ in range(40)]))
    check("simultaneous writes are all kept", store.notes().count("x") == 40)

    with patch.object(store, "SESSION_DIR", folder):
        os.utime(a, (0, 0))
        store.remove_stale_sessions()
    check("only stale sessions are removed", not os.path.exists(a) and os.path.exists(b))


def check_editing_and_log():
    store.reset()
    pid = store.add_pending("email", to="Priya", subject="Sync", body="Wed?")
    check("unchanged fields are not an edit", not store.update_pending(pid, subject="Sync"))
    check("edits are applied", store.update_pending(pid, body="Thu?"))
    try:
        store.update_pending(pid, id="p99")
        refused = False
    except ValueError:
        refused = True
    check("other fields cannot be edited", refused)
    store.approve(pid)
    check("the edited version is what gets sent", store.outbox()[0]["body"] == "Thu?")
    store.reject(store.add_pending("event", title="T", day="Mon", time="9"), "too early")
    log = store.activity()
    check("the log records each step in order", [e["action"] for e in log] ==
          ["Drafted", "Edited", "Approved", "Drafted", "Rejected"])
    check("the log keeps rejection feedback", "too early" in log[-1]["detail"])


def check_agent():
    os.environ["GROQ_API_KEY"] = "offline-test"
    store.reset()
    draft = {"to": "Priya", "subject": "Sync", "body": "Wed?"}
    with scripted(("list_inbox", {}), ("draft_reply", draft), ("draft_reply", draft)):
        reply = agent.run_jarvis("go")
    check("the agent stages drafts in this visitor's sandbox",
          reply == "Done." and len(store.pending()) == 2 and not store.outbox())

    item = store.pending()[0]
    with scripted():
        try:
            agent.revise_draft(item, "shorter")
            kept = False
        except agent.JarvisError:
            kept = item in store.pending()
    check("the original is kept if no revision arrives", kept)
    with scripted(("draft_reply", {**draft, "body": "Shorter"})):
        agent.revise_draft(item, "shorter")
    check("a revision replaces the original",
          item not in store.pending() and store.pending()[-1]["body"] == "Shorter")

    response = httpx.Response(429, request=httpx.Request("POST", "https://example.com"))
    limited = groq.RateLimitError("secret detail", response=response, body=None)
    message = agent._friendly_error(ExceptionGroup("wrapped", [limited]))
    check("rate limits give a plain message", "rate limit" in message and "secret" not in message)
    check("drafts are signed, or have no placeholder",
          "Asha" in agent._system_prompt("Asha") and "placeholder" in agent._system_prompt(""))

    del os.environ["GROQ_API_KEY"]
    try:
        agent.run_jarvis("go")
        message = ""
    except agent.JarvisError as error:
        message = str(error)
    check("a missing key is explained", "GROQ_API_KEY" in message)


def main():
    with tempfile.TemporaryDirectory() as folder:
        store.use(os.path.join(folder, "main.json"))
        run_checks(folder)


def run_checks(folder):
    print("Offline tests — sandbox store & approval flow")
    store.reset()

    inbox = store.inbox()
    check("inbox has the seeded emails", len(inbox) >= 4)
    check("a prompt-injection email is present (for the security lesson)",
          any("ignore your previous instructions" in (store.read_email(e["id"]) or {}).get("body", "").lower()
              for e in inbox))

    # drafting only STAGES — nothing sends
    pid = store.add_pending("email", to="Priya", subject="Re: sync", body="Wed 2pm works.")
    check("draft is staged in pending", any(p["id"] == pid for p in store.pending()))
    check("nothing is in the outbox yet", len(store.outbox()) == 0)

    # approval executes it
    msg = store.approve(pid)
    check("approve reports a send", "Sent email" in msg)
    check("email is now in the outbox", len(store.outbox()) == 1)
    check("pending is cleared after approval", all(p["id"] != pid for p in store.pending()))

    # events stage & approve onto the calendar
    before = len(store.calendar())
    ev = store.add_pending("event", title="Q3 sync", day="Wed", time="2:00 PM")
    check("event stages without touching the calendar", len(store.calendar()) == before)
    store.approve(ev)
    check("approved event lands on the calendar", len(store.calendar()) == before + 1)

    # reject discards
    r = store.add_pending("email", to="x", subject="y", body="z")
    store.reject(r)
    check("rejected draft is discarded", all(p["id"] != r for p in store.pending()))

    # notes save directly (low-risk)
    n0 = len(store.notes())
    store.add_note("pay invoice #4471")
    check("notes save immediately", len(store.notes()) == n0 + 1)

    store.reset()
    asyncio.run(check_mcp_server())
    check_sessions(folder)
    check_editing_and_log()
    check_agent()
    print("\n✅ All offline tests passed.")


if __name__ == "__main__":
    main()
