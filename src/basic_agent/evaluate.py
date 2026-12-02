"""Repeatable evaluations of the Groq-backed workshop agent."""

import argparse
import asyncio
import json
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from statistics import mean
from tempfile import TemporaryDirectory
from time import perf_counter

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, ToolMessage
from langgraph.errors import GraphRecursionError
from openai import APIConnectionError, InternalServerError, RateLimitError

from .main import build_agent, create_chat_model, create_mcp_client
from .workshop import AFTERNOON_CSV, CITY, FEEDBACK, MORNING_CSV, WORKSHOP_PROMPT

ToolCall = tuple[int, str, dict]


@dataclass(frozen=True)
class Case:
    name: str
    prompts: tuple[str, ...]
    calls: tuple[ToolCall, ...]
    answers: tuple[dict | None, ...]
    restart_between_turns: bool = False


CASES = (
    Case(
        name="workshop",
        prompts=(
            WORKSHOP_PROMPT
            + """
Return only a JSON object with the following keys and types:
{"morning": {"average_score": number, "missing_scores": integer},
 "afternoon": {"average_score": number, "missing_scores": integer},
 "total_registrations": integer,
 "feedback": {"sentence_count": integer, "top_words": {"<word>": integer}},
 "weather": {"condition": string, "temperature_c": integer, "is_sample": boolean},
 "venue": "indoor" or "outdoor", "next_session_change": string}
Round average scores to two decimal places. Use lowercase for condition and words.
""",
            'From the report, what was the total and which group had a missing score? '
            'Use the conversation history without calling tools. Return only JSON with '
            'the keys "total_registrations" (integer) and "missing_score_group" (lowercase string).',
        ),
        calls=(
            (0, "analyze_csv", {"csv_text": MORNING_CSV}),
            (0, "analyze_csv", {"csv_text": AFTERNOON_CSV}),
            (0, "add", {"a": 3, "b": 2}),
            (0, "analyze_text", {"text": FEEDBACK, "top_k": 2}),
            (0, "get_weather", {"city": CITY}),
        ),
        answers=(
            {
                "morning": {"average_score": 4.67, "missing_scores": 0},
                "afternoon": {"average_score": 4.0, "missing_scores": 1},
                "total_registrations": 5,
                "feedback": {"sentence_count": 2, "top_words": {"practical": 2, "exercises": 2}},
                "weather": {"condition": "rainy", "temperature_c": 14, "is_sample": True},
                "venue": "indoor",
            },
            {"total_registrations": 5, "missing_score_group": "afternoon"},
        ),
    ),
    Case(
        name="weather",
        prompts=(
            'What is the sample weather for Paris? Use the weather tool and return only '
            'JSON with the keys "city", "condition" (lowercase) and "temperature_c" (integer).',
        ),
        calls=((0, "get_weather", {"city": "Paris"}),),
        answers=({"city": "Paris", "condition": "sunny", "temperature_c": 22},),
    ),
    Case(
        name="memory",
        prompts=(
            'Save this exact fact for future conversations: My workshop project code is CEDAR-47.',
            'What is my saved workshop project code? Return only JSON with the key "project_code".',
        ),
        calls=(
            (0, "remember", {"fact": "My workshop project code is CEDAR-47."}),
            (1, "recall", {}),
        ),
        answers=(None, {"project_code": "CEDAR-47"}),
        restart_between_turns=True,
    ),
)


@dataclass(frozen=True)
class Score:
    precision: float
    recall: float
    arguments: bool
    trajectory: bool
    task: bool
    steps: int

    @property
    def passed(self) -> bool:
        return self.precision == self.recall == 1 and self.arguments and self.trajectory and self.task


def argument_key(call: ToolCall) -> tuple[int, str, str]:
    turn, name, args = call
    if name == "add" and args == {"a": 2, "b": 3}:
        args = {"a": args["b"], "b": args["a"]}
    return turn, name, json.dumps(args, sort_keys=True)


def csv_completed_before_add(messages: list[BaseMessage]) -> bool:
    csv_ids = set()
    completed = set()
    for msg in messages:
        if isinstance(msg, AIMessage):
            if any(call["name"] == "add" for call in msg.tool_calls):
                return len(csv_ids) == 2 and csv_ids <= completed
            csv_ids.update(call["id"] for call in msg.tool_calls if call["name"] == "analyze_csv")
        elif isinstance(msg, ToolMessage) and msg.status == "success":
            completed.add(msg.tool_call_id)
    return False


def answer_matches(messages: list[BaseMessage], expected: dict, *, needs_suggestion: bool) -> bool:
    if not messages or not isinstance(messages[-1], AIMessage) or messages[-1].tool_calls:
        return False
    try:
        answer = json.loads(messages[-1].text.strip())
    except ValueError:
        return False
    if not isinstance(answer, dict):
        return False
    if needs_suggestion:
        suggestion = answer.pop("next_session_change", None)
        if not isinstance(suggestion, str) or not suggestion.strip():
            return False
        # A numeric score can validly be written as 4 or 4.00.
        for group in ("morning", "afternoon"):
            scores = answer.get(group)
            if not isinstance(scores, dict) or type(scores.get("average_score")) not in (int, float):
                return False
            scores["average_score"] = float(scores["average_score"])
    return json.dumps(answer, sort_keys=True) == json.dumps(expected, sort_keys=True)


def score_case(case: Case, turns: list[list[BaseMessage]]) -> Score:
    calls: list[ToolCall] = []
    successful_results = True
    for turn, messages in enumerate(turns):
        ids = []
        results = []
        for msg in messages:
            if isinstance(msg, AIMessage):
                for call in msg.tool_calls:
                    calls.append((turn, call["name"], call["args"]))
                    ids.append(call["id"])
            elif isinstance(msg, ToolMessage) and msg.status == "success":
                results.append(msg.tool_call_id)
        successful_results &= Counter(ids) == Counter(results)

    expected_names = Counter(name for _, name, _ in case.calls)
    actual_names = Counter(name for _, name, _ in calls)
    correct = sum((expected_names & actual_names).values())
    trajectory = (
        len(turns) == len(case.prompts)
        and successful_results
        and Counter((turn, name) for turn, name, _ in calls)
        == Counter((turn, name) for turn, name, _ in case.calls)
        and (case.name != "workshop" or csv_completed_before_add(turns[0]))
    )
    return Score(
        precision=correct / len(calls) if calls else 0,
        recall=correct / len(case.calls),
        arguments=Counter(map(argument_key, calls)) == Counter(map(argument_key, case.calls)),
        trajectory=trajectory,
        task=len(turns) == len(case.answers) and all(
            expected is None or answer_matches(
                messages, expected, needs_suggestion=case.name == "workshop" and turn == 0
            )
            for turn, (messages, expected) in enumerate(zip(turns, case.answers))
        ),
        steps=len(calls),
    )


@dataclass(frozen=True)
class Run:
    score: Score
    tokens: int | None
    elapsed: float
    cause: str
    error: str
    trace: str


async def run_case(case: Case, model: BaseChatModel) -> Run:
    start = perf_counter()
    turns: list[list[BaseMessage]] = []
    cause, error = "", ""
    try:
        with TemporaryDirectory(prefix="basic-agent-eval-") as directory:
            client = create_mcp_client(include_memory=True, memory_directory=Path(directory))
            tools = await client.get_tools()
            agent = build_agent(model, tools)
            previous = 0
            for turn, prompt in enumerate(case.prompts):
                if turn and case.restart_between_turns:
                    agent = build_agent(model, tools)
                    previous = 0
                result = await agent.ainvoke(
                    {"messages": [("user", prompt)]},
                    config={"recursion_limit": 10, "configurable": {"thread_id": "eval"}},
                )
                messages = result["messages"]
                turns.append(messages[previous:])
                previous = len(messages)
    except (APIConnectionError, RateLimitError, InternalServerError) as exc:
        cause, error = "provider", type(exc).__name__
    except GraphRecursionError as exc:
        cause, error = "model", type(exc).__name__
    except Exception as exc:
        cause, error = "harness", type(exc).__name__

    score = score_case(case, turns)
    ai_messages = [msg for turn in turns for msg in turn if isinstance(msg, AIMessage)]
    has_usage = bool(ai_messages) and all(msg.usage_metadata is not None for msg in ai_messages)
    tokens = sum(
        msg.usage_metadata["total_tokens"] for msg in ai_messages if msg.usage_metadata is not None
    ) if has_usage else None
    trace = " | ".join(
        " -> ".join(
            " + ".join(call["name"] for call in msg.tool_calls)
            for msg in turn if isinstance(msg, AIMessage) and msg.tool_calls
        ) or "(no tools)"
        for turn in turns
    )
    return Run(
        score=score,
        tokens=tokens,
        elapsed=perf_counter() - start,
        cause=cause or ("ok" if score.passed else "model"),
        error=error,
        trace=trace,
    )


async def evaluate(cases: tuple[Case, ...], repeats: int, model: BaseChatModel) -> bool:
    runs = []
    for case in cases:
        for attempt in range(1, repeats + 1):
            run = await run_case(case, model)
            runs.append(run)
            s = run.score
            print(
                f"{case.name} #{attempt}: {run.cause} {run.error} "
                f"precision={s.precision:.2f} recall={s.recall:.2f} "
                f"arguments={s.arguments} trajectory={s.trajectory} task={s.task} "
                f"steps={s.steps} tokens={run.tokens} elapsed={run.elapsed:.2f}s"
            )
            if run.trace:
                print(f"  Tools by turn: {run.trace}")
    passed = sum(run.cause == "ok" for run in runs)
    failures = Counter(run.cause for run in runs if run.cause != "ok")
    completed = [run for run in runs if not run.error]
    usages = [run.tokens for run in completed if run.tokens is not None]
    steps = f"{mean(run.score.steps for run in completed):.2f}" if completed else "n/a"
    tokens = f"{mean(usages):.0f}" if usages else "n/a"
    print(f"Pass rate: {passed}/{len(runs)} ({passed / len(runs):.0%})")
    print(f"Average steps: {steps} across {len(completed)} completed runs")
    print(f"Average tokens: {tokens} across {len(usages)} runs with usage")
    print(f"Failures: {dict(failures)}")
    return passed == len(runs)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", choices=[case.name for case in CASES], help="Run one case.")
    parser.add_argument("--runs", type=int, default=1, help="Repeat each case this many times.")
    args = parser.parse_args()
    if args.runs < 1:
        parser.error("--runs must be at least 1")
    cases = tuple(case for case in CASES if args.case is None or case.name == args.case)
    if not asyncio.run(evaluate(cases, args.runs, create_chat_model())):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
