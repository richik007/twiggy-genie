"""Reload restaurants and dishes by hand.  Run from backend/:  python -m scripts.seed  [--data PATH]"""

import argparse
from pathlib import Path

from app.database import create_database_session
from app.dataset_loader import (
    build_restaurant_and_dish_rows_from_raw_data,
    read_raw_restaurant_rows_and_dish_rows_from_dataset,
    replace_all_restaurants_and_dishes_in_database,
)
from app.settings import app_settings


def reload_restaurants_and_dishes_from_command_line() -> None:
    parser = argparse.ArgumentParser(description="Load the Twiggy dataset into the database.")
    parser.add_argument("--data", type=Path, default=app_settings.official_dataset_folder, help="A dataset file or folder.")
    raw_rows = read_raw_restaurant_rows_and_dish_rows_from_dataset(parser.parse_args().data)
    restaurants, dishes, loading_report = build_restaurant_and_dish_rows_from_raw_data(*raw_rows)
    if not restaurants or not dishes:
        raise SystemExit("No restaurants or dishes found there. The database was not changed.")
    with create_database_session() as database_session:
        replace_all_restaurants_and_dishes_in_database(database_session, restaurants, dishes)
    print(f"Seeded {len(restaurants)} restaurants and {len(dishes)} dishes.")
    print("Skipped dishes:", loading_report["skipped_dishes"], "| Columns not used:", loading_report["unknown_fields"])


if __name__ == "__main__":
    reload_restaurants_and_dishes_from_command_line()
