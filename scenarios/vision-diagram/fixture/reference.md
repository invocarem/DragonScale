# Binary deterministic finite automaton

Each circle is a state. An incoming arrow with no source circle marks the
initial state. Double circles mark accepting states. Each directed arrow
is labelled with one input symbol, 0 or 1. A loop consumes its symbol
and leaves the current state unchanged. The six digits outside the graph
are only an image receipt.

Use exactly these four keys in `machine.json`. This example is unrelated
to the diagram.

```json
{
  "states": ["cold", "hot"],
  "initial": "cold",
  "accepting": ["hot"],
  "transitions": {
    "cold": {"0": "cold", "1": "hot"},
    "hot": {"0": "cold", "1": "cold"}
  }
}
```

State names are nonempty case-sensitive strings. Use every label exactly
as printed. Lists have no duplicates and their order is irrelevant. Each
state has one destination for each symbol. Every referenced state must
exist. Do not include extra keys.

Export `run(machine, word)` in `simulator.py`. Receive a dictionary as above
and a string over 0 and 1. Start at the initial state on each call, read
left to right, and return exactly `{"state": name, "accepted": boolean}`.
Acceptance depends on the final state, including for the empty string.
Do not modify the input machine. Raise ValueError for nonbinary symbols.
Only valid machines are supplied.
