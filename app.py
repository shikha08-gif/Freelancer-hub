from flask import Flask, render_template, request, redirect, url_for, flash, session
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.utils import secure_filename
from database import get_connection
from datetime import datetime, timedelta, timezone
import os
import secrets
import math
import mysql.connector

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY") or secrets.token_hex(32)
app.config["MAX_CONTENT_LENGTH"] = 2 * 1024 * 1024
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
app.config["SESSION_COOKIE_SECURE"] = os.environ.get("HTTPS_ONLY", "").lower() == "true"

PROFILE_UPLOAD_FOLDER = os.path.join(app.static_folder, "upload", "profiles")
os.makedirs(PROFILE_UPLOAD_FOLDER, exist_ok=True)
ALLOWED_PROFILE_EXTENSIONS = {"png", "jpg", "jpeg", "webp"}


def create_notification(cursor, user_id, message, link=None):
    if not user_id:
        return
    cursor.execute(
        """
        INSERT INTO notifications (user_id, message, link)
        VALUES (%s, %s, %s)
        """,
        (user_id, message, link),
    )


@app.route("/")
def home():
    connection = get_connection()
    cursor = connection.cursor(dictionary=True)
    try:
        cursor.execute("SELECT COUNT(*) AS count FROM users WHERE role = 'freelancer'")
        freelancer_count = cursor.fetchone()["count"]
        cursor.execute("SELECT COUNT(*) AS count FROM projects")
        project_count = cursor.fetchone()["count"]
        cursor.execute("SELECT COUNT(*) AS count FROM projects WHERE status = 'completed'")
        completed_count = cursor.fetchone()["count"]
        cursor.execute("SELECT ROUND(AVG(rating), 1) AS average FROM reviews")
        average_rating = cursor.fetchone()["average"]
        return render_template(
            "index.html",
            stats={
                "freelancers": freelancer_count,
                "projects": project_count,
                "completed": completed_count,
                "rating": average_rating,
            },
        )
    finally:
        cursor.close()
        connection.close()


@app.route("/notifications")
def notifications():
    if "user_id" not in session:
        flash("Please login first.", "warning")
        return redirect(url_for("login"))

    conn = get_connection()
    cursor = conn.cursor(dictionary=True)
    try:
        cursor.execute(
            """
            SELECT id, message, link, is_read, created_at
            FROM notifications
            WHERE user_id = %s
            ORDER BY created_at DESC
            """,
            (session["user_id"],),
        )
        items = cursor.fetchall()

        cursor.execute(
            """
            SELECT COUNT(*) AS unread_count
            FROM notifications
            WHERE user_id = %s AND is_read = FALSE
            """,
            (session["user_id"],),
        )
        unread_count = cursor.fetchone()["unread_count"]

        return render_template("notifications.html", notifications=items, unread_count=unread_count)
    finally:
        cursor.close()
        conn.close()


@app.route("/notifications/<int:notification_id>/read", methods=["POST"])
def mark_notification_read(notification_id):
    if "user_id" not in session:
        flash("Please login first.", "warning")
        return redirect(url_for("login"))

    conn = get_connection()
    cursor = conn.cursor(dictionary=True)
    try:
        cursor.execute(
            """
            SELECT id, link
            FROM notifications
            WHERE id = %s AND user_id = %s
            """,
            (notification_id, session["user_id"]),
        )
        item = cursor.fetchone()

        if not item:
            flash("Notification not found.", "warning")
            return redirect(url_for("notifications"))

        cursor.execute(
            """
            UPDATE notifications
            SET is_read = TRUE
            WHERE id = %s AND user_id = %s
            """,
            (notification_id, session["user_id"]),
        )
        conn.commit()

        link = item["link"] or url_for("notifications")
        if not link.startswith("/") or link.startswith("//"):
            link = url_for("notifications")
        return redirect(link)
    finally:
        cursor.close()
        conn.close()


@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        role = request.form.get("role", "freelancer")

        if not name or not email or not password:
            flash("Please fill in all required fields.")
            return redirect(url_for("register"))
        if len(name) > 120 or len(email) > 254:
            flash("Name or email address is too long.", "danger")
            return redirect(url_for("register"))
        if email.count("@") != 1 or any(character.isspace() for character in email):
            flash("Enter a valid email address.", "danger")
            return redirect(url_for("register"))

        if role not in ["freelancer", "client"]:
            flash("Invalid role selected.")
            return redirect(url_for("register"))

        if len(password) < 8:
            flash("Password must contain at least 8 characters.")
            return redirect(url_for("register"))

        connection = None
        cursor = None
        try:
            connection = get_connection()
            cursor = connection.cursor()

            cursor.execute("SELECT id FROM users WHERE email = %s", (email,))
            if cursor.fetchone():
                flash("An account with this email already exists.")
                return redirect(url_for("register"))

            hashed_password = generate_password_hash(password)
            cursor.execute(
                """
                INSERT INTO users (name, email, password, role)
                VALUES (%s, %s, %s, %s)
                """,
                (name, email, hashed_password, role),
            )
            connection.commit()

            flash("Account created successfully! You can now login.")
            return redirect(url_for("login"))
        except mysql.connector.IntegrityError:
            if connection:
                connection.rollback()
            app.logger.info("Account registration rejected for a duplicate email address.")
            flash("An account with this email already exists.", "warning")
            return redirect(url_for("register"))
        except mysql.connector.Error:
            if connection:
                connection.rollback()
            app.logger.exception("Database error during account registration")
            flash("Registration failed. Please try again.")
            return redirect(url_for("register"))
        finally:
            if cursor:
                cursor.close()
            if connection:
                connection.close()

    return render_template("register.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = request.form.get("email", "").strip()
        password = request.form.get("password", "")

        connection = get_connection()
        cursor = connection.cursor(dictionary=True)
        try:
            cursor.execute("SELECT * FROM users WHERE email = %s", (email,))
            user = cursor.fetchone()
            if user and check_password_hash(user["password"], password):
                session["user_id"] = user["id"]
                session["user_name"] = user["name"]
                session["user_email"] = user["email"]
                session["user_role"] = user["role"]
                return redirect(url_for("dashboard"))
            flash("Invalid email or password.")
        finally:
            cursor.close()
            connection.close()

    return render_template("login.html")


@app.route("/dashboard")
def dashboard():
    if "user_id" not in session:
        flash("Please login first.")
        return redirect(url_for("login"))

    if session.get("user_role") == "client":
        return redirect(url_for("client_dashboard"))

    connection = get_connection()
    cursor = connection.cursor(dictionary=True)
    try:
        user_id = session["user_id"]
        cursor.execute(
            "SELECT COUNT(*) AS count FROM proposals WHERE freelancer_id = %s",
            (user_id,),
        )
        proposal_count = cursor.fetchone()["count"]

        cursor.execute(
            """
            SELECT COUNT(*) AS count
            FROM proposals
            WHERE freelancer_id = %s AND status = 'accepted'
            """,
            (user_id,),
        )
        active_projects = cursor.fetchone()["count"]

        cursor.execute(
            """
            SELECT ROUND(AVG(rating), 1) AS average_rating, COUNT(*) AS review_count
            FROM reviews
            WHERE freelancer_id = %s
            """,
            (user_id,),
        )
        rating = cursor.fetchone()

        cursor.execute(
            """
            SELECT id, title, description, category, budget, skills, client_name, created_at
            FROM projects
            WHERE status = 'open'
            ORDER BY created_at DESC
            LIMIT 3
            """
        )
        projects = cursor.fetchall()

        cursor.execute(
            "SELECT profile_image FROM freelancer_profiles WHERE user_id = %s",
            (user_id,),
        )
        profile = cursor.fetchone()

        return render_template(
            "dashboard.html",
            user_name=session["user_name"],
            proposal_count=proposal_count,
            active_projects=active_projects,
            average_rating=rating["average_rating"],
            review_count=rating["review_count"],
            projects=projects,
            profile=profile,
        )
    finally:
        cursor.close()
        connection.close()


@app.route("/logout")
def logout():
    session.clear()
    flash("You have been logged out.")
    return redirect(url_for("home"))


@app.route("/forgot-password", methods=["GET", "POST"])
def forgot_password():
    if request.method == "POST":
        email = request.form.get("email", "").strip()

        connection = get_connection()
        cursor = connection.cursor(dictionary=True)
        try:
            cursor.execute("SELECT * FROM users WHERE email = %s", (email,))
            user = cursor.fetchone()

            if not user:
                flash("No account found with this email.")
                return redirect(url_for("forgot_password"))

            token = secrets.token_urlsafe(32)
            expires_at = datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(minutes=15)

            cursor.execute(
                "DELETE FROM password_resets WHERE user_id = %s",
                (user["id"],),
            )
            cursor.execute(
                """
                INSERT INTO password_resets (user_id, token, expires_at)
                VALUES (%s, %s, %s)
                """,
                (user["id"], token, expires_at),
            )
            connection.commit()

            reset_link = url_for("reset_password", token=token, _external=True)
            return render_template("reset_link.html", reset_link=reset_link)
        finally:
            cursor.close()
            connection.close()

    return render_template("forgot_password.html")


@app.route("/reset-password/<token>", methods=["GET", "POST"])
def reset_password(token):
    connection = get_connection()
    cursor = connection.cursor(dictionary=True)
    try:
        cursor.execute(
            """
            SELECT *
            FROM password_resets
            WHERE token = %s AND expires_at > NOW()
            """,
            (token,),
        )
        reset_data = cursor.fetchone()

        if not reset_data:
            flash("This reset link is invalid or expired.")
            return redirect(url_for("forgot_password"))

        if request.method == "POST":
            password = request.form.get("password", "")
            confirm_password = request.form.get("confirm_password", "")

            if password != confirm_password:
                flash("Passwords do not match.")
                return redirect(url_for("reset_password", token=token))
            if len(password) < 8:
                flash("Password must contain at least 8 characters.", "danger")
                return redirect(url_for("reset_password", token=token))

            hashed_password = generate_password_hash(password)
            cursor.execute(
                "UPDATE users SET password = %s WHERE id = %s",
                (hashed_password, reset_data["user_id"]),
            )
            cursor.execute("DELETE FROM password_resets WHERE token = %s", (token,))
            connection.commit()
            flash("Password changed successfully. Please login.")
            return redirect(url_for("login"))

        return render_template("reset_password.html", token=token)
    finally:
        cursor.close()
        connection.close()


@app.route("/profile", methods=["GET", "POST"])
def profile():
    if "user_id" not in session:
        flash("Please login first.")
        return redirect(url_for("login"))
    if session.get("user_role") != "freelancer":
        flash("Freelancer profiles are available to freelancer accounts.", "warning")
        return redirect(url_for("dashboard"))

    user_id = session["user_id"]
    connection = get_connection()
    cursor = connection.cursor(dictionary=True)
    try:
        cursor.execute("SELECT * FROM freelancer_profiles WHERE user_id = %s", (user_id,))
        profile_data = cursor.fetchone()

        if request.method == "POST":
            title = request.form.get("title", "").strip()
            bio = request.form.get("bio", "").strip()
            skills = request.form.get("skills", "").strip()
            hourly_rate = request.form.get("hourly_rate", "")
            experience = request.form.get("experience", "")
            location = request.form.get("location", "").strip()
            try:
                hourly_rate_value = float(hourly_rate) if hourly_rate else None
                if hourly_rate_value is not None and (
                    not math.isfinite(hourly_rate_value) or hourly_rate_value < 0
                ):
                    raise ValueError
            except ValueError:
                flash("Enter a valid hourly rate of zero or more.", "danger")
                return redirect(url_for("profile"))

            uploaded_file = request.files.get("profile_image")
            profile_image = profile_data["profile_image"] if profile_data and profile_data.get("profile_image") else None

            if uploaded_file and uploaded_file.filename:
                safe_name = secure_filename(uploaded_file.filename)
                extension = safe_name.rsplit(".", 1)[-1].lower() if "." in safe_name else ""
                if extension not in ALLOWED_PROFILE_EXTENSIONS:
                    flash("Upload a PNG, JPG, JPEG, or WEBP image.", "danger")
                    return redirect(url_for("profile"))

                profile_image = secrets.token_hex(16) + "." + extension
                uploaded_file.save(os.path.join(PROFILE_UPLOAD_FOLDER, profile_image))

            if profile_data:
                cursor.execute(
                    """
                    UPDATE freelancer_profiles
                    SET title = %s,
                        bio = %s,
                        skills = %s,
                        hourly_rate = %s,
                        experience = %s,
                        location = %s,
                        profile_image = %s
                    WHERE user_id = %s
                    """,
                    (
                        title,
                        bio,
                        skills,
                        hourly_rate_value,
                        experience,
                        location,
                        profile_image,
                        user_id,
                    ),
                )
            else:
                cursor.execute(
                    """
                    INSERT INTO freelancer_profiles
                    (user_id, title, bio, skills, hourly_rate, experience, location, profile_image)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                    """,
                    (
                        user_id,
                        title,
                        bio,
                        skills,
                        hourly_rate_value,
                        experience,
                        location,
                        profile_image,
                    ),
                )

            connection.commit()
            flash("Profile updated successfully!")
            return redirect(url_for("profile"))

        return render_template("profile.html", user_name=session["user_name"], profile=profile_data)
    finally:
        cursor.close()
        connection.close()


@app.route("/projects")
def projects():
    if "user_id" not in session:
        flash("Please login first.")
        return redirect(url_for("login"))
    if session.get("user_role") != "freelancer":
        flash("Project applications are available to freelancer accounts.", "warning")
        return redirect(url_for("client_dashboard"))

    connection = get_connection()
    cursor = connection.cursor(dictionary=True)
    try:
        cursor.execute(
            """
            SELECT *
            FROM projects
            WHERE status = 'open'
            ORDER BY created_at DESC
            """
        )
        projects_list = cursor.fetchall()
        return render_template("find_projects.html", projects=projects_list, user_name=session["user_name"])
    finally:
        cursor.close()
        connection.close()


@app.route("/find-projects")
def find_projects():
    return projects()


@app.route("/project/<int:project_id>")
def project_details(project_id):
    if "user_id" not in session:
        flash("Please login first.")
        return redirect(url_for("login"))

    connection = get_connection()
    cursor = connection.cursor(dictionary=True)
    try:
        cursor.execute("SELECT * FROM projects WHERE id = %s", (project_id,))
        project = cursor.fetchone()
        if not project:
            flash("Project not found.")
            return redirect(url_for("projects"))
        if session.get("user_role") == "client":
            if project["client_id"] != session.get("user_id"):
                flash("You can only view your own projects.", "warning")
                return redirect(url_for("client_dashboard"))
            proposal_submitted = False
        else:
            cursor.execute(
                """
                SELECT id FROM proposals
                WHERE project_id = %s AND freelancer_id = %s
                """,
                (project_id, session["user_id"]),
            )
            proposal_submitted = cursor.fetchone() is not None
            if project["status"] != "open" and not proposal_submitted:
                flash("This project is no longer accepting proposals.", "info")
                return redirect(url_for("projects"))
        return render_template(
            "project_details.html",
            project=project,
            proposal_submitted=proposal_submitted,
        )
    finally:
        cursor.close()
        connection.close()


@app.route("/submit-proposal/<int:project_id>", methods=["GET", "POST"])
def submit_proposal(project_id):
    if "user_id" not in session:
        flash("Please login first.")
        return redirect(url_for("login"))
    if session.get("user_role") != "freelancer":
        flash("Only freelancers can submit proposals.", "warning")
        return redirect(url_for("dashboard"))

    connection = get_connection()
    cursor = connection.cursor(dictionary=True)
    try:
        cursor.execute("SELECT * FROM projects WHERE id = %s", (project_id,))
        project = cursor.fetchone()
        if not project:
            flash("Project not found.")
            return redirect(url_for("projects"))
        if project["status"] != "open":
            flash("This project is no longer accepting proposals.", "warning")
            return redirect(url_for("project_details", project_id=project_id))

        cursor.execute(
            "SELECT id FROM proposals WHERE project_id = %s AND freelancer_id = %s",
            (project_id, session["user_id"]),
        )
        if cursor.fetchone():
            flash("You have already submitted a proposal for this project.")
            return redirect(url_for("project_details", project_id=project_id))

        if request.method == "POST":
            cover_letter = request.form.get("cover_letter", "").strip()
            bid_amount = request.form.get("bid_amount", "")
            delivery_days = request.form.get("delivery_days", "")

            if not cover_letter or not bid_amount or not delivery_days:
                flash("Please fill all fields.")
                return redirect(url_for("submit_proposal", project_id=project_id))
            try:
                bid_amount = float(bid_amount)
                delivery_days = int(delivery_days)
                if not math.isfinite(bid_amount) or bid_amount <= 0 or delivery_days <= 0:
                    raise ValueError
            except ValueError:
                flash("Enter a bid greater than zero and a delivery time of at least one day.", "danger")
                return redirect(url_for("submit_proposal", project_id=project_id))

            cursor.execute(
                """
                INSERT INTO proposals (project_id, freelancer_id, cover_letter, bid_amount, delivery_days)
                VALUES (%s, %s, %s, %s, %s)
                """,
                (project_id, session["user_id"], cover_letter, bid_amount, delivery_days),
            )
            create_notification(
                cursor,
                project["client_id"],
                f"New proposal received for {project['title']}.",
                url_for("view_project_proposals", project_id=project["id"]),
            )
            connection.commit()
            flash("Proposal submitted successfully!")
            return redirect(url_for("project_details", project_id=project_id))

        return render_template("submit_proposal.html", project=project)
    finally:
        cursor.close()
        connection.close()


@app.route("/my-proposals")
def my_proposals():
    if "user_id" not in session:
        flash("Please login first.")
        return redirect(url_for("login"))
    if session.get("user_role") != "freelancer":
        flash("Proposal tracking is available to freelancer accounts.", "warning")
        return redirect(url_for("dashboard"))

    connection = get_connection()
    cursor = connection.cursor(dictionary=True)
    try:
        cursor.execute(
            """
            SELECT
                p.id,
                p.cover_letter,
                p.bid_amount,
                p.delivery_days,
                p.status,
                p.created_at,
                pr.id AS project_id,
                pr.title AS project_title,
                pr.category,
                pr.budget,
                pr.client_name
            FROM proposals p
            INNER JOIN projects pr ON p.project_id = pr.id
            WHERE p.freelancer_id = %s
            ORDER BY p.created_at DESC
            """,
            (session["user_id"],),
        )
        proposals = cursor.fetchall()
        return render_template("my_proposals.html", proposals=proposals)
    finally:
        cursor.close()
        connection.close()


@app.route("/my-projects")
def my_projects():
    if "user_id" not in session:
        flash("Please login first.")
        return redirect(url_for("login"))
    if session.get("user_role") != "freelancer":
        flash("Your active freelance projects are available to freelancer accounts.", "warning")
        return redirect(url_for("dashboard"))

    connection = get_connection()
    cursor = connection.cursor(dictionary=True)
    try:
        cursor.execute(
            """
            SELECT
                pr.id AS project_id,
                pr.title,
                pr.description,
                pr.category,
                pr.client_name,
                p.bid_amount,
                p.delivery_days,
                pr.status AS project_status,
                p.created_at AS started_at
            FROM proposals p
            INNER JOIN projects pr ON p.project_id = pr.id
            WHERE p.freelancer_id = %s AND p.status = 'accepted'
            ORDER BY p.created_at DESC
            """,
            (session["user_id"],),
        )
        projects_list = cursor.fetchall()
        return render_template("my_project.html", projects=projects_list)
    finally:
        cursor.close()
        connection.close()


@app.route("/post-project", methods=["GET", "POST"])
def post_project():
    if "user_id" not in session:
        flash("Please login first.")
        return redirect(url_for("login"))

    connection = get_connection()
    cursor = connection.cursor(dictionary=True)
    try:
        cursor.execute("SELECT role, name FROM users WHERE id = %s", (session["user_id"],))
        user = cursor.fetchone()
        if not user or user["role"] != "client":
            flash("Only clients can post projects.")
            return redirect(url_for("dashboard"))

        if request.method == "POST":
            title = request.form.get("title", "").strip()
            description = request.form.get("description", "").strip()
            category = request.form.get("category", "").strip()
            skills = request.form.get("skills", "").strip()
            budget_text = request.form.get("budget", "").strip()

            if not all([title, description, category, skills, budget_text]):
                flash("Please fill in all fields.")
            else:
                try:
                    budget = float(budget_text)
                    if not math.isfinite(budget) or budget <= 0:
                        raise ValueError

                    cursor.execute(
                        """
                        INSERT INTO projects (title, description, category, budget, skills, client_name, client_id, status)
                        VALUES (%s, %s, %s, %s, %s, %s, %s, 'open')
                        """,
                        (title, description, category, budget, skills, user["name"], session["user_id"]),
                    )
                    connection.commit()
                    flash("Project posted successfully!")
                    return redirect(url_for("my_posted_projects"))
                except ValueError:
                    flash("Enter a valid budget greater than zero.")
                except mysql.connector.Error:
                    connection.rollback()
                    app.logger.exception("Database error while posting a project")
                    flash("Could not post project. Please try again.")

        return render_template("post_project.html")
    finally:
        cursor.close()
        connection.close()


@app.route("/my-posted-projects")
def my_posted_projects():
    if "user_id" not in session:
        return redirect(url_for("login"))

    connection = get_connection()
    cursor = connection.cursor(dictionary=True)
    try:
        cursor.execute("SELECT role FROM users WHERE id = %s", (session["user_id"],))
        user = cursor.fetchone()
        if not user or user["role"] != "client":
            flash("This page is only for clients.")
            return redirect(url_for("dashboard"))

        cursor.execute(
            """
            SELECT *
            FROM projects
            WHERE client_id = %s
            ORDER BY created_at DESC
            """,
            (session["user_id"],),
        )
        projects_list = cursor.fetchall()
        return render_template("my_posted_projects.html", projects=projects_list)
    finally:
        cursor.close()
        connection.close()


@app.route("/project/<int:project_id>/delete", methods=["POST"])
def delete_posted_project(project_id):
    if "user_id" not in session:
        flash("Please login first.", "warning")
        return redirect(url_for("login"))

    if session.get("user_role") != "client":
        flash("Only clients can delete posted projects.", "danger")
        return redirect(url_for("dashboard"))

    connection = get_connection()
    cursor = connection.cursor(dictionary=True)
    try:
        cursor.execute(
            "SELECT status FROM projects WHERE id = %s AND client_id = %s",
            (project_id, session["user_id"]),
        )
        project = cursor.fetchone()
        if not project:
            flash("Project not found or access denied.", "danger")
            return redirect(url_for("my_posted_projects"))

        if project["status"] != "open":
            flash("Only open projects can be deleted.", "warning")
            return redirect(url_for("my_posted_projects"))

        cursor.execute(
            """
            DELETE FROM projects
            WHERE id = %s AND client_id = %s AND status = 'open'
            """,
            (project_id, session["user_id"]),
        )
        if cursor.rowcount != 1:
            connection.rollback()
            flash("The project could not be deleted because its status changed.", "warning")
            return redirect(url_for("my_posted_projects"))

        connection.commit()
        flash("Project deleted successfully.", "success")
        return redirect(url_for("my_posted_projects"))
    except Exception:
        connection.rollback()
        raise
    finally:
        cursor.close()
        connection.close()


@app.route("/client-dashboard")
def client_dashboard():
    if "user_id" not in session:
        flash("Please login first.", "warning")
        return redirect(url_for("login"))

    if session.get("user_role") != "client":
        flash("Access denied. Client account required.", "danger")
        return redirect(url_for("dashboard"))

    conn = get_connection()
    cursor = conn.cursor(dictionary=True)
    try:
        client_id = session["user_id"]

        cursor.execute("SELECT COUNT(*) AS total_projects FROM projects WHERE client_id = %s", (client_id,))
        total_projects = cursor.fetchone()["total_projects"]

        cursor.execute("SELECT COUNT(*) AS open_projects FROM projects WHERE client_id = %s AND status = 'open'", (client_id,))
        open_projects = cursor.fetchone()["open_projects"]

        cursor.execute(
            """
            SELECT COUNT(*) AS total_proposals
            FROM proposals p
            JOIN projects pr ON p.project_id = pr.id
            WHERE pr.client_id = %s
            """,
            (client_id,),
        )
        total_proposals = cursor.fetchone()["total_proposals"]

        cursor.execute(
            """
            SELECT
                pr.id,
                pr.title,
                pr.category,
                pr.budget,
                pr.status,
                pr.created_at,
                COUNT(p.id) AS proposal_count
            FROM projects pr
            LEFT JOIN proposals p ON p.project_id = pr.id
            WHERE pr.client_id = %s
            GROUP BY pr.id, pr.title, pr.category, pr.budget, pr.status, pr.created_at
            ORDER BY pr.created_at DESC
            """,
            (client_id,),
        )
        projects = cursor.fetchall()

        return render_template(
            "client_dashboard.html",
            name=session.get("user_name", "Client"),
            total_projects=total_projects,
            open_projects=open_projects,
            total_proposals=total_proposals,
            projects=projects,
        )
    finally:
        cursor.close()
        conn.close()


@app.route("/project/<int:project_id>/proposals")
def view_project_proposals(project_id):
    if "user_id" not in session:
        flash("Please login first.", "warning")
        return redirect(url_for("login"))

    if session.get("user_role") != "client":
        flash("Only clients can view project proposals.", "danger")
        return redirect(url_for("dashboard"))

    conn = get_connection()
    cursor = conn.cursor(dictionary=True)
    try:
        cursor.execute(
            """
            SELECT id, title, budget, status
            FROM projects
            WHERE id = %s AND client_id = %s
            """,
            (project_id, session["user_id"]),
        )
        project = cursor.fetchone()
        if not project:
            flash("Project not found or access denied.", "danger")
            return redirect(url_for("client_dashboard"))

        cursor.execute(
            """
            SELECT
                p.id AS proposal_id,
                p.cover_letter,
                p.bid_amount,
                p.status AS proposal_status,
                p.created_at,
                u.id AS freelancer_id,
                u.name AS freelancer_name,
                u.email AS freelancer_email
            FROM proposals p
            JOIN users u ON p.freelancer_id = u.id
            WHERE p.project_id = %s
            ORDER BY p.created_at DESC
            """,
            (project_id,),
        )
        proposals = cursor.fetchall()
        return render_template("proposals.html", project=project, proposals=proposals)
    finally:
        cursor.close()
        conn.close()


@app.route("/proposal/<int:proposal_id>/<action>", methods=["POST"])
def update_proposal_status(proposal_id, action):
    if "user_id" not in session:
        flash("Please login first.", "warning")
        return redirect(url_for("login"))

    if session.get("user_role") != "client":
        flash("Only clients can manage proposals.", "danger")
        return redirect(url_for("dashboard"))

    if action not in ["accept", "reject"]:
        flash("Invalid action.", "danger")
        return redirect(url_for("client_dashboard"))

    new_status = "accepted" if action == "accept" else "rejected"
    conn = get_connection()
    cursor = conn.cursor(dictionary=True)
    try:
        cursor.execute(
            """
            SELECT p.id, p.project_id, p.status, p.freelancer_id, pr.status AS project_status
            FROM proposals p
            JOIN projects pr ON p.project_id = pr.id
            WHERE p.id = %s AND pr.client_id = %s
            """,
            (proposal_id, session["user_id"]),
        )
        proposal = cursor.fetchone()
        if not proposal:
            flash("Proposal not found or access denied.", "danger")
            return redirect(url_for("client_dashboard"))

        if proposal["status"].lower() != "pending":
            flash("This proposal has already been processed.", "warning")
            return redirect(url_for("view_project_proposals", project_id=proposal["project_id"]))

        if proposal["project_status"].lower() != "open":
            flash("This project is no longer open.", "warning")
            return redirect(url_for("view_project_proposals", project_id=proposal["project_id"]))

        cursor.execute(
            "UPDATE proposals SET status = %s WHERE id = %s",
            (new_status, proposal_id),
        )

        if action == "accept":
            cursor.execute(
                """
                SELECT freelancer_id
                FROM proposals
                WHERE project_id = %s AND id != %s AND LOWER(status) = 'pending'
                """,
                (proposal["project_id"], proposal_id),
            )
            other_applicants = cursor.fetchall()
            cursor.execute(
                "UPDATE projects SET status = 'assigned' WHERE id = %s AND client_id = %s",
                (proposal["project_id"], session["user_id"]),
            )
            cursor.execute(
                """
                UPDATE proposals
                SET status = 'rejected'
                WHERE project_id = %s AND id != %s AND LOWER(status) = 'pending'
                """,
                (proposal["project_id"], proposal_id),
            )
            for applicant in other_applicants:
                create_notification(
                    cursor,
                    applicant["freelancer_id"],
                    "The client selected another freelancer for this project.",
                    url_for("my_proposals"),
                )
        create_notification(
            cursor,
            proposal["freelancer_id"],
            f"Your proposal has been {new_status}.",
            url_for("dashboard"),
        )

        conn.commit()
        flash("Proposal accepted successfully." if action == "accept" else "Proposal rejected successfully.", "success")
        return redirect(url_for("view_project_proposals", project_id=proposal["project_id"]))
    except Exception:
        conn.rollback()
        raise
    finally:
        cursor.close()
        conn.close()


@app.route("/project/<int:project_id>/complete", methods=["POST"])
def complete_project(project_id):
    if "user_id" not in session:
        flash("Please login first.", "warning")
        return redirect(url_for("login"))

    if session.get("user_role") != "client":
        flash("Only clients can complete projects.", "danger")
        return redirect(url_for("dashboard"))

    conn = get_connection()
    cursor = conn.cursor(dictionary=True)
    try:
        cursor.execute(
            """
            SELECT pr.id, pr.status, p.freelancer_id, pr.title
            FROM projects pr
            JOIN proposals p ON p.project_id = pr.id AND p.status = 'accepted'
            WHERE pr.id = %s AND pr.client_id = %s
            """,
            (project_id, session["user_id"]),
        )
        project = cursor.fetchone()
        if not project:
            flash("Project not found or access denied.", "danger")
            return redirect(url_for("client_dashboard"))

        if project["status"] != "assigned":
            flash("Only assigned projects can be completed.", "warning")
            return redirect(url_for("client_dashboard"))

        cursor.execute(
            "UPDATE projects SET status = 'completed' WHERE id = %s AND client_id = %s",
            (project_id, session["user_id"]),
        )
        create_notification(
            cursor,
            project["freelancer_id"],
            f'"{project["title"]}" has been marked complete.',
            url_for("my_projects"),
        )
        conn.commit()
        flash("Project marked as completed!", "success")
        return redirect(url_for("client_dashboard"))
    except Exception:
        conn.rollback()
        raise
    finally:
        cursor.close()
        conn.close()


@app.route("/project/<int:project_id>/review", methods=["GET", "POST"])
def review_freelancer(project_id):
    if "user_id" not in session:
        flash("Please login first.", "warning")
        return redirect(url_for("login"))

    if session.get("user_role") != "client":
        flash("Only clients can review freelancers.", "danger")
        return redirect(url_for("dashboard"))

    conn = get_connection()
    cursor = conn.cursor(dictionary=True)
    try:
        cursor.execute(
            """
            SELECT
                pr.id,
                pr.title,
                pr.status,
                p.freelancer_id,
                u.name AS freelancer_name
            FROM projects pr
            JOIN proposals p ON p.project_id = pr.id AND LOWER(p.status) = 'accepted'
            JOIN users u ON u.id = p.freelancer_id
            WHERE pr.id = %s AND pr.client_id = %s AND pr.status = 'completed'
            """,
            (project_id, session["user_id"]),
        )
        project = cursor.fetchone()
        if not project:
            flash("Only completed projects with an accepted freelancer can be reviewed.", "warning")
            return redirect(url_for("client_dashboard"))

        cursor.execute("SELECT id FROM reviews WHERE project_id = %s", (project_id,))
        if cursor.fetchone():
            flash("You have already reviewed this project.", "info")
            return redirect(url_for("client_dashboard"))

        if request.method == "POST":
            try:
                rating = int(request.form.get("rating", "0"))
            except (ValueError, TypeError):
                rating = 0

            comment = request.form.get("comment", "").strip()
            if rating < 1 or rating > 5:
                flash("Please select a rating from 1 to 5.", "danger")
            elif len(comment) > 2000:
                flash("Review must be 2000 characters or fewer.", "danger")
            else:
                cursor.execute(
                    """
                    INSERT INTO reviews (project_id, client_id, freelancer_id, rating, comment)
                    VALUES (%s, %s, %s, %s, %s)
                    """,
                    (project_id, session["user_id"], project["freelancer_id"], rating, comment),
                )
                conn.commit()
                flash("Your review has been submitted!", "success")
                return redirect(url_for("client_dashboard"))

        return render_template("review_freelancer.html", project=project, profile={"user_id": project["freelancer_id"]})
    except Exception:
        conn.rollback()
        raise
    finally:
        cursor.close()
        conn.close()


@app.route("/freelancer/<int:user_id>/reviews")
def freelancer_reviews(user_id):
    if "user_id" not in session:
        flash("Please login to view freelancer reviews.", "warning")
        return redirect(url_for("login"))

    conn = get_connection()
    cursor = conn.cursor(dictionary=True)
    try:
        cursor.execute("SELECT id, name FROM users WHERE id = %s AND role = 'freelancer'", (user_id,))
        freelancer = cursor.fetchone()
        if not freelancer:
            flash("Freelancer not found.", "warning")
            return redirect(url_for("dashboard"))

        cursor.execute(
            """
            SELECT
                r.rating,
                r.comment,
                r.created_at,
                c.name AS client_name,
                pr.title AS project_title
            FROM reviews r
            JOIN users c ON c.id = r.client_id
            JOIN projects pr ON pr.id = r.project_id
            WHERE r.freelancer_id = %s
            ORDER BY r.created_at DESC
            """,
            (user_id,),
        )
        reviews = cursor.fetchall()

        cursor.execute(
            "SELECT ROUND(AVG(rating), 1) AS average_rating, COUNT(*) AS review_count FROM reviews WHERE freelancer_id = %s",
            (user_id,),
        )
        summary = cursor.fetchone()

        return render_template(
            "freelancer_review.html",
            freelancer=freelancer,
            reviews=reviews,
            average_rating=summary["average_rating"] if summary else None,
            review_count=summary["review_count"] if summary else 0,
        )
    finally:
        cursor.close()
        conn.close()


if __name__ == "__main__":
    app.run(debug=os.environ.get("FLASK_DEBUG", "").lower() == "true")