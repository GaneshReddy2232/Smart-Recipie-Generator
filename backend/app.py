# app.py
from flask import Flask, render_template, request, redirect, url_for
import json
import os
from datetime import datetime

app = Flask(__name__)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
RECIPES_PATH = os.path.join(BASE_DIR, "recipe_db.json")
RATINGS_PATH = os.path.join(BASE_DIR, "ratings.json")
SUBS_PATH = os.path.join(BASE_DIR, "models", "substitutions.json")


# -------------------------
# Load recipe & substitution DBs (with friendly error messages)
# -------------------------
def load_json_safely(path, default=None):
    if not os.path.exists(path):
        return default
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception as e:
        # If file exists but is invalid, return default (app will handle)
        print(f"Warning: Failed to load JSON from {path}: {e}")
        return default


RECIPES = load_json_safely(RECIPES_PATH, default=[])
if RECIPES is None:
    RECIPES = []

SUBS = load_json_safely(SUBS_PATH, default={})
if SUBS is None:
    SUBS = {}

# -------------------------
# Ratings file initialization and helpers
# -------------------------
DEFAULT_RATINGS_CONTENT = {"ratings": [], "favorites": []}


def init_ratings_file():
    """
    Ensure ratings.json exists and has a valid structure.
    If file is missing or invalid, create/overwrite with a default structure.
    """
    if not os.path.exists(RATINGS_PATH):
        try:
            with open(RATINGS_PATH, "w", encoding="utf-8") as f:
                json.dump(DEFAULT_RATINGS_CONTENT, f, indent=2)
            return
        except Exception as e:
            print(f"Error creating ratings file: {e}")
            return
    # If exists, validate
    try:
        with open(RATINGS_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict) or "ratings" not in data or "favorites" not in data:
            raise ValueError("Invalid ratings.json structure")
    except Exception:
        # Repair the file
        try:
            with open(RATINGS_PATH, "w", encoding="utf-8") as f:
                json.dump(DEFAULT_RATINGS_CONTENT, f, indent=2)
            print("Repaired invalid ratings.json with default content.")
        except Exception as e:
            print(f"Error repairing ratings file: {e}")


def read_ratings():
    init_ratings_file()
    with open(RATINGS_PATH, "r", encoding="utf-8") as f:
        return json.load(f)


def write_ratings(data):
    with open(RATINGS_PATH, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)


# ensure ratings file exists at startup
init_ratings_file()

def normalize_ingredients_from_form(form):
    items = form.getlist("ingredients") or []
    if not items:
        raw = form.get("ingredients_text", "") or form.get("ingredients", "") or ""
        items = [i.strip() for i in raw.split(",") if i.strip()]
    normalized = []
    seen = set()
    for it in items:
        key = it.lower().strip()
        if key and key not in seen:
            seen.add(key)
            normalized.append(key)
    return normalized


# -------------------------
# Recipe scoring & substitutions
# -------------------------
def score_recipe(recipe, ingredients, filters):
    """
    Simple scoring:
      - fraction of recipe ingredients matched by provided ingredients
      - penalties for dietary mismatches
      - penalty for exceeding max_time
    """
    try:
        recipe_ing = set(i.lower() for i in recipe.get("ingredients", []))
    except Exception:
        recipe_ing = set()
    provided = set(i.lower() for i in ingredients)
    if not recipe_ing:
        return 0.0
    matched = recipe_ing & provided
    score = len(matched) / len(recipe_ing)

    diet = filters.get("diet")
    if diet:
        d = diet.lower()
        if d == "vegetarian" and recipe.get("non_vegetarian", False):
            score -= 0.5
        if d == "gluten-free" and not recipe.get("gluten_free", False):
            score -= 0.3
        if d == "nonveg":
            # Nonveg preference: slightly prefer non-veg recipes (no strict exclusion)
            if recipe.get("non_vegetarian", False):
                score += 0.05

    max_time = filters.get("max_time")
    if max_time:
        try:
            if recipe.get("time_minutes") and int(recipe.get("time_minutes", 0)) > int(max_time):
                score -= 0.2
        except Exception:
            pass

    # keep within sensible bounds
    return round(max(score, -1.0), 4)


def suggest_substitutions(missing):
    """
    Map missing ingredient tokens to substitution suggestions from SUBS.
    """
    out = {}
    for m in missing:
        if not m:
            continue
        key = m.lower()
        if key in SUBS:
            out[m] = SUBS[key]
    return out

def get_unique_ingredients():
    """
    Collect unique ingredient tokens from RECIPES and return
    a sorted list for display in templates.
    """
    uniq = set()
    for r in RECIPES:
        for ing in r.get("ingredients", []):
            if ing and isinstance(ing, str):
                uniq.add(ing.strip())
    # sort alphabetically (case-insensitive)
    return sorted(uniq, key=lambda x: x.lower())

# -------------------------
# Routes
# -------------------------

@app.route("/", methods=["GET", "POST"])
def index():
    """
    GET: render search form with dynamic ingredient list.
    POST: process selected ingredients + filters and render results.
    """
    # compute ingredient options for the template (always)
    ingredient_options = get_unique_ingredients()

    if request.method == "POST":
        # ingredients from checkboxes or comma input
        # note: normalize_ingredients_from_form should use 'ingredients' and 'ingredients_text'
        ingredients = normalize_ingredients_from_form(request.form)

        # filters
        diet = request.form.get("diet", "") or ""
        cuisine = request.form.get("cuisine", "") or ""
        max_time = request.form.get("max_time", "") or ""
        filters = {"diet": diet, "max_time": max_time, "cuisine": cuisine}

        matched = []
        for r in RECIPES:
            # optional strict cuisine filtering
            if cuisine:
                try:
                    if str(r.get("cuisine", "")).lower() != cuisine.lower():
                        continue
                except Exception:
                    continue

            s = score_recipe(r, ingredients, filters)
            if s > 0:
                missing = [
                    ing for ing in r.get("ingredients", []) 
                    if ing.lower() not in [p.lower() for p in ingredients]
                ]
                subs = suggest_substitutions(missing)
                matched.append({
                    **r,
                    "score": round(s, 2),
                    "missing": missing,
                    "subs": subs
                })

        matched = sorted(matched, key=lambda x: x.get("score", 0), reverse=True)
        return render_template(
            "results.html",
            recipes=matched,
            ingredients=ingredients,
            diet=diet,
            cuisine=cuisine,
            max_time=max_time,
            ingredient_options=ingredient_options
        )

    # GET: render page with ingredient options
    return render_template("index.html", ingredient_options=ingredient_options, ingredients=[], diet="", cuisine="", max_time="")


@app.route("/recipe/<rid>", methods=["GET", "POST"])
def recipe_detail(rid):
    """
    Display recipe details. Accept POST to submit a rating.
    """
    recipe = next((r for r in RECIPES if r.get("id") == rid), None)
    if not recipe:
        return "Recipe not found", 404

    if request.method == "POST":
        # rating form posted
        try:
            rating = int(request.form.get("rating", 0))
        except Exception:
            rating = 0
        data = read_ratings()
        data.setdefault("ratings", []).append({
            "id": rid,
            "rating": rating,
            "time": datetime.utcnow().isoformat()
        })
        write_ratings(data)
        return redirect(url_for("recipe_detail", rid=rid))

    # GET
    return render_template("recipe.html", recipe=recipe)


@app.route("/favorites", methods=["GET", "POST"])
def favorites():
    """
    GET: show favorites (reads from ratings.json -> favorites list)
    POST: toggle save/unsave favorite via form (if recipe_id provided)
    """
    if request.method == "POST":
        recipe_id = request.form.get("recipe_id")
        if recipe_id:
            data = read_ratings()
            favs = data.setdefault("favorites", [])
            if recipe_id in favs:
                favs.remove(recipe_id)
            else:
                favs.append(recipe_id)
            write_ratings(data)
        return redirect(url_for("favorites"))

    data = read_ratings()
    fav_ids = data.get("favorites", []) if isinstance(data, dict) else []
    favs = [r for r in RECIPES if r.get("id") in fav_ids]
    return render_template("results.html", recipes=favs, ingredients=[], diet="", cuisine="")


@app.route("/health")
def health():
    return {"status": "ok"}


# -------------------------
# App entry
# -------------------------
if __name__ == "__main__":
    # Helpful startup messages if data missing
    if not RECIPES:
        print(f"Warning: No recipes loaded from {RECIPES_PATH}. Ensure the file exists and contains valid JSON.")
    if not SUBS:
        print(f"Note: No substitutions loaded from {SUBS_PATH} (file missing or empty).")
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 5000)), debug=True)
