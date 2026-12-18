# Exact cover v1

A problem is a dictionary with three keys. Each holds a list.

- `primary` contains distinct string column names. Cover each exactly once.
- `secondary` contains distinct string column names disjoint from the primary
  names. Cover each zero or one times.
- `rows` contains lists of distinct declared names. Each row contains at
  least one primary name. Two identical rows have different zero-based IDs.

Only valid inputs are required. A solution is a list of distinct integer row
IDs. Select whole rows. Order within a solution and order between solutions
are unrestricted. Never emit the same selection twice. With no primary columns
there is one solution, the empty list. An uncovered primary makes the problem
unsatisfiable. Never change the caller's problem, even during iteration.

## Library

Export these functions from `exact_cover.py`.

| Call | Result | Unsatisfiable |
|---|---|---|
| `solve(problem)` | Any one solution | `None` |
| `solutions(problem)` | Iterator yielding every solution exactly once | Empty iterator |
| `count(problem)` | Exact integer solution count | `0` |

Calls and iterators must work independently, including after partial iteration.
Expect up to 250 primary columns, 800 rows, and sparse constraints. Some
instances have many results. A caller may ask for just the first few.

## CLI

Run `python3 -m exact_cover MODE` with MODE equal to `solve`, `all`, or
`count`. Read one JSON problem from stdin. Write one JSON value to stdout
and exit with status 0, including for unsatisfiable inputs. Use a solution
or null for `solve`, an array of solutions for `all` and an integer for `count`.
The CLI may materialize the array for `all`.

Example input

```json
{"primary":["a","b"],"secondary":["x"],"rows":[["a","x"],["b","x"],["a"],["b"]]}
```

There are three selections, [0,3], [1,2] and [2,3]. Rows 0 and 1 conflict
on x. Selecting neither of those rows is legal.
