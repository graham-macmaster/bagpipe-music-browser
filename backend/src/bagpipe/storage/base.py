"""What can go wrong with cloud storage, whoever provides it."""


class StorageError(Exception):
    pass


class AuthLapsed(StorageError):
    """The sign-in no longer works; the user must connect again."""


class Unreachable(StorageError):
    """Offline, or the provider is not answering properly."""
