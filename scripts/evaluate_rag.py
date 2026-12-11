"""Run with python -m scripts.evaluate_rag."""
from rag import embedder, load, search


if __name__ == "__main__":
    cases = [
        ("milk shop dairy cold storage milk supplier location", "smeda-dairy.pdf"),
        ("how do I set a financial savings goal and save every week", "cfpb-savings.pdf"),
        ("investment goals risk tolerance and investment professional background", "sec-goals.txt"),
        ("medical retail shop hospital equipment supplies", "smeda-retail.pdf"),
        ("manage bill due dates and pay timing with irregular income and an emergency cash reserve",
         "cfpb-emergency-cashflow.txt"),
    ]
    model = embedder()
    knowledge = load(model)
    passed = 0
    for query, source in cases:
        hits = search(model, knowledge, query)
        rank = next((i for i, hit in enumerate(hits, 1) if hit["file"] == source), None)
        passed += rank is not None
        print(f"{query}: expected {source}, rank {rank}; retrieved {[hit['file'] for hit in hits]}")
    print(f"Recall@4: {passed}/{len(cases)}")
    raise SystemExit(passed != len(cases))

