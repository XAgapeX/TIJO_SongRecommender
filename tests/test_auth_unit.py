import unittest
from unittest.mock import Mock

from fastapi import HTTPException

from backend.routes.auth_route import (
    get_current_user,
    hash_password,
    validate_password,
    verify_password,
)


class PasswordValidationTests(unittest.TestCase):
    def test_accepts_password_with_all_required_character_types(self):
        # Arrange
        password = "StrongPass1"

        # Act
        result = validate_password(password)

        # Assert
        self.assertIsNone(result)

    def test_rejects_password_shorter_than_eight_characters(self):
        # Arrange
        password = "Aa1shor"

        # Act
        result = validate_password(password)

        # Assert
        self.assertEqual(result, "Hasło musi mieć co najmniej 8 znaków")

    def test_rejects_password_without_lowercase_and_uppercase_letters(self):
        # Arrange
        password = "12345678"

        # Act
        result = validate_password(password)

        # Assert
        self.assertEqual(result, "Hasło musi zawierać małą i wielką literę")

    def test_rejects_password_without_a_digit(self):
        # Arrange
        password = "StrongPassword"

        # Act
        result = validate_password(password)

        # Assert
        self.assertEqual(result, "Hasło musi zawierać cyfrę")


class PasswordHashTests(unittest.TestCase):
    def test_hashes_same_password_with_different_salts(self):
        # Arrange
        password = "StrongPass1"

        # Act
        first_hash = hash_password(password)
        second_hash = hash_password(password)

        # Assert
        self.assertNotEqual(first_hash, second_hash)
        self.assertTrue(verify_password(password, first_hash))
        self.assertTrue(verify_password(password, second_hash))

    def test_verifies_matching_password(self):
        # Arrange
        password = "StrongPass1"
        password_hash = hash_password(password)

        # Act
        result = verify_password(password, password_hash)

        # Assert
        self.assertTrue(result)

    def test_rejects_non_matching_password(self):
        # Arrange
        password_hash = hash_password("StrongPass1")

        # Act
        result = verify_password("DifferentPass2", password_hash)

        # Assert
        self.assertFalse(result)

    def test_rejects_malformed_password_hash(self):
        # Arrange
        malformed_hash = "not-a-valid-hash"

        # Act
        result = verify_password("StrongPass1", malformed_hash)

        # Assert
        self.assertFalse(result)


class CurrentUserTests(unittest.TestCase):
    def test_rejects_missing_bearer_token(self):
        # Arrange
        db = Mock()

        # Act
        with self.assertRaises(HTTPException) as error:
            get_current_user(authorization=None, db=db)

        # Assert
        self.assertEqual(error.exception.status_code, 401)
        db.query.assert_not_called()

    def test_rejects_unknown_session_token(self):
        # Arrange
        db = Mock()
        db.query.return_value.filter.return_value.first.return_value = None

        # Act
        with self.assertRaises(HTTPException) as error:
            get_current_user(authorization="Bearer unknown-token", db=db)

        # Assert
        self.assertEqual(error.exception.status_code, 401)
        self.assertEqual(db.query.call_count, 1)

    def test_returns_user_for_valid_session(self):
        # Arrange
        db = Mock()
        session = Mock(user_id=42)
        user = Mock(id=42)
        db.query.return_value.filter.return_value.first.side_effect = [session, user]

        # Act
        result = get_current_user(authorization="Bearer valid-token", db=db)

        # Assert
        self.assertIs(result, user)
        self.assertEqual(db.query.call_count, 2)


if __name__ == "__main__":
    unittest.main()
