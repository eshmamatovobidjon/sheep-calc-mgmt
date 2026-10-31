"""Russian messages returned by the API."""

AUTH_MISSING = "Откройте приложение из Telegram."
AUTH_INVALID = "Неверные данные авторизации Telegram. Откройте приложение заново."
AUTH_EXPIRED = "Сессия устарела. Закройте и откройте приложение заново."
NO_ACCESS = "Нет доступа. Откройте бота и нажмите /start, затем дождитесь одобрения администратора."
FORBIDDEN = "Нет доступа к этой функции."
NOT_FOUND = "Не найдено."
CLIENT_NOT_FOUND = "Клиент не найден."
CLIENT_EXISTS = "Клиент «{name}» уже есть."
PAYMENT_NOT_FOUND = "Оплата не найдена или уже удалена."
TRIP_NOT_FOUND = "Рейс не найден."
TRIP_INVALID = "В данных рейса есть ошибки — исправьте отмеченные поля."
TRIP_INVALID_TRUNCATED = "Ошибок слишком много — показаны первые. Исправьте их и проверьте снова."
TRIP_NUMBER_MISMATCH = "Номер рейса в адресе и в данных не совпадает."
FILE_WRONG_TYPE = "Нужен Excel-файл в формате .xlsx — заполненный шаблон рейса."
FILE_TOO_BIG = "Файл слишком большой: максимум {mb} МБ."
FILE_EMPTY = "Файл пустой."
FILE_REJECTED = "Файл отклонён. Исправьте ошибки и загрузите файл снова."
FILE_REJECTED_TRUNCATED = "Файл отклонён. Ошибок слишком много — показаны первые."
UPLOAD_EXPIRED = "Загруженный файл уже обработан или не найден. Загрузите его снова."
USER_NOT_FOUND = "Пользователь не найден."
CANNOT_CHANGE_ADMIN = "Нельзя изменить администратора."
CLIENT_REQUIRED = "Выберите клиента."
SEND_FAILED = "Не удалось отправить файл. Откройте бота, нажмите /start и попробуйте снова."
AMOUNT_INVALID = "Введите сумму целым числом сум, больше 0."
AMOUNT_TOO_BIG = "Слишком большая сумма."
DATE_FUTURE = "Дата не может быть в будущем."
DATE_RANGE = "Дата «с» позже даты «по»."
PHONE_INVALID = "Телефон: только цифры, пробелы и символы + - ( )."

# Pydantic error type -> message (value errors carry their own message).
VALIDATION_MESSAGES = {
    "missing": "Обязательное поле.",
    "string_too_short": "Слишком коротко (минимум {min_length}).",
    "string_too_long": "Слишком длинно (максимум {max_length}).",
    "enum": "Недопустимое значение.",
    "extra_forbidden": "Неизвестное поле.",
}
VALIDATION_DEFAULT = "Неверное значение."
INVALID_INPUT = "Проверьте введённые данные."
SERVER_ERROR = "Внутренняя ошибка. Попробуйте позже."
DB_UNAVAILABLE = "База данных недоступна."
