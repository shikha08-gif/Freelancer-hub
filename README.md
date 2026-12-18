# FreelanceHub

FreelanceHub is a Flask application for clients to post projects and freelancers to apply, manage work, and receive reviews.

## Run locally

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
py app.py
```

Create the MySQL database and tables by running [schema.sql](./schema.sql) once in MySQL Workbench or with the MySQL command-line client. It uses `CREATE DATABASE IF NOT EXISTS` and `CREATE TABLE IF NOT EXISTS`; it does not drop existing data.

The app connects to a local MySQL server using these environment variables (defaults are shown):

```powershell
$env:DB_HOST = "localhost"
$env:DB_PORT = "3306"
$env:DB_USER = "root"
$env:DB_PASSWORD = ""
$env:DB_NAME = "freelancehub"
$env:SECRET_KEY = "set-a-long-random-value"
py app.py
```

Open `http://127.0.0.1:5000`.

For deployments, configure a persistent `SECRET_KEY`. Set `HTTPS_ONLY=true` when serving behind HTTPS. The built-in password reset page displays a short-lived reset link for local development; email delivery needs a mail provider to be configured.

## Available workflows

- Register and sign in as a client or freelancer.
- Clients can publish projects, review proposals, accept or reject freelancers, mark work complete, and leave reviews.
- Freelancers can maintain their profile, browse open work, submit proposals, and track accepted projects.
- Both roles can view notifications and mark them read.
