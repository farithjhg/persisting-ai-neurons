"""Simulated customers: an agent sits down, scans the table's QR code and dines.

A customer agent has a persona (allergies, tastes, how decisive, how the food
lands) and a mind that decides its next action from what the waiter says:

    say  "<text>"   speak to the waiter
    wait <minutes>  stay quiet: browsing the menu, chatting, eating. A proactive
                    waiter will come over on its own, as a real one would.
    leave           done (after paying)

Minds:
- ScriptedMind  deterministic and offline; reproducible for tests and demos.
- LLMMind       Claude role-plays the persona, for realistic and varied guests
                (needs the Anthropic SDK and credentials).

Channels (how the customer reaches the waiter):
- InProcessChannel  the waiter runs in this process on a simulated clock, so an
                    hour-long dinner takes a second.
- HttpChannel       a real HTTP client, exactly like the phone that scanned the
                    QR code. Run the server with --speed to compress time.
"""

import json
import re
import time
import urllib.parse
import urllib.request
from dataclasses import dataclass, field

from .proactive import tick

MODEL = "claude-opus-5-5"
FALLBACK_BETA = "server-side-fallback-2026-07-01"


@dataclass
class Persona:
    name: str
    description: str               # for the LLM mind
    allergies: list = field(default_factory=list)   # allergen names, e.g. ["nuts"]
    drink: str = "Cola"
    starter: str = None
    main: str = "Ribeye Steak"
    dessert: str = None
    takes_wine: bool = False       # accepts a wine pairing with the main
    decisive: bool = True          # if False, goes quiet before choosing, so the waiter helps
    verdict: str = "positive"      # how the food lands: positive | negative
    asks: list = field(default_factory=list)   # questions to ask along the way


PERSONAS = {
    "regular": Persona(
        "regular", "A relaxed regular who knows what they like: a cold beer, a steak, a glass of red with it.",
        drink="Estrella", main="Ribeye Steak", takes_wine=True, dessert="Lemon Sorbet"),
    "nut_allergy": Persona(
        "nut_allergy", "A careful diner with a serious nut allergy who checks every dish before ordering.",
        allergies=["nuts"], drink="Sparkling Water", starter="Garlic Prawns", main="Grilled Salmon",
        dessert="Lemon Sorbet", asks=["Does the chocolate brownie contain nuts?"]),
    "indecisive": Persona(
        "indecisive", "A first-time visitor who takes ages to choose and is happy to follow the waiter's advice.",
        drink="Cava", main="Mushroom Risotto", decisive=False, takes_wine=True, dessert="Chocolate Brownie"),
    "unhappy": Persona(
        "unhappy", "A guest in a hurry whose steak arrives a bit cold; polite but honest about it.",
        drink="Cola", main="Ribeye Steak", verdict="negative"),
}


@dataclass
class Action:
    kind: str          # say | wait | leave
    text: str = ""
    minutes: int = 0


# ----------------------------------------------------------------------------- minds

class ScriptedMind:
    """Reacts to the waiter the way the persona would, with no randomness."""

    def __init__(self, persona):
        self.p = persona
        self.waited = set()      # moments where an indecisive guest already went quiet
        self.asked = []
        self.refills = 0
        self.declined_wine = False
        self.quiet = 0           # minutes since the waiter last said anything

    def _hesitate(self, moment):
        if not self.p.decisive and moment not in self.waited:
            self.waited.add(moment)
            return Action("wait", minutes=5)
        return None

    def next(self, said):
        """``said``: the waiter's latest messages (texts). Returns the next Action."""
        if said:
            self.quiet = 0
        action = self._react(said)
        if action.kind == "wait":
            self.quiet += action.minutes
        return action

    def _react(self, said):
        if not said:
            if self.quiet >= 45:  # ignored for too long: wave the waiter over
                return Action("say", "Excuse me, could I get the bill, please?", minutes=0)
            return Action("wait", minutes=5)
        t = said[-1].lower()
        if "payment of" in t:
            return Action("leave")
        if "here is your bill" in t:
            return Action("say", "I'll pay by card, thanks.")
        if "which allergy" in t:
            return Action("say", ", ".join(self.p.allergies).capitalize() or "Sorry, no allergies after all.")
        if "allergies" in t and ("does anyone" in t or "let me know" in t):
            wait = self._hesitate("allergies")
            if wait:
                return wait
            if self.p.allergies:
                return Action("say", f"Yes, I'm allergic to {' and '.join(self.p.allergies)}.")
            return Action("say", "No allergies, thanks.")
        if "can i get you another" in t:
            self.refills += 1
            return Action("say", "Yes please, that would be lovely." if self.refills == 1 else "No thanks, I'm fine.")
        if "how is the" in t:
            if self.p.verdict == "negative":
                return Action("say", f"To be honest, the {self.p.main.lower()} is a bit cold.")
            return Action("say", "It's delicious, thank you!")
        if "so sorry" in t or "glad you're enjoying" in t or "out to you shortly" in t \
                or "with you shortly" in t:
            return Action("wait", minutes=40)  # waiting for food, or eating
        if "may i suggest" in t or "shall i bring you one" in t:
            return self._on_suggestion(t)
        if "bring the bill" in t:
            return Action("say", "Just the bill, please.")
        if "dessert" in t:
            if not self.p.dessert:
                return Action("say", "No dessert for me, thanks.")
            for q in self.p.asks:
                if "brownie" in q.lower() and q not in self.asked:
                    self.asked.append(q)
                    return Action("say", q)
            return Action("say", f"I'll have the {self.p.dessert}, please.")
        if "starter" in t:
            wait = self._hesitate("starter")
            if wait:
                return wait
            return Action("say", f"We'll start with the {self.p.starter}, please." if self.p.starter
                          else "No starter, thanks.")
        if "main course" in t:
            wait = self._hesitate("main")
            if wait:
                return wait
            return Action("say", f"I'll have the {self.p.main}, please.")
        if "to drink" in t:
            wait = self._hesitate("drink")
            if wait:
                return wait
            article = "An" if self.p.drink[0].lower() in "aeiou" else "A"
            return Action("say", f"{article} {self.p.drink}, please.")
        if "take your time" in t or "joined your table" in t or "of course" in t:
            return Action("wait", minutes=5)
        if "instead?" in t:  # a safe alternative after an allergen answer
            return Action("say", "Yes please, I'll have that instead.")
        if "contains" in t or "does not contain" in t:
            return Action("wait", minutes=2)
        return Action("wait", minutes=10)

    def _on_suggestion(self, t):
        name = (re.search(r"(?:suggest|suggestion,) the ([^(?.]+?)(?: \(| is |\?|\.)", t) or [None, ""])[1]
        if "pairs" in t or "favourite with guests who order" in t or "goes nicely" in t:
            if self.p.takes_wine and not self.declined_wine:
                return Action("say", "Yes please, that sounds perfect.")
            self.declined_wine = True
            return Action("say", "No thanks, I'm happy with what I have.")
        if "instead" in t:  # alternative after an allergy refusal
            return Action("say", "Yes please, I'll have that instead.")
        if not self.p.decisive:
            return Action("say", "Yes please, let's do that.")
        mine = [x.lower() for x in (self.p.drink, self.p.starter or "", self.p.main, self.p.dessert or "")]
        if name and any(name.strip() in m or m in name for m in mine if m):
            return Action("say", "Yes please.")
        return Action("say", "No thanks, I know what I'd like.")


class LLMMind:
    """Claude plays the persona. Each turn it sees the whole conversation so far."""

    SYSTEM = """You are role-playing a guest at a restaurant, talking to its virtual waiter on your phone
after scanning the QR code on your table. Stay in character:

{description}
Allergies: {allergies}.

Behave like a real guest: short, natural messages; answer the waiter's questions; you may ask about
dishes, ingredients or allergens. Sometimes you go quiet for a few minutes (choosing, chatting, eating):
use the "wait" action for that, with how many minutes. While your food is coming and while you eat,
wait instead of talking. When the bill arrives, pay. After paying, leave."""

    SCHEMA = {
        "type": "object",
        "properties": {
            "action": {"type": "string", "enum": ["say", "wait", "leave"]},
            "text": {"type": "string"},
            "minutes": {"type": "integer"},
        },
        "required": ["action", "text", "minutes"],
        "additionalProperties": False,
    }

    def __init__(self, persona, client=None, model=MODEL):
        self.p = persona
        self.model = model
        if client is None:
            from .llm import make_client
            client = make_client()
        self.client = client
        self.history = []

    def observe(self, speaker, text):
        self.history.append((speaker, text))

    def request(self):
        transcript = "\n".join(f"{'You' if s == 'customer' else 'Waiter'}: {t}" for s, t in self.history)
        return {
            "model": self.model,
            "max_tokens": 2048,
            "betas": [FALLBACK_BETA],
            "fallbacks": "default",
            "system": [{"type": "text", "cache_control": {"type": "ephemeral"},
                        "text": self.SYSTEM.format(description=self.p.description,
                                                   allergies=", ".join(self.p.allergies) or "none")}],
            "output_config": {"effort": "low", "format": {"type": "json_schema", "schema": self.SCHEMA}},
            "messages": [{"role": "user", "content": f"Conversation so far:\n{transcript}\n\nWhat do you do next?"}],
        }

    def next(self, said):
        response = self.client.beta.messages.create(**self.request())
        if response.stop_reason in ("refusal", "max_tokens"):
            raise RuntimeError(f"customer model stopped: {response.stop_reason}")
        data = json.loads(next(b.text for b in response.content if b.type == "text"))
        if data["action"] not in ("say", "wait", "leave"):
            raise ValueError(f"unknown action {data['action']!r}")
        if data["action"] == "say" and not data["text"].strip():
            return Action("wait", minutes=2)
        return Action(data["action"], data["text"].strip(), max(1, min(45, int(data["minutes"] or 1))))


# -------------------------------------------------------------------------- channels

class InProcessChannel:
    """The waiter in this process, on a simulated clock (``clock.now`` in seconds)."""

    def __init__(self, waiter, clock):
        self.w, self.clock = waiter, clock
        self.vid, self.turn = None, 0

    def minute(self):
        return self.clock.now / 60

    def _new(self):
        msgs = self.w.messages_after(self.vid, self.turn)
        if msgs:
            self.turn = msgs[-1]["turn"]
        return [m for m in msgs if m["speaker"] == "waiter"]

    def scan(self, qr_url):
        token = urllib.parse.urlparse(qr_url).path.rsplit("/", 1)[-1]
        self.vid = self.w.scan(token).visit_id
        return self._new()

    def say(self, text):
        self.clock.now += 30  # it takes a moment to type
        self.w.handle(self.vid, text)
        return self._new()

    def wait(self, minutes):
        for _ in range(minutes):
            self.clock.now += 60
            if tick(self.w, self.vid):
                break  # the waiter came over; the guest responds
        return self._new()

    @property
    def closed(self):
        return self.w.g.node(self.vid).props["status"] == "closed"


class HttpChannel:
    """A phone talking to the waiter's HTTP API. ``speed`` must match the server's --speed."""

    def __init__(self, speed=1.0, poll=0.2):
        self.speed, self.poll = speed, poll
        self.base = self.vid = None
        self.turn = 0
        self.started = time.time()

    def minute(self):
        return (time.time() - self.started) * self.speed / 60

    def _call(self, method, url, body=None):
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(url, data=data, method=method, headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=30) as resp:
            return json.loads(resp.read())

    def _new(self):
        msgs = self._call("GET", f"{self.base}/visits/{self.vid}/messages?after={self.turn}")["messages"]
        if msgs:
            self.turn = msgs[-1]["turn"]
        return [m for m in msgs if m["speaker"] == "waiter"]

    def scan(self, qr_url):
        parts = urllib.parse.urlparse(qr_url)
        self.base = f"{parts.scheme}://{parts.netloc}"
        self.vid = self._call("GET", qr_url)["visit_id"]
        return self._new()

    def say(self, text):
        self._call("POST", f"{self.base}/visits/{self.vid}/messages", {"text": text})
        return self._new()

    def wait(self, minutes):
        deadline = time.time() + minutes * 60 / self.speed
        while time.time() < deadline:
            msgs = self._new()
            if msgs:
                return msgs
            time.sleep(self.poll)
        return []

    @property
    def closed(self):
        return self._call("GET", f"{self.base}/visits/{self.vid}")["status"] == "closed"


# ---------------------------------------------------------------------------- runner

def dine(mind, channel, qr_url, max_steps=80, log=print):
    """One customer's whole visit. Returns the transcript as (minute, speaker, text)."""
    start = channel.minute()
    transcript = []

    def record(speaker, text):
        transcript.append((round(channel.minute() - start, 1), speaker, text))
        if hasattr(mind, "observe"):
            mind.observe(speaker, text)
        if log:
            log(f"[{transcript[-1][0]:5.1f} min] {speaker.upper():8}: {text}")

    if log:
        log(f"(scans the QR code: {qr_url})")
    said = [m["text"] for m in channel.scan(qr_url)]
    for text in said:
        record("waiter", text)
    for _ in range(max_steps):
        action = mind.next(said)
        if action.kind == "leave" or channel.closed:
            break
        if action.kind == "say" and action.text.lower().startswith("excuse me"):
            transcript.append((round(channel.minute() - start, 1), "event", "customer had to call the waiter"))
        if action.kind == "say":
            record("customer", action.text)
            said = [m["text"] for m in channel.say(action.text)]
        else:
            if log:
                log(f"[{channel.minute() - start:5.1f} min] {'':8}  ... (customer is quiet for {action.minutes} min)")
            said = [m["text"] for m in channel.wait(action.minutes)]
        for text in said:
            record("waiter", text)
    return transcript
