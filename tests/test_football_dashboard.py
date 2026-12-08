from football_dashboard import football_dashboard


def test_dashboard_is_a_mobile_friendly_live_html_page():
    response = football_dashboard()
    assert response.status_code == 200
    assert "text/html" in response.media_type
    body = response.body.decode("utf-8")
    assert "Sports Machine Desk" in body
    assert 'fetch("/slips/football/automatic?horizon_hours=72"' in body
    assert "No automated bet placement" in body
    assert "Africa/Nairobi" in body
