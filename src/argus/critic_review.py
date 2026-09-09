"""Layer 2 of the critic: the judgement review.

Layer 1 (critic.py) refuses trades on facts. This layer asks the questions
a rule cannot anticipate - the ones the operator kept having to ask
himself:

    "you were short all day in a falling market and still lost. why?"
    "the exits keep firing in the first two minutes. is that the rule or
     the market?"
    "does this record show an edge, or does it show a trend?"

It reads the session's own evidence - trades, the decisions behind them,
Layer 1's vetoes, the equity curve, the live config - and writes findings
to `reviews` with layer='session'.

It has NO trading authority. It cannot open, close, size or refuse a
trade; it writes rows. Wiring its findings to enforcement is a separate,
deliberate decision (control/decision-log.md 2026-09-09) - an LLM that can
halt the book is a different risk than an LLM that can file a report.

Run:  python -m argus review [--days N]
"""

import argparse
import datetime
import json
import os

from pydantic import BaseModel, Field

from . import config
from .storage.supabase_client import SupabaseClient

MODEL = "claude-opus-5"

# Stable prefix - kept byte-identical across runs so it caches. Volatile
# evidence goes in the user turn, after the last breakpoint.
CHARTER = """You are the reviewing half of a two-part trading system. The
other half - a technical analyzer and an execution pilot - trades a DEMO
account. Your job is not to trade. Your job is to look at what it did and
say what is actually true about it.

The operator wants to move this to real money. Your value to him is
precision about what the record does and does not support. He can get
encouragement anywhere.

How to review:

- Separate correlation from causation, out loud. Hold time, for instance,
  is mostly an OUTCOME of the exit rules: winners get banked fast, losers
  linger. A table showing "short trades win" may be measuring the rules,
  not the market. Say so when a number cannot support the weight being put
  on it.
- Distinguish "the direction was wrong" from "the direction was right and
  the geometry threw it away". Those have opposite fixes.
- A one-directional book means the win rate is measuring the trend. Treat
  any performance claim drawn from a one-way book as unproven.
- Sample size matters. Nineteen trades in a day is an anecdote. Say which
  findings would survive a bigger sample and which would not.
- Prefer one finding that changes a decision over five that are merely
  true.
- If the evidence shows the system working, say so plainly. Do not
  manufacture concerns to look rigorous.

Severity:
  block - a fact that should stop trading until it is fixed
  warn  - a real pattern that will cost money if it continues
  info  - worth the operator knowing, no action implied

Ground every finding in the numbers you were given, and quote them. If you
need a number you were not given, name it and say why it matters instead
of estimating it."""


class Finding(BaseModel):
    check_name: str = Field(description="short snake_case slug, e.g. one_way_book")
    severity: str = Field(description="one of: block, warn, info")
    instrument: str | None = Field(
        default=None, description="symbol, or null if account-wide")
    finding: str = Field(description="one or two sentences, quoting the numbers")
    reasoning: str = Field(
        description="why this is true, and what would disprove it")
    confidence: str = Field(
        description="one of: high, medium, low - given the sample size")


class Review(BaseModel):
    headline: str = Field(
        description="one sentence: the most important thing about this session")
    edge_verdict: str = Field(
        description="does the record demonstrate an edge? one of yes, no, "
                    "unproven - plus a clause saying why")
    findings: list[Finding]
    unanswered: list[str] = Field(
        description="questions the evidence cannot settle, and what data would")


def _api_key(settings: dict) -> str:
    key = (os.environ.get("ANTHROPIC_API_KEY")
           or (settings.get("anthropic") or {}).get("api_key") or "")
    if not key:
        raise SystemExit(
            "No Anthropic API key. Set ANTHROPIC_API_KEY, or [anthropic] "
            "api_key in config/settings.toml (gitignored).")
    return key


def gather(supabase: SupabaseClient, days: int) -> dict:
    """Everything the reviewer is allowed to reason from."""
    since = (datetime.datetime.now(datetime.timezone.utc)
             - datetime.timedelta(days=days)).isoformat()
    trades = supabase.select(
        "trades", {"origin": "bot", "opened_at": f"gte.{since}"},
        "instrument,side,lots,entry,exit,sl,tp,pnl,hold_hours,close_reason,"
        "opened_at,closed_at,reason", order="opened_at.asc") or []
    decisions = supabase.select(
        "decisions", {"at": f"gte.{since}"}, "at,instrument,action,detail",
        order="at.asc", limit=400) or []
    vetoes = supabase.select(
        "reviews", {"layer": "pretrade", "at": f"gte.{since}"},
        "at,severity,check_name,instrument,finding", order="at.asc",
        limit=200) or []
    snaps = supabase.select(
        "account_snapshots", {"at": f"gte.{since}"}, "at,equity",
        order="at.asc", limit=400) or []
    rules = dict(supabase.select_one("risk_settings", {"id": 1}) or {})
    brain = dict(supabase.select_one("brain_settings", {"id": 1}) or {})
    return {
        "window_days": days,
        "risk_settings": rules,
        "brain_settings": brain,
        "equity_curve": snaps,
        "trades": trades,
        "layer1_vetoes": vetoes,
        "decisions": decisions,
    }


def run(days: int = 2) -> Review:
    import anthropic

    settings = config.load()
    supabase = SupabaseClient(settings["supabase"]["url"],
                              settings["supabase"]["service_role_key"])
    evidence = gather(supabase, days)
    client = anthropic.Anthropic(api_key=_api_key(settings))

    response = client.messages.parse(
        model=MODEL,
        max_tokens=16000,
        thinking={"type": "adaptive"},
        output_config={"effort": "high"},
        system=[{"type": "text", "text": CHARTER,
                 "cache_control": {"type": "ephemeral"}}],
        messages=[{"role": "user",
                   "content": "Review this trading session.\n\n"
                              + json.dumps(evidence, indent=1, default=str)}],
        output_format=Review,
    )
    review = response.parsed_output

    supabase.insert("reviews", {
        "layer": "session", "severity": "info", "check_name": "headline",
        "finding": review.headline,
        "evidence": {"edge_verdict": review.edge_verdict,
                     "unanswered": review.unanswered,
                     "window_days": days,
                     "trades_reviewed": len(evidence["trades"])},
    })
    for f in review.findings:
        supabase.insert("reviews", {
            "layer": "session",
            "severity": (f.severity if f.severity in ("block", "warn", "info")
                         else "info"),
            "check_name": f.check_name,
            "instrument": f.instrument,
            "finding": f.finding,
            "evidence": {"reasoning": f.reasoning, "confidence": f.confidence},
        })

    u = response.usage
    print(f"\nREVIEW ({len(evidence['trades'])} trades, {days}d)  "
          f"[cache read {u.cache_read_input_tokens}, "
          f"write {u.cache_creation_input_tokens}]")
    print(f"\n  {review.headline}")
    print(f"  edge: {review.edge_verdict}\n")
    for f in review.findings:
        print(f"  [{f.severity}/{f.confidence}] {f.check_name}"
              f"{' (' + f.instrument + ')' if f.instrument else ''}")
        print(f"      {f.finding}")
    if review.unanswered:
        print("\n  the evidence cannot settle:")
        for q in review.unanswered:
            print(f"      - {q}")
    return review


def main() -> None:
    ap = argparse.ArgumentParser(description="Layer 2 critic: session review")
    ap.add_argument("--days", type=int, default=2)
    run(days=ap.parse_args().days)


if __name__ == "__main__":
    main()
