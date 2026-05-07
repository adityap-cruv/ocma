import os
import dotenv

dotenv.load_dotenv()


MONGO_URL = "mongodb+srv://aadityasoni901:6vyazKeqJemF4jlG@genuin.ambrxx9.mongodb.net"
DB_NAME = os.getenv("DB_NAME", "genuin")
SHARD_ID = int(os.getenv("SHARD_ID", 0))       # This Node's ID
TOTAL_NODES = int(os.getenv("TOTAL_NODES", 1)) # Total Shards
API_KEY = os.getenv("API_KEY", "dev-secret-key") # API Key for authentication
ENCRYPTION_KEY = os.getenv("ENCRYPTION_KEY", "J9Z5Z5Z5Z5Z5Z5Z5Z5Z5Z5Z5Z5Z5Z5Z5Z5Z5Z5Z5Z5U=") # Default Fernet key for dev
EMAIL_PROVIDER = os.getenv("EMAIL_PROVIDER", "gmail") # Default email provider (gmail, mailgun, etc.)
OPENROUTER_API_KEY = os.getenv("OPENROUTER_API_KEY", "")
# AWS Config
AWS_ACCESS_KEY_ID = os.getenv("AWS_ACCESS_KEY_ID")
AWS_SECRET_ACCESS_KEY = os.getenv("AWS_SECRET_ACCESS_KEY")
AWS_REGION = os.getenv("AWS_REGION", "ap-south-1")
AWS_S3_BUCKET_NAME = os.getenv("BUCKET", "cms-email-attachments")
DISABLE_WATCHER = os.getenv("DISABLE_WATCHER", "False").lower() == "true" # Disable IMAP watcher if True

# SMTP Config
SMTP_TIMEOUT_SECONDS = int(os.getenv("SMTP_TIMEOUT_SECONDS", "30"))
SMTP_POOL_ENABLED = os.getenv("SMTP_POOL_ENABLED", "false").strip().lower() in {
    "1",
    "true",
    "yes",
    "on",
}
SMTP_POOL_IDLE_TTL_SECONDS = max(0, int(os.getenv("SMTP_POOL_IDLE_TTL_SECONDS", "300")))
SMTP_POOL_MAX_CONNECTIONS = max(1, int(os.getenv("SMTP_POOL_MAX_CONNECTIONS", "20")))
ENV = os.getenv("ENV", "local")
