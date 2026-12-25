"""Every setting the app needs, read once from environment variables (or from backend/.env on your laptop)."""

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

BACKEND_FOLDER_SO_PATHS_WORK_FROM_ANY_FOLDER = Path(__file__).resolve().parent.parent
load_dotenv(BACKEND_FOLDER_SO_PATHS_WORK_FROM_ANY_FOLDER / ".env")


def read_true_or_false_setting_from_environment(setting_name: str, value_if_setting_is_missing: bool) -> bool:
    text_from_environment = os.getenv(setting_name)
    if text_from_environment is None:
        return value_if_setting_is_missing
    return text_from_environment.strip().lower() in {"1", "true", "yes", "on"}


def read_comma_separated_setting_as_tuple(setting_name: str, value_if_setting_is_missing: str) -> tuple[str, ...]:
    text_from_environment = os.getenv(setting_name, value_if_setting_is_missing)
    return tuple(one_part.strip() for one_part in text_from_environment.split(",") if one_part.strip())


LOCAL_SQLITE_FILE_FOR_QUICK_LAPTOP_TESTING = f"sqlite:///{BACKEND_FOLDER_SO_PATHS_WORK_FROM_ANY_FOLDER / 'twiggy_local.db'}"


@dataclass(frozen=True)
class AppSettingsReadFromEnvironment:
    database_connection_url: str = os.getenv("DATABASE_URL", LOCAL_SQLITE_FILE_FOR_QUICK_LAPTOP_TESTING)
    max_database_connections: int = int(os.getenv("MAX_DATABASE_CONNECTIONS", "10"))  # per server copy
    official_dataset_folder: Path = Path(
        os.getenv("DATA_DIR", str(BACKEND_FOLDER_SO_PATHS_WORK_FROM_ANY_FOLDER / "data" / "twiggy"))
    )
    fill_empty_database_with_restaurants_on_startup: bool = read_true_or_false_setting_from_environment("AUTO_SEED", True)
    hours_before_login_token_expires: int = int(os.getenv("TOKEN_TTL_HOURS", "720"))
    password_hashing_rounds: int = int(os.getenv("PASSWORD_ITERATIONS", "600000"))
    allow_eval_token_endpoint_for_hackathon_tests: bool = read_true_or_false_setting_from_environment(
        "ENABLE_EVAL_ENDPOINT", True
    )
    websites_allowed_to_call_api_from_browser: tuple[str, ...] = read_comma_separated_setting_as_tuple(
        "CORS_ORIGINS", "http://localhost:5173"
    )
    timezone_used_for_opening_hours: str = os.getenv("TWIGGY_TIMEZONE", "Asia/Kolkata")
    refuse_orders_outside_opening_hours: bool = read_true_or_false_setting_from_environment("ENFORCE_OPEN_HOURS", False)
    max_delivery_distance_in_km: float = float(os.getenv("MAX_DELIVERY_KM", "15"))
    rider_speed_in_km_per_hour: float = float(os.getenv("RIDER_SPEED_KMPH", "20"))
    minutes_for_rider_pickup_and_handover: int = int(os.getenv("PICKUP_BUFFER_MIN", "5"))
    minutes_before_order_confirmation_expires: int = int(os.getenv("CONFIRMATION_TTL_MIN", "10"))
    order_total_in_rupees_that_needs_a_second_yes: int = int(os.getenv("HIGH_VALUE_ORDER_RUPEES", "2000"))
    simulated_minutes_per_real_minute: float = float(os.getenv("ORDER_SIMULATOR_SPEED", "1"))
    language_model_api_key: str = os.getenv("LLM_API_KEY", "").strip()
    language_model_name: str = os.getenv("LLM_MODEL") or "gemini-3.5-flash-lite"
    backup_language_model_name: str = os.getenv("LLM_BACKUP_MODEL", "").strip()  # used when the first one fails
    language_model_base_url: str = os.getenv("LLM_BASE_URL", "").strip()  # empty = Google Gemini
    genie_messages_per_user_and_day: int = int(os.getenv("GENIE_MESSAGES_PER_USER_AND_DAY", "50"))
    genie_messages_per_day: int = int(os.getenv("GENIE_MESSAGES_PER_DAY", "1000"))


app_settings = AppSettingsReadFromEnvironment()
