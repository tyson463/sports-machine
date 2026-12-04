
from historical_data import load_matches, parse_date


def test_parse_date():
    assert parse_date("04/12/2026") is not None
    assert parse_date("invalid") is None


def test_load_matches_from_csv(tmp_path):
    csv_file = tmp_path / "matches.csv"

    csv_file.write_text(
        "Date,HomeTeam,AwayTeam,FTHG,FTAG,B365H,B365D,B365A\n"
        "01/12/2026,Arsenal,Chelsea,2,0,1.80,3.50,4.50\n"
        "02/12/2026,Liverpool,Everton,1,1,2.00,3.20,3.80\n",
        encoding="utf-8"
    )

    matches = load_matches(str(csv_file))

    assert len(matches) == 2
    assert matches[0]["home_team"] == "Arsenal"
    assert matches[0]["result"] == "home"
    assert matches[0]["odds"] == (1.8, 3.5, 4.5)
    assert matches[1]["result"] == "draw"
    assert matches[1]["status"] == "completed"


def test_loader_skips_invalid_rows(tmp_path):
    csv_file = tmp_path / "bad.csv"

    csv_file.write_text(
        "Date,HomeTeam,AwayTeam,FTHG,FTAG\n"
        "invalid,Arsenal,Chelsea,2,0\n"
        "01/12/2026,Arsenal,Arsenal,2,0\n",
        encoding="utf-8"
    )

    assert load_matches(str(csv_file)) == []
    
