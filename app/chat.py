"""Follow-up questions about a saved answer.

plan (AI: is a new search needed?) -> the answer's own sources + new ones -> reply (AI) -> the same checks as a full answer -> keep it
"""
from pydantic import BaseModel, ValidationError

from . import answers, library, own_cases, research, sources
from .research import Point, WriteFailed

NEW_PASSAGES = 20
LAST_TURNS = 6


class FollowPlan(sources.Plan):
    search: bool


class Reply(BaseModel):
    answer: str
    points: list[Point]
    check: list[str]


PLAN_NOTE = """

The question is a follow-up to an answer already given. Also decide:
- search: false when that answer and its sources are enough, for example to explain, shorten, reword, draft something from it or argue the
  other side on the same law. true when the follow-up brings a new fact, section, court, remedy or issue, or asks for more or newer judgments.
- When search is false, leave searches, sections and cases empty.
- plain: the follow-up rewritten as one full question that makes sense on its own."""

REPLY_PROMPT = """You are a senior Indian legal researcher. Today is {today}. An advocate has read your answer and asks a follow-up.
Reply to the follow-up only. Do not repeat the answer.

<earlier_answer>
{earlier}
</earlier_answer>

<follow_up>
{question}
</follow_up>

<passages>
{passages}
</passages>

<replaced_sections>
{laws}
</replaced_sections>

Rules:{rules}
- If the follow-up changes a fact, say clearly whether the earlier conclusion changes. If the earlier answer was wrong or incomplete on this, say so.
- If the sources do not settle it, say that first. If the advocate is mistaken, say so politely and show why.

Fields:
- answer: the direct reply in 1 to 3 sentences. If they asked for a draft (a letter, a ground, an argument), put the full draft here, ready to
  send: short paragraphs with a blank line between them, and no label such as "Draft" in front.
- points: 1 to 5 short points that support the reply, each with its `sources`. Empty if the reply needs none.
- check: only what the advocate must verify before relying on this reply. Usually 0 to 2 lines.
Do not write passage ids inside the text. No filler, no offers of more help."""


def earlier(a: dict, turns: list[dict]) -> str:
    """The answer and the latest follow-ups as plain text."""
    out = ["Question: " + a["question"], "Short answer: " + a["short_answer"]]
    out += ["- " + x["text"] for k in ("law", "application", "risks") for x in a[k]]
    out += [f"- {x['doc']}: {x['proposition']}" for x in a["authorities"]]
    out += ["Next step: " + x for x in a["next_steps"]] + ["Not settled: " + x for x in a["gaps"]]
    for t in turns[-LAST_TURNS:]:
        out += ["", "Follow-up: " + t["question"], "Reply: " + t["answer"], *("- " + p["text"] for p in t["points"])]
    return "\n".join(out)


def context_for_search(a: dict, turns: list[dict]) -> str:
    """What the search planner may see. Its searches go to outside services, so nothing written from the firm's own files is included."""
    # `used_own` is set when the writer was given such a file, because it may draw on one without citing it
    if any(x.get("used_own") for x in [a, *turns]) or any(own_cases.is_own(p["url"]) for p in _known(a, turns)):
        return "\n".join(["Question: " + a["question"], *("Follow-up: " + t["question"] for t in turns[-LAST_TURNS:])])
    return earlier(a, turns)


def plan(a: dict, turns: list[dict], question: str) -> FollowPlan:
    asked = f"{question}\n\nEarlier answer, for context:\n{context_for_search(a, turns)}"
    r = research.client.messages.parse(model=research.MODEL, max_tokens=8000, output_config={"effort": "low"}, output_format=FollowPlan,
                                       messages=[{"role": "user", "content": sources.PROMPT.format(question=asked) + PLAN_NOTE}])
    if r.parsed_output is None:
        raise ValueError("The follow-up could not be read. Please reword it and try again.")
    return r.parsed_output


def write(a: dict, turns: list[dict], question: str, passages: list[dict]) -> Reply:
    prompt = research.fill(REPLY_PROMPT, passages, earlier=earlier(a, turns), question=question,
                           rules=research.WRITE_PROMPT.split("Rules:")[1].split("\n\nFields:")[0])
    try:
        with research.client.messages.stream(model=research.MODEL, max_tokens=24000, output_config={"effort": research.EFFORT},
                                             output_format=Reply, messages=[{"role": "user", "content": prompt}]) as stream:
            r = stream.get_final_message()
    except ValidationError as e:
        raise WriteFailed("The reply came back incomplete. Please try again.") from e
    if r.stop_reason != "end_turn" or r.parsed_output is None:
        raise WriteFailed(f"The reply could not be completed ({r.stop_reason}). Please try again.")
    return r.parsed_output


def _known(a: dict, turns: list[dict]) -> list[dict]:
    """The paragraphs already cited in the answer and in earlier replies."""
    refs = a["authorities"] + [s for k in ("law", "application", "risks") for x in a[k] for s in x["sources"]]
    refs += [s for t in turns for p in t["points"] for s in p["sources"]]
    return [{"doc": s["doc"], "court": s["court"], "n": s["para"], "url": s["url"], "text": s["text"]} for s in refs if s.get("text")]


def reply(answer_id: str, question: str, progress=lambda stage, **info: None) -> dict:
    a = answers.get(answer_id)
    if not a:
        raise WriteFailed("That saved answer no longer exists.")
    turns = a["chat"]
    progress("search")
    p = plan(a, turns, question)
    found = {"urls": [], "passages": [], "notes": []}
    if p.search:
        progress("read", looking=[*p.sections, *p.searches])
        found = sources.find(p, lambda f: progress("read", found=f))
    new = research.retrieve(" ".join([question, p.plain, *p.searches, *p.sections]), library.documents(), must=found["urls"])[:NEW_PASSAGES]
    own = own_cases.relevant(" ".join([question, p.plain, *p.searches, *p.sections]))
    unique = {(x["doc"], x["text"]): x for x in [*found["passages"], *new, *own, *_known(a, turns)]}  # the answer's own come last and win
    passages = [x | {"id": f"P{n}"} for n, x in enumerate(unique.values(), 1)]
    progress("write", found=[{"title": t} for t in dict.fromkeys(x["doc"] for x in passages)])
    r = write(a, turns, question, passages)
    done = research.assemble(research.Draft(short_answer=r.answer, plain_summary=[], law=r.points, authorities=[], application=[], risks=[],
                                            next_steps=[], gaps=r.check), passages)
    turn = {"question": question, "answer": done["short_answer"], "points": done["law"], "check": done["gaps"] + found["notes"],
            "warnings": done["warnings"], "used_own": any(own_cases.is_own(x["url"]) for x in passages) or any(x.get("used_own") for x in [a, *turns])}
    return answers.add_turn(answer_id, turn)


def start(answer_id: str, question: str) -> str:
    return research.run_job(lambda progress: reply(answer_id, question, progress))
