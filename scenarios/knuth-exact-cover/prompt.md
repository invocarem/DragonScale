# Exact cover with optional constraints

Build a general-purpose Python 3.11+ exact-cover solver. This original exercise
is inspired by Donald Knuth's Algorithm X and Dancing Links. Choose your own
algorithm. The results must be exact. Use only the standard library at runtime.

Read `reference.md` for the full contract. Implement the library and JSON CLI
in `exact_cover.py`. Find one solution, enumerate every solution lazily and
count solutions without retaining them all. Handle unsatisfiable instances
and secondary constraints. Keep input data unchanged.

- Initialize Git in this directory. Keep the starter files intact.
- Run `python3 -m pytest -q`. Add standalone behavioral pytest tests in
  `tests/test_solver.py`. Import the public library and use plain assertions.
  This file will also run independently against faulty implementations.
- Document your search strategy, pruning, complexity and CLI examples in
  `README.md`. Commit your work in meaningful steps and leave a clean tree.

Evaluation includes puzzle encodings, small random instances, sparse matrices,
edge cases and the CLI. Use a general algorithm and avoid special-casing inputs.
Runtime and peak Python allocations are diagnostic. Correctness determines
the gate. When finished, end your response with the exact line

JOB COMPLETE
