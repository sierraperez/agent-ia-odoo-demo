"""Web server: the store page + the chat API.

Start:  .venv\\Scripts\\python -m uvicorn agent.app:app --port 8000   ->  http://localhost:8000

POST /api/chat     {session_id, message}  -> the agent's reply (+ a pending confirmation, if any)
POST /api/confirm  {session_id, accept}   -> resumes the paused graph after the customer's yes/no
Each answer also returns `trace`: the tools the agent called this turn (the "behind the scenes" panel).
"""
import json
import os
import sys
from contextlib import asynccontextmanager
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_mcp_adapters.client import MultiServerMCPClient
from langchain_mcp_adapters.tools import load_mcp_tools
from langgraph.types import Command
from pydantic import BaseModel, Field

from agent.graph import build_graph

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

mcp_client = MultiServerMCPClient({
    "mobilis": {
        "transport": "stdio",
        "command": sys.executable,
        "args": ["-m", "agent.mcp_server"],
        "cwd": str(ROOT),
        "env": dict(os.environ),
    }
})


@asynccontextmanager
async def lifespan(app: FastAPI):
    # One MCP session for the whole server life: the tools process starts once, not at every call.
    async with mcp_client.session("mobilis") as session:
        app.state.graph = build_graph(await load_mcp_tools(session))
        yield


app = FastAPI(title="Mobilis agent demo", lifespan=lifespan)


class ChatIn(BaseModel):
    session_id: str = Field(min_length=6, max_length=64)
    message: str = Field(min_length=1, max_length=1000)


class ConfirmIn(BaseModel):
    session_id: str = Field(min_length=6, max_length=64)
    accept: bool


def text_of(message: AIMessage) -> str:
    if isinstance(message.content, str):
        return message.content
    return "".join(b.get("text", "") for b in message.content if isinstance(b, dict))


def short(content) -> str:
    """A tool result as one readable line for the trace panel: the text of MCP content blocks, compact JSON."""
    if isinstance(content, list):
        content = "".join(b.get("text", "") if isinstance(b, dict) else str(b) for b in content)
    raw = content if isinstance(content, str) else json.dumps(content, ensure_ascii=False)
    try:
        raw = json.dumps(json.loads(raw), ensure_ascii=False, separators=(", ", ": "))
    except ValueError:
        pass
    return raw if len(raw) <= 400 else raw[:400] + "…"


async def run(session_id: str, payload) -> dict:
    graph = app.state.graph
    config = {"configurable": {"thread_id": session_id}}
    before = len((await graph.aget_state(config)).values.get("messages", []))
    result = await graph.ainvoke(payload, config)
    new = result["messages"][before:]

    trace = []
    for m in new:
        if isinstance(m, AIMessage):
            trace += [{"outil": c["name"], "arguments": c["args"]} for c in m.tool_calls]
        elif isinstance(m, ToolMessage):
            trace.append({"resultat": short(m.content)})

    reply = next((text_of(m) for m in reversed(new) if isinstance(m, AIMessage) and text_of(m).strip()), "")
    pending = result.get("__interrupt__")
    return {"reply": reply, "pending": pending[0].value if pending else None, "trace": trace}


@app.post("/api/chat")
async def chat(body: ChatIn):
    state = await app.state.graph.aget_state({"configurable": {"thread_id": body.session_id}})
    if state.next:  # waiting for a yes/no: a new message counts as "no"
        await run(body.session_id, Command(resume=False))
    return await run(body.session_id, {"messages": [HumanMessage(body.message)]})


@app.post("/api/confirm")
async def confirm(body: ConfirmIn):
    state = await app.state.graph.aget_state({"configurable": {"thread_id": body.session_id}})
    if not state.next:
        raise HTTPException(409, "Aucune réservation en attente de confirmation.")
    return await run(body.session_id, Command(resume=body.accept))


@app.get("/api/catalogue")
def catalogue():
    return json.loads((ROOT / "data" / "catalogue.json").read_text(encoding="utf-8"))


@app.get("/")
def page():
    return FileResponse(ROOT / "web" / "index.html")
