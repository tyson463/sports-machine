
from fastapi import FastAPI
from opportunity_service import add_opportunity, get_opportunities
from database import initialize_database
from scoring import score_opportunity
from football_service import analyze_match
app = FastAPI(
    title="Sports Machine",
    description="Football intelligence and match analysis platform",
    version="0.1.0"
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

    score = add_opportunity(opportunity)

    return {
        "status": "created",
        "score": score
    }


@app.get("/opportunities")
def list_opportunities():
    return get_opportunities()


@app.get("/opportunities/scored")
def list_scored_opportunities():
    opportunities = get_opportunities()

    results = []
@app.post("/football/analyze")
def football_analyze(match: dict):
    try:
        return analyze_match(match)
    except (KeyError, ValueError) as error:
        return {
            "status": "error",
            "message": str(error)
        }
    for opportunity in opportunities:
        results.append({
            **dict(opportunity),
            "score": opportunity["score"]
        })

    return results

