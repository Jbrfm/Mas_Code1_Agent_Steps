import json
import unittest
from contextlib import redirect_stdout
from io import StringIO

from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from langchain_core.messages import AIMessage, ToolMessage

from basic_agent.evaluate import CASES, run_case, score_case
from basic_agent.main import run_offline


WORKSHOP, WEATHER, MEMORY = CASES


def tool_call(name, args, call_id):
    return {"name": name, "args": args, "id": call_id}


class ScriptedModel(FakeMessagesListChatModel):
    def bind_tools(self, tools, **kwargs):
        return self


class JudgeTest(unittest.TestCase):
    def test_correct_weather_answer_does_not_hide_wrong_arguments(self):
        [answer] = WEATHER.answers
        score = score_case(WEATHER, [[
            AIMessage(content="", tool_calls=[tool_call("get_weather", {"city": "London"}, "weather")]),
            ToolMessage(content="rainy, 14 C", tool_call_id="weather"),
            AIMessage(content=json.dumps(answer)),
        ]])
        self.assertEqual((score.precision, score.recall), (1, 1))
        self.assertTrue(score.task)
        self.assertFalse(score.arguments)
        self.assertFalse(score.passed)

    def test_workshop_requires_csv_results_before_add_and_a_correct_report(self):
        calls = [
            tool_call(name, args, str(index))
            for index, (_, name, args) in enumerate(WORKSHOP.calls)
        ]
        results = [ToolMessage(content="result", tool_call_id=call["id"]) for call in calls]
        report, follow_up = WORKSHOP.answers
        final = AIMessage(content=json.dumps(dict(report, next_session_change="Add practice time.")))
        follow_up_messages = [AIMessage(content=json.dumps(follow_up))]
        correct_order = [
            AIMessage(content="", tool_calls=calls[:2]), *results[:2],
            AIMessage(content="", tool_calls=calls[2:]), *results[2:],
        ]
        self.assertTrue(score_case(WORKSHOP, [correct_order + [final], follow_up_messages]).passed)

        parallel = [AIMessage(content="", tool_calls=calls), *results, final]
        score = score_case(WORKSHOP, [parallel, follow_up_messages])
        self.assertTrue(score.arguments and score.task)
        self.assertFalse(score.trajectory)

        wrong_report = AIMessage(content=json.dumps(
            dict(report, total_registrations=6, next_session_change="Add practice time.")
        ))
        score = score_case(WORKSHOP, [correct_order + [wrong_report], follow_up_messages])
        self.assertTrue(score.trajectory)
        self.assertFalse(score.task)


class EvalIntegrationTest(unittest.IsolatedAsyncioTestCase):
    async def test_offline_workshop_runs_all_four_tools_and_reports_results(self):
        with redirect_stdout(StringIO()) as output:
            await run_offline()
        report = output.getvalue()
        self.assertEqual(report.count("[MCP] analyze_csv("), 2)
        for marker in (
            "[MCP] add(", "[MCP] get_weather(", "[MCP] analyze_text(",
            "Morning group: average score 4.67/5. Missing scores: 0.",
            "Afternoon group: average score 4.00/5. Missing scores: 1.",
            "Total registrations: 5", "Most frequent words: practical (2), exercises (2).",
            "Recommended venue: indoors",
        ):
            self.assertIn(marker, report)

    async def test_memory_eval_uses_real_mcp_tools_with_a_scripted_model(self):
        usage = {"input_tokens": 8, "output_tokens": 2, "total_tokens": 10}
        model = ScriptedModel(responses=[
            AIMessage(content="", usage_metadata=usage, tool_calls=[
                tool_call("remember", {"fact": "My workshop project code is CEDAR-47."}, "save")
            ]),
            AIMessage(content="Saved.", usage_metadata=usage),
            AIMessage(content="", usage_metadata=usage, tool_calls=[tool_call("recall", {}, "read")]),
            AIMessage(content='{"project_code": "CEDAR-47"}', usage_metadata=usage),
        ])
        run = await run_case(MEMORY, model)
        self.assertEqual(run.cause, "ok", run.error)
        self.assertTrue(run.score.passed)
        self.assertEqual((run.score.steps, run.tokens, run.trace), (2, 40, "remember | recall"))
