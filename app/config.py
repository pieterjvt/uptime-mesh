import os

class Config:
    NODE_ID = os.getenv("NODE_ID", "node-test")
    WEBSITE = os.getenv("WEBSITE", "https://example.com")

    INTERVAL = int(os.getenv("INTERVAL", 5))
    TIMEOUT = float(os.getenv("TIMEOUT", 3))

    EXPECTED_STATUS = int(os.getenv("EXPECTED_STATUS", 200))

    MAX_MEASUREMENT_AGE = 15