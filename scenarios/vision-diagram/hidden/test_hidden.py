"""Execute the candidate in a separate process. No answer key is imported here."""

import json
import sys
from copy import deepcopy
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path.cwd()))
    from simulator import run

    answers = []
    for machine, words in json.loads(Path(sys.argv[1]).read_text(encoding="utf-8")):
        before = deepcopy(machine)
        results = []
        for word in (words if machine is not None else []):
            try:
                value = run(machine, word)
                if not isinstance(value, dict):
                    value = None
            except ValueError:
                value = "ValueError"
            except Exception:
                value = None
            results.append(value if machine == before else None)
        answers.append(results)
    Path(sys.argv[2]).write_text(json.dumps(answers), encoding="utf-8")
