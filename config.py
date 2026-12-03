
import os


class Settings:
    APP_NAME = "Sports Machine"
    VERSION = "0.1.0"
    ENVIRONMENT = os.getenv("ENVIRONMENT", "development")
    DEBUG = os.getenv("DEBUG", "false").lower() == "true"


settings = Settings()

