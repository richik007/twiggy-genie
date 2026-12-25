"""Loads the Twiggy dataset (JSON or CSV files) into the database.

We don't know the dataset's exact column names in advance, so each field is looked up from a list of
likely names ("price", "cost", "price_inr" ...). Any column we couldn't use is reported by scripts/seed.py.
"""

import csv
import json
import re
from datetime import datetime
from pathlib import Path
from statistics import median
from typing import Any

from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from app.database import wait_until_no_other_copy_sets_up_the_database
from app.guardrails import LABEL_THAT_MEANS_THE_RESTAURANT_TOLD_US_NOTHING
from app.location import convert_city_name_to_standard_spelling
from app.models import CartItemTable, CartTable, DishTable, OrderConfirmationTable, RestaurantTable
from app.settings import app_settings
from app.untrusted_text import clean_a_name_from_the_dataset

# fmt: off
POSSIBLE_COLUMN_NAMES_FOR_EACH_RESTAURANT_FIELD = {
    "id": ["id", "restaurant_id", "rid"],
    "name": ["name", "restaurant_name", "title"],
    "description": ["description", "about", "desc"],
    "city": ["city"],
    "area": ["area", "locality", "neighbourhood", "neighborhood", "address"],
    "lat": ["lat", "latitude"],
    "lng": ["lng", "lon", "long", "longitude"],
    "cuisines": ["cuisines", "cuisine", "cuisine_types"],
    "rating": ["rating", "avg_rating", "stars"],
    "is_open": ["is_open", "open", "isopen", "status"],
    "opens_at": ["opens_at", "open_time", "opening_time", "opens"],
    "closes_at": ["closes_at", "close_time", "closing_time", "closes"],
    "hours": ["hours", "open_hours", "timings", "opening_hours"],
}
POSSIBLE_COLUMN_NAMES_FOR_EACH_DISH_FIELD = {
    "id": ["id", "dish_id", "item_id"],
    "restaurant_id": ["restaurant_id", "rid", "restaurant"],
    "name": ["name", "dish_name", "item_name", "title"],
    "description": ["description", "desc", "about"],
    "cuisine": ["cuisine", "category"],
    "diet_type": ["diet_type", "veg_type", "veg_nonveg", "veg_or_nonveg", "food_type", "type", "diet", "is_veg", "veg"],
    "is_jain": ["is_jain", "jain", "jain_friendly", "jainfriendly"],
    "spice_level": ["spice_level", "spice", "spiciness", "spicy"],
    "allergens": ["allergens", "allergen", "contains"],
    "price": ["price", "cost", "price_inr", "mrp"],
    "prep_time_min": ["prep_time_min", "prep_time", "prep_minutes", "prep_time_mins", "preparation_time"],
    "rating": ["rating", "avg_rating"],
    "is_available": ["is_available", "available", "in_stock"],
    "tags": ["tags", "labels"],
}
COLUMNS_THAT_MAY_HOLD_A_RESTAURANTS_OWN_MENU = ("dishes", "menu", "items", "menu_items")
SPICE_WORDS_CONVERTED_TO_OUR_0_TO_5_SCALE = {
    "none": 0, "no": 0, "not spicy": 0, "mild": 1, "low": 1, "medium": 3, "moderate": 3,
    "spicy": 4, "hot": 4, "high": 4, "very hot": 5, "extra hot": 5, "very spicy": 5, "extra spicy": 5, "fiery": 5,
}
# fmt: on
HIGHEST_SPICE_LEVEL_WE_USE = 5


# ---------- reading files ----------


def read_json_or_csv_file(file_path: Path) -> Any:
    if file_path.suffix.lower() == ".json":
        return json.loads(file_path.read_text(encoding="utf-8"))
    with file_path.open(newline="", encoding="utf-8-sig") as open_csv_file:
        return list(csv.DictReader(open_csv_file))


def read_raw_restaurant_rows_and_dish_rows_from_dataset(dataset_path: Path) -> tuple[list[dict], list[dict]]:
    if dataset_path.is_file():
        files_to_read = [dataset_path]
    else:
        files_to_read = sorted(one_file for one_file in dataset_path.iterdir() if one_file.suffix.lower() in {".json", ".csv"})
    names_that_exist_as_json = {one_file.stem for one_file in files_to_read if one_file.suffix.lower() == ".json"}
    raw_restaurant_rows: list[dict] = []
    raw_dish_rows: list[dict] = []
    for one_file in files_to_read:
        if one_file.suffix.lower() == ".csv" and one_file.stem in names_that_exist_as_json:
            continue  # the same rows again in another format: loading both would double every dish
        lowercase_file_name = one_file.stem.lower()
        if "intent" in lowercase_file_name:
            continue  # the sample intents are for the evals, not for the database
        file_content = read_json_or_csv_file(one_file)
        if isinstance(file_content, dict):  # e.g. {"restaurants": [...], "dishes": [...]}
            for top_level_key, top_level_value in file_content.items():
                if not isinstance(top_level_value, list):
                    continue
                if "restaurant" in top_level_key.lower():
                    raw_restaurant_rows += top_level_value
                elif any(word in top_level_key.lower() for word in ("dish", "menu", "item")):
                    raw_dish_rows += top_level_value
        elif "restaurant" in lowercase_file_name:
            raw_restaurant_rows += file_content
        elif any(word in lowercase_file_name for word in ("dish", "menu", "item", "food")):
            raw_dish_rows += file_content
        elif file_content and any(column.lower() in {"dishes", "menu", "cuisines"} for column in file_content[0]):
            raw_restaurant_rows += file_content
        else:
            raw_dish_rows += file_content
    return raw_restaurant_rows, raw_dish_rows


# ---------- turning messy values into clean ones ----------


def flatten_row_and_lowercase_its_column_names(raw_row: dict) -> dict:
    """Lower-case every key and lift nested dicts (like "location": {"lat": .., "lng": ..}) up one level."""
    clean_row: dict[str, Any] = {}
    for column_name, column_value in raw_row.items():
        if isinstance(column_value, dict):
            for nested_name, nested_value in column_value.items():
                clean_row.setdefault(str(nested_name).strip().lower(), nested_value)
        else:
            clean_row[str(column_name).strip().lower()] = column_value
    location_value = clean_row.get("location")
    if isinstance(location_value, (list, tuple)) and len(location_value) == 2:
        clean_row.setdefault("lat", location_value[0])
        clean_row.setdefault("lng", location_value[1])
    elif isinstance(location_value, str):
        latitude_comma_longitude = re.fullmatch(r"\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*", location_value)
        if latitude_comma_longitude:
            clean_row.setdefault("lat", latitude_comma_longitude.group(1))
            clean_row.setdefault("lng", latitude_comma_longitude.group(2))
        else:
            clean_row.setdefault("area", location_value)
    return clean_row


def pick_first_filled_value_from_possible_columns(clean_row: dict, possible_column_names: list[str]) -> Any:
    for column_name in possible_column_names:
        column_value = clean_row.get(column_name)
        if column_value is not None and column_value != "":
            return column_value
    return None


def find_restaurant_field_in_row(clean_row: dict, field_name: str) -> Any:
    return pick_first_filled_value_from_possible_columns(clean_row, POSSIBLE_COLUMN_NAMES_FOR_EACH_RESTAURANT_FIELD[field_name])


def find_dish_field_in_row(clean_row: dict, field_name: str) -> Any:
    return pick_first_filled_value_from_possible_columns(clean_row, POSSIBLE_COLUMN_NAMES_FOR_EACH_DISH_FIELD[field_name])


def convert_text_to_decimal_number_or_none(raw_value) -> float | None:
    if raw_value is None or raw_value == "":
        return None
    try:
        return float(str(raw_value).replace(",", "").strip())
    except ValueError:
        return None


def pull_first_whole_number_out_of_text(raw_value, value_if_no_number_found: int) -> int:
    if raw_value is None:
        return value_if_no_number_found
    first_number_found = re.search(r"\d+(?:\.\d+)?", str(raw_value).replace(",", ""))
    if not first_number_found:
        return value_if_no_number_found
    return int(round(float(first_number_found.group())))


def convert_text_to_true_or_false(raw_value, value_if_unclear: bool) -> bool:
    if isinstance(raw_value, bool):
        return raw_value
    tidy_text = str(raw_value if raw_value is not None else "").strip().lower()
    if tidy_text in {"1", "true", "yes", "y", "t", "open", "available"}:
        return True
    if tidy_text in {"0", "false", "no", "n", "f", "closed", "unavailable"}:
        return False
    return value_if_unclear


def convert_text_or_list_into_clean_list_of_words(raw_value) -> list[str]:
    if raw_value is None:
        return []
    if isinstance(raw_value, (list, tuple)):
        return [str(one_item).strip() for one_item in raw_value if str(one_item).strip()]
    tidy_text = str(raw_value).strip()
    if tidy_text.startswith("["):  # a JSON list stored inside a CSV cell
        try:
            return convert_text_or_list_into_clean_list_of_words(json.loads(tidy_text))
        except json.JSONDecodeError:
            pass
    return [one_part.strip() for one_part in re.split(r"[;,|]", tidy_text) if one_part.strip()]


def convert_diet_label_into_veg_egg_or_nonveg(raw_value) -> str:
    if isinstance(raw_value, bool):  # from an "is_veg" column
        return "veg" if raw_value else "nonveg"
    squashed_text = re.sub(r"[\s_-]", "", str(raw_value or "").lower())
    if squashed_text.startswith("non") or squashed_text in {"false", "0", "n", "no"}:
        return "nonveg"
    if "egg" in squashed_text:
        return "egg"
    if squashed_text in {"veg", "vegetarian", "v", "true", "1", "y", "yes", "jain", "pureveg", "purevegetarian", "vegan"}:
        return "veg"
    return "nonveg"  # unknown label: treat it as non-veg, the safe choice for vegetarian users


def convert_spice_label_into_a_number(raw_value) -> float:
    if raw_value is None or raw_value == "":
        return 0
    if isinstance(raw_value, bool):
        return 3 if raw_value else 0
    tidy_text = str(raw_value).strip().lower()
    if tidy_text in SPICE_WORDS_CONVERTED_TO_OUR_0_TO_5_SCALE:
        return SPICE_WORDS_CONVERTED_TO_OUR_0_TO_5_SCALE[tidy_text]
    number_found = convert_text_to_decimal_number_or_none(tidy_text)
    return max(0.0, number_found) if number_found is not None else 2


def convert_time_text_into_hh_mm(raw_value) -> str | None:
    if raw_value is None or raw_value == "":
        return None
    tidy_text = str(raw_value).strip().upper().replace(".", ":")
    for time_format in ("%H:%M", "%H:%M:%S", "%I:%M %p", "%I:%M%p", "%I %p", "%I%p", "%H"):
        try:
            return datetime.strptime(tidy_text, time_format).strftime("%H:%M")
        except ValueError:
            continue
    return None


# ---------- building database rows ----------


def read_allergen_labels_or_mark_them_unknown(clean_row: dict) -> list[str]:
    """An empty label says "no allergens". A label that isn't there at all says nothing, which is not the same."""
    column_names = POSSIBLE_COLUMN_NAMES_FOR_EACH_DISH_FIELD["allergens"]
    if all(clean_row.get(column_name) is None for column_name in column_names):
        return [LABEL_THAT_MEANS_THE_RESTAURANT_TOLD_US_NOTHING]
    return convert_text_or_list_into_clean_list_of_words(find_dish_field_in_row(clean_row, "allergens"))


def build_restaurant_and_dish_rows_from_raw_data(
    raw_restaurant_rows: list[dict], raw_dish_rows: list[dict]
) -> tuple[list[RestaurantTable], list[DishTable], dict]:
    raw_dish_rows = list(raw_dish_rows)  # a copy, because nested menus get added to it
    restaurants_by_id: dict[str, RestaurantTable] = {}
    restaurant_id_by_lowercase_name: dict[str, str] = {}
    every_known_restaurant_column = (
        {name for names in POSSIBLE_COLUMN_NAMES_FOR_EACH_RESTAURANT_FIELD.values() for name in names}
        | set(COLUMNS_THAT_MAY_HOLD_A_RESTAURANTS_OWN_MENU)
        | {"location"}
    )
    every_known_dish_column = {name for names in POSSIBLE_COLUMN_NAMES_FOR_EACH_DISH_FIELD.values() for name in names} | {
        "location"
    }
    loading_report: dict = {"unknown_fields": set(), "skipped_dishes": 0}

    for row_number, raw_restaurant_row in enumerate(raw_restaurant_rows, start=1):
        clean_row = flatten_row_and_lowercase_its_column_names(raw_restaurant_row)
        loading_report["unknown_fields"] |= {
            f"restaurant.{name}" for name in clean_row if name not in every_known_restaurant_column
        }
        restaurant_id = str(find_restaurant_field_in_row(clean_row, "id") or f"r{row_number}")
        opening_time = convert_time_text_into_hh_mm(find_restaurant_field_in_row(clean_row, "opens_at"))
        closing_time = convert_time_text_into_hh_mm(find_restaurant_field_in_row(clean_row, "closes_at"))
        hours_in_one_column = find_restaurant_field_in_row(clean_row, "hours")
        if (opening_time is None or closing_time is None) and isinstance(hours_in_one_column, str):
            opening_and_closing_text = re.split(r"\s*(?:-|–|\bto\b)\s*", hours_in_one_column, flags=re.IGNORECASE)
            if len(opening_and_closing_text) == 2:
                opening_time = convert_time_text_into_hh_mm(opening_and_closing_text[0])
                closing_time = convert_time_text_into_hh_mm(opening_and_closing_text[1])
        new_restaurant = RestaurantTable(
            id=restaurant_id,
            name=clean_a_name_from_the_dataset(find_restaurant_field_in_row(clean_row, "name") or restaurant_id),
            description=str(find_restaurant_field_in_row(clean_row, "description") or ""),
            city=convert_city_name_to_standard_spelling(find_restaurant_field_in_row(clean_row, "city")),
            area=str(find_restaurant_field_in_row(clean_row, "area") or ""),
            lat=convert_text_to_decimal_number_or_none(find_restaurant_field_in_row(clean_row, "lat")),
            lng=convert_text_to_decimal_number_or_none(find_restaurant_field_in_row(clean_row, "lng")),
            cuisines=convert_text_or_list_into_clean_list_of_words(find_restaurant_field_in_row(clean_row, "cuisines")),
            rating=convert_text_to_decimal_number_or_none(find_restaurant_field_in_row(clean_row, "rating")) or 0.0,
            is_open=convert_text_to_true_or_false(find_restaurant_field_in_row(clean_row, "is_open"), value_if_unclear=True),
            opens_at=opening_time,
            closes_at=closing_time,
        )
        restaurants_by_id[restaurant_id] = new_restaurant
        restaurant_id_by_lowercase_name[new_restaurant.name.lower()] = restaurant_id
        for menu_column in COLUMNS_THAT_MAY_HOLD_A_RESTAURANTS_OWN_MENU:
            if isinstance(clean_row.get(menu_column), list):
                raw_dish_rows += [
                    {"restaurant_id": restaurant_id, **nested_dish}
                    for nested_dish in clean_row[menu_column]
                    if isinstance(nested_dish, dict)
                ]

    built_dishes: list[DishTable] = []
    raw_spice_values_in_same_order: list[float] = []
    dish_ids_already_used: set[str] = set()
    for row_number, raw_dish_row in enumerate(raw_dish_rows, start=1):
        clean_row = flatten_row_and_lowercase_its_column_names(raw_dish_row)
        loading_report["unknown_fields"] |= {f"dish.{name}" for name in clean_row if name not in every_known_dish_column}
        restaurant_reference = find_dish_field_in_row(clean_row, "restaurant_id")
        restaurant_id = str(restaurant_reference) if restaurant_reference is not None else None
        if restaurant_id not in restaurants_by_id:  # maybe the dataset links dishes by restaurant NAME
            restaurant_id = (
                restaurant_id_by_lowercase_name.get(str(restaurant_reference).strip().lower())
                if restaurant_reference is not None
                else None
            )
        if restaurant_id is None:
            loading_report["skipped_dishes"] += 1
            continue
        dish_id = str(find_dish_field_in_row(clean_row, "id") or f"d{row_number}")
        if dish_id in dish_ids_already_used:
            dish_id = f"{restaurant_id}-{dish_id}"  # some datasets number dishes 1..N inside every restaurant
        dish_ids_already_used.add(dish_id)
        diet_label = find_dish_field_in_row(clean_row, "diet_type")
        dish_tags = [
            tag.lower() for tag in convert_text_or_list_into_clean_list_of_words(find_dish_field_in_row(clean_row, "tags"))
        ]
        dish_is_jain = (
            convert_text_to_true_or_false(find_dish_field_in_row(clean_row, "is_jain"), value_if_unclear=False)
            or "jain" in str(diet_label).lower()
            or "jain" in dish_tags
        )
        raw_spice_values_in_same_order.append(convert_spice_label_into_a_number(find_dish_field_in_row(clean_row, "spice_level")))
        first_cuisine_of_restaurant = (restaurants_by_id[restaurant_id].cuisines or [""])[0]
        built_dishes.append(
            DishTable(
                id=dish_id,
                restaurant_id=restaurant_id,
                name=clean_a_name_from_the_dataset(find_dish_field_in_row(clean_row, "name") or dish_id),
                description=str(find_dish_field_in_row(clean_row, "description") or ""),
                cuisine=str(find_dish_field_in_row(clean_row, "cuisine") or first_cuisine_of_restaurant),
                diet_type=convert_diet_label_into_veg_egg_or_nonveg(diet_label),
                is_jain=dish_is_jain,
                allergens=read_allergen_labels_or_mark_them_unknown(clean_row),
                price=pull_first_whole_number_out_of_text(find_dish_field_in_row(clean_row, "price"), 0),
                prep_time_min=pull_first_whole_number_out_of_text(find_dish_field_in_row(clean_row, "prep_time_min"), 20),
                rating=convert_text_to_decimal_number_or_none(find_dish_field_in_row(clean_row, "rating")) or 0.0,
                is_available=convert_text_to_true_or_false(
                    find_dish_field_in_row(clean_row, "is_available"), value_if_unclear=True
                ),
            )
        )

    highest_raw_spice = max(raw_spice_values_in_same_order, default=0)
    spice_rescale_factor = HIGHEST_SPICE_LEVEL_WE_USE / highest_raw_spice if highest_raw_spice > HIGHEST_SPICE_LEVEL_WE_USE else 1
    for dish, raw_spice in zip(built_dishes, raw_spice_values_in_same_order, strict=True):
        dish.spice_level = max(0, min(HIGHEST_SPICE_LEVEL_WE_USE, round(raw_spice * spice_rescale_factor)))

    for restaurant_id, restaurant in restaurants_by_id.items():
        dishes_of_this_restaurant = [dish for dish in built_dishes if dish.restaurant_id == restaurant_id]
        if dishes_of_this_restaurant:
            restaurant.avg_prep_min = int(median(dish.prep_time_min for dish in dishes_of_this_restaurant))
        if not restaurant.cuisines:
            restaurant.cuisines = sorted({dish.cuisine for dish in dishes_of_this_restaurant if dish.cuisine})

    loading_report["unknown_fields"] = sorted(loading_report["unknown_fields"])
    return list(restaurants_by_id.values()), built_dishes, loading_report


def replace_all_restaurants_and_dishes_in_database(
    database_session: Session, restaurants: list[RestaurantTable], dishes: list[DishTable]
) -> None:
    """Users and past orders are kept; carts and unused previews are emptied (their dishes are about to disappear)."""
    database_session.execute(delete(OrderConfirmationTable))  # previews of carts that are about to be emptied
    database_session.execute(delete(CartItemTable))
    database_session.execute(update(CartTable).values(restaurant_id=None))
    database_session.execute(delete(DishTable))
    database_session.execute(delete(RestaurantTable))
    database_session.add_all(restaurants)
    database_session.flush()
    database_session.add_all(dishes)
    database_session.commit()


def fill_database_with_restaurants_if_it_is_empty(database_session: Session) -> None:
    wait_until_no_other_copy_sets_up_the_database(database_session)  # a second copy then finds the restaurants of the first
    number_of_restaurants_already_saved = database_session.scalar(select(func.count()).select_from(RestaurantTable))
    if number_of_restaurants_already_saved:
        return
    raw_rows = read_raw_restaurant_rows_and_dish_rows_from_dataset(app_settings.official_dataset_folder)
    restaurants, dishes, _loading_report = build_restaurant_and_dish_rows_from_raw_data(*raw_rows)
    replace_all_restaurants_and_dishes_in_database(database_session, restaurants, dishes)
