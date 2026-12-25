"""One error type for every broken business rule, so REST and MCP report it the same way."""


class BusinessRuleBrokenError(Exception):
    def __init__(self, error_code: str, message_for_user: str, http_status_code: int = 400, extra_details: dict | None = None):
        super().__init__(message_for_user)
        self.error_code = error_code
        self.message_for_user = message_for_user
        self.http_status_code = http_status_code
        self.extra_details = extra_details or {}

    def convert_to_json_friendly_dict(self) -> dict:
        error_as_dict = {"code": self.error_code, "message": self.message_for_user}
        if self.extra_details:
            error_as_dict["details"] = self.extra_details
        return error_as_dict
