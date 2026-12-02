"""Verify conversation history and persistent MCP memory without a Groq key."""

import json
import unittest
from contextlib import redirect_stdout
from io import StringIO
from tempfile import TemporaryDirectory
from unittest.mock import patch

from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from langchain_core.messages import AIMessage, BaseMessage, ToolMessage

from basic_agent.main import create_mcp_client, run_agent
from basic_agent.workshop import WORKSHOP_PROMPT


class RecordingModel(FakeMessagesListChatModel):
    seen: list[list[BaseMessage]]

    def bind_tools(self, tools, **kwargs):
        return self

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        self.seen.append(messages)
        return super()._generate(messages, stop, run_manager, **kwargs)


class MemoryTest(unittest.IsolatedAsyncioTestCase):
    async def test_follow_up_receives_workshop_history_and_tool_result(self):
        question = "Which venue did the report recommend?"
        model = RecordingModel(seen=[], responses=[
            AIMessage(content="", tool_calls=[
                {"name": "get_weather", "args": {"city": "London"}, "id": "weather"}
            ]),
            AIMessage(content="The sample weather supports an indoor venue."),
            AIMessage(content="The report recommended an indoor venue."),
        ])
        with (
            patch.dict("os.environ", {"OPENAI_API_KEY": "test-key"}),
            patch("basic_agent.main.ChatOpenAI", return_value=model),
            redirect_stdout(StringIO()),
        ):
            await run_agent(follow_ups=(question,))

        follow_up_messages = model.seen[-1]
        self.assertEqual(
            [msg.content for msg in follow_up_messages if msg.type == "human"],
            [WORKSHOP_PROMPT, question],
        )
        self.assertTrue(any(
            isinstance(msg, ToolMessage) and msg.tool_call_id == "weather"
            and "rainy" in str(msg.content)
            for msg in follow_up_messages
        ))

    async def test_saved_facts_survive_memory_server_restart(self):
        fact = "نام پروژه سدر است"
        with TemporaryDirectory() as directory:
            client = create_mcp_client(include_memory=True)
            client.connections["memory"]["cwd"] = directory
            async with client.session("memory") as session:
                empty = await session.call_tool("recall")
                self.assertEqual(json.loads(empty.content[0].text), [])
                for _ in range(2):
                    saved = await session.call_tool("remember", {"fact": fact})
                    self.assertFalse(saved.isError)

            async with client.session("memory") as session:
                recalled = await session.call_tool("recall")
                self.assertFalse(recalled.isError)
                self.assertEqual(json.loads(recalled.content[0].text), [fact])
