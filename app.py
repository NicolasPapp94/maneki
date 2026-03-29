import re
import time
from flask import Flask, render_template, jsonify
import requests
from bs4 import BeautifulSoup

app = Flask(__name__)

WHOLESALE_URL = "https://wholesalegaming.com/pokemon/"
DOLARHOY_URL = "https://dolarhoy.com/"
BASE_URL = "https://wholesalegaming.com"

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    )
}

# Simple in-memory cache
_cache = {}
CACHE_TTL = 1800  # 30 minutes


def parse_ars_price(text):
    """Parse an Argentine peso price string robustly.

    Handles formats:
      "1415.000"  -> 1415.0   (dot = decimal, 3 decimal places)
      "1.415,00"  -> 1415.0   (dot = thousands, comma = decimal)
      "1415,00"   -> 1415.0   (comma = decimal)
      "$1415"     -> 1415.0
    """
    clean = re.sub(r"[^\d.,]", "", text.strip())
    if not clean:
        return None
    if "." in clean and "," in clean:
        clean = clean.replace(".", "").replace(",", ".")
    elif "," in clean:
        clean = clean.replace(",", ".")
    match = re.search(r"\d+\.?\d*", clean)
    if match:
        return float(match.group())
    return None


def get_dolar_blue():
    try:
        r = requests.get(DOLARHOY_URL, headers=HEADERS, timeout=10)
        r.raise_for_status()
        soup = BeautifulSoup(r.text, "lxml")

        for cotizacion in soup.select(".cotizacion"):
            link = cotizacion.find("a", href=True)
            if link and "blue" in link["href"].lower():
                val_el = cotizacion.select_one(".values .venta .val")
                if val_el:
                    value = parse_ars_price(val_el.get_text(strip=True))
                    if value:
                        return value

        return None
    except Exception as e:
        print(f"Error fetching dolar blue: {e}")
        return None



def search_image_ddg(name):
    """Search DuckDuckGo Images for a product and return first image URL."""
    try:
        from ddgs import DDGS
        query = f"{name} pokemon product"
        with DDGS() as ddgs:
            results = list(ddgs.images(query, max_results=1))
        if results:
            return results[0].get("image")
    except Exception as e:
        print(f"DDG search failed for '{name}': {e}")
    return None


def scrape_products():
    try:
        r = requests.get(WHOLESALE_URL, headers=HEADERS, timeout=15)
        r.raise_for_status()
        soup = BeautifulSoup(r.text, "lxml")

        products = []

        for row in soup.find_all("tr"):
            cells = row.find_all("td")
            if len(cells) < 3:
                continue

            name_cell = cells[0]
            price_cell = cells[2]

            link = name_cell.find("a", href=True)
            if not link:
                continue

            name = link.get_text(strip=True)
            href = link["href"]

            if href.startswith("http"):
                product_url = href
            elif href.startswith("/"):
                product_url = BASE_URL + href
            else:
                product_url = BASE_URL + "/" + href.lstrip("/")

            if re.match(r"^(Specials|Categories|News|View All)", name, re.I):
                continue

            price_text = price_cell.get_text(strip=True)
            match = re.search(r"\$?([\d,]+\.?\d*)", price_text.replace(",", ""))
            if not match:
                continue

            price_usd = float(match.group(1))
            if price_usd <= 0:
                continue

            status_text = cells[3].get_text(strip=True).lower() if len(cells) > 3 else ""
            in_stock = "out" not in status_text and "back" not in status_text and bool(status_text)

            products.append({
                "name": name,
                "url": product_url,
                "price_usd": price_usd,
                "image": None,
                "in_stock": in_stock,
                "status": cells[3].get_text(strip=True) if len(cells) > 3 else "",
            })

        return products
    except Exception as e:
        print(f"Error scraping products: {e}")
        return []


def fetch_all_data():
    now = time.time()
    if _cache.get("timestamp") and now - _cache["timestamp"] < CACHE_TTL:
        return _cache.get("products", []), _cache.get("dolar")

    products = scrape_products()
    dolar = get_dolar_blue()

    # Always search images via DuckDuckGo (sequential to avoid rate-limiting)
    for i, p in enumerate(products):
        img = search_image_ddg(p["name"])
        if img:
            products[i]["image"] = img
        time.sleep(0.8)

    _cache["products"] = products
    _cache["dolar"] = dolar
    _cache["timestamp"] = now

    return products, dolar


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/api/products")
def api_products():
    products, dolar = fetch_all_data()
    return jsonify({"products": products, "dolar_blue": dolar})


@app.route("/api/refresh")
def api_refresh():
    _cache.clear()
    products, dolar = fetch_all_data()
    return jsonify({"products": products, "dolar_blue": dolar})


if __name__ == "__main__":
    app.run(debug=True, port=5050)
