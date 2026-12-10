"""CLI script to initialize tables (if needed) and seed MEDGUARD synthetic data."""

import argparse
import json
import sys
from pathlib import Path

# Ensure backend root is importable
BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.database import SessionLocal, engine
from app.models import Base
from app.services.seed_service import reset_synthetic_network, seed_synthetic_network


def main() -> None:
    parser = argparse.ArgumentParser(description="Seed MEDGUARD synthetic healthcare network data.")
    parser.add_argument(
        "--reset-demo",
        action="store_true",
        help="Safely clear contaminated non-production rows and re-seed baseline demo data.",
    )
    args = parser.parse_args()

    Base.metadata.create_all(bind=engine)
    with SessionLocal() as db:
        summary = reset_synthetic_network(db) if args.reset_demo else seed_synthetic_network(db)
        db.commit()
    print(json.dumps({"seed_result": summary}, indent=2))


if __name__ == "__main__":
    main()
