
import database
from database import initialize_database
from opportunity_service import add_opportunity, get_opportunities


def test_opportunity_score_is_stored_as_number(tmp_path, monkeypatch):
    db_path = tmp_path / "test.db"
    monkeypatch.setattr(database, "DATABASE_NAME", str(db_path))

    initialize_database()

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

    result = add_opportunity(opportunity)
    saved = get_opportunities()

    assert result["score"] == 80
    assert result["rating"] == "High"
    assert len(saved) == 1
    assert isinstance(saved[0]["score"], (int, float))
    assert saved[0]["score"] == 80
  
