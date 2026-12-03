from scoring import score_opportunity


def test_high_quality_opportunity():
    opportunity = {
        "title": "AI Developer Opportunity",
        "description": "A detailed opportunity for developers to build AI products.",
        "category": "Technology",
        "url": "https://example.com",
        "source": "Test Source"
    }

    result = score_opportunity(opportunity)

    assert result["score"] == 100
    assert result["rating"] == "High"


def test_empty_opportunity():
    opportunity = {
        "title": "",
        "description": "",
        "category": "",
        "url": "",
        "source": ""
    }

    result = score_opportunity(opportunity)

    assert result["score"] == 20
    assert result["rating"] == "Low"
