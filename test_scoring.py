
from scoring import score_opportunity


def test_high_quality_opportunity():
    opportunity = {
        "title": "Strong Football Analysis",
        "description": (
            "Detailed analysis of recent team form, squad "
            "availability, opponent quality and verified "
            "match statistics."
        ),
        "category": "football",
        "source": "verified_test",
        "url": "https://www.premierleague.com/"
    }

    result = score_opportunity(opportunity)

    assert result["score"] == 80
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

    assert result["score"] == 0
    assert result["rating"] == "Low"


def test_invalid_url_gets_no_url_points():
    opportunity = {
        "title": "Football Analysis",
        "description": "A detailed football analysis with sufficient information.",
        "category": "football",
        "source": "test",
        "url": "not-a-url"
    }

    result = score_opportunity(opportunity)

    assert result["score"] == 40
    assert result["rating"] == "Medium"


def test_missing_category_and_source():
    opportunity = {
        "title": "Football Analysis",
        "description": "A detailed football analysis with sufficient information.",
        "category": "",
        "source": "",
        "url": "https://www.premierleague.com/"
    }

    result = score_opportunity(opportunity)

    assert result["score"] == 50
    assert result["rating"] == "Medium"
    
