import os
import unittest
from unittest.mock import Mock, patch

import numpy as np
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.database.db_init import Base, get_db
from backend.database.tables.songs import Song
from backend.database.tables.users import Favorite, Session as UserSession, User
from backend.routes import auth_route, predict_route, songs_route
from backend.routes.auth_route import hash_password
from backend.services import predict_service


def make_song(track_id, track_name):
    return Song(
        track_id=track_id,
        artists="Test Artist",
        album_name="Test Album",
        track_name=track_name,
        popularity=50,
        duration_ms=180000,
        explicit=False,
        danceability=0.5,
        energy=0.6,
        key=5,
        loudness=-6.0,
        mode=1,
        speechiness=0.05,
        acousticness=0.3,
        instrumentalness=0.0,
        liveness=0.1,
        valence=0.7,
        tempo=120.0,
        time_signature=4,
        track_genre="pop",
    )


class SongApiIntegrationTests(unittest.TestCase):
    def setUp(self):
        # Arrange
        self.engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        self.session_factory = sessionmaker(
            autocommit=False, autoflush=False, bind=self.engine
        )
        Base.metadata.create_all(bind=self.engine)

        app = FastAPI()
        app.include_router(songs_route.router)
        app.include_router(predict_route.router)

        def override_get_db():
            db = self.session_factory()
            try:
                yield db
            finally:
                db.close()

        app.dependency_overrides[get_db] = override_get_db
        self.client = TestClient(app)
        self.addCleanup(self.client.close)
        self.addCleanup(self.engine.dispose)
        self.addCleanup(app.dependency_overrides.clear)

        with self.session_factory() as db:
            db.add_all(
                [
                    make_song("track-midnight", "Midnight City"),
                    make_song("track-sunrise", "Sunrise"),
                ]
            )
            db.commit()

    def test_search_returns_matching_song(self):
        # Arrange
        search_term = "midnight"

        # Act
        response = self.client.get(f"/songs/search/{search_term}")

        # Assert
        self.assertEqual(response.status_code, 200)
        self.assertEqual([song["track_id"] for song in response.json()], ["track-midnight"])

    def test_search_returns_not_found_when_no_song_matches(self):
        # Arrange
        search_term = "nonexistent"

        # Act
        response = self.client.get(f"/songs/search/{search_term}")

        # Assert
        self.assertEqual(response.status_code, 404)

    def test_song_details_returns_song_by_track_id(self):
        # Arrange
        track_id = "track-sunrise"

        # Act
        response = self.client.get(f"/songs/{track_id}")

        # Assert
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["track_name"], "Sunrise")

    def test_song_details_returns_not_found_for_unknown_track(self):
        # Arrange
        track_id = "missing-track"

        # Act
        response = self.client.get(f"/songs/{track_id}")

        # Assert
        self.assertEqual(response.status_code, 404)

    def test_recommendations_return_empty_list_when_model_is_unavailable(self):
        # Arrange
        payload = {"track_ids": ["track-midnight"]}

        # Act
        with patch.object(predict_service.ml_loader, "model", None):
            response = self.client.post("/songs/recommend", json=payload)

        # Assert
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), [])

    def test_recommendations_return_similar_song_and_exclude_input(self):
        # Arrange
        payload = {"track_ids": ["track-midnight"]}
        model = Mock()
        model.kneighbors.return_value = (None, np.array([[0, 1]]))

        # Act
        with patch.object(predict_service.ml_loader, "model", model):
            response = self.client.post("/songs/recommend", json=payload)

        # Assert
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            [song["track_id"] for song in response.json()],
            ["track-sunrise"],
        )

    def test_recommendations_validate_required_track_ids(self):
        # Arrange
        payload = {}

        # Act
        response = self.client.post("/songs/recommend", json=payload)

        # Assert
        self.assertEqual(response.status_code, 422)


class AuthApiIntegrationTests(unittest.TestCase):
    def setUp(self):
        # Arrange
        self.engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        self.session_factory = sessionmaker(
            autocommit=False, autoflush=False, bind=self.engine
        )
        Base.metadata.create_all(bind=self.engine)

        app = FastAPI()
        app.include_router(auth_route.router)

        def override_get_db():
            db = self.session_factory()
            try:
                yield db
            finally:
                db.close()

        app.dependency_overrides[get_db] = override_get_db
        self.client = TestClient(app)
        self.addCleanup(self.client.close)
        self.addCleanup(self.engine.dispose)
        self.addCleanup(app.dependency_overrides.clear)

        auth_route.registration_attempts.clear()
        self.addCleanup(auth_route.registration_attempts.clear)
        self.email_patcher = patch(
            "backend.routes.auth_route.send_verification_email"
        )
        self.email_patcher.start()
        self.addCleanup(self.email_patcher.stop)
        self.smtp_patcher = patch.dict(
            os.environ,
            {"SMTP_HOST": "", "SMTP_USER": "", "SMTP_PASSWORD": ""},
        )
        self.smtp_patcher.start()
        self.addCleanup(self.smtp_patcher.stop)

    def register_payload(self, **overrides):
        payload = {
            "email": "listener@example.com",
            "username": "listener",
            "password": "StrongPass1",
            "password_confirm": "StrongPass1",
            "terms_accepted": True,
            "marketing_consent": False,
        }
        payload.update(overrides)
        return payload

    def create_verified_user(self, email="listener@example.com", password="StrongPass1"):
        with self.session_factory() as db:
            user = User(
                email=email,
                username="listener",
                password_hash=hash_password(password),
                is_verified=1,
                terms_accepted=1,
            )
            db.add(user)
            db.commit()
            db.refresh(user)
            return user.id

    def create_authenticated_user(self):
        user_id = self.create_verified_user()
        token = "integration-session-token"
        with self.session_factory() as db:
            db.add(UserSession(token=token, user_id=user_id))
            db.add(make_song("favorite-track", "Favorite Song"))
            db.commit()
        return {"Authorization": f"Bearer {token}"}

    def test_register_creates_unverified_user_and_returns_verification_url(self):
        # Arrange
        payload = self.register_payload(email=" Listener@Example.com ")

        # Act
        response = self.client.post("/auth/register", json=payload)

        # Assert
        self.assertEqual(response.status_code, 200)
        self.assertIn("/verify-email?token=", response.json()["verification_url"])
        with self.session_factory() as db:
            user = db.query(User).filter(User.email == "listener@example.com").first()
            self.assertIsNotNone(user)
            self.assertEqual(user.is_verified, 0)

    def test_register_rejects_invalid_email(self):
        # Arrange
        payload = self.register_payload(email="invalid-email")

        # Act
        response = self.client.post("/auth/register", json=payload)

        # Assert
        self.assertEqual(response.status_code, 422)

    def test_register_rejects_weak_password(self):
        # Arrange
        payload = self.register_payload(password="weakpass", password_confirm="weakpass")

        # Act
        response = self.client.post("/auth/register", json=payload)

        # Assert
        self.assertEqual(response.status_code, 422)

    def test_register_rejects_duplicate_email(self):
        # Arrange
        self.client.post("/auth/register", json=self.register_payload())

        # Act
        response = self.client.post(
            "/auth/register",
            json=self.register_payload(username="another-listener"),
        )

        # Assert
        self.assertEqual(response.status_code, 409)

    def test_verify_email_marks_user_as_verified(self):
        # Arrange
        self.client.post("/auth/register", json=self.register_payload())
        with self.session_factory() as db:
            user = db.query(User).filter(User.email == "listener@example.com").first()
            token = user.verification_token

        # Act
        response = self.client.post("/auth/verify-email", params={"token": token})

        # Assert
        self.assertEqual(response.status_code, 200)
        with self.session_factory() as db:
            user = db.query(User).filter(User.email == "listener@example.com").first()
            self.assertEqual(user.is_verified, 1)
            self.assertIsNone(user.verification_token)

    def test_verify_email_rejects_unknown_token(self):
        # Arrange
        token = "unknown-verification-token"

        # Act
        response = self.client.post("/auth/verify-email", params={"token": token})

        # Assert
        self.assertEqual(response.status_code, 400)

    def test_login_returns_token_and_persists_session(self):
        # Arrange
        user_id = self.create_verified_user()
        payload = {"email": "listener@example.com", "password": "StrongPass1"}

        # Act
        response = self.client.post("/auth/login", json=payload)

        # Assert
        self.assertEqual(response.status_code, 200)
        token = response.json()["token"]
        self.assertTrue(token)
        self.assertEqual(response.json()["user"]["id"], user_id)
        with self.session_factory() as db:
            self.assertIsNotNone(
                db.query(UserSession).filter(UserSession.token == token).first()
            )

    def test_login_rejects_unverified_user(self):
        # Arrange
        self.client.post("/auth/register", json=self.register_payload())
        payload = {"email": "listener@example.com", "password": "StrongPass1"}

        # Act
        response = self.client.post("/auth/login", json=payload)

        # Assert
        self.assertEqual(response.status_code, 403)

    def test_login_rejects_incorrect_password(self):
        # Arrange
        self.create_verified_user()
        payload = {"email": "listener@example.com", "password": "WrongPass2"}

        # Act
        response = self.client.post("/auth/login", json=payload)

        # Assert
        self.assertEqual(response.status_code, 401)

    def test_current_user_endpoint_requires_authentication(self):
        # Arrange
        headers = {}

        # Act
        response = self.client.get("/auth/me", headers=headers)

        # Assert
        self.assertEqual(response.status_code, 401)

    def test_favorites_can_be_added_listed_and_removed(self):
        # Arrange
        headers = self.create_authenticated_user()

        # Act
        add_response = self.client.post(
            "/auth/favorites",
            json={"track_id": "favorite-track"},
            headers=headers,
        )
        list_response = self.client.get("/auth/favorites", headers=headers)
        remove_response = self.client.delete(
            "/auth/favorites/favorite-track",
            headers=headers,
        )
        empty_list_response = self.client.get("/auth/favorites", headers=headers)

        # Assert
        self.assertEqual(add_response.status_code, 200)
        self.assertEqual(list_response.status_code, 200)
        self.assertEqual(
            [song["track_id"] for song in list_response.json()],
            ["favorite-track"],
        )
        self.assertEqual(remove_response.status_code, 200)
        self.assertEqual(empty_list_response.json(), [])
        with self.session_factory() as db:
            self.assertEqual(db.query(Favorite).count(), 0)

    def test_favorite_rejects_unknown_song(self):
        # Arrange
        headers = self.create_authenticated_user()

        # Act
        response = self.client.post(
            "/auth/favorites",
            json={"track_id": "missing-track"},
            headers=headers,
        )

        # Assert
        self.assertEqual(response.status_code, 404)


if __name__ == "__main__":
    unittest.main()
