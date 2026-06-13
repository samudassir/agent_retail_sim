import os
from dotenv import load_dotenv

load_dotenv()

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
GEMINI_MODEL = "models/gemini-2.5-flash"

REORDER_THRESHOLD = 5
INITIAL_STOCK = 10
REORDER_QUANTITY = 5

PRODUCTS = [
    "Air Conditioner",
    "Washing Machine",
    "Dryer",
    "Refrigerator",
    "Dishwasher",
    "Range/Oven",
    "Chest Freezer",
    "Wine Cooler",
    "85-inch Smart TV",
    "Home Theater System",
]

# Manufacturer suggested retail prices
BASE_PRICES = {
    "Air Conditioner":      2500,
    "Washing Machine":      2200,
    "Dryer":                2000,
    "Refrigerator":         3500,
    "Dishwasher":           2300,
    "Range/Oven":           3000,
    "Chest Freezer":        2100,
    "Wine Cooler":          2800,
    "85-inch Smart TV":     3200,
    "Home Theater System":  4500,
}

# Seller A — BudgetMart Electronics
# Cheapest prices, mixed quality (some great, some poor), 8/10 products
# Missing: Wine Cooler, Home Theater System
SELLER_A = {
    "display_name": "BudgetMart Electronics",
    "overall_rating": 3.2,
    "price_factor": 0.85,    # 15% below base MSRP
    "max_discount": 0.15,    # will negotiate up to 15% off their quote
    "available_products": {
        "Air Conditioner", "Washing Machine", "Dryer",
        "Refrigerator", "Dishwasher", "Range/Oven",
        "Chest Freezer", "85-inch Smart TV",
    },
    "product_ratings": {
        "Air Conditioner":  4.8,  # one of their 5-star products
        "Washing Machine":  2.1,
        "Dryer":            3.5,
        "Refrigerator":     4.9,  # another strong product
        "Dishwasher":       2.3,
        "Range/Oven":       3.8,
        "Chest Freezer":    2.5,
        "85-inch Smart TV": 4.7,
    },
}

# Seller B — MidTier Appliances
# Mid-range prices, consistently good quality, 9/10 products
# Missing: Chest Freezer
SELLER_B = {
    "display_name": "MidTier Appliances",
    "overall_rating": 4.1,
    "price_factor": 0.95,    # 5% below MSRP
    "max_discount": 0.08,
    "available_products": {
        "Air Conditioner", "Washing Machine", "Dryer",
        "Refrigerator", "Dishwasher", "Range/Oven",
        "Wine Cooler", "85-inch Smart TV", "Home Theater System",
    },
    "product_ratings": {
        "Air Conditioner":      4.2,
        "Washing Machine":      4.0,
        "Dryer":                4.3,
        "Refrigerator":         4.1,
        "Dishwasher":           4.4,
        "Range/Oven":           3.9,
        "Wine Cooler":          4.0,
        "85-inch Smart TV":     4.2,
        "Home Theater System":  4.1,
    },
}

# Seller C — Premium Home Solutions
# Premium prices, excellent quality, 7/10 products
# Missing: Washing Machine, Dryer, Dishwasher
SELLER_C = {
    "display_name": "Premium Home Solutions",
    "overall_rating": 4.8,
    "price_factor": 1.05,    # 5% above MSRP (premium)
    "max_discount": 0.04,    # very little room to negotiate
    "available_products": {
        "Air Conditioner", "Refrigerator", "Range/Oven",
        "Wine Cooler", "85-inch Smart TV",
        "Home Theater System", "Chest Freezer",
    },
    "product_ratings": {
        "Air Conditioner":      4.9,
        "Refrigerator":         5.0,
        "Range/Oven":           4.8,
        "Wine Cooler":          4.9,
        "85-inch Smart TV":     5.0,
        "Home Theater System":  4.9,
        "Chest Freezer":        4.7,
    },
}

# A2A server ports — each seller runs its own HTTP server
SELLER_PORTS = {
    "Seller A": 8101,
    "Seller B": 8102,
    "Seller C": 8103,
}

SELLER_PROFILES = {
    "Seller A": SELLER_A,
    "Seller B": SELLER_B,
    "Seller C": SELLER_C,
}

# ── Composite scoring weights ─────────────────────────────────────────
# These three weights must sum to 1.0.
# Tune them to shift the agent's purchasing philosophy:
#   - Raise WEIGHT_PRICE to prioritise cost savings
#   - Raise WEIGHT_PRODUCT_RATING for customer satisfaction focus
#   - Raise WEIGHT_SELLER_RATING for reliability / after-sales focus
SCORING_WEIGHTS = {
    "price":         0.40,   # 40% — lower normalised price is better
    "product_rating": 0.40,  # 40% — per-product quality (1–5 ★)
    "seller_rating":  0.20,  # 20% — seller's overall reputation (1–5 ★)
}

# Floor rating below which we apply a quality penalty multiplier
QUALITY_PENALTY_THRESHOLD = 3.0   # product ratings below this get penalised
QUALITY_PENALTY_MULTIPLIER = 0.75  # their score is multiplied by this
