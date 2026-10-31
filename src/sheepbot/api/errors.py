class FieldErrors(Exception):
    """422 response with a message and per-field errors, e.g. {"sales[3].gross_kg": "..."}.

    `errors` is a plain list for problems that have no form field (rows of an uploaded file).
    """

    def __init__(
        self, detail: str, fields: dict[str, str] | None = None, errors: list[str] | None = None
    ) -> None:
        super().__init__(detail)
        self.detail = detail
        self.fields = fields or {}
        self.errors = errors or []
