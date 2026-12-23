"""Notifications, filtered to the configured events: through an Apprise
server, and to any Apprise URLs in the config file."""

import base64
import json
import logging
import threading
from http.client import HTTPException
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import Request, urlopen

log = logging.getLogger(__name__)

JOB_FAILED = "job_failed"
LOW_SPACE = "low_space"
QUEUE_PAUSED = "queue_paused"
EVENTS = {
    JOB_FAILED: "a download fails for good, or cannot be moved",
    LOW_SPACE: "there is too little disk space",
    QUEUE_PAUSED: "the queue is paused",
}
# What Apprise's server means by them.
ANSWERS = {
    204: "Apprise has nothing under that configuration key.",
    401: "Apprise does not accept the username and password.",
    403: "Apprise denies access to that configuration.",
    404: "Apprise has nothing under that configuration key.",
    424: "Apprise has no channel with that tag, or could not reach it.",
}


class Notifier:
    def __init__(self, config):
        self.config = config          # the "notifications" section
        self.undelivered = {}         # connection id -> why its last one was not

    def send(self, event, title, body, kind="failure"):
        connections = [
            connection for connection in self.config["connections"]
            if event in connection["on"]
        ]
        urls = self.config["apprise_urls"] if event in self.config["on"] else []
        log.warning("%s: %s - %s", event, title, body)

        if connections or urls:
            # Callers can hold the job lock, and a send can take long.
            threading.Thread(
                target=self.deliver, args=(connections, urls, title, body, kind),
                daemon=True,
            ).start()

    def deliver(self, connections, urls, title, body, kind):
        for connection in connections:
            error = post(connection, title, body, kind)
            self.undelivered[connection["id"]] = error

            if error:
                log.error("%s not told of %r: %s", connection["name"], title, error)

        if urls and not post_to_urls(urls, title, body, kind):
            log.error("not every one of apprise_urls was told of %r", title)


def test(connection):
    """The error, or None."""
    return post(connection, f"Test from {__package__}", "Notifications work.", "info")


def post(connection, title, body, kind):
    """Hand one message to the Apprise server. The error, or None."""
    user, password = connection["apprise_user"], connection["apprise_password"]
    credentials = base64.b64encode(f"{user}:{password}".encode()).decode()
    key = quote(connection["apprise_key"], safe="")

    try:
        request = Request(
            f"{connection['apprise_url'].rstrip('/')}/notify/{key}",
            data=json.dumps({
                "title": title, "body": body, "type": kind, "tag": connection["tag"],
            }).encode(),
            headers={
                "Content-Type": "application/json",
                **({"Authorization": f"Basic {credentials}"} if user else {}),
            },
        )

        with urlopen(request, timeout=30):
            return None
    except HTTPError as error:
        return ANSWERS.get(error.code, f"Apprise answered {error.code}.")
    except (OSError, ValueError, HTTPException) as error:
        return f"{connection['apprise_url']} cannot be reached: {error}"


def post_to_urls(urls, title, body, kind):
    """Whether every one of them took it."""
    import apprise

    targets = apprise.Apprise()

    for url in urls:
        targets.add(url)

    return targets.notify(title=title, body=body, notify_type=kind)
