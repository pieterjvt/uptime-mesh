import os

class Config:
    WEBSITE = os.getenv("WEBSITE", "https://example.com")
    INTERVAL = int(os.getenv("INTERVAL", 10))