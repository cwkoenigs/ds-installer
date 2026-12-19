"""FAKE snowflake.snowpark: a session that only remembers its connection name and scope."""


class Session:
    class _Builder:
        def __init__(self):
            self._options = {}

        def config(self, key, value):
            self._options[key] = value
            return self

        def configs(self, options):
            self._options.update(options)
            return self

        def create(self):
            return Session(dict(self._options))

        getOrCreate = create  # noqa: N815 - mirrors the real API name

    builder = _Builder()

    def __init__(self, options: dict):
        self.connection = options.get("connection_name", "")
        self.database = self.schema = ""

    def use_database(self, name: str) -> None:
        self.database = name

    def use_schema(self, name: str) -> None:
        self.schema = name
