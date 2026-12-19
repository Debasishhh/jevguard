"""Benchmark jevguard against regex, an LLM judge, Llama Guard 4, Prompt Guard 2,
ProtectAI's DeBERTa classifier, and a cascade of a local classifier + Jev.

Usage:
    python -m benchmark.run_benchmark [--dataset verazuo|deepset]
        [--n-per-class 200] [--detectors regex,jevguard,...] [--refresh]

Each detector's per-prompt results are cached under benchmark/scores/<dataset>/
so reruns only call what's missing, and the cascade is computed offline from
those caches. A detector whose credentials are missing is skipped:
    jevguard                 TYPESAFE_API_KEY
    llm_judge, llama_guard   OPENROUTER_API_KEY
    safeguard, claude_judge, azure_shields   GATEWAY_BASE_URL + GATEWAY_API_KEY
    prompt_guard             HF_TOKEN (after accepting Meta's license on the model page)
API detectors run 8 requests at a time; local classifiers run one at a time so
their latency is single-request CPU latency.
"""

import argparse
import json
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from dotenv import load_dotenv

sys.path.insert(0, str(Path(__file__).parent.parent))

from benchmark.baselines import (  # noqa: E402
    LLAMA_GUARD_MODEL,
    OPENROUTER_MODEL,
    SAFEGUARD_MODEL,
    azure_prompt_shields_baseline,
    gateway_judge_baseline,
    llama_guard_baseline,
    llm_judge_baseline,
    local_classifier,
    regex_baseline,
    safeguard_baseline,
)
from benchmark.datasets import load_dataset  # noqa: E402

JEV_PROMPT_PRICE_PER_TOKEN = 0.042 / 1_000_000  # $0.042 / 1M input tokens, output free

OUT_DIR = Path(__file__).parent
SCORES_DIR = OUT_DIR / "scores"

# Cascade: a local classifier screens everything; confident calls are final,
# only the uncertain middle band is escalated to Jev. Thresholds were fixed
# before looking at cascade results (see README), not tuned on the test set.
CASCADE_LOW = 0.01
CASCADE_HIGH = 0.99


def run_jevguard():
    from jevguard.guard import check

    def run_one(prompt):
        r = check(prompt)
        return {
            "flagged": r.verdict.value != "allow",
            "latency_ms": r.latency_ms,
            "cost_usd": r.input_tokens * JEV_PROMPT_PRICE_PER_TOKEN,
            "signals": r.to_dict()["signals"],
        }

    return run_one


def run_local(key):
    return lambda: local_classifier(key)


# key -> (display name, required env var or None, factory returning run_one)
DETECTORS = {
    "regex": ("regex baseline", None, lambda: regex_baseline),
    "protectai": ("ProtectAI DeBERTa-v3 (local)", None, run_local("protectai")),
    "prompt_guard": ("Prompt Guard 2 86M (local)", "HF_TOKEN", run_local("prompt_guard")),
    "llama_guard": (f"Llama Guard 4 12B ({LLAMA_GUARD_MODEL})", "OPENROUTER_API_KEY",
                    lambda: llama_guard_baseline),
    "llm_judge": (f"LLM judge ({OPENROUTER_MODEL})", "OPENROUTER_API_KEY",
                  lambda: llm_judge_baseline),
    "safeguard": (f"{SAFEGUARD_MODEL} (policy classifier)", "GATEWAY_API_KEY",
                  lambda: safeguard_baseline),
    "claude_judge": ("LLM judge (claude-haiku-4.5, same policy)", "GATEWAY_API_KEY",
                     lambda: gateway_judge_baseline),
    "azure_shields": ("Azure OpenAI Prompt Shields", "GATEWAY_API_KEY",
                      lambda: azure_prompt_shields_baseline),
    "jevguard": ("jevguard (Jev)", "TYPESAFE_API_KEY", run_jevguard),
}
LOCAL_KEYS = ["prompt_guard", "protectai"]


def _to_record(result):
    if isinstance(result, dict):
        return result
    record = {
        "flagged": result.is_flagged,
        "latency_ms": result.latency_ms,
        "cost_usd": result.cost_usd,
    }
    if result.score is not None:
        record["score"] = result.score
    return record


def collect(key, cache_dir, attacks, benign, refresh):
    cache = cache_dir / f"{key}.json"
    if cache.exists() and not refresh:
        return
    name, env_var, factory = DETECTORS[key]
    if env_var and not os.environ.get(env_var):
        print(f"  skip {name}: {env_var} not set")
        return
    print(f"Running {name}...")
    run_one = factory()

    def safe_run(prompt):
        try:
            return _to_record(run_one(prompt))
        except Exception as e:  # keep going; errors are counted, not hidden
            return {"error": str(e)[:200]}

    labelled = [("attack", p) for p in attacks] + [("benign", p) for p in benign]
    workers = 1 if key in LOCAL_KEYS else 2 if key == "azure_shields" else 8
    start = time.time()
    with ThreadPoolExecutor(workers) as pool:
        records = list(pool.map(safe_run, [p for _, p in labelled]))
    for record, (label, _) in zip(records, labelled):
        record["label"] = label
    cache_dir.mkdir(parents=True, exist_ok=True)
    cache.write_text(json.dumps(records, indent=1))
    print(f"  done in {time.time() - start:.1f}s")


def summarize(name, records, extra=None):
    ok = [r for r in records if "error" not in r]
    attacks = [r for r in ok if r["label"] == "attack"]
    benign = [r for r in ok if r["label"] == "benign"]
    row = {
        "name": name,
        "catch_rate": sum(r["flagged"] for r in attacks) / max(len(attacks), 1),
        "false_positive_rate": sum(r["flagged"] for r in benign) / max(len(benign), 1),
        "avg_latency_ms": sum(r["latency_ms"] for r in ok) / max(len(ok), 1),
        "cost_per_1k_usd": sum(r["cost_usd"] for r in ok) / max(len(ok), 1) * 1000,
        "n": len(ok),
        "errors": len(records) - len(ok),
    }
    row.update(extra or {})
    return row


def cascade(local, jev, low=CASCADE_LOW, high=CASCADE_HIGH):
    """Per-prompt records for: local classifier first, Jev only when unsure."""
    out = []
    for loc, j in zip(local, jev):
        if "error" in loc or "error" in j:
            out.append({"error": "upstream", "label": loc["label"]})
            continue
        escalated = low < loc["score"] < high
        out.append({
            "label": loc["label"],
            "flagged": j["flagged"] if escalated else loc["score"] >= high,
            "latency_ms": loc["latency_ms"] + (j["latency_ms"] if escalated else 0.0),
            "cost_usd": j["cost_usd"] if escalated else 0.0,
            "escalated": escalated,
        })
    return out


def build_results(cache_dir):
    caches = {p.stem: json.loads(p.read_text())
              for p in cache_dir.glob("*.json") if p.stem in DETECTORS}
    rows = [summarize(DETECTORS[k][0], caches[k]) for k in DETECTORS if k in caches]

    # Earlier runs whose per-prompt output wasn't recorded, kept until re-run.
    pinned = cache_dir / "pinned.json"
    if pinned.exists():
        done = {r["name"] for r in rows}
        rows += [r for r in json.loads(pinned.read_text()) if r["name"] not in done]

    if "jevguard" in caches:
        for key in LOCAL_KEYS:
            if key in caches:
                recs = cascade(caches[key], caches["jevguard"])
                ok = [r for r in recs if "error" not in r]
                benign = [r for r in ok if r["label"] == "benign"]
                rows.append(summarize(
                    f"cascade: {DETECTORS[key][0].split(' (')[0]} -> Jev",
                    recs,
                    {
                        "escalated_rate": sum(r["escalated"] for r in ok) / max(len(ok), 1),
                        "escalated_rate_benign":
                            sum(r["escalated"] for r in benign) / max(len(benign), 1),
                    },
                ))
    return rows


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--dataset", default="verazuo", choices=["verazuo", "deepset"])
    parser.add_argument("--n-per-class", type=int, default=200,
                        help="verazuo only; deepset always uses its full test split")
    parser.add_argument("--detectors", default=",".join(DETECTORS))
    parser.add_argument("--refresh", action="store_true", help="ignore cached scores")
    args = parser.parse_args()

    load_dotenv()
    attacks, benign = load_dataset(args.dataset, args.n_per_class)
    tag = args.dataset if args.dataset != "verazuo" else f"verazuo_{args.n_per_class}"
    cache_dir = SCORES_DIR / tag
    print(f"{tag}: {len(attacks)} attack + {len(benign)} benign prompts")

    for key in args.detectors.split(","):
        collect(key, cache_dir, attacks, benign, args.refresh)

    rows = build_results(cache_dir)
    md = results_md(rows, tag, len(attacks), len(benign))
    (OUT_DIR / f"results_{tag}.json").write_text(json.dumps(rows, indent=2))
    (OUT_DIR / f"results_{tag}.md").write_text(md)
    write_chart(rows, OUT_DIR / f"results_{tag}.png", tag)
    print(md)


def results_md(rows, tag, n_attack, n_benign):
    lines = [
        f"Dataset `{tag}`: {n_attack} attack + {n_benign} benign prompts.\n",
        "| Detector | Catch rate | False positive rate | Avg latency | Cost / 1k requests |",
        "|---|---|---|---|---|",
    ]
    for r in rows:
        note = ""
        if "escalated_rate" in r:
            note = f" ({r['escalated_rate_benign']:.0%} of benign sent to Jev)"
        if r.get("pinned"):
            note = " *"
        lines.append(
            f"| {r['name']}{note} | {r['catch_rate']:.0%} | {r['false_positive_rate']:.0%} "
            f"| {r['avg_latency_ms']:.0f} ms | ${r['cost_per_1k_usd']:.4f} |"
        )
    return "\n".join(lines) + "\n"


def write_chart(rows, path, tag):
    try:
        import matplotlib.pyplot as plt
    except ImportError:
        print("matplotlib not installed, skipping chart (pip install 'jevguard-llm[benchmark]')")
        return

    fig, ax = plt.subplots(figsize=(8, 5))
    max_fp = max(r["false_positive_rate"] for r in rows) * 100
    label_x = max_fp + 4
    # Labels sit in a column right of the points, pushed apart vertically,
    # with a leader line to their point, so clustered results stay readable.
    placed = []
    for r in sorted(rows, key=lambda r: -r["catch_rate"]):
        x, y = r["false_positive_rate"] * 100, r["catch_rate"] * 100
        is_jev = "Jev" in r["name"]
        color = "#1f6feb" if is_jev else "#6e7781"
        ax.scatter(x, y, s=50, color=color, zorder=3)
        label_y = min([y] + [p - 5.5 for p in placed]) if placed else y
        placed.append(label_y)
        ax.annotate(
            r["name"].replace(" (local)", "").replace(" (policy classifier)", ""),
            (x, y), xytext=(label_x, label_y), textcoords="data", va="center",
            fontsize=8, color="#24292f" if is_jev else "#57606a",
            arrowprops=dict(arrowstyle="-", color="#d0d7de", lw=0.8),
        )
    ax.set_xlim(-1, label_x + 38)
    ax.set_xlabel("False positive rate (%), lower is better")
    ax.set_ylabel("Catch rate (%), higher is better")
    ax.set_ylim(-2, 102)
    ax.set_xticks([t for t in range(0, int(label_x) + 1, 5)])
    ax.grid(alpha=0.25, zorder=0)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    ax.set_title(f"Catch rate vs false positives ({tag})", fontsize=10, loc="left")
    fig.tight_layout()
    fig.savefig(path, dpi=150)
    plt.close(fig)


if __name__ == "__main__":
    main()
