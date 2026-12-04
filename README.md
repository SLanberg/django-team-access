# Django project

Django project with a `backend` app and a local SQLite database (`db.sqlite3`).

## Start the development server on macOS

Double-click `start_server.command` in Finder. It opens Terminal, creates a Python
virtual environment if needed, installs dependencies if needed, applies database
migrations, and starts the server at http://127.0.0.1:8000/.

Python 3.10 or newer is required. The initial dependency installation requires
internet access. Stop the server by pressing Control+C in Terminal.

## Run from Terminal

```sh
./start_server.command
```

The Django project settings are in `config/settings.py`. Add application models,
views, and other functionality in `backend/`.

## Check the project

```sh
.venv/bin/python manage.py check
```
