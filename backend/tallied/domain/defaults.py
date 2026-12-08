"""Starter data for new users: a sensible category tree (editable, deletable)."""

from sqlalchemy.orm import Session

from tallied.db.models import Category, User

# name, icon (lucide), colour, kind, children
DEFAULT_CATEGORIES: list[tuple[str, str, str, str, list[str]]] = [
    (
        "Income",
        "banknote",
        "#16a34a",
        "income",
        ["Salary", "Refunds", "Interest & dividends", "Other income"],
    ),
    (
        "Housing",
        "house",
        "#7c3aed",
        "expense",
        ["Rent", "Utilities", "Internet & phone", "Furniture"],
    ),
    ("Groceries", "shopping-basket", "#ea580c", "expense", []),
    ("Eating out", "utensils", "#f59e0b", "expense", ["Restaurants", "Takeaway", "Coffee"]),
    (
        "Transport",
        "train-front",
        "#0891b2",
        "expense",
        ["Public transport", "Car", "Fuel", "Taxi & rides"],
    ),
    ("Shopping", "shopping-bag", "#db2777", "expense", ["Clothing", "Electronics", "Household"]),
    ("Health", "heart-pulse", "#dc2626", "expense", ["Pharmacy", "Doctor", "Sport"]),
    ("Subscriptions", "repeat", "#4f46e5", "expense", ["Streaming", "Software", "Memberships"]),
    ("Insurance", "shield-check", "#475569", "expense", []),
    ("Leisure", "ticket", "#9333ea", "expense", ["Travel", "Hobbies", "Events"]),
    ("Education", "graduation-cap", "#0d9488", "expense", []),
    ("Gifts & donations", "gift", "#e11d48", "expense", []),
    ("Fees & taxes", "landmark", "#64748b", "expense", ["Bank fees", "Taxes"]),
    ("Savings & investments", "piggy-bank", "#059669", "both", []),
]


# Icons (lucide names) for the default subcategories; others inherit the parent's icon.
CHILD_ICONS: dict[str, str] = {
    "Salary": "briefcase",
    "Refunds": "undo-2",
    "Interest & dividends": "trending-up",
    "Other income": "coins",
    "Rent": "key-round",
    "Utilities": "zap",
    "Internet & phone": "wifi",
    "Furniture": "sofa",
    "Restaurants": "utensils",
    "Takeaway": "package",
    "Coffee": "coffee",
    "Public transport": "train-front",
    "Car": "car",
    "Fuel": "fuel",
    "Taxi & rides": "car-taxi-front",
    "Clothing": "shirt",
    "Electronics": "laptop",
    "Household": "lamp",
    "Pharmacy": "pill",
    "Doctor": "stethoscope",
    "Sport": "dumbbell",
    "Streaming": "tv",
    "Software": "app-window",
    "Memberships": "id-card",
    "Travel": "plane",
    "Hobbies": "palette",
    "Events": "ticket",
    "Bank fees": "landmark",
    "Taxes": "receipt",
}


def seed_user(db: Session, user: User) -> None:
    for name, icon, color, kind, children in DEFAULT_CATEGORIES:
        parent = Category(user_id=user.id, name=name, icon=icon, color=color, kind=kind)
        db.add(parent)
        db.flush()
        for child in children:
            db.add(
                Category(
                    user_id=user.id,
                    name=child,
                    parent_id=parent.id,
                    icon=CHILD_ICONS.get(child, icon),
                    color=color,
                    kind=kind,
                )
            )
    db.flush()
