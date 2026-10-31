class FieldErrors(Exception):
    """422 response with a message and per-field errors, e.g. {"sales[3].gross_kg": "..."}."""

    def __init__(self, detail: str, fields: dict[str, str]) -> None:
        super().__init__(detail)
        self.detail = detail
        self.fields = fields
