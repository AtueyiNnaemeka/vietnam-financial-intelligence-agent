"""Score the agent against values checked by hand in the source PDFs.

    python -m evaluations.score              # rule-based agent only
    python -m evaluations.score --llm        # also run an LLM baseline

The LLM baseline needs OPENAI_API_KEY and EVAL_MODEL. Optional PRICE_IN and
PRICE_OUT (USD per million tokens) turn token counts into a cost.
"""
import argparse
import csv
import json
import os
import re
import sys
import time
import urllib.request
from pathlib import Path

from src.agent.agent import answer_question
from src.retrieval.structured import load_metrics

HERE = Path(__file__).parent
TOLERANCE = 0.01      # success criterion: within 1% of the report
MIN_ACCURACY = 0.95   # success criterion: share of answerable questions correct
# A figure is a comma-grouped number or a percentage. Years are not grouped.
FIGURE = re.compile(r"-?\d{1,3}(?:,\d{3})+(?:\.\d+)?|-?\d+(?:\.\d+)?\s*%")


def first_figure(text):
    match = FIGURE.search(text or "")
    return None if match is None else float(match.group().replace(",", "").replace("%", ""))


def load_cases(path):
    with open(path, encoding="utf-8-sig", newline="") as handle:
        cases = list(csv.DictReader(handle))
    blank = [c["id"] for c in cases
             if c["kind"] == "answerable" and not c["expected_value"].strip()]
    if blank:
        sys.exit(f"Fill expected_value from the PDFs first. Blank rows: {', '.join(blank)}")
    return cases


def is_correct(case, answer):
    got = first_figure(answer)
    if case["kind"] == "unanswerable":
        return got is None
    expected = float(case["expected_value"].replace(",", "").strip())
    return got is not None and abs(got - expected) <= TOLERANCE * abs(expected)


def rules_answer(question, data):
    return answer_question(question, data)["answer"], 0, 0


def llm_answer(question, data):
    rows = data[["ticker", "year", "metric_id", "value"]].to_csv(index=False)
    body = {"model": os.environ["EVAL_MODEL"], "messages": [
        {"role": "system", "content":
         "Answer only from the CSV. Write figures in full with comma separators, "
         "with no other figures. If the CSV cannot answer, reply exactly: NOT AVAILABLE.\n" + rows},
        {"role": "user", "content": question}]}
    request = urllib.request.Request(
        "https://api.openai.com/v1/chat/completions", json.dumps(body).encode(),
        {"Authorization": f"Bearer {os.environ['OPENAI_API_KEY']}",
         "Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=60) as response:
        reply = json.load(response)
    usage = reply["usage"]
    return (reply["choices"][0]["message"]["content"],
            usage["prompt_tokens"], usage["completion_tokens"])


def evaluate(name, system, cases, data):
    results = []
    for case in cases:
        start = time.perf_counter()
        answer, tokens_in, tokens_out = system(case["question"], data)
        results.append({
            "system": name, "id": case["id"], "kind": case["kind"],
            "question": case["question"], "expected": case["expected_value"],
            "answer": answer, "correct": is_correct(case, answer),
            "latency_ms": round((time.perf_counter() - start) * 1000, 1),
            "tokens_in": tokens_in, "tokens_out": tokens_out})
    return results


def summarise(results):
    answerable = [r for r in results if r["kind"] == "answerable"]
    unanswerable = [r for r in results if r["kind"] == "unanswerable"]
    correct = sum(r["correct"] for r in answerable)
    invented = sum(not r["correct"] for r in unanswerable)
    tokens_in = sum(r["tokens_in"] for r in results)
    tokens_out = sum(r["tokens_out"] for r in results)
    accuracy = correct / len(answerable)
    summary = {
        "correct": f"{correct}/{len(answerable)}", "accuracy_pct": round(100 * accuracy, 1),
        "invented_on_unanswerable": f"{invented}/{len(unanswerable)}",
        "mean_latency_ms": round(sum(r["latency_ms"] for r in results) / len(results), 1),
        "tokens_in": tokens_in, "tokens_out": tokens_out,
        "passed": accuracy >= MIN_ACCURACY and invented == 0}
    if tokens_in and os.getenv("PRICE_IN") and os.getenv("PRICE_OUT"):
        summary["cost_usd"] = round(
            (tokens_in * float(os.environ["PRICE_IN"])
             + tokens_out * float(os.environ["PRICE_OUT"])) / 1e6, 6)
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--llm", action="store_true")
    parser.add_argument("--cases", default=HERE / "ground_truth.csv")
    parser.add_argument("--metrics", default="data/processed/financial_metrics.csv")
    args = parser.parse_args()
    cases = load_cases(args.cases)
    data = load_metrics(args.metrics)
    if data.empty:
        sys.exit("No processed data. Run: python -m src.ingestion.preprocess")
    systems = {"rules": rules_answer}
    if args.llm:
        systems["llm"] = llm_answer
    results, summaries = [], {}
    for name, system in systems.items():
        run = evaluate(name, system, cases, data)
        results += run
        summaries[name] = summarise(run)
    out = Path("data/processed")
    out.mkdir(parents=True, exist_ok=True)
    with open(out / "scores.csv", "w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=results[0])
        writer.writeheader()
        writer.writerows(results)
    print(json.dumps(summaries, indent=2))
    for r in results:
        if not r["correct"]:
            print(f"FAIL [{r['system']}] {r['question']} -> {r['answer'][:120]}")
    sys.exit(0 if all(s["passed"] for s in summaries.values()) else 1)


if __name__ == "__main__":
    main()
