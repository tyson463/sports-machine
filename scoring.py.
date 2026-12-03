def score_opportunity(opportunity):
    score = 0

    title = opportunity.get("title", "")
    description = opportunity.get("description", "")
    category = opportunity.get("category", "")

    if title:
        score += 20

    if len(description) > 50:
        score += 20

    if category:
        score += 15

    if opportunity.get("url"):
        score += 15

    if opportunity.get("source"):
        score += 10

    score += 20

    return {
        "score": min(score, 100),
        "rating": (
            "High" if score >= 75
            else "Medium" if score >= 45
            else "Low"
        )
    }
