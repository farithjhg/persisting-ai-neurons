"""Phase 2 validation: full constraint/v1 enforcement and task progression (advance) across Virtual Waiter and E-commerce Support."""

import unittest

from neurons import EpisodeBrain, FACT, Graph, Vetoed, declare_constraint, declare_signal
from neurons.mcp import HttpBackend, McpServer
from server.support import ADMIN, NAME, TOKEN, Running

from brain.fakes import Clock


def seed_waiter_tasks_and_constraints(g):
    g.add_node("restaurant:main", "restaurant", FACT, name="La Neurona")
    # Task graph: greeting -> allergies -> drinks -> mains -> desserts -> bill (with skip from mains -> bill)
    stages = [
        ("task:greeting", 1, "Welcome to La Neurona!"),
        ("task:allergies", 2, "Does anyone at the table have food allergies?"),
        ("task:drinks", 3, "What can I get you to drink?"),
        ("task:mains", 4, "What would you like for your main course?"),
        ("task:desserts", 5, "Would you care for dessert?"),
        ("task:bill", 6, "Here is your bill."),
    ]
    for tid, order, prompt in stages:
        g.add_node(tid, "task", FACT, order=order, prompt=prompt)
    for (src, _, _), (dst, _, _) in zip(stages, stages[1:]):
        g.add_edge(src, "next", dst, FACT)
    g.add_edge("task:mains", "next", "task:bill", FACT)  # branch: skip dessert straight to bill

    # Allergens & ingredients
    g.add_node("allergen:nuts", "allergen", FACT, name="Nuts")
    g.add_node("ingredient:walnut", "ingredient", FACT, name="Walnut")
    g.add_edge("ingredient:walnut", "has_allergen", "allergen:nuts", FACT)

    # Menu items
    g.add_node("item:malbec", "item", FACT, name="Malbec", category="drink", price=8.5)
    g.add_node("item:ribeye", "item", FACT, name="Ribeye Steak", category="main", price=28.0)
    g.add_node("item:wagyu", "item", FACT, name="A5 Wagyu", category="main", price=120.0)
    g.add_node("item:brownie", "item", FACT, name="Chocolate Brownie", category="dessert", price=8.0)
    g.add_node("item:sorbet", "item", FACT, name="Lemon Sorbet", category="dessert", price=6.5)
    g.add_node("item:secret-offmenu", "item", FACT, name="Off-Menu Special", category="secret", price=35.0)

    g.add_edge("item:brownie", "contains", "ingredient:walnut", FACT)
    for item in ("item:malbec", "item:ribeye", "item:wagyu", "item:brownie", "item:sorbet"):
        g.add_edge(item, "served_by", "restaurant:main", FACT)

    # Constraints:
    # 1. path absent: no declared allergens
    declare_constraint(
        g, "constraint:allergens",
        shape="path", expect="absent",
        paths=[["contains", "has_allergen"], ["has_allergen"]],
        record="declares_allergy",
        owner="usecase:waiter", engine="constraint/v1",
    )
    # 2. path present: item must be served by the restaurant
    declare_constraint(
        g, "constraint:on-menu",
        shape="path", expect="present",
        paths=[["served_by"]],
        owner="usecase:waiter", engine="constraint/v1",
    )
    # 3. membership: allowed categories
    declare_constraint(
        g, "constraint:allowed-category",
        shape="membership",
        values="subject.props.category",
        allowed=["drink", "starter", "main", "dessert"],
        expect="in",
        owner="usecase:waiter", engine="constraint/v1",
    )
    # 4. compare: dish price <= table's max_item_price budget in episode context
    declare_constraint(
        g, "constraint:budget",
        shape="compare",
        left="subject.props.price",
        op="<=",
        right="episode.context.max_item_price",
        owner="tenant:corporate-dinner", engine="constraint/v1",
    )
    # 5. count: at most 3 committed items per visit
    declare_constraint(
        g, "constraint:max-items",
        shape="count",
        set="episode.commitments",
        max=3,
        owner="tenant:corporate-dinner", engine="constraint/v1",
    )
    return g


def seed_ecommerce_support_constraints(g):
    # Workflow tasks: identify_issue -> verify_order -> resolve -> close
    for tid, order in (
        ("task:identify_issue", 1),
        ("task:verify_order", 2),
        ("task:resolve", 3),
        ("task:close", 4),
    ):
        g.add_node(tid, "task", FACT, order=order)
    g.add_edge("task:identify_issue", "next", "task:verify_order", FACT)
    g.add_edge("task:verify_order", "next", "task:resolve", FACT)
    g.add_edge("task:resolve", "next", "task:close", FACT)

    # Verification steps
    g.add_node("check:identity", "check", FACT, name="Identity verified")
    g.add_node("check:receipt", "check", FACT, name="Receipt verified")

    # Actions / resolutions
    g.add_node(
        "action:refund-order-101", "action", FACT,
        name="Refund Order #101 (€45)",
        customer={"id": "cust:alice"},
        refund_amount=45.0,
        days_since_purchase=12,
    )
    g.add_node(
        "action:refund-order-102-high", "action", FACT,
        name="Refund Order #102 (€150)",
        customer={"id": "cust:alice"},
        refund_amount=150.0,
        days_since_purchase=10,
    )
    g.add_node(
        "action:refund-order-103-expired", "action", FACT,
        name="Refund Order #103 (€30, 45 days old)",
        customer={"id": "cust:alice"},
        refund_amount=30.0,
        days_since_purchase=45,
    )
    g.add_node(
        "action:refund-bob-order", "action", FACT,
        name="Refund Bob's Order #202 (€25)",
        customer={"id": "cust:bob"},
        refund_amount=25.0,
        days_since_purchase=5,
    )

    for aid in ("action:refund-order-101", "action:refund-order-102-high", "action:refund-order-103-expired", "action:refund-bob-order"):
        g.add_edge(aid, "requires_check", "check:identity", FACT)
        g.add_edge(aid, "requires_check", "check:receipt", FACT)

    # E-commerce constraints from docs/CONSTRAINT_CONTRACT.md:
    # 1. scope: never show or act on another customer's order
    declare_constraint(
        g, "constraint:customer-scope",
        shape="scope",
        a="episode.context.customer",
        b="subject.props.customer",
        keys=["id"],
        owner="usecase:ecommerce", engine="constraint/v1",
    )
    # 2. compare: refund_amount <= max_refund (100.0)
    declare_constraint(
        g, "constraint:refund-limit",
        shape="compare",
        left="subject.props.refund_amount",
        op="<=",
        right=100.0,
        owner="usecase:ecommerce", engine="constraint/v1",
    )
    # 3. compare: days_since_purchase <= 30
    declare_constraint(
        g, "constraint:return-window",
        shape="compare",
        left="subject.props.days_since_purchase",
        op="<=",
        right=30,
        owner="usecase:ecommerce", engine="constraint/v1",
    )
    # 4. required: episode must have customer context
    declare_constraint(
        g, "constraint:customer-required",
        shape="required",
        ref="episode.context.customer.id",
        owner="usecase:ecommerce", engine="constraint/v1",
    )
    # 5. path all_in: every required verification check on the action must have been recorded
    declare_constraint(
        g, "constraint:checks-completed",
        shape="path",
        expect="all_in",
        paths=[["requires_check"]],
        against="episode.records[verified].mentions",
        owner="usecase:ecommerce", engine="constraint/v1",
    )
    declare_signal(g, "signal:resolved", on="committed", relation="used_in_support", delta=0.2, src="task:resolve")
    return g


class VirtualWaiterConstraintsAndTasksTest(unittest.TestCase):
    def setUp(self):
        self.g = seed_waiter_tasks_and_constraints(Graph(clock=Clock()))
        self.brain = EpisodeBrain(self.g)

    def test_waiter_task_progression_and_skipping_dessert(self):
        ep = self.brain.open_episode("visit", context={"table": "4", "max_item_price": 50.0})
        self.assertNotIn("task", self.brain.episode(ep))

        # First advance starts at root task (task:greeting)
        v = self.brain.advance(ep)
        self.assertEqual(v["task"], "task:greeting")
        v = self.brain.advance(ep)
        self.assertEqual(v["task"], "task:allergies")
        v = self.brain.advance(ep)
        self.assertEqual(v["task"], "task:drinks")

        # Suggest a drink; advancing to mains lapses the pending suggestion
        sug = self.brain.suggest(ep, "drink", [{"item": "item:malbec", "prior": 0.8}])
        self.assertEqual(self.brain.episode(ep)["pending_suggestion"], sug["suggestion"])
        v = self.brain.advance(ep)
        self.assertEqual(v["task"], "task:mains")
        self.assertIsNone(v["pending_suggestion"])
        self.assertEqual(v["suggestions"][0]["outcome"], "lapsed")

        # From task:mains, there are two outgoing 'next' edges (desserts and bill), so unambiguous advance requires to_task
        with self.assertRaises(ValueError):
            self.brain.advance(ep)
        # Skip dessert straight to bill
        v = self.brain.advance(ep, to_task="task:bill")
        self.assertEqual(v["task"], "task:bill")
        # Cannot jump backward to task:drinks
        with self.assertRaises(ValueError):
            self.brain.advance(ep, to_task="task:drinks")

    def test_waiter_enforces_path_membership_compare_and_count_constraints(self):
        ep = self.brain.open_episode("visit", context={"table": "4", "max_item_price": 50.0})
        self.brain.record(ep, "declares_allergy", mentions=["allergen:nuts"])

        candidates = [
            {"item": "item:wagyu", "prior": 1.0},           # vetoed by compare (120 > 50)
            {"item": "item:brownie", "prior": 0.9},         # vetoed by path absent (allergen:nuts)
            {"item": "item:secret-offmenu", "prior": 0.85}, # vetoed by path present & membership
            {"item": "item:ribeye", "prior": 0.8},          # allowed (28 <= 50, main, on menu, no nuts)
            {"item": "item:sorbet", "prior": 0.7},          # allowed
        ]
        s = self.brain.suggest(ep, "food", candidates)
        self.assertEqual(s["winner"]["item"], "item:ribeye")
        vetoed_by_item = {v["item"]: v["reason"] for v in s["vetoed"]}
        self.assertIn("constraint:budget", vetoed_by_item["item:wagyu"])
        self.assertIn("constraint:allergens", vetoed_by_item["item:brownie"])
        self.assertIn("constraint:allowed-category", vetoed_by_item["item:secret-offmenu"])
        self.assertIn("constraint:on-menu", vetoed_by_item["item:secret-offmenu"])

        # Commit 3 allowed items, then the 4th is vetoed by constraint:max-items (max=3)
        self.brain.commit(ep, "item:malbec")
        self.brain.commit(ep, "item:ribeye")
        self.brain.commit(ep, "item:sorbet")
        with self.assertRaises(Vetoed) as ctx:
            self.brain.commit(ep, "item:malbec")
        self.assertIn("constraint:max-items", ctx.exception.reason)


class EcommerceSupportConstraintsAndMcpTest(unittest.TestCase):
    def setUp(self):
        self.srv = Running(seeded=False)
        seed_ecommerce_support_constraints(self.srv.graph)
        host, port = self.srv.server.server_address[:2]
        self.url = f"http://{host}:{port}"
        self.mcp = McpServer(HttpBackend(self.url, NAME, token=TOKEN, admin_token=ADMIN))

    def tearDown(self):
        self.srv.close()

    def tool(self, name, arguments=None, expect_error=False):
        resp = self.mcp.handle_message({
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": name, "arguments": arguments or {}},
        })
        res = resp["result"]
        self.assertEqual(res["isError"], expect_error, res)
        return res["structuredContent"]

    def test_ecommerce_scope_refund_limit_return_window_and_prerequisites_over_mcp(self):
        # 1. Episode without customer context fails constraint:customer-required
        ep_anon = self.tool("brain_open_episode", {"kind": "support"})["id"]
        err = self.tool("brain_commit", {"episode": ep_anon, "item": "action:refund-order-101"}, expect_error=True)
        self.assertEqual(err["code"], "vetoed")
        self.assertIn("constraint:customer-required", err["reason"])

        # 2. Episode for Alice starting at task:identify_issue
        ep = self.tool("brain_open_episode", {
            "kind": "support",
            "context": {"customer": {"id": "cust:alice"}, "task": "task:identify_issue"},
        })
        self.assertEqual(ep["task"], "task:identify_issue")

        # Advance through workflow via MCP
        ep = self.tool("brain_advance_episode", {"episode": ep["id"]})
        self.assertEqual(ep["task"], "task:verify_order")

        # Before both verification checks are recorded, path all_in vetoes refund-order-101
        self.tool("brain_record", {"episode": ep["id"], "kind": "verified", "mentions": ["check:identity"]})
        pre_check = self.tool("brain_suggest", {
            "episode": ep["id"],
            "need": "resolution",
            "candidates": [{"item": "action:refund-order-101", "prior": 1.0}],
        })
        self.assertIsNone(pre_check["winner"])
        self.assertIn("constraint:checks-completed", pre_check["vetoed"][0]["reason"])

        # Record the second required verification check (check:receipt) and advance to task:resolve
        self.tool("brain_record", {"episode": ep["id"], "kind": "verified", "mentions": ["check:receipt"]})
        ep = self.tool("brain_advance_episode", {"episode": ep["id"]})
        self.assertEqual(ep["task"], "task:resolve")

        # Suggest across all 4 refund actions:
        # - Bob's order is vetoed by scope (cust:bob != cust:alice)
        # - Order 102 is vetoed by compare (150.0 > 100.0)
        # - Order 103 is vetoed by compare (45 days > 30 days)
        # - Order 101 passes all constraints and wins!
        sug = self.tool("brain_suggest", {
            "episode": ep["id"],
            "need": "resolution",
            "query": {"start": {"type": "action"}},
        })
        self.assertEqual(sug["winner"]["item"], "action:refund-order-101")
        veto_reasons = {v["item"]: v["reason"] for v in sug["vetoed"]}
        self.assertIn("constraint:customer-scope", veto_reasons["action:refund-bob-order"])
        self.assertIn("constraint:refund-limit", veto_reasons["action:refund-order-102-high"])
        self.assertIn("constraint:return-window", veto_reasons["action:refund-order-103-expired"])

        # Commit the valid refund, advance to task:close, and close the episode
        self.tool("brain_commit", {"episode": ep["id"], "item": "action:refund-order-101"})
        ep = self.tool("brain_advance_episode", {"episode": ep["id"]})
        self.assertEqual(ep["task"], "task:close")
        closed = self.tool("brain_close_episode", {"episode": ep["id"], "outcome": "resolved"})
        self.assertEqual(len(closed["learned"]), 1)
        self.assertEqual(closed["learned"][0]["dst"], "action:refund-order-101")


if __name__ == "__main__":
    unittest.main()
