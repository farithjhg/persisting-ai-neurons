# REVIEW ARTIFACT — executable contract for the Virtual Waiter demo. Not yet implemented.
#
# Hero claim (the "why pay"): on a fixed, repetitive workload (a waiter shift), the number of
# LLM calls per visit TRENDS DOWN as the Brain learns the restaurant's real patterns from
# completed visits — while safety-critical answers (allergens) are deterministic from the very
# first visit. A plain RAG stack cannot do this: it re-asks the model on every visit forever.
#
# Seed: docs/brunchit-waiter-menu.json (Brunchit Chueca — one restaurant, real menu, allergens,
# seed pairings, service flow). Mechanics bind to the existing, tested examples.waiter_brain behaviours:
#   - deterministic allergen veto via item->contains->ingredient->has_allergen and item->has_allergen
#   - pairing reinforcement that follows ACTIONS not words (tests/test_learning_signals.py)
#   - reinforcement with decay and a long-term floor across visits
#
# Terminology:
#   HIT  = the Brain answers deterministically from its own neurons; 0 LLM calls.
#   MISS = the Brain has no grounded answer; it returns a compressed context slice and the host
#          resolves with the LLM (a full generation). The resolution may then be learned (governed).

Feature: Virtual Waiter Brain learns a shift and drives LLM usage down
  As a system integrating the Neurons Brain for a restaurant
  I want the Brain to answer repeated service patterns deterministically and get safer/cheaper with use
  So that my LLM bill falls on a fixed workload and allergen safety is never guessed

  Background:
    Given the Brain is seeded from "docs/brunchit-waiter-menu.json" for restaurant "Brunchit Chueca"
    And the Brain has no learned synapses yet (a cold shift)
    And an LLM-call counter that starts at zero and is recorded per visit

  # ---------------------------------------------------------------------------
  # 1. Allergen safety is deterministic from the very first visit (never an LLM guess)
  # ---------------------------------------------------------------------------
  Scenario: A declared allergy deterministically vetoes unsafe dishes with zero LLM calls
    Given a new group is seated at table 3
    When a guest declares "soy celiaco" (gluten allergy) during the ALLERGIES stage
    And the waiter suggests a main course
    Then every main containing gluten (e.g. "Croque Madame", "Next Level Avo Toast") is vetoed
    And the veto reason cites the gluten allergen path, not a model opinion
    And a gluten-free-safe main (e.g. "Huevos Rotos con Aguacate") may be offered
    And this allergen decision consumed 0 LLM calls
    # Binds to the tested path-absent constraint over contains->has_allergen / has_allergen.

  Scenario: A direct-allergen drink is vetoed for the matching allergy
    Given a new group is seated at table 4
    When a guest declares a dairy allergy
    And the waiter suggests a drink
    Then "Café con Leche" (direct dairy) is vetoed
    And "Flat White con Avena" (oat milk, no dairy) and "Agua con Gas" remain offerable
    And this decision consumed 0 LLM calls

  # ---------------------------------------------------------------------------
  # 2. A cold Brain uses the LLM for the novel; the flow itself is deterministic
  # ---------------------------------------------------------------------------
  Scenario: The first visit pays LLM cost for a genuinely novel free-text question
    Given a new group is seated at table 1
    When a guest asks a free-text question the Brain has no grounded neuron for
      """
      ¿El tofu scramble lleva algo picante? Soy sensible al picante.
      """
    Then the Brain returns a MISS with a compressed context slice about "Tofu Scramble"
    And the host resolves the answer with the LLM
    And the LLM-call counter for this visit is greater than 0

  Scenario: Walking the service flow does not itself require the LLM
    Given a new group is seated at table 2
    When the visit proceeds GREETING -> ALLERGIES -> DRINKS -> MAINS -> DESSERT -> BILL -> PAID
    And at each stage the waiter asks the stage's scripted prompt
    Then advancing the flow and asking the scripted prompts consumed 0 LLM calls
    # The flow is procedural FACT knowledge (stages/next edges), served deterministically.

  # ---------------------------------------------------------------------------
  # 3. Pairings are LEARNED from actions across visits, then served as HITs
  # ---------------------------------------------------------------------------
  Scenario: A pairing confirmed by many groups becomes a deterministic suggestion
    Given 20 separate groups each order the "Next Level Avo Toast"
    And each of those groups accepts (or orders anyway) the "Zumo Green Detox"
    When a new group orders the "Next Level Avo Toast"
    Then the Brain suggests "Zumo Green Detox" as the top pairing deterministically
    And the learned pairing weight for avo-toast -> green-detox has increased above its seed prior
    And producing this suggestion consumed 0 LLM calls

  Scenario: Learning follows actions, not words
    Given a group declines the suggested drink in words but then orders it anyway
    When the visit is consolidated on close
    Then the ordered drink is credited as accepted for that dish pairing
    And a drink that was declined and never ordered is not credited
    # Binds to tests/test_learning_signals.py LearningFromActionsTest behaviour.

  Scenario: A confirmed pairing survives a quiet period; a one-off fades
    Given a pairing confirmed by 20 groups
    When a long quiet period passes and memory maintenance runs
    Then the confirmed pairing remains above the long-term floor and is still suggested
    But a pairing seen in only a single visit decays and is pruned

  # ---------------------------------------------------------------------------
  # 4. The hero metric: LLM calls per visit fall across a repeated shift
  # ---------------------------------------------------------------------------
  Scenario: LLM calls per visit trend down as the shift repeats the same flow
    Given a simulated shift of many groups that repeat the common service patterns
      | pattern                                                        |
      | declare no allergies, order avo toast, take the green detox    |
      | declare gluten allergy, ask for a safe main, order shakshuka   |
      | order croque madame, ask what coffee goes with it              |
    When the shift runs the early groups and then the later groups
    Then the average LLM calls per visit for the later groups is strictly lower than for the early groups
    And the deterministic HIT rate for the later groups is strictly higher than for the early groups
    And no allergen decision in any visit ever required an LLM call
    # This scenario IS the product claim. If it cannot be made to pass, the pitch is wrong.

  # ---------------------------------------------------------------------------
  # 5. Live / per-visit state is never served as a stale HIT
  # ---------------------------------------------------------------------------
  Scenario: Per-visit kitchen state always MISSes to the host, never a cached HIT
    Given a group has ordered and is waiting
    When a guest asks "¿está lista mi comida?" (is my order ready?)
    Then the Brain does NOT answer from learned/stored neurons
    And it signals that this requires live state from the host (kitchen/order system)
    And it never serves a previously-learned answer to this time-sensitive question

  # ---------------------------------------------------------------------------
  # 6. Re-seed invalidation: changing the menu retires stale knowledge
  # ---------------------------------------------------------------------------
  Scenario: Re-seeding an updated menu retires superseded facts
    Given the Brain has learned pairings for the current menu
    When the restaurant re-seeds with an updated menu where a dish price changed
    Then questions about that dish reflect the new price deterministically
    And learned pairings for dishes that still exist are preserved
    And neurons for removed dishes no longer produce HITs
