"""Demonstrate learning through HTTP only, against a dedicated empty Brain.

Start run-brain.ps1 -BrainName demo-support -Port 8001 (or its Bash equivalent),
then run python demo-brain-server.py. Feedback is scripted, not produced by an LLM.
"""

import argparse
import http.client
import json
import math
import os
from pathlib import Path
import sys
import time
from urllib.parse import quote, urlsplit
from uuid import uuid4


BASE_URL = "http://127.0.0.1:8001"
BRAIN_NAME = "demo-support"
ITERATIONS = 5
TIMEOUT = 10.0
SCENARIO = {
    "name": "technical-support",
    "issue": "issue:slow-sync",
    "initial_solution": "solution:restart-app",
    "successful_solution": "solution:rebuild-cache",
    "restriction": "environment:offline",
    "facts": [
        {"id": "issue:slow-sync", "type": "issue", "props": {"name": "Application sync is slow"}},
        {"id": "solution:restart-app", "type": "solution", "props": {"name": "Restart the application"}},
        {"id": "solution:rebuild-cache", "type": "solution", "props": {"name": "Rebuild cache from the service"}},
        {"id": "environment:offline", "type": "environment", "props": {"name": "No network connection"}},
    ],
    "priors": [
        {"item": "solution:restart-app", "prior": 1.0},
        {"item": "solution:rebuild-cache", "prior": 0.2},
    ],
    "relation": "helps_with",
    "accepted_delta": 0.2,
    "rejected_delta": -0.1,
}


class DemoError(Exception):
    pass


def require(condition, message):
    if not condition:
        raise DemoError(message)


def segment(value):
    return quote(value, safe="")


class DemoClient:
    def __init__(self, base_url, brain, token, admin_token, timeout=TIMEOUT, verbose=False):
        self.url = urlsplit(base_url)
        require(self.url.scheme in ("http", "https") and self.url.hostname and
                not self.url.username and not self.url.password and not self.url.query and
                not self.url.fragment and self.url.path in ("", "/"),
                "The URL must be an HTTP(S) origin without credentials, a path, query or fragment.")
        require(math.isfinite(timeout) and timeout > 0, "Timeout must be finite and positive.")
        require(token and admin_token and token != admin_token, "Set two distinct Brain and admin tokens.")
        require(all(value.isascii() and value.isprintable() and value == value.strip()
                for value in (token, admin_token)), "Tokens must be printable ASCII without surrounding spaces.")
        self.prefix = "/v1/brains/" + segment(brain)
        self.token, self.admin_token = token, admin_token
        self.timeout, self.verbose = timeout, verbose

    def request(self, method, route, body=None, admin=False, expected=200, key=None):
        connection_type = http.client.HTTPSConnection if self.url.scheme == "https" else http.client.HTTPConnection
        connection = connection_type(self.url.hostname, self.url.port, timeout=self.timeout)
        headers = {"Authorization": "Bearer " + (self.admin_token if admin else self.token)}
        if key:
            headers["Idempotency-Key"] = key
        data = None
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        started = time.perf_counter()
        try:
            connection.request(method, route, body=data, headers=headers)
            response = connection.getresponse()
            payload = json.loads(response.read())
        finally:
            connection.close()
        print(f"  {method:<6} {route} -> {response.status} ({(time.perf_counter() - started) * 1000:.0f} ms)")
        if self.verbose:
            if body is not None:
                print("    request: " + json.dumps(body, sort_keys=True))
            print("    response: " + json.dumps(payload, sort_keys=True))
        require(response.status == expected,
                f"{method} {route}: expected {expected}, got {response.status} ({payload.get('code', 'unknown')}).")
        return payload

    def open_episode(self, phase):
        episode = self.request("POST", self.prefix + "/episodes", {
            "kind": "support", "context": {"scenario": SCENARIO["name"], "phase": phase, "feedback": "scripted"},
        }, expected=201)
        return self.prefix + "/episodes/" + segment(episode["id"])

    def write(self, episode, operation, body, expected=200):
        return self.request("POST", episode + "/" + operation, body, expected=expected, key=uuid4().hex)


def show_ranking(result):
    print(f"    {'Candidate':<30} {'Prior':>8} {'Learned':>8} {'Score':>8}")
    for candidate in result["ranked"]:
        print(f"    {candidate['item']:<30} {candidate['prior']:>8.3f} "
              f"{candidate['learned']:>8.3f} {candidate['score']:>8.3f}")
    for candidate in result["vetoed"]:
        print(f"    VETO {candidate['item']}: {candidate['reason']}")
    print("    Winner: " + (result["winner"]["item"] if result["winner"] else "none"))


def run_demo(client, iterations=ITERATIONS):
    require(isinstance(iterations, int) and iterations >= 3, "Use at least three training iterations.")
    print(f"Brain Server learning demo | {SCENARIO['name']} | SCRIPTED feedback | no LLM calls")
    client.request("GET", "/v1/health")
    info = client.request("GET", client.prefix)
    facts = client.request("GET", client.prefix + "/admin/facts", admin=True)
    require(not any(layer["nodes"] or layer["edges"] for layer in info["stats"].values()) and facts["total"] == 0,
            "Demo refused: the Brain is not empty. Start a dedicated Brain with a new name, directory and port; "
            "nothing was changed. Do not run other writers against it during the demo.")

    print("\n1. SEED: curated facts, priors, a constraint, and outcome signals")
    admin = client.prefix + "/admin"
    for fact in SCENARIO["facts"]:
        client.request("PUT", admin + "/facts/" + segment(fact["id"]),
                       {key: value for key, value in fact.items() if key != "id"}, admin=True, expected=201)
    for candidate in SCENARIO["priors"]:
        route = (admin + "/facts/" + segment(SCENARIO["issue"]) + "/synapses/" +
                 segment(SCENARIO["relation"]) + "/" + segment(candidate["item"]))
        client.request("PUT", route, {"weight": candidate["prior"]}, admin=True, expected=201)
    client.request("PUT", admin + "/facts/" + segment(SCENARIO["successful_solution"]) +
                   "/synapses/incompatible_with/" + segment(SCENARIO["restriction"]), {}, admin=True, expected=201)
    rule = client.request("PUT", admin + "/constraints/environment", {
        "shape": "path", "expect": "absent", "paths": [["incompatible_with"]],
        "record": "environment", "owner": "usecase:demo", "engine": "constraint/v1",
    }, admin=True, expected=201)
    require(rule["enforced"], "The server does not enforce the demo constraint.")
    for outcome in ("accepted", "rejected"):
        client.request("PUT", admin + "/signals/" + outcome, {
            "on": outcome, "relation": SCENARIO["relation"], "delta": SCENARIO[outcome + "_delta"],
        }, admin=True, expected=201)
    issue = client.request("GET", admin + "/facts/" + segment(SCENARIO["issue"]), admin=True)
    candidates = [{"item": edge["dst"], "prior": edge["weight"]}
                  for edge in issue["out"] if edge["rel"] == SCENARIO["relation"]]

    def suggest(episode):
        result = client.request("POST", episode + "/suggest", {
            "need": "solution", "candidates": candidates, "for": SCENARIO["issue"],
        })
        show_ranking(result)
        return result

    print("\n2. BASELINE: initial ranking, no learned experience")
    episode = client.open_episode("baseline")
    baseline = suggest(episode)
    require(baseline["winner"]["item"] == SCENARIO["initial_solution"], "Unexpected baseline winner.")
    require(all(candidate["learned"] == 0 for candidate in baseline["ranked"]), "Baseline is not untrained.")
    require(not client.write(episode, "close", {"outcome": "baseline"})["learned"], "Baseline taught unexpectedly.")

    for iteration in range(1, iterations + 1):
        print(f"\n3.{iteration} EXPERIENCE: scripted support session {iteration}/{iterations}")
        episode = client.open_episode(f"training-{iteration}")
        client.write(episode, "record", {"kind": "reported_issue", "mentions": [SCENARIO["issue"]],
                                       "data": {"text": "Sync is slow", "source": "scripted-demo"}})
        result = suggest(episode)
        if result["winner"]["item"] != SCENARIO["successful_solution"]:
            print("    Scripted feedback: restarting did not fix the issue; reject it.")
            client.write(episode, "record", {"kind": "declined", "data": {"source": "scripted-demo"}})
            result = suggest(episode)
        require(result["winner"]["item"] == SCENARIO["successful_solution"], "Expected the successful alternative.")
        print("    Scripted feedback: cache rebuild worked; accept and commit it.")
        client.write(episode, "commit", {"item": SCENARIO["successful_solution"]})
        closed = client.write(episode, "close", {"outcome": "resolved"})
        require(any(change["dst"] == SCENARIO["successful_solution"] and change["delta"] > 0
                    for change in closed["learned"]), "The accepted outcome did not teach the Brain.")
        for change in closed["learned"]:
            print(f"    LEARN {change['src']} -{change['relation']}-> {change['dst']}: {change['delta']:+.3f}")

    print("\n4. PROOF: same candidates and priors, a new episode, a different winner")
    episode = client.open_episode("after-learning")
    learned = suggest(episode)
    require(learned["winner"]["item"] == SCENARIO["successful_solution"],
            "Learning did not change the winner; check the scenario's deltas, priors and iteration count.")
    current_issue = client.request("GET", admin + "/facts/" + segment(SCENARIO["issue"]), admin=True)
    require(current_issue == issue, "Learning changed the curated facts or priors.")
    require(not client.write(episode, "close", {"outcome": "evaluated"})["learned"], "Evaluation taught unexpectedly.")

    print("\n5. BOUNDARY: the learned favorite is incompatible with offline operation")
    episode = client.open_episode("constraint")
    client.write(episode, "record", {"kind": "environment", "mentions": [SCENARIO["restriction"]]})
    guarded = suggest(episode)
    require(any(item["item"] == SCENARIO["successful_solution"] for item in guarded["vetoed"]),
            "The learned favorite was not vetoed.")
    require(guarded["winner"]["item"] == SCENARIO["initial_solution"], "Expected the compatible alternative.")
    veto = client.write(episode, "commit", {"item": SCENARIO["successful_solution"]}, expected=409)
    require(veto.get("code") == "vetoed", "The commitment failed for a reason other than the constraint.")
    require(not client.request("GET", episode)["commitments"], "The forbidden commitment was stored.")
    require(not client.write(episode, "close", {"outcome": "guard_verified"})["learned"], "Boundary check taught unexpectedly.")
    print("\nPASS: ranking changed through experience; curated priors stayed fixed; the constraint still won.")
    print("Episodes and learning remain on the server. Re-running requires another empty demo Brain.")
    return {"baseline": baseline, "learned": learned, "guarded": guarded}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--url", default=BASE_URL)
    parser.add_argument("--brain", default=BRAIN_NAME)
    parser.add_argument("--iterations", type=int, default=ITERATIONS)
    parser.add_argument("--timeout", type=float, default=TIMEOUT)
    parser.add_argument("--verbose", action="store_true", help="print synthetic JSON request and response bodies")
    args = parser.parse_args(argv)
    try:  # python-dotenv is optional: without it, the tokens come from the environment alone
        from dotenv import load_dotenv
    except ImportError:
        pass
    else:
        load_dotenv(Path(__file__).with_name(".env"), override=False)
    try:
        client = DemoClient(args.url, args.brain, os.environ.get("NEURONS_BRAIN_TOKEN"),
                            os.environ.get("NEURONS_ADMIN_TOKEN"), args.timeout, args.verbose)
        run_demo(client, args.iterations)
    except (DemoError, OSError, http.client.HTTPException, ValueError) as error:
        print(f"Demo stopped: {error}", file=sys.stderr)
        print("No automatic retries or cleanup: inspect the Brain before continuing.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())