"""DragonScale runner — dispatch (optional) + grade one sandbox.

Usage:
  # grade an existing directory (no dispatch — smoke tests, manual runs)
  python3 bench/run.py --scenario flappy-build --label smoke-good \
      --prebuilt scripts/smoke_good

  # full run: dispatch opencode -> model, then grade
  python3 bench/run.py --scenario flappy-build --label run-oc-001 \
      --runner opencode --provider MYPROVIDER --model my-model --timeout 3600

  # opencode model as one string (Provider/Model), custom workdir
  python3 bench/run.py --scenario flappy-build --label run-ds-001 \
      --runner opencode --model MYPROVIDER/my-model --workdir /tmp/ds-sandbox --timeout 3600

  # jcode fallback
  python3 bench/run.py --scenario flappy-build --label run-jc-001 \
      --runner jcode --provider my-provider --timeout 3600

  # foo-ai with a configured provider
  python3 bench/run.py --scenario flappy-build --label run-foo-001 \
      --runner foo-ai --provider my-provider --timeout 3600
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
from time import perf_counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

# Runs live OUTSIDE the project tree (default ~/DragoScaleRuns) so a
# model's git commands inside a sandbox can never walk up and commit
# into this repo (luna v4: no nested .git -> its commits landed in
# dragonscale main). Override with $DRAGONSCALE_RUNS.
RUNS_ROOT = Path(
    os.environ.get("DRAGONSCALE_RUNS", str(Path.home() / "DragoScaleRuns"))
).expanduser().resolve()


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--scenario", required=True)
    ap.add_argument("--label", required=True)
    ap.add_argument("--prebuilt", help="grade an existing directory instead of dispatching")
    ap.add_argument("--runner", choices=["jcode", "opencode", "foo-ai"], default="opencode")
    ap.add_argument("--provider", default=None,
                    help="jcode provider profile, foo-ai provider name, or opencode "
                         "provider name (combined with --model into Provider/Model)")
    ap.add_argument("--model", help="model name for opencode or foo-ai, or report label "
                                    "with --prebuilt")
    ap.add_argument("--foo-ai-launch", type=Path,
                    help="foo-ai launch TOML file or directory containing foo-ai.toml")
    ap.add_argument("--foo-live-launch", type=Path,
                    help="opt in to a live foo-from-docs check using an external Chat Completions TOML")
    ap.add_argument("--foo-live-provider", help="provider from --foo-live-launch (default: default_provider)")
    ap.add_argument("--workdir", help="directory to create for the sandbox "
                                      "(default: runs/<label>/sandbox)")
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--layout", type=int, choices=range(6), default=0,
                    help="vision-diagram layout rotation, independent of --seed")
    ap.add_argument("--timeout", type=int, default=3600)
    ap.add_argument("--max-nudges", type=int, default=5,
                    help="opencode: re-open the session with a continuation "
                         "prompt until the model says JOB COMPLETE "
                         "(0 = one-shot, no nudging)")
    args = ap.parse_args()
    if args.foo_live_provider and not args.foo_live_launch:
        ap.error("--foo-live-provider requires --foo-live-launch")
    if args.foo_live_launch and args.scenario != "foo-from-docs":
        ap.error("--foo-live-launch applies only to foo-from-docs")
    started = perf_counter()
    dispatch_seconds = None

    scenario = ROOT / "scenarios" / args.scenario
    vision = args.scenario == "vision-diagram"
    if args.layout and not vision:
        ap.error("--layout applies only to vision-diagram")
    if not scenario.is_dir():
        sys.exit(f"scenario not found: {scenario}")

    runs = RUNS_ROOT / args.label
    runs.mkdir(parents=True, exist_ok=True)
    sandbox = Path(args.workdir).expanduser().resolve() if args.workdir \
        else runs / "sandbox"

    # Model identity for the report: explicit --model wins; else the
    # dispatched model; else whatever dispatch.json records (re-grades).
    model_label = args.model
    if args.foo_live_launch:
        from bench.foo_live import load_provider, verify
        try:
            live_provider = load_provider(args.foo_live_launch, args.foo_live_provider, sandbox)
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            ap.error("Cannot load live Chat Completions provider. Check the external TOML, "
                     "provider name, model and HTTPS or loopback base_url.")

    if args.prebuilt:
        src = (ROOT / args.prebuilt).resolve()
        if src == sandbox.resolve():
            sys.exit(f"refusing: --prebuilt {args.prebuilt} is the run dir itself "
                     f"(--label {args.label}) — would delete the evidence")
        if sandbox.exists():
            shutil.rmtree(sandbox)
        shutil.copytree(src, sandbox)
        if not model_label:
            dj = runs / "dispatch.json"
            if dj.exists():
                model_label = json.loads(dj.read_text()).get("model")
    else:
        if sandbox.exists():
            shutil.rmtree(sandbox)
        shutil.copytree(scenario / "fixture", sandbox)
        if vision:
            from bench.diagram import render
            (sandbox / "diagram.png").write_bytes(render(args.seed, args.layout))
        from bench.dispatcher import dispatch_foo_ai, dispatch_jcode, dispatch_opencode

        provider_label = args.provider
        dispatch_started = perf_counter()
        if args.runner == "jcode":
            res = dispatch_jcode(sandbox, scenario / "prompt.md", args.provider,
                                 timeout=args.timeout)
            model_label = model_label or args.provider
        elif args.runner == "foo-ai":
            res = dispatch_foo_ai(sandbox, scenario / "prompt.md", args.provider,
                                  model=args.model, timeout=args.timeout,
                                  launch=args.foo_ai_launch)
            provider_label = res["provider"]
            model_label = res["model"]
        else:
            model = args.model
            if not model:
                sys.exit("--model required for opencode runner "
                         "(--provider NAME --model NAME, or --model Provider/Model)")
            if "/" not in model and args.provider:
                model = f"{args.provider}/{model}"
            res = dispatch_opencode(sandbox, scenario / "prompt.md", model,
                                    timeout=args.timeout,
                                    max_nudges=args.max_nudges)
            model_label = model
        dispatch_seconds = perf_counter() - dispatch_started
        stdout = res["stdout"].encode("utf-8")
        stderr = res["stderr"].encode("utf-8")
        dispatch = {"exit": res["exit"], "timeout_seconds": args.timeout,
                    "timed_out": res.get("timed_out", False)}
        (runs / "dispatch.json").write_text(json.dumps(
            {"runner": args.runner, "provider": provider_label, "model": model_label,
             "workdir": str(sandbox), **dispatch,
             "duration_seconds": dispatch_seconds,
             "nudges": res.get("nudges", 0),
             "stdout_bytes": len(stdout), "stderr_bytes": len(stderr)},
            indent=2))
        (runs / "dispatch.stdout.log").write_bytes(stdout)
        (runs / "dispatch.stderr.log").write_bytes(stderr)

    from bench.grader import grade, render_markdown

    # Controls = --prebuilt pointing at a smoke fixture (scripts/smoke_*):
    # the PASS/FAIL verdict is load-bearing grader self-validation.
    # Everything else (dispatched runs, re-grades of model sandboxes) is
    # a capability measurement — report leads with score + defect profile.
    kind = "control" if (args.prebuilt
                         and args.prebuilt.replace("\\", "/").startswith("scripts/")) \
        else "model"

    grading_started = perf_counter()
    report = grade(sandbox, scenario, args.label, seed=args.seed, model=model_label,
                   kind=kind, layout=args.layout)
    if vision:
        report["vision"]["runner"] = "prebuilt" if args.prebuilt else args.runner
    grading_seconds = perf_counter() - grading_started
    if args.foo_live_launch:
        report["foo_live"] = verify(sandbox, report["verdict"]["result"], live_provider)
    if not args.prebuilt:
        from bench import trace
        report["dispatch"] = dispatch
        report["trace"] = trace.summarize(res["stdout"], res["stderr"], args.runner)
    report["timing"] = {
        "dispatch_seconds": dispatch_seconds,
        "grading_seconds": grading_seconds,
        "total_seconds": perf_counter() - started,
    }
    (runs / "report.json").write_text(json.dumps(report, indent=2))
    (runs / "report.md").write_text(render_markdown(report), encoding="utf-8")

    if kind == "control":
        # Controls (smoke fixtures): the verdict is the load-bearing
        # grader self-check — emit it (tests parse this JSON).
        print(json.dumps(report["verdict"], indent=2))
    else:
        # Model runs: capability measurement — lead with the score and
        # the defect profile, NOT a PASS/FAIL verdict (the verdict still
        # lives in report.json for the machine interface).
        print(json.dumps({
            "score": report.get("score", {}).get("total"),
            **({"timed_out": dispatch["timed_out"]} if not args.prebuilt else {}),
            **({"foo_live": report["foo_live"]} if "foo_live" in report else {}),
            **({"status": report["verdict"]["result"]} if vision else {}),
            "defects": report["verdict"]["reasons"],
        }, indent=2))
    print(f"report: {runs / 'report.md'}", file=sys.stderr)


if __name__ == "__main__":
    main()
