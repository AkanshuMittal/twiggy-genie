"""Seed restaurants and dishes. Run: python scripts/seed_catalog.py"""

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.db.session import get_session_factory  # noqa: E402
from app.services.catalog_data import CatalogError, load_catalog  # noqa: E402
from app.services.catalog_seed import seed_catalog  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, default=ROOT / "data")
    args = parser.parse_args()

    try:
        restaurants, dishes = load_catalog(args.data_dir)
    except (OSError, CatalogError, ValueError) as error:
        sys.exit(f"Dataset problem, nothing was written: {error}")

    try:
        with get_session_factory()() as db:
            seed_catalog(db, restaurants, dishes)
    except Exception as error:
        # The full message could show connection details.
        sys.exit(f"Seeding failed and was rolled back: {type(error).__name__}")

    print(f"Seeded {len(restaurants)} restaurants and {len(dishes)} dishes.")


if __name__ == "__main__":
    main()