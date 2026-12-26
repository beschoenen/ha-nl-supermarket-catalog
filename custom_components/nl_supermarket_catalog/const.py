"""Constants for NL Supermarket Catalog."""

from datetime import timedelta

DOMAIN = "nl_supermarket_catalog"

SHOPS = {"ah": "Albert Heijn", "jumbo": "Jumbo", "plus": "Plus"}

CONF_SHOP = "shop"
CONF_PATH = "path"
CONF_INTERVAL = "interval_days"
CONF_IMPORT = "import_tiles"

SUBENTRY_TILE = "tile"
CONF_CATEGORY = "category"
CONF_TITLE = "title"
CONF_SEARCH = "search"
CONF_MODE = "mode"
# A list of id and name, because Home Assistant does not keep the order of the keys of stored settings.
CONF_PRODUCTS = "products"
CONF_MAX_PRODUCTS = "max_products"
MODE_PICK = "pick"
MODE_FOLLOW = "follow"

CATALOG_DIR = "shopping_catalogs"
DEFAULT_INTERVAL_DAYS = 1
MAX_INTERVAL_DAYS = 30
DEFAULT_MAX_PRODUCTS = 8
MAX_PRODUCTS = 50
MAX_PICK_RESULTS = 300

# Limit of Shopping List Catalog.
MAX_CATALOG_BYTES = 1_000_000

SOURCE_URL = "https://raw.githubusercontent.com/supermarkt/checkjebon/main/data/supermarkets.json"
SOURCE_COMMITS_URL = "https://api.github.com/repos/supermarkt/checkjebon/commits"
SOURCE_PATH = "data/supermarkets.json"
MAX_SOURCE_BYTES = 50_000_000
SOURCE_CACHE = timedelta(minutes=10)

TICK = timedelta(hours=1)
# Without slack, an hourly tick that lands seconds early makes a daily update drift by an hour a day.
TICK_SLACK = timedelta(minutes=10)
RETRY_AFTER = timedelta(hours=6)
STALE_AFTER = timedelta(days=14)
