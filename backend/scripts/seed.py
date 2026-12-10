"""CLI script to initialize tables (if needed) and seed MEDGUARD synthetic data."""

import json
import sys
from pathlib import Path

# Ensure backend root is importable
BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.database import SessionLocal, engine
from app.models import Base
from app.services.seed_service import seed_synthetic_network


def main() -> None:
    Base.metadata.create_all(bind=engine)
    with SessionLocal() as db:
        summary = seed_synthetic_network(db)
    print(json.dumps({"seed_result": summary}, indent=2))


if __name__ == "__main__":
    main()
