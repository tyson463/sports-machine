
from fastapi import FastAPI, HTTPException

from opportunity_service import add_opportunity, get_opportunities
from database import initialize_database
from football_service import analyze_match
from football_data import create_fixture
from fixture_service import save_fixture, get_fixtures
from football_intelligence_service import analyze_football_fixture


app = FastAPI(
    title="Sports Machine",
    description="Football intelligence and match analysis platform",
    version="0.2.0"
)

initialize_database()


@app.get("/")
def home():
    return {
        "status": "active",
        "message": "Sports Machine is running!"
    }


@app.get("/health")
def health():
    return {"healthy": True}


@app.get("/football/health")
def football_health():
    return {
        "status": "active",
        "module": "football intelligence"
    }


@app.post("/opportunities")
def create_opportunity(
    title: str,
    description: str = "",
    category: str = "",
    source: str = "",
    url: str = ""
):
    opportunity = {
        "title": title,
        "description": description,
        "category": category,
        "source": source,
        "url": url
    }

    score_result = add_opportunity(opportunity)

    return {
        "status": "created",
        "score": score_result["score"],
        "rating": score_result["rating"]
    }


@app.get("/opportunities")
def list_opportunities():
    return get_opportunities()


@app.get("/opportunities/scored")
def list_scored_opportunities():
    opportunities = get_opportunities()

    results = []

    for opportunity in opportunities:
        item = dict(opportunity)
        numeric_score = item["score"]

        if numeric_score >= 70:
            rating = "High"
        elif numeric_score >= 40:
            rating = "Medium"
        else:
            rating = "Low"

        item["score"] = numeric_score
        item["rating"] = rating

        results.append(item)

    return results


@app.post("/football/analyze")
def football_analyze(match: dict):
    try:
        return analyze_match(match)
    except (KeyError, ValueError) as error:
        raise HTTPException(status_code=422, detail=str(error))


@app.post("/football/intelligence/analyze")
def football_intelligence_analyze(request: dict):
    try:
        return analyze_football_fixture(
            home_team=request.get("home_team"),
            away_team=request.get("away_team"),
            kickoff=request.get("kickoff"),
            matches=request.get("matches"),
            home_players=request.get("home_players"),
            away_players=request.get("away_players")
        )
    except (KeyError, ValueError, TypeError) as error:
        raise HTTPException(status_code=422, detail=str(error))


@app.post("/football/fixtures/validate")
def validate_football_fixture(fixture: dict):
    try:
        validated_fixture = create_fixture(
            fixture.get("home_team"),
            fixture.get("away_team"),
            fixture.get("kickoff"),
            fixture.get("competition")
        )

        storage_result = save_fixture(validated_fixture)

        return {
            "status": "valid",
            "storage": storage_result,
            "fixture": validated_fixture
        }

    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error))


@app.get("/football/fixtures")
def list_football_fixtures():
    return get_fixtures()
    
