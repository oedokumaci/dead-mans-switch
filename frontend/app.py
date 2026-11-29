"""Dead Man's Switch — Localhost Frontend (prototype).

Single-file FastAPI app. Read-only mock data — no GitHub auth, no
actual git pushes. Visual prototype only.

Run:
    uvx --from "fastapi[standard]" fastapi dev frontend/app.py

Then open http://localhost:8000.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from jinja2 import DictLoader, Environment


# ---------------------------------------------------------------------------
# Mock world. Replace with real git/GitHub bindings once UI is approved.
# ---------------------------------------------------------------------------


@dataclass
class Template:
    name: str
    to: str
    subject: str
    body: str
    updated: datetime


@dataclass
class World:
    """In-memory mock of the bits the real app would derive from git
    log + the repo's working tree. Mutated by the heartbeat and
    template-save handlers so the prototype feels live."""

    repo: str = "oedokumaci/dead-mans-switch"
    branch: str = "main"
    author_name: str = "Onurcan Edokumaci"
    author_email: str = "owner@example.com"
    heartbeat_interval_hours: int = 336  # 14 days
    number_of_warnings: int = 2
    warnings_accrued: int = 0
    last_heartbeat: datetime = field(
        default_factory=lambda: datetime.now(timezone.utc) - timedelta(hours=52)
    )
    last_heartbeat_sha: str = "7c8d12af1bc40e93b6"
    history: list[dict[str, Any]] = field(default_factory=list)
    templates: list[Template] = field(default_factory=list)


def _seed_world() -> World:
    now = datetime.now(timezone.utc)
    w = World()
    w.history = [
        {"sha": "7c8d12a", "when": now - timedelta(hours=52), "kind": "heartbeat"},
        {"sha": "b3f6019", "when": now - timedelta(hours=350), "kind": "heartbeat"},
        {"sha": "1d8aa44", "when": now - timedelta(hours=670), "kind": "heartbeat"},
        {"sha": "f02c91e", "when": now - timedelta(hours=980), "kind": "heartbeat"},
    ]
    w.templates = [
        Template(
            name="gf.txt",
            to="gf@gmail.com",
            subject="Oops, I did it again",
            body=(
                "Hey Babe,\n\n"
                "OK, don't freak out. You're reading this probably because I'm\n"
                "dead or I forgot to turn off my dead man's switch again.\n\n"
                "Hopefully it's the latter, so just text me saying that I'm a\n"
                "dumbass and that I forgot to turn off my dead man's switch.\n"
                "If it's the former though, I'm sorry that I'm literally\n"
                "ghosting you. I hope it wasn't one of those accidents like in\n"
                "Final Destination."
            ),
            updated=now - timedelta(days=14),
        ),
        Template(
            name="loan_shark.txt",
            to="${LOAN_SHARK_EMAIL}",
            subject="I'm a dead man",
            body=(
                "Hey,\n\n"
                "You said I'll be a dead man if I don't pay you back. Well, I\n"
                "hate to break the news but I'm actually a dead man.\n\n"
                "You can collect the 5 grand I owe you from my bff\n"
                "${PERSON_I_HATE_THE_MOST}, he'll be good for it.\n\n"
                "Keep the change."
            ),
            updated=now - timedelta(days=14),
        ),
        Template(
            name="will.txt",
            to="saul.goodman@shady-law.com",
            subject="I'm dead",
            body=(
                "Hey, I'm dead. I have 200 bucks in my bank account.\n"
                "I want you to give that and also all my stuff to my\n"
                "girlfriend. You can reach her at ${GF_EMAIL}.\n\n"
                "Thank you for your service,\n"
                'Like you always said: "It\'s all good, man."'
            ),
            updated=now - timedelta(days=14),
        ),
    ]
    return w


WORLD = _seed_world()


# ---------------------------------------------------------------------------
# Derived view-model. Keeps templates dumb.
# ---------------------------------------------------------------------------


def _humanize_delta(delta: timedelta, *, short: bool = False) -> str:
    seconds = int(delta.total_seconds())
    sign = "" if seconds >= 0 else "−"
    seconds = abs(seconds)
    days, rem = divmod(seconds, 86400)
    hours, rem = divmod(rem, 3600)
    minutes = rem // 60
    if short:
        if days:
            return f"{sign}{days}d {hours}h"
        if hours:
            return f"{sign}{hours}h {minutes}m"
        return f"{sign}{minutes}m"
    parts: list[str] = []
    if days:
        parts.append(f"{days} day{'s' if days != 1 else ''}")
    if hours:
        parts.append(f"{hours} hour{'s' if hours != 1 else ''}")
    if not parts:
        parts.append(f"{minutes} minute{'s' if minutes != 1 else ''}")
    return sign + ", ".join(parts)


def _phase(world: World) -> dict[str, Any]:
    now = datetime.now(timezone.utc)
    since_last = now - world.last_heartbeat
    interval = timedelta(hours=world.heartbeat_interval_hours)
    remaining = world.number_of_warnings - world.warnings_accrued
    if since_last < interval:
        state = "alive"
        next_action = "warning"
        next_at = world.last_heartbeat + interval
        if remaining <= 0:
            next_action = "passed away"
    elif remaining > 0:
        state = "warning"
        next_action = "warning" if remaining > 1 else "passed away"
        next_at = world.last_heartbeat + interval * (
            world.warnings_accrued + 2
        )
    else:
        state = "passed_away"
        next_action = "—"
        next_at = world.last_heartbeat + interval
    final_at = world.last_heartbeat + interval * (world.number_of_warnings + 1)
    progress = min(since_last.total_seconds() / interval.total_seconds(), 1.0)
    return {
        "state": state,
        "since_last": since_last,
        "since_last_human": _humanize_delta(since_last),
        "interval": interval,
        "next_action": next_action,
        "next_at": next_at,
        "next_in_human": _humanize_delta(next_at - now, short=True),
        "final_at": final_at,
        "final_in_human": _humanize_delta(final_at - now, short=True),
        "progress": progress,
        "remaining": remaining,
        "now": now,
    }


# ---------------------------------------------------------------------------
# Templates. Inline Jinja for the single-file constraint.
# ---------------------------------------------------------------------------


BASE = r"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>{{ page_title }} · Dead Man's Switch</title>
  <link rel="preconnect" href="https://fonts.googleapis.com">
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
  <link href="https://fonts.googleapis.com/css2?family=Newsreader:ital,opsz,wght@0,6..72,300..800;1,6..72,300..800&family=IBM+Plex+Mono:wght@300;400;500;600&display=swap" rel="stylesheet">
  <style>
    :root {
      --bg:        #F3EEE2;
      --bg-tint:   #ECE5D2;
      --bg-warm:   #E9DEC2;
      --ink:       #1B2330;
      --ink-soft:  #4B5363;
      --ink-quiet: #7A7264;
      --hairline:  #C3B9A4;
      --hairline-soft: #D9D0BB;
      --alive:     #455F44;
      --warning:   #97631E;
      --terminal:  #7E2A2A;
      --seal:      #B33522;
      --seal-deep: #802516;
      --serif: "Newsreader", "Iowan Old Style", Georgia, serif;
      --mono:  "IBM Plex Mono", ui-monospace, "SF Mono", Menlo, monospace;
    }
    * { box-sizing: border-box; }
    html, body {
      margin: 0; padding: 0;
      background: var(--bg);
      color: var(--ink);
      font-family: var(--serif);
      font-feature-settings: "kern", "liga", "onum";
      font-variant-numeric: oldstyle-nums;
      -webkit-font-smoothing: antialiased;
      text-rendering: optimizeLegibility;
    }
    body {
      background:
        radial-gradient(1100px 700px at 12% -10%, rgba(177,142,86,0.10), transparent 60%),
        radial-gradient(900px 600px at 100% 100%, rgba(126,42,42,0.06), transparent 65%),
        var(--bg);
      min-height: 100vh;
      display: flex; flex-direction: column;
    }
    /* Subtle paper grain via SVG noise — gives the cream a printed feel */
    body::before {
      content: "";
      position: fixed; inset: 0;
      pointer-events: none;
      background-image: url("data:image/svg+xml;utf8,<svg xmlns='http://www.w3.org/2000/svg' width='240' height='240'><filter id='n'><feTurbulence type='fractalNoise' baseFrequency='0.85' numOctaves='2' stitchTiles='stitch'/><feColorMatrix values='0 0 0 0 0  0 0 0 0 0  0 0 0 0 0  0 0 0 0.06 0'/></filter><rect width='100%' height='100%' filter='url(%23n)'/></svg>");
      mix-blend-mode: multiply;
      opacity: 0.5;
      z-index: 0;
    }
    .page {
      position: relative; z-index: 1;
      width: 100%;
      max-width: 880px;
      margin: 0 auto;
      padding: 56px 64px 96px;
      flex: 1;
      display: flex; flex-direction: column;
    }
    @media (max-width: 720px) {
      .page { padding: 32px 24px 64px; }
    }

    /* ---------------------------------------------------------------- */
    /* Header: a thin printer's rule + 3-column masthead.                */
    /* ---------------------------------------------------------------- */
    .rule {
      border: 0;
      border-top: 1px solid var(--ink);
      margin: 0;
    }
    .rule-soft {
      border-top: 1px solid var(--hairline);
    }
    .rule-double {
      border: 0;
      border-top: 1px solid var(--ink);
      border-bottom: 1px solid var(--ink);
      height: 3px;
    }
    header.masthead {
      display: grid;
      grid-template-columns: 1fr auto 1fr;
      align-items: baseline;
      padding: 16px 0 18px;
      gap: 24px;
    }
    .masthead .wordmark {
      font-family: var(--serif);
      font-weight: 600;
      letter-spacing: 0.18em;
      text-transform: uppercase;
      font-size: 12.5px;
    }
    .masthead .wordmark .dot {
      display: inline-block;
      width: 6px; height: 6px;
      border-radius: 50%;
      background: var(--seal);
      vertical-align: middle;
      margin: -3px 8px 0 0;
      box-shadow: 0 0 0 2px var(--bg), 0 0 0 3px var(--seal-deep);
    }
    .masthead .stamp {
      font-family: var(--mono);
      font-size: 11px;
      letter-spacing: 0.04em;
      color: var(--ink-soft);
      text-align: center;
      white-space: nowrap;
    }
    .masthead nav {
      display: flex;
      justify-content: flex-end;
      gap: 22px;
      font-family: var(--mono);
      font-size: 11px;
      letter-spacing: 0.16em;
      text-transform: uppercase;
    }
    .masthead nav a {
      color: var(--ink-soft);
      text-decoration: none;
      position: relative;
      padding-bottom: 4px;
    }
    .masthead nav a:hover { color: var(--ink); }
    .masthead nav a.is-active {
      color: var(--ink);
    }
    .masthead nav a.is-active::after {
      content: "";
      position: absolute;
      left: 0; right: 0; bottom: -2px;
      height: 1px; background: var(--ink);
    }
    .masthead nav a .num {
      display: inline-block;
      font-variant: normal;
      margin-right: 4px;
      opacity: 0.55;
    }

    /* ---------------------------------------------------------------- */
    /* Section heading, used at top of each view.                       */
    /* ---------------------------------------------------------------- */
    .eyebrow {
      display: flex;
      align-items: baseline;
      justify-content: space-between;
      margin: 56px 0 0;
    }
    .eyebrow .kicker {
      font-family: var(--serif);
      font-style: italic;
      font-weight: 400;
      font-size: 20px;
      letter-spacing: 0.02em;
      color: var(--ink-soft);
    }
    .eyebrow .ornament {
      font-family: var(--serif);
      font-size: 22px;
      color: var(--seal);
      letter-spacing: 0;
    }

    /* ---------------------------------------------------------------- */
    /* Page-load reveal. Vertical hairlines stagger in.                 */
    /* ---------------------------------------------------------------- */
    @keyframes rise {
      0%   { opacity: 0; transform: translateY(10px); }
      100% { opacity: 1; transform: translateY(0);    }
    }
    @keyframes fade {
      0%   { opacity: 0; }
      100% { opacity: 1; }
    }
    .reveal { opacity: 0; animation: rise 700ms cubic-bezier(.22,.61,.36,1) forwards; }
    .reveal-1 { animation-delay:  60ms; }
    .reveal-2 { animation-delay: 140ms; }
    .reveal-3 { animation-delay: 240ms; }
    .reveal-4 { animation-delay: 340ms; }
    .reveal-5 { animation-delay: 460ms; }
    @media (prefers-reduced-motion: reduce) {
      .reveal { opacity: 1; animation: none; }
    }

    /* ---------------------------------------------------------------- */
    /* Footer.                                                          */
    /* ---------------------------------------------------------------- */
    footer.colophon {
      margin-top: auto;
      padding: 22px 0 0;
      display: grid;
      grid-template-columns: 1fr 1fr;
      font-family: var(--mono);
      font-size: 10.5px;
      letter-spacing: 0.06em;
      color: var(--ink-quiet);
      text-transform: uppercase;
    }
    footer.colophon .right { text-align: right; }
    {% block extra_css %}{% endblock %}
  </style>
</head>
<body>
  <div class="page">
    <hr class="rule"/>
    <header class="masthead">
      <div class="wordmark"><span class="dot"></span>Dead Man's Switch</div>
      <div class="stamp">{{ now_stamp }}</div>
      <nav>
        <a href="/"               class="{% if active == 'status' %}is-active{% endif %}"><span class="num">I.</span>Status</a>
        <a href="/heartbeat"      class="{% if active == 'heartbeat' %}is-active{% endif %}"><span class="num">II.</span>Heartbeat</a>
        <a href="/correspondence" class="{% if active == 'correspondence' %}is-active{% endif %}"><span class="num">III.</span>Correspondence</a>
      </nav>
    </header>
    <hr class="rule-double"/>

    {% block body %}{% endblock %}

    <footer class="colophon">
      <div>v2.1.0 · Personal mortality utility</div>
      <div class="right">Localhost · No data leaves this machine</div>
    </footer>
  </div>
  {% block scripts %}{% endblock %}
</body>
</html>
"""


STATUS = r"""{% extends "base.html" %}
{% block extra_css %}
  .verdict {
    margin: 64px 0 56px;
    text-align: center;
    line-height: 1.0;
  }
  .verdict .lede {
    display: block;
    font-family: var(--serif);
    font-style: italic;
    font-weight: 300;
    font-size: clamp(54px, 8vw, 92px);
    letter-spacing: -0.025em;
    line-height: 0.95;
    color: var(--ink);
  }
  .verdict .lede .state {
    font-style: normal;
    font-weight: 500;
    position: relative;
    color: {% if phase.state == 'alive' %}var(--alive){% elif phase.state == 'warning' %}var(--warning){% else %}var(--terminal){% endif %};
  }
  .verdict .lede .state::after {
    content: "";
    position: absolute;
    left: 0; right: 0; bottom: 0.1em;
    height: 0.04em;
    background: currentColor;
    opacity: 0.18;
  }
  .verdict .annot {
    margin-top: 28px;
    font-family: var(--mono);
    font-size: 12px;
    letter-spacing: 0.16em;
    text-transform: uppercase;
    color: var(--ink-soft);
  }
  .verdict .annot .dotsep {
    margin: 0 10px;
    color: var(--hairline);
  }
  .verdict .annot .breath {
    display: inline-block;
    width: 8px; height: 8px;
    margin-right: 10px;
    background: {% if phase.state == 'alive' %}var(--alive){% elif phase.state == 'warning' %}var(--warning){% else %}var(--terminal){% endif %};
    border-radius: 50%;
    vertical-align: middle;
    transform: translateY(-1px);
    animation: pulse 2.6s ease-in-out infinite;
  }
  @keyframes pulse {
    0%, 100% { opacity: 0.45; transform: translateY(-1px) scale(1); }
    50%      { opacity: 1.00; transform: translateY(-1px) scale(1.15); }
  }
  @media (prefers-reduced-motion: reduce) {
    .verdict .annot .breath { animation: none; opacity: 0.85; }
  }

  /* Ledger table — typographic */
  .ledger {
    margin: 56px 0 24px;
    padding: 0;
    border-top: 1px solid var(--hairline);
  }
  .ledger dl {
    display: grid;
    grid-template-columns: 220px 1fr auto;
    column-gap: 32px;
    row-gap: 0;
    margin: 0;
  }
  .ledger dt, .ledger dd {
    padding: 18px 0;
    border-bottom: 1px solid var(--hairline-soft);
    margin: 0;
  }
  .ledger dt {
    font-family: var(--serif);
    font-style: italic;
    font-weight: 400;
    color: var(--ink-soft);
    font-size: 16px;
  }
  .ledger dd {
    font-family: var(--mono);
    font-size: 13px;
    color: var(--ink);
    letter-spacing: -0.005em;
  }
  .ledger dd.tag {
    text-align: right;
    color: var(--ink-quiet);
    font-size: 11.5px;
    letter-spacing: 0.06em;
    text-transform: uppercase;
  }
  .ledger dd .accent { color: var(--seal); }

  /* Cycle bar */
  .cycle {
    margin: 48px 0 0;
  }
  .cycle .label {
    display: flex;
    justify-content: space-between;
    font-family: var(--mono);
    font-size: 10.5px;
    letter-spacing: 0.14em;
    text-transform: uppercase;
    color: var(--ink-quiet);
    margin-bottom: 14px;
  }
  .cycle .track {
    position: relative;
    height: 18px;
    background: transparent;
  }
  .cycle .track::before {
    content: "";
    position: absolute;
    left: 0; right: 0; top: 50%;
    height: 1px;
    background: var(--hairline);
  }
  .cycle .ticks {
    position: absolute; inset: 0;
    display: flex;
    justify-content: space-between;
  }
  .cycle .ticks span {
    width: 1px; background: var(--ink-quiet); opacity: 0.5;
  }
  .cycle .fill {
    position: absolute;
    left: 0; top: 50%;
    height: 1px;
    background: var(--ink);
    width: calc({{ (phase.progress * 100)|round(2) }}% );
    transition: width 600ms ease;
  }
  .cycle .head {
    position: absolute;
    top: 50%;
    left: calc({{ (phase.progress * 100)|round(2) }}% );
    transform: translate(-50%, -50%);
    width: 11px; height: 11px;
    background: var(--bg);
    border: 1.5px solid var(--ink);
    border-radius: 50%;
    box-shadow: inset 0 0 0 2px var(--bg), 0 0 0 4px rgba(27,35,48,0.06);
  }
  .cycle .markers {
    display: flex;
    justify-content: space-between;
    margin-top: 14px;
    font-family: var(--mono);
    font-size: 10.5px;
    letter-spacing: 0.08em;
    color: var(--ink-soft);
  }

  /* Recent history */
  .history {
    margin: 56px 0 0;
  }
  .history h3 {
    font-family: var(--serif);
    font-style: italic;
    font-weight: 400;
    font-size: 16px;
    color: var(--ink-soft);
    margin: 0 0 14px;
  }
  .history ul {
    list-style: none;
    padding: 0;
    margin: 0;
    border-top: 1px solid var(--hairline-soft);
  }
  .history li {
    display: grid;
    grid-template-columns: 110px 1fr auto;
    align-items: baseline;
    gap: 16px;
    padding: 10px 0;
    border-bottom: 1px solid var(--hairline-soft);
    font-family: var(--mono);
    font-size: 12px;
    color: var(--ink-soft);
  }
  .history li .sha { color: var(--ink); }
  .history li .when { font-style: normal; }
  .history li .ago { color: var(--ink-quiet); text-align: right; font-size: 11.5px; }
{% endblock %}

{% block body %}
  <div class="eyebrow reveal reveal-1">
    <span class="kicker">Status</span>
    <span class="ornament">§</span>
  </div>

  <div class="verdict reveal reveal-2">
    <div class="lede">
      You are <span class="state">{{ {'alive':'alive','warning':'warned','passed_away':'past'}[phase.state] }}</span>.
    </div>
    <div class="annot">
      <span class="breath"></span>
      {% if phase.state == 'alive' %}
        Last heartbeat {{ phase.since_last_human }} ago
        <span class="dotsep">·</span>
        Next {{ phase.next_action }} in {{ phase.next_in_human }}
      {% elif phase.state == 'warning' %}
        Interval exceeded · {{ phase.remaining }} warning{{ 's' if phase.remaining != 1 else '' }} remaining
      {% else %}
        Switch has fired · No further action will be taken
      {% endif %}
    </div>
  </div>

  <div class="ledger reveal reveal-3">
    <dl>
      <dt>Last heartbeat</dt>
        <dd>{{ phase.since_last_human }} ago</dd>
        <dd class="tag">{{ world.last_heartbeat_sha[:7] }}</dd>
      <dt>Heartbeat interval</dt>
        <dd>{{ world.heartbeat_interval_hours }} hours <span style="color:var(--ink-quiet)">·  {{ (world.heartbeat_interval_hours / 24)|round(0)|int }} days</span></dd>
        <dd class="tag">configured</dd>
      <dt>Warnings accrued</dt>
        <dd>{{ world.warnings_accrued }} of {{ world.number_of_warnings }}</dd>
        <dd class="tag">ladder</dd>
      <dt>Next event</dt>
        <dd>{{ phase.next_action }} <span style="color:var(--ink-quiet)">— in {{ phase.next_in_human }}</span></dd>
        <dd class="tag">scheduled</dd>
      <dt>Final event</dt>
        <dd>passed away <span style="color:var(--ink-quiet)">— in {{ phase.final_in_human }}</span></dd>
        <dd class="tag">terminal</dd>
      <dt>Repository</dt>
        <dd>{{ world.repo }} <span style="color:var(--ink-quiet)">·  {{ world.branch }}</span></dd>
        <dd class="tag">origin</dd>
    </dl>
  </div>

  <div class="cycle reveal reveal-4">
    <div class="label"><span>Cycle</span><span>{{ (phase.progress * 100)|round(0)|int }}% elapsed</span></div>
    <div class="track">
      <div class="ticks">
        <span></span><span></span><span></span><span></span><span></span><span></span><span></span><span></span>
      </div>
      <div class="fill"></div>
      <div class="head"></div>
    </div>
    <div class="markers">
      <span>↳ heartbeat</span>
      <span>warning →</span>
      <span>final →</span>
    </div>
  </div>

  <div class="history reveal reveal-5">
    <h3>Recent commits</h3>
    <ul>
      {% for h in world.history %}
      <li>
        <span class="sha">{{ h.sha }}</span>
        <span class="when">{{ h.kind }}</span>
        <span class="ago">{{ humanize(now - h.when) }} ago</span>
      </li>
      {% endfor %}
    </ul>
  </div>
{% endblock %}
"""


HEARTBEAT = r"""{% extends "base.html" %}
{% block extra_css %}
  .ceremony {
    margin: 96px auto 0;
    max-width: 560px;
    text-align: center;
  }
  .ceremony h1 {
    font-family: var(--serif);
    font-style: italic;
    font-weight: 300;
    font-size: clamp(40px, 5.6vw, 60px);
    letter-spacing: -0.015em;
    line-height: 1.05;
    margin: 0 0 18px;
  }
  .ceremony .blurb {
    font-family: var(--serif);
    font-size: 17px;
    line-height: 1.55;
    color: var(--ink-soft);
    margin: 0 auto 56px;
    max-width: 440px;
  }
  .ceremony .blurb em {
    color: var(--ink);
    font-style: italic;
  }
  .receipt {
    text-align: left;
    margin: 0 auto 56px;
    padding: 26px 28px;
    background:
      linear-gradient(180deg, rgba(255,255,255,0.5), rgba(255,255,255,0)),
      var(--bg-tint);
    border: 1px solid var(--hairline);
    border-radius: 2px;
    position: relative;
    box-shadow: 0 1px 0 rgba(27,35,48,0.04);
  }
  .receipt::before {
    content: "Pending";
    position: absolute;
    top: -10px; left: 22px;
    background: var(--bg);
    padding: 0 8px;
    font-family: var(--mono);
    font-size: 10px;
    letter-spacing: 0.18em;
    text-transform: uppercase;
    color: var(--ink-soft);
  }
  .receipt dl {
    display: grid;
    grid-template-columns: 120px 1fr;
    column-gap: 16px;
    row-gap: 12px;
    margin: 0;
    font-family: var(--mono);
    font-size: 12.5px;
  }
  .receipt dt {
    color: var(--ink-quiet);
    text-transform: uppercase;
    letter-spacing: 0.08em;
    font-size: 11px;
  }
  .receipt dd {
    margin: 0;
    color: var(--ink);
  }
  .seal-button {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    background: var(--seal);
    color: #F7EFE0;
    border: none;
    border-radius: 2px;
    padding: 22px 56px;
    font-family: var(--serif);
    font-weight: 500;
    letter-spacing: 0.32em;
    text-transform: uppercase;
    font-size: 14px;
    cursor: pointer;
    position: relative;
    transition: transform 120ms ease, box-shadow 120ms ease, background 120ms ease;
    box-shadow:
      0 1px 0 rgba(255,255,255,0.18) inset,
      0 2px 0 var(--seal-deep),
      0 6px 22px rgba(126,42,42,0.20);
    text-shadow: 0 1px 0 rgba(60,15,8,0.4);
  }
  .seal-button:hover {
    background: #C24230;
    transform: translateY(-1px);
    box-shadow:
      0 1px 0 rgba(255,255,255,0.20) inset,
      0 3px 0 var(--seal-deep),
      0 10px 28px rgba(126,42,42,0.30);
  }
  .seal-button:active {
    transform: translateY(1px);
    box-shadow:
      0 1px 0 rgba(255,255,255,0.18) inset,
      0 1px 0 var(--seal-deep);
  }
  .seal-button .glyph {
    font-style: italic;
    font-weight: 400;
    letter-spacing: 0;
    margin-right: 14px;
    font-size: 18px;
    opacity: 0.85;
  }
  .ceremony .escape {
    margin-top: 32px;
    font-family: var(--mono);
    font-size: 11.5px;
    letter-spacing: 0.12em;
    text-transform: uppercase;
    color: var(--ink-quiet);
  }
  .ceremony .escape a {
    color: var(--ink-soft);
    text-decoration: none;
    border-bottom: 1px solid var(--hairline);
    padding-bottom: 2px;
  }
  .ceremony .escape a:hover { color: var(--ink); border-color: var(--ink); }

  /* Confirmation modal */
  .modal-backdrop {
    position: fixed; inset: 0;
    background: rgba(243,238,226,0.78);
    backdrop-filter: blur(4px) saturate(0.9);
    -webkit-backdrop-filter: blur(4px) saturate(0.9);
    z-index: 10;
    display: none;
    align-items: center;
    justify-content: center;
    animation: fade 200ms ease forwards;
  }
  .modal-backdrop.is-open { display: flex; }
  .modal {
    width: min(520px, calc(100vw - 48px));
    background: var(--bg);
    border: 1px solid var(--ink);
    box-shadow: 0 14px 40px rgba(27,35,48,0.18), 0 2px 8px rgba(27,35,48,0.08);
    padding: 36px 40px 28px;
    position: relative;
  }
  .modal::before, .modal::after {
    content: "";
    position: absolute;
    left: 18px; right: 18px;
    height: 1px;
    background: var(--ink);
  }
  .modal::before { top: 10px; }
  .modal::after  { bottom: 10px; }
  .modal h2 {
    margin: 0 0 14px;
    font-family: var(--serif);
    font-style: italic;
    font-weight: 400;
    font-size: 24px;
    color: var(--ink);
  }
  .modal p {
    margin: 0 0 24px;
    font-family: var(--serif);
    font-size: 15px;
    line-height: 1.55;
    color: var(--ink-soft);
  }
  .modal p code {
    font-family: var(--mono);
    background: var(--bg-tint);
    padding: 1px 6px;
    border-radius: 2px;
    color: var(--ink);
  }
  .modal .actions {
    display: flex;
    justify-content: flex-end;
    gap: 12px;
  }
  .modal button {
    cursor: pointer;
    font-family: var(--mono);
    font-size: 11.5px;
    letter-spacing: 0.14em;
    text-transform: uppercase;
    padding: 11px 18px;
    border-radius: 2px;
  }
  .modal button.cancel {
    background: transparent;
    border: 1px solid var(--hairline);
    color: var(--ink-soft);
  }
  .modal button.cancel:hover { border-color: var(--ink); color: var(--ink); }
  .modal button.commit {
    background: var(--seal);
    color: #F7EFE0;
    border: 1px solid var(--seal-deep);
  }
  .modal button.commit:hover { background: #C24230; }
{% endblock %}

{% block body %}
  <div class="eyebrow reveal reveal-1">
    <span class="kicker">Heartbeat</span>
    <span class="ornament">§</span>
  </div>

  <section class="ceremony">
    <h1 class="reveal reveal-2">Confirm your continuation.</h1>
    <p class="blurb reveal reveal-2">
      This pushes an empty commit to your repository so the workflow
      knows you are <em>still here</em>. It resets the warning ladder
      to zero.
    </p>

    <div class="receipt reveal reveal-3">
      <dl>
        <dt>Action</dt>     <dd>Empty commit</dd>
        <dt>Author</dt>     <dd>{{ world.author_name }} &lt;{{ world.author_email }}&gt;</dd>
        <dt>Message</dt>    <dd>heartbeat</dd>
        <dt>Repository</dt> <dd>{{ world.repo }}</dd>
        <dt>Branch</dt>     <dd>{{ world.branch }}</dd>
      </dl>
    </div>

    <form method="post" action="/heartbeat" id="hbForm" class="reveal reveal-4">
      <button type="button" id="hbOpen" class="seal-button">
        <span class="glyph">⌖</span> Mark me alive
      </button>
    </form>

    <div class="escape reveal reveal-5">
      <a href="/">↩ Return to status without committing</a>
    </div>
  </section>

  <div class="modal-backdrop" id="hbModal" role="dialog" aria-modal="true" aria-labelledby="hbTitle">
    <div class="modal">
      <h2 id="hbTitle">Push a heartbeat?</h2>
      <p>
        About to write an empty commit titled <code>heartbeat</code>
        to <code>{{ world.repo }}</code> on <code>{{ world.branch }}</code>.
        This is a real action — the warning ladder will reset to zero
        and the cron will treat you as alive on its next run.
      </p>
      <div class="actions">
        <button type="button" class="cancel" id="hbCancel">Not yet</button>
        <button type="button" class="commit" id="hbCommit">Commit &amp; push</button>
      </div>
    </div>
  </div>
{% endblock %}

{% block scripts %}
<script>
  (function () {
    const modal  = document.getElementById('hbModal');
    const form   = document.getElementById('hbForm');
    document.getElementById('hbOpen').addEventListener('click', () => modal.classList.add('is-open'));
    document.getElementById('hbCancel').addEventListener('click', () => modal.classList.remove('is-open'));
    document.getElementById('hbCommit').addEventListener('click', () => form.submit());
    modal.addEventListener('click', (e) => { if (e.target === modal) modal.classList.remove('is-open'); });
    document.addEventListener('keydown', (e) => { if (e.key === 'Escape') modal.classList.remove('is-open'); });
  })();
</script>
{% endblock %}
"""


CORRESPONDENCE = r"""{% extends "base.html" %}
{% block extra_css %}
  .preamble {
    margin: 56px auto 32px;
    max-width: 580px;
    text-align: left;
    font-family: var(--serif);
    font-size: 16.5px;
    line-height: 1.6;
    color: var(--ink-soft);
  }
  .preamble em { color: var(--ink); }

  .files {
    margin: 24px 0 0;
    padding: 0;
    list-style: none;
    border-top: 1px solid var(--hairline);
  }
  .file {
    display: grid;
    grid-template-columns: 1fr auto;
    gap: 24px;
    align-items: baseline;
    padding: 22px 0;
    border-bottom: 1px solid var(--hairline-soft);
  }
  .file .meta { display: flex; flex-direction: column; gap: 8px; }
  .file .title {
    font-family: var(--serif);
    font-style: italic;
    font-weight: 400;
    font-size: 22px;
    color: var(--ink);
    line-height: 1.15;
  }
  .file .title .filename {
    font-family: var(--mono);
    font-style: normal;
    font-weight: 400;
    font-size: 12px;
    color: var(--ink-quiet);
    letter-spacing: 0.04em;
    margin-left: 12px;
    text-transform: uppercase;
  }
  .file .recipients {
    font-family: var(--mono);
    font-size: 12.5px;
    color: var(--ink-soft);
    letter-spacing: -0.005em;
  }
  .file .recipients .lbl {
    display: inline-block;
    width: 30px;
    color: var(--ink-quiet);
    text-transform: uppercase;
    letter-spacing: 0.12em;
    font-size: 10px;
  }
  .file .stats {
    font-family: var(--mono);
    font-size: 10.5px;
    color: var(--ink-quiet);
    text-transform: uppercase;
    letter-spacing: 0.12em;
    text-align: right;
    line-height: 1.6;
  }
  .file .stats .word { color: var(--ink-soft); }
  .file .actions {
    grid-column: 1 / -1;
    margin-top: 8px;
  }
  .file .actions a {
    font-family: var(--mono);
    font-size: 11px;
    letter-spacing: 0.16em;
    text-transform: uppercase;
    color: var(--ink-soft);
    text-decoration: none;
    margin-right: 22px;
    border-bottom: 1px solid var(--hairline);
    padding-bottom: 2px;
  }
  .file .actions a:hover { color: var(--ink); border-color: var(--ink); }
  .file.is-editing { background: var(--bg-tint); margin: 0 -24px; padding: 22px 24px; }

  .editor {
    grid-column: 1 / -1;
    margin-top: 18px;
    border: 1px solid var(--hairline);
    background: #FAF5E9;
    padding: 0;
  }
  .editor .row {
    display: grid;
    grid-template-columns: 80px 1fr;
    border-bottom: 1px solid var(--hairline-soft);
  }
  .editor .row label {
    padding: 12px 14px;
    background: var(--bg-warm);
    font-family: var(--mono);
    font-size: 10.5px;
    text-transform: uppercase;
    letter-spacing: 0.12em;
    color: var(--ink-soft);
    border-right: 1px solid var(--hairline-soft);
    align-self: stretch;
    display: flex; align-items: center;
  }
  .editor .row input, .editor .row textarea {
    width: 100%;
    background: transparent;
    border: none;
    outline: none;
    padding: 12px 14px;
    font-family: var(--mono);
    font-size: 13px;
    color: var(--ink);
    resize: vertical;
  }
  .editor .row textarea {
    min-height: 240px;
    font-family: var(--serif);
    font-size: 15px;
    line-height: 1.55;
  }
  .editor .row input:focus, .editor .row textarea:focus {
    background: rgba(255,255,255,0.5);
  }
  .editor .toolbar {
    display: flex;
    justify-content: flex-end;
    align-items: center;
    padding: 14px 14px;
    gap: 12px;
    background: var(--bg-tint);
  }
  .editor .toolbar .hint {
    flex: 1;
    font-family: var(--mono);
    font-size: 10.5px;
    color: var(--ink-quiet);
    text-transform: uppercase;
    letter-spacing: 0.12em;
  }
  .editor .toolbar button {
    cursor: pointer;
    border: 1px solid var(--hairline);
    background: transparent;
    color: var(--ink-soft);
    font-family: var(--mono);
    font-size: 11px;
    letter-spacing: 0.14em;
    text-transform: uppercase;
    padding: 10px 16px;
    border-radius: 2px;
  }
  .editor .toolbar button:hover { color: var(--ink); border-color: var(--ink); }
  .editor .toolbar button.save {
    background: var(--ink);
    color: #F2EDE3;
    border-color: var(--ink);
  }
  .editor .toolbar button.save:hover { background: #2A3445; }
{% endblock %}

{% block body %}
  <div class="eyebrow reveal reveal-1">
    <span class="kicker">Correspondence</span>
    <span class="ornament">§</span>
  </div>

  <p class="preamble reveal reveal-2">
    Letters that will be delivered when the switch fires. Each one is
    a plain text file under <em>emails/</em>. Edits are committed
    individually, with a message naming the file.
  </p>

  <ul class="files reveal reveal-3">
    {% for t in world.templates %}
    {% set is_edit = editing == t.name %}
    <li class="file {% if is_edit %}is-editing{% endif %}">
      <div class="meta">
        <div class="title">{{ t.subject }}<span class="filename">{{ t.name }}</span></div>
        <div class="recipients">
          <span class="lbl">To</span> {{ t.to }}
        </div>
      </div>
      <div class="stats">
        {{ t.body.split('\n')|length }} lines<br>
        <span class="word">{{ t.body|length }} chars</span><br>
        updated {{ humanize(now - t.updated) }} ago
      </div>
      <div class="actions">
        {% if is_edit %}
          <a href="/correspondence">Close</a>
        {% else %}
          <a href="/correspondence?edit={{ t.name }}">Edit</a>
        {% endif %}
      </div>

      {% if is_edit %}
      <form method="post" action="/correspondence/save" class="editor">
        <input type="hidden" name="name" value="{{ t.name }}">
        <div class="row">
          <label for="to_{{ loop.index }}">To</label>
          <input id="to_{{ loop.index }}" name="to" value="{{ t.to }}">
        </div>
        <div class="row">
          <label for="subject_{{ loop.index }}">Subject</label>
          <input id="subject_{{ loop.index }}" name="subject" value="{{ t.subject }}">
        </div>
        <div class="row">
          <label for="body_{{ loop.index }}">Body</label>
          <textarea id="body_{{ loop.index }}" name="body">{{ t.body }}</textarea>
        </div>
        <div class="toolbar">
          <div class="hint">Saving will commit and push as &quot;update {{ t.name }}&quot;</div>
          <button type="button" onclick="window.location='/correspondence'">Discard</button>
          <button type="submit" class="save">Save &amp; push</button>
        </div>
      </form>
      {% endif %}
    </li>
    {% endfor %}
  </ul>
{% endblock %}
"""


# ---------------------------------------------------------------------------
# Render setup
# ---------------------------------------------------------------------------

env = Environment(
    loader=DictLoader({
        "base.html": BASE,
        "status.html": STATUS,
        "heartbeat.html": HEARTBEAT,
        "correspondence.html": CORRESPONDENCE,
    }),
    autoescape=True,
    trim_blocks=False,
    lstrip_blocks=False,
)


def _render(name: str, **ctx: Any) -> HTMLResponse:
    now = datetime.now(timezone.utc)
    ctx.setdefault("now", now)
    ctx.setdefault(
        "now_stamp",
        f"{now.strftime('%Y.%m.%d')}  ·  {now.strftime('%H:%M')} UTC",
    )
    ctx.setdefault("humanize", _humanize_delta)
    ctx.setdefault("world", WORLD)
    ctx.setdefault("phase", _phase(WORLD))
    return HTMLResponse(env.get_template(name).render(**ctx))


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

app = FastAPI(title="Dead Man's Switch — Frontend")


@app.get("/", response_class=HTMLResponse)
def view_status(request: Request) -> HTMLResponse:
    return _render("status.html", active="status", page_title="Status")


@app.get("/heartbeat", response_class=HTMLResponse)
def view_heartbeat(request: Request) -> HTMLResponse:
    return _render(
        "heartbeat.html", active="heartbeat", page_title="Heartbeat"
    )


@app.post("/heartbeat")
def post_heartbeat() -> RedirectResponse:
    # Mock: reset the counters as if a real commit landed.
    now = datetime.now(timezone.utc)
    WORLD.last_heartbeat = now
    WORLD.warnings_accrued = 0
    new_sha = f"{int(now.timestamp()):x}"[:7]
    WORLD.last_heartbeat_sha = new_sha + "abcdef0"
    WORLD.history.insert(0, {"sha": new_sha, "when": now, "kind": "heartbeat"})
    return RedirectResponse("/", status_code=303)


@app.get("/correspondence", response_class=HTMLResponse)
def view_correspondence(request: Request, edit: str | None = None) -> HTMLResponse:
    return _render(
        "correspondence.html",
        active="correspondence",
        page_title="Correspondence",
        editing=edit,
    )


@app.post("/correspondence/save")
def save_correspondence(
    name: str = Form(...),
    to: str = Form(...),
    subject: str = Form(...),
    body: str = Form(...),
) -> RedirectResponse:
    for i, t in enumerate(WORLD.templates):
        if t.name == name:
            WORLD.templates[i] = replace(
                t,
                to=to,
                subject=subject,
                body=body,
                updated=datetime.now(timezone.utc),
            )
            break
    return RedirectResponse("/correspondence", status_code=303)
