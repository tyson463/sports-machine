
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

    # Validate URL
    valid_url = False

    try:
        parsed_url = urlparse(url)

        valid_url = (
            parsed_url.scheme in ("http", "https")
            and bool(parsed_url.netloc)
            and "." in parsed_url.netloc
            and " " not in parsed_url.netloc
        )
    except ValueError:
        valid_url = False

    # Valid URL: 20 points
    if valid_url:
        score += 20

    # Complete record bonus: 10 points
    if (
        title
        and description
        and category
        and source
        and valid_url
    ):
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
    
    
