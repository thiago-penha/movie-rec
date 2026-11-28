import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, update

from api import auth
from api.letterboxd_export import MAX_UPLOAD_BYTES
from api.main import app
from common.models import Job, LetterboxdImport, UserMovie

client = TestClient(app)


@pytest.fixture(autouse=True)
def fresh_rate_limits():
    auth.limiter.reset()


def user_token(email: str = "ana@example.com") -> dict[str, str]:
    response = client.post(
        "/api/auth/register",
        json={"email": email, "password": "correct horse", "display_name": "Ana"},
    )
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def upload(headers, data: bytes, filename: str = "letterboxd-export.zip"):
    return client.post("/api/letterboxd/imports", files={"file": (filename, data)}, headers=headers)


def count(db_session, model, *where) -> int:
    db_session.expire_all()
    return db_session.scalar(select(func.count()).select_from(model).where(*where))


def test_upload_stores_one_row_per_film_and_queues_matching(db_session, export) -> None:
    headers = user_token()

    response = upload(headers, export.zip())

    assert response.status_code == 202
    import_id = response.json()["import_id"]
    assert count(db_session, UserMovie) == 21
    assert count(db_session, UserMovie, UserMovie.match_status == "pending") == 21
    job = db_session.scalar(select(Job))
    assert (job.type, job.payload) == ("match_letterboxd_import", {"import_id": import_id})

    status = client.get(f"/api/letterboxd/imports/{import_id}", headers=headers).json()
    assert status["status"] == "pending"
    assert (status["total_entries"], status["matched_entries"]) == (21, 0)


def test_re_uploading_updates_rows_instead_of_duplicating_them(db_session, export) -> None:
    headers = user_token()
    upload(headers, export.zip())
    # Pretend the worker matched everything.
    db_session.execute(update(UserMovie).values(match_status="matched"))
    db_session.commit()

    second = upload(headers, export.zip())

    assert count(db_session, UserMovie) == 21
    status = client.get(f"/api/letterboxd/imports/{second.json()['import_id']}", headers=headers)
    # Nothing new to match: done at once, earlier matches kept, no second job.
    assert status.json()["status"] == "done"
    assert status.json()["matched_entries"] == 21
    assert count(db_session, Job) == 1


def test_a_renamed_film_is_matched_again(db_session, export) -> None:
    headers = user_token()
    upload(headers, export.zip())
    db_session.execute(update(UserMovie).values(match_status="matched"))
    db_session.commit()
    watched = export.files()["watched.csv"].replace("Paddington 2,2017", "Paddington 2,2018")

    upload(headers, export.zip(**{"watched.csv": watched}))

    pending = db_session.scalars(
        select(UserMovie.lb_name).where(UserMovie.match_status == "pending")
    ).all()
    assert pending == ["Paddington 2"]


def test_the_zip_syncs_the_history_and_a_single_csv_only_adds(db_session, export) -> None:
    headers = user_token()
    upload(headers, export.zip())
    files = export.files()
    without_up = "\n".join(line for line in files["watched.csv"].splitlines() if ",Up," not in line)
    ratings_without_up = "\n".join(
        line for line in files["ratings.csv"].splitlines() if ",Up," not in line
    )

    # A ratings.csv without "Up" adds nothing and removes nothing.
    upload(headers, ratings_without_up.encode(), filename="ratings.csv")
    assert count(db_session, UserMovie, UserMovie.lb_name == "Up") == 1

    # The full export without "Up" means it was removed on Letterboxd.
    upload(headers, export.zip(**{"watched.csv": without_up, "ratings.csv": ratings_without_up}))
    assert count(db_session, UserMovie, UserMovie.lb_name == "Up") == 0
    assert count(db_session, UserMovie) == 20


@pytest.mark.parametrize(
    ("filename", "data", "status", "code"),
    [
        ("export.zip", b"not a zip", 400, "unsupported_file"),
        ("export.zip", b"x" * (MAX_UPLOAD_BYTES + 1), 413, "file_too_large"),
    ],
)
def test_bad_files_get_a_clear_4xx(db_session, filename, data, status, code) -> None:
    response = upload(user_token(), data, filename)

    assert response.status_code == status
    assert response.json()["code"] == code
    assert response.json()["detail"]
    assert count(db_session, LetterboxdImport) == 0  # nothing half-stored


def test_imports_need_a_login_and_are_private(db_session, export) -> None:
    assert upload({}, export.zip()).status_code == 401

    import_id = upload(user_token(), export.zip()).json()["import_id"]
    other = user_token("bia@example.com")

    response = client.get(f"/api/letterboxd/imports/{import_id}", headers=other)
    assert response.status_code == 404  # not 403: do not reveal it exists


def test_unmatched_entries_are_listed(db_session, export) -> None:
    headers = user_token()
    import_id = upload(headers, export.zip()).json()["import_id"]
    db_session.execute(
        update(UserMovie)
        .where(UserMovie.lb_name == "Cléo from 5 to 7")
        .values(match_status="not_found")
    )
    db_session.commit()

    status = client.get(f"/api/letterboxd/imports/{import_id}", headers=headers).json()

    assert status["unmatched"] == [
        {"name": "Cléo from 5 to 7", "year": 1962, "status": "not_found"}
    ]


def test_history_and_deleting_it(db_session, export) -> None:
    headers = user_token()
    upload(headers, export.zip())

    history = client.get("/api/me/movies", headers=headers).json()
    assert len(history) == 21
    assert history[0]["name"] == "Interstellar"  # most recently watched first
    assert history[0]["movie"] is None  # not matched yet

    assert client.delete("/api/me/movies", headers=headers).status_code == 204
    assert client.get("/api/me/movies", headers=headers).json() == []
    assert count(db_session, LetterboxdImport) == 0
    assert client.get("/api/me", headers=headers).status_code == 200  # the account stays
