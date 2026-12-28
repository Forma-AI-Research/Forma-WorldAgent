# Constraint-guided repair

The default workflow records the planned support, attachment and motion constraints in
`analysis/constraints.json`. After assembly, the measured scene graph adds the actual contact
and clearance relationships. The reviewer uses the failing check and previous attempts to select a repair.

| Level | Action | Example |
| --- | --- | --- |
| L1 | Solve locally using existing measurements. | Shift a chair to clear a drawer. |
| L2 | Ask the model to adjust approved numeric parameters within their bounds. | Change the depth of the drawer. |
| L3 | Rebuild an object program when its structure needs to change. | Add a missing drawer. |

The [router](../src/forma/repair_router.py) can escalate when a repair fails or the required
parameter is unavailable. A structural issue can go directly to L3. The [dependency graph](../src/forma/dependency_graph.py)
propagates changes through supports and joints. Nearby objects may only need a clearance check.

For example, changing a desk's dimensions can require repositioning the books on it and the lamp
on top of the books. The chair needs a new clearance check. An unrelated shelf can be reused.

Each stage starts its next attempt from the best eligible candidate. A regression on a previously
satisfied hard constraint can reject the change. See `repair_history.json` for proposed repairs,
`review_rounds.json` for the selected revision and `delivery/report.json` for the final checks.
A proposed change alone does not establish that the issue was resolved.
