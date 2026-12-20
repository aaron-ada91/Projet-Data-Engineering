import os

BOT_NAME = "internships"

SPIDER_MODULES = ["internships.spiders"]
NEWSPIDER_MODULE = "internships.spiders"

# Respect du fichier robots.txt
ROBOTSTXT_OBEY = True

# Identification transparente du scraper
USER_AGENT = os.getenv(
    "SCRAPER_USER_AGENT",
    "internship-search (+https://github.com/aaron-ada91/Projet-Data-Engineering)",
)

# Limitation des requêtes
CONCURRENT_REQUESTS = 2
CONCURRENT_REQUESTS_PER_DOMAIN = 2
DOWNLOAD_DELAY = float(os.getenv("DOWNLOAD_DELAY", "2"))
DOWNLOAD_TIMEOUT = 30

# Gestion adaptative de la cadence
AUTOTHROTTLE_ENABLED = True
AUTOTHROTTLE_START_DELAY = 2
AUTOTHROTTLE_MAX_DELAY = 30
AUTOTHROTTLE_TARGET_CONCURRENCY = 1.0

# Gestion des erreurs HTTP temporaires
RETRY_ENABLED = True
RETRY_TIMES = 3
RETRY_HTTP_CODES = [429, 500, 502, 503, 504, 408]

# Désactivation des cookies
COOKIES_ENABLED = False

# Encodage et journalisation
FEED_EXPORT_ENCODING = "utf-8"
LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO")

# Pipeline de normalisation et de stockage MongoDB
ITEM_PIPELINES = {
    "internships.pipelines.InternshipsPipeline": 300,
}
