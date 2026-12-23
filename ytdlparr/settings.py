"""What is changed in the web UI: saved beside the config file, and laid
over everything the config file and the environment say."""

import json
import os
import secrets
import threading
from pathlib import Path

from werkzeug.security import check_password_hash, generate_password_hash


class Settings:
    def __init__(self, path, config):
        """Changes config in place, here and on every save, so that what
        reads it as it runs needs no restart."""
        self.path = Path(path)
        self.config = config
        self.lock = threading.Lock()
        self.stored = {"settings": {}, "login": None}

        if self.path.exists():
            self.stored.update(json.loads(self.path.read_text()))

        for section, values in self.stored["settings"].items():
            self.config[section].update(values)

        if "secret" not in self.stored:
            self.stored["secret"] = secrets.token_hex(32)

    def save(self, section, values):
        with self.lock:
            settings = self.stored["settings"]
            self._write({
                **self.stored,
                "settings": {
                    **settings, section: {**settings.get(section, {}), **values},
                },
            })
            self.config[section].update(values)

    @property
    def secret(self):
        """Signs the session cookies."""
        return self.stored["secret"]

    @property
    def login(self):
        return self.stored["login"]

    def create_login(self, user, password):
        """False when there is one already."""
        with self.lock:
            if self.login:
                return False

            self._write({**self.stored, "login": {
                "user": user,
                "password": generate_password_hash(password),
                # In the session, so that a new login ends the old ones.
                "id": secrets.token_hex(16),
            }})

            return True

    def is_login(self, user, password):
        return (
            secrets.compare_digest(user.encode(), self.login["user"].encode())
            and check_password_hash(self.login["password"], password)
        )

    def _write(self, stored):
        """Readable by the owner only: it holds passwords."""
        temporary = self.path.with_name(self.path.name + ".tmp")
        temporary.unlink(missing_ok=True)
        descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)

        with os.fdopen(descriptor, "w") as file:
            json.dump(stored, file, indent=2)

        temporary.replace(self.path)
        self.stored = stored
