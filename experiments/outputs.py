"""Save greedy completions for the same prompts, or compare two saved runs.

outputs.py save --out bf16.json          (server running one variant)
outputs.py compare bf16.json 4bit.json
"""
import argparse
import json
import random
import urllib.request


def prompts(n=200, seed=5):
    r = random.Random(seed)
    out = []
    for _ in range(n):
        a, b = r.randint(11, 99), r.randint(11, 99)
        out.append((f"Question: What is {a} plus {b}?\nAnswer:", str(a + b)))
    return out


def save(url, model, out):
    rows = []
    for text, answer in prompts():
        body = {"model": model, "prompt": text, "max_tokens": 12, "temperature": 0}
        request = urllib.request.Request(url + "/v1/completions", json.dumps(body).encode(),
                                         {"Content-Type": "application/json"})
        with urllib.request.urlopen(request, timeout=120) as response:
            completion = json.load(response)["choices"][0]["text"]
        first = completion.strip().split("\n")[0]
        digits = "".join(c if c.isdigit() else " " for c in first).split()
        rows.append({"text": completion, "correct": bool(digits) and digits[0] == answer})
    with open(out, "w") as f:
        json.dump(rows, f)


def compare(a, b):
    return {"n": len(a),
            "identical_text": sum(x["text"] == y["text"] for x, y in zip(a, b, strict=True)) / len(a),
            "accuracy_a": sum(x["correct"] for x in a) / len(a),
            "accuracy_b": sum(x["correct"] for x in b) / len(b),
            "answers_lost": sum(x["correct"] and not y["correct"] for x, y in zip(a, b, strict=True)),
            "answers_gained": sum(y["correct"] and not x["correct"] for x, y in zip(a, b, strict=True))}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="command", required=True)
    s = sub.add_parser("save")
    s.add_argument("--url", default="http://127.0.0.1:8000")
    s.add_argument("--model", default="qwen")
    s.add_argument("--out", required=True)
    c = sub.add_parser("compare")
    c.add_argument("a")
    c.add_argument("b")
    a = p.parse_args()
    if a.command == "save":
        save(a.url, a.model, a.out)
    else:
        with open(a.a) as x, open(a.b) as y:
            print(json.dumps(compare(json.load(x), json.load(y)), indent=1))


if __name__ == "__main__":
    main()
