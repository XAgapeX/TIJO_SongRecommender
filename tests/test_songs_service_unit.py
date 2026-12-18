import unittest
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np

from backend.services import predict_service, songs_service


def make_song(track_id, song_id, **features):
    defaults = {
        "danceability": 0.2,
        "energy": 0.4,
        "loudness": -5.0,
        "speechiness": 0.1,
        "acousticness": 0.8,
        "instrumentalness": 0.0,
        "liveness": 0.2,
        "valence": 0.3,
        "tempo": 100.0,
    }
    defaults.update(features)
    return SimpleNamespace(id=song_id, track_id=track_id, **defaults)


class SongServiceTests(unittest.TestCase):
    def test_searches_by_name_with_default_limit(self):
        # Arrange
        db = Mock()
        expected_songs = [Mock()]
        query = db.query.return_value
        query.filter.return_value.limit.return_value.all.return_value = expected_songs

        # Act
        result = songs_service.get_songs_by_name(db, "night")

        # Assert
        self.assertIs(result, expected_songs)
        query.filter.assert_called_once()
        query.filter.return_value.limit.assert_called_once_with(10)
        query.filter.return_value.limit.return_value.all.assert_called_once_with()

    def test_searches_by_name_with_custom_limit(self):
        # Arrange
        db = Mock()
        query = db.query.return_value
        query.filter.return_value.limit.return_value.all.return_value = []

        # Act
        result = songs_service.get_songs_by_name(db, "jazz", limit=3)

        # Assert
        self.assertEqual(result, [])
        query.filter.return_value.limit.assert_called_once_with(3)

    def test_gets_song_by_track_id(self):
        # Arrange
        db = Mock()
        expected_song = Mock()
        query = db.query.return_value
        query.filter.return_value.first.return_value = expected_song

        # Act
        result = songs_service.get_song_by_track_id(db, "track-123")

        # Assert
        self.assertIs(result, expected_song)
        query.filter.assert_called_once()
        query.filter.return_value.first.assert_called_once_with()


class RecommendationServiceTests(unittest.TestCase):
    def test_returns_empty_list_when_model_is_unavailable(self):
        # Arrange
        db = Mock()

        # Act
        with unittest.mock.patch.object(predict_service.ml_loader, "model", None):
            result = predict_service.get_recommendations(db, ["track-1"])

        # Assert
        self.assertEqual(result, [])
        db.query.assert_not_called()

    def test_returns_empty_list_when_input_tracks_are_missing(self):
        # Arrange
        db = Mock()
        db.query.return_value.filter.return_value.all.return_value = []

        # Act
        with unittest.mock.patch.object(predict_service.ml_loader, "model", Mock()):
            result = predict_service.get_recommendations(db, ["missing-track"])

        # Assert
        self.assertEqual(result, [])
        self.assertEqual(db.query.call_count, 1)

    def test_averages_and_normalizes_features_and_excludes_input_tracks(self):
        # Arrange
        db = Mock()
        input_songs = [
            make_song("track-1", 1),
            make_song(
                "track-2",
                2,
                danceability=0.6,
                energy=0.8,
                loudness=-15.0,
                speechiness=0.3,
                acousticness=0.4,
                instrumentalness=0.2,
                liveness=0.6,
                valence=0.7,
                tempo=200.0,
            ),
        ]
        candidates = [
            make_song("track-1", 1),
            make_song("track-2", 2),
            make_song("track-3", 3),
            make_song("track-4", 4),
        ]
        db.query.return_value.filter.return_value.all.side_effect = [
            input_songs,
            candidates,
        ]
        model = Mock()
        model.kneighbors.return_value = (None, np.array([[0, 1, 2, 3]]))

        # Act
        with unittest.mock.patch.object(predict_service.ml_loader, "model", model):
            result = predict_service.get_recommendations(
                db, ["track-1", "track-2"], n_neighbors=2
            )

        # Assert
        profile, = model.kneighbors.call_args.args
        self.assertEqual(
            profile.columns.tolist(),
            [
                "danceability",
                "energy",
                "loudness",
                "speechiness",
                "acousticness",
                "instrumentalness",
                "liveness",
                "valence",
                "tempo",
            ],
        )
        self.assertAlmostEqual(profile.iloc[0]["danceability"], 0.4)
        self.assertAlmostEqual(profile.iloc[0]["loudness"], 40 / 55)
        self.assertAlmostEqual(profile.iloc[0]["tempo"], 0.6)
        model.kneighbors.assert_called_once_with(profile, n_neighbors=4)
        self.assertEqual([song.track_id for song in result], ["track-3", "track-4"])

    def test_preserves_model_order_and_skips_missing_candidate_rows(self):
        # Arrange
        db = Mock()
        input_songs = [make_song("track-1", 1)]
        candidates = [
            make_song("track-1", 1),
            make_song("track-2", 2),
            make_song("track-3", 3),
        ]
        db.query.return_value.filter.return_value.all.side_effect = [
            input_songs,
            candidates,
        ]
        model = Mock()
        model.kneighbors.return_value = (None, np.array([[2, 0, 1, 3]]))

        # Act
        with unittest.mock.patch.object(predict_service.ml_loader, "model", model):
            result = predict_service.get_recommendations(db, ["track-1"])

        # Assert
        self.assertEqual([song.track_id for song in result], ["track-3", "track-2"])

    def test_limits_number_of_recommendations(self):
        # Arrange
        db = Mock()
        input_songs = [make_song("track-1", 1)]
        candidates = [
            make_song("track-1", 1),
            make_song("track-2", 2),
            make_song("track-3", 3),
        ]
        db.query.return_value.filter.return_value.all.side_effect = [
            input_songs,
            candidates,
        ]
        model = Mock()
        model.kneighbors.return_value = (None, np.array([[1, 2, 0]]))

        # Act
        with unittest.mock.patch.object(predict_service.ml_loader, "model", model):
            result = predict_service.get_recommendations(
                db, ["track-1"], n_neighbors=1
            )

        # Assert
        self.assertEqual([song.track_id for song in result], ["track-2"])


if __name__ == "__main__":
    unittest.main()
