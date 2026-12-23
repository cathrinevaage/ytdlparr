"""The web UI: an account, created on the first visit, and the settings."""

import re
import secrets
from datetime import timedelta
from urllib.parse import urlsplit

from flask import (
    Blueprint, abort, redirect, render_template, request, session, url_for,
)

from .notify import EVENTS, test

NAME = __package__


def register(app, settings, notifier, menu, add_pages):
    """menu is [(endpoint, label)], the first being where you land;
    add_pages puts the app's own pages behind the login."""
    app.secret_key = settings.secret
    app.config.update(
        # Cookies ignore the port, and the apps can share a host.
        SESSION_COOKIE_NAME=f"{NAME}_session",
        SESSION_COOKIE_SAMESITE="Strict",
        PERMANENT_SESSION_LIFETIME=timedelta(days=30),
    )
    pages = Blueprint("web", __name__)

    @pages.context_processor
    def shared():
        return {"name": NAME, "menu": menu}

    @pages.before_request
    def guard():
        origin = request.headers.get("Origin")

        if (
            request.method == "POST" and origin
            and urlsplit(origin).netloc != request.host
        ):
            abort(403)

        if settings.login is None:
            page = "web.register"
        elif session.get("login") != settings.login["id"]:
            page = "web.login"
        elif request.endpoint in ("web.register", "web.login"):
            page = menu[0][0]
        else:
            return None

        return None if request.endpoint == page else redirect(url_for(page))

    def enter():
        session.clear()
        session.permanent = True
        session["login"] = settings.login["id"]

        return home()

    # A page of its own, with its own field names: password managers then
    # offer a new password, and not the ones they have.
    @pages.route("/register", methods=["GET", "POST"])
    def register():
        problem = None

        if request.method == "POST":
            username = request.form.get("username", "").strip()
            password = request.form.get("new-password", "")

            if not username or not password:
                problem = "Choose a username and a password."
            elif password != request.form.get("confirm-password"):
                problem = "The passwords are not the same."
            elif not settings.create_login(username, password):
                return redirect(url_for("web.login"))
            else:
                return enter()

        return render_template("register.html", problem=problem)

    @pages.route("/login", methods=["GET", "POST"])
    def login():
        problem = None

        if request.method == "POST":
            username = request.form.get("username", "").strip()

            if settings.is_login(username, request.form.get("password", "")):
                return enter()

            problem = "Wrong username or password."

        return render_template("login.html", problem=problem)

    @pages.post("/logout")
    def logout():
        session.clear()

        return redirect(url_for("web.login"))

    @pages.get("/")
    def home():
        return redirect(url_for(menu[0][0]))

    @pages.route("/settings/notifications", methods=["GET", "POST"])
    def notifications():
        section = settings.config["notifications"]
        problem = message = None

        if request.method == "POST" and "outage_hours" in section:
            hours = request.form.get("outage_hours", "").strip()

            if hours.isdecimal() and int(hours) > 0:
                settings.save("notifications", {"outage_hours": int(hours)})
                message = "Saved."
            else:
                problem = "The hours must be a whole number above 0."

        return render_template(
            "notifications.html", section=section, events=EVENTS,
            undelivered=notifier.undelivered, problem=problem, message=message,
        )

    @pages.route("/settings/notifications/<connection_id>", methods=["GET", "POST"])
    def connection(connection_id):
        connections = settings.config["notifications"]["connections"]
        is_new = connection_id == "new"
        current = new_connection(connections) if is_new else next(
            (item for item in connections if item["id"] == connection_id), None
        )

        if current is None:
            abort(404)

        values, problems, message, typed = current, [], None, ""
        action = request.form.get("action")

        if action == "delete" and not is_new:
            save_connections([item for item in connections if item is not current])

            return redirect(url_for("web.notifications"))

        if request.method == "POST":
            values, problems = read_connection(request.form, current)
            typed = request.form.get("apprise_password", "")

            if not problems and action == "test":
                error = test(values)
                problems = [f"The test was not delivered: {error}"] if error else []
                message = None if error else "The test was sent. Nothing is saved yet."
            elif not problems:
                save_connections(
                    [*connections, values] if is_new
                    else [values if item is current else item for item in connections]
                )

                return redirect(url_for("web.notifications"))

        return render_template(
            "connection.html",
            # Of a saved password, the page only says that there is one. One
            # just typed stays in the form until it is saved.
            values={**values, "apprise_password": typed},
            has_password=bool(current["apprise_password"]),
            is_new=is_new, events=EVENTS, problems=problems, message=message,
        )

    def save_connections(connections):
        settings.save("notifications", {"connections": connections})

    add_pages(pages)
    app.register_blueprint(pages)


def new_connection(connections):
    """The first gets every event. The next ones are on the same server,
    most likely, for another tag."""
    connection = {
        "id": secrets.token_hex(8), "name": "", "apprise_url": "",
        "apprise_key": "mediastack", "apprise_user": "", "apprise_password": "",
        "tag": NAME, "on": list(EVENTS),
    }

    if not connections:
        return connection

    server = ("apprise_url", "apprise_key", "apprise_user", "apprise_password")

    return {
        **connection, **{field: connections[-1][field] for field in server},
        "tag": "", "on": [],
    }


def read_connection(form, current):
    """The connection in the form, and what is wrong with it."""
    texts = ("name", "apprise_url", "apprise_key", "apprise_user", "tag")
    values = {
        **current,
        **{field: form.get(field, "").strip() for field in texts},
        # Left empty, the password stays as it is.
        "apprise_password": (
            form.get("apprise_password") or current["apprise_password"]
        ),
        "on": [event for event in EVENTS if event in form.getlist("on")],
    }
    missing = {
        "name": "name", "apprise_key": "configuration key",
        # Without one, Apprise would send to every untagged channel.
        "tag": "tag",
    }
    problems = [
        f"The {label} is missing."
        for field, label in missing.items() if not values[field]
    ]

    if not re.match(r"https?://[^/\s]+", values["apprise_url"]):
        problems.append("The server address must start with http:// or https://.")

    return values, problems
