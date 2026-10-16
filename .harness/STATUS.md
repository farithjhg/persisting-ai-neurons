State: PLANNING
Step: 0/6 — Base: claude/brave-newton-qo4xj9@6ed677b894ac238a9ef639f83207ede9f2966bac
Task type: feature. MVP task A of docs/MVP_PLAN.md (plan page: https://claude.ai/artifact/Ec2ipB9M8MjfWDEzR6vQfk).
Previous task (brain independence review) COMPLETE; its harness files are in git history at 15c2a2b.
Baseline: .harness/expected_demo_learned.txt holds the learned synapses demo.py prints at Base (deterministic
  across two runs; the fact-node count is not frozen because version 4 adds the protection neuron).
Last verify (step 0): bash .harness/dod.sh -> "DOD FAIL: importing neurons failed: ... ModuleNotFoundError: No module
  named 'neurons'" (exit 1). Probe sanity: on today's code Waiter(Graph()) refuses the brownie suggestion, the brownie
  order and keeps the late-allergy cancellation (suggest/act/recheck all False), so the dod probe can only pass once the
  three moments really go through a removable brain constraint.
Next action: human reviews .harness/ and arms the gate (.claude/harness/approve.sh), then "go".
