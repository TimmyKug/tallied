"""Known-merchant starter categorisation."""

from tallied.automation.known import match, normalise
from tallied.db.models import TransactionType

OUT, IN = TransactionType.WITHDRAWAL, TransactionType.DEPOSIT


def test_normalise_folds_umlauts_and_punctuation():
    assert normalise("Bäckerei Müller-Groß, E.ON") == "BAECKEREI MUELLER GROSS E ON"


def test_match_common_merchants():
    assert match("REWE Markt GmbH Kartenzahlung", OUT) == "Groceries"
    assert match("dm-drogerie markt Fil. 1234", OUT) == "Shopping / Household"
    assert match("DB Vertrieb GmbH", OUT) == "Transport / Public transport"
    assert match("Lieferando.de", OUT) == "Eating out / Takeaway"
    assert match("Uber Eats", OUT) == "Eating out / Takeaway"
    assert match("UBER *TRIP", OUT) == "Transport / Taxi & rides"
    assert match("Stadtwerke Musterstadt Abschlag", OUT) == "Housing / Utilities"
    assert match("H&M Online", OUT) == "Shopping / Clothing"
    assert match("Example GmbH LOHN/GEHALT 11/26", IN) == "Income / Salary"


def test_match_respects_direction_and_word_boundaries():
    assert match("Example GmbH Gehalt", OUT) is None
    assert match("REWE", IN) is None
    assert match("Lohnsteuerhilfe Verein", IN) is None
    assert match("Realitätscheck Coaching", OUT) is None
    assert match("Jane Doe", OUT) is None


def test_new_transaction_from_known_merchant_is_categorised(client, checking):
    r = client.post(
        "/api/transactions",
        json={
            "splits": [
                {
                    "date": "2026-03-03",
                    "amount": "23.45",
                    "source_id": checking["id"],
                    "destination_name": "EDEKA Center Musterstadt",
                }
            ]
        },
    )
    assert r.status_code == 201, r.text
    s = client.get(f"/api/transactions/{r.json()['splits'][0]['id']}").json()["splits"][0]
    assert s["category"]["name"] == "Groceries"
    assert s["provenance"]["category_id"] == {"by": "known", "locked": False}


def test_user_category_wins_over_known_merchant(client, checking):
    r = client.post(
        "/api/transactions",
        json={
            "splits": [
                {
                    "date": "2026-03-03",
                    "amount": "40",
                    "source_id": checking["id"],
                    "destination_name": "Lidl",
                    "category_name": "Gifts & donations",
                }
            ]
        },
    )
    s = client.get(f"/api/transactions/{r.json()['splits'][0]['id']}").json()["splits"][0]
    assert s["category"]["name"] == "Gifts & donations"


def test_similar_uncategorized_offers_same_payee_only(client, checking):
    def tx(payee):
        r = client.post(
            "/api/transactions",
            json={
                "splits": [
                    {
                        "date": "2026-03-03",
                        "amount": "5",
                        "source_id": checking["id"],
                        "destination_name": payee,
                    }
                ]
            },
        )
        return r.json()["splits"][0]["id"]

    a, b, c = tx("Corner Bakery"), tx("Corner Bakery"), tx("Other Shop")
    client.patch(f"/api/transactions/{a}", json={"category_name": "Eating out / Coffee"})
    sim = client.get(f"/api/transactions/{a}/similar").json()
    assert sim == {"payee": "Corner Bakery", "ids": [b]}
    assert c not in sim["ids"]
