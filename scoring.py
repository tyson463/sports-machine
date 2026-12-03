
from urllib.parse import urlparse


def score_opportunity(opportunity):
    score = 0

    title = str(opportunity.get("title", "")).strip()
    description = str(opportunity.get("description", "")).strip()
    category = str(opportunity.get("category", "")).strip()
    source = str(opportunity.get("source", "")).strip()
    url = str(opportunity.get("url", "")).strip()

    # Title quality: 15 points
    if len(title) >= 5:
        score += 15

    # Description quality: up to 25 points
    if len(description) >= 50:
        score += 15
    if len(description) >= 150:
        score += 10

    # Category: 10 points
    if category:
        score += 10

    # Source information: 10 points
    if source:
        score += 10

    # Valid HTTP/HTTPS URL: 20 points
    try:
        parsed_url = urlparse(url)
        if parsed_url.scheme in ("http", "https") and parsed_url.netloc:
            score += 20
    except ValueError:
        pass

    # Complete record bonus: 10 points
    if title and description and category and source and url:
        score += 10

    rating = (
        "High" if score >= 70
        else "Medium" if score >= 40
        else "Low"
    )

    return {
        "score": score,
        "rating": rating
    }
    
