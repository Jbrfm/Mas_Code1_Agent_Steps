"""A workshop reporting exercise with sample data."""

import json

from mcp import ClientSession
from mcp.types import TextContent


CITY = "London"
MORNING_CSV = "name,score\nAli,5\nSara,4\nReza,5"
AFTERNOON_CSV = "name,score\nMina,4\nOmid,"
FEEDBACK = "Practical exercises were useful. We want more practical exercises."

WORKSHOP_PROMPT = f"""Write a short report in English about a training workshop in {CITY}.
Use analyze_csv on the morning and afternoon registration tables separately.
For each group, report the average score out of 5 and the number of missing scores.
Once both calls return, pass their row_count values to add and report the total registrations.

Morning registrations:
{MORNING_CSV}

Afternoon registrations:
{AFTERNOON_CSV}

Use analyze_text with top_k=2 on the following feedback. Report the sentence count
and the two most frequent words with their counts. Suggest one change for the next session.
{FEEDBACK}

Use get_weather to check the sample weather for {CITY} and recommend an indoor or
outdoor venue based on the result. Label the weather as sample data in the report.
"""


async def run_workshop_locally(session: ClientSession) -> None:
    """Run the same exercise through the MCP server without calling a model."""

    async def call(name: str, **arguments: str | int) -> str:
        print(f"[MCP] {name}({arguments})", flush=True)
        result = await session.call_tool(name, arguments)
        if result.isError:
            raise RuntimeError(f"{name} failed: {result.content}")
        if len(result.content) != 1 or not isinstance(result.content[0], TextContent):
            raise RuntimeError(f"{name} returned an unexpected response")
        return result.content[0].text

    morning = json.loads(await call("analyze_csv", csv_text=MORNING_CSV))
    afternoon = json.loads(await call("analyze_csv", csv_text=AFTERNOON_CSV))
    total = await call("add", a=morning["row_count"], b=afternoon["row_count"])
    feedback = json.loads(await call("analyze_text", text=FEEDBACK, top_k=2))
    weather = await call("get_weather", city=CITY)

    print(f"\n{CITY} Workshop Report")
    for label, group in [("Morning", morning), ("Afternoon", afternoon)]:
        score = group["columns"]["score"]
        print(
            f"{label} group: average score {score['mean']:.2f}/5. "
            f"Missing scores: {score['missing_count']}."
        )
    print(f"Total registrations: {total}")
    top_words = ", ".join(f"{word['word']} ({word['count']})" for word in feedback["top_words"])
    print(f"Feedback: {feedback['sentence_count']} sentences. Most frequent words: {top_words}.")
    print("Next session: allow more time for hands-on practice.")
    print(f"Sample weather for {CITY}: {weather}")
    if weather.startswith("rainy"):
        print("Recommended venue: indoors because of the rain.")
    elif weather.startswith("sunny"):
        print("Recommended venue: outdoors because of the sunny weather.")
