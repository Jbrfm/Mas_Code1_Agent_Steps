import argparse
import asyncio
import os
import sys
from pathlib import Path
from dotenv import load_dotenv
from langchain_openai import ChatOpenAI
from langchain.agents import create_agent
from langchain_mcp_adapters.client import MultiServerMCPClient

from .workshop import WORKSHOP_PROMPT, run_workshop_locally

# Read configuration from the project root.
load_dotenv(Path(__file__).resolve().parents[2] / ".env")


def create_mcp_client() -> MultiServerMCPClient:
    """Launch the server using the same Python environment as the agent."""
    return MultiServerMCPClient(
        {
            "basic": {
                "transport": "stdio",
                "command": sys.executable,
                "args": ["-m", "basic_agent.mcp_server"],
            }
        }
    )


async def run_agent() -> None:
    api_key = os.getenv("OPENAI_API_KEY", "").strip()
    if not api_key or api_key == "YOUR_GROQ_API_KEY":
        raise SystemExit("Add your Groq API key to OPENAI_API_KEY in .env first.")

    llm = ChatOpenAI(
        model=os.getenv("MODEL", "openai/gpt-oss-20b"),
        temperature=0,
        base_url=os.getenv("OPENAI_BASE_URL", "https://api.groq.com/openai/v1"),
        api_key=api_key,
        timeout=30,
        max_retries=0,
    )
    client = create_mcp_client()
    tools = await client.get_tools()
    print("Loaded MCP tools:", [tool.name for tool in tools])
    agent = create_agent(llm, tools=tools)
    result = await agent.ainvoke(
        {"messages": [("user", WORKSHOP_PROMPT)]},
        config={"recursion_limit": 10},
    )
    for msg in result["messages"]:
        print(f"[{msg.type}] {msg.content}")
        for tc in getattr(msg, "tool_calls", None) or []:
            print(f"   -> {tc['name']}({tc['args']})")


async def run_offline() -> None:
    client = create_mcp_client()
    async with client.session("basic") as session:
        listing = await session.list_tools()
        print("Loaded MCP tools:", [tool.name for tool in listing.tools])
        await run_workshop_locally(session)


def main() -> None:
    parser = argparse.ArgumentParser(description="Report on a workshop using MCP tools.")
    parser.add_argument("--offline", action="store_true", help="Run the workshop workflow without an LLM.")
    args = parser.parse_args()
    asyncio.run(run_offline() if args.offline else run_agent())


if __name__ == "__main__":
    main()
