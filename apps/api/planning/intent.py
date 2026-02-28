def classify_intent(question: str) -> str:
    q = question.lower()
    if any(k in q for k in ["сколько", "count", "кол-во", "количество"]):
        return "aggregation"
    if any(k in q for k in ["список", "list", "top", "перечень"]):
        return "lookup"
    return "unknown"
