"""Tests for docforensic_common.enums"""

from docforensic_common.enums.enums import (
    AccountType,
    DocumentStatus,
    TokenStatus,
    UserStatus,
    UserType,
)


class TestEnumValues:
    """Verify typo fixes and enum integrity."""

    def test_user_status_deleted_fixed(self):
        assert UserStatus.DELETED.value == "deleted"  # was 'delated'

    def test_document_status_processed_fixed(self):
        assert DocumentStatus.PROCESSED.value == "processed"  # was 'proccessed'

    def test_user_status_str(self):
        assert str(UserStatus.ACTIVE) == "active"

    def test_all_user_types(self):
        assert {e.value for e in UserType} == {"admin", "common", "client", "superuser"}

    def test_all_account_types(self):
        assert {e.value for e in AccountType} == {"basic", "premium", "enterprise", "trial", "free"}

    def test_token_status(self):
        assert TokenStatus.ACTIVE.value == "active"
        assert TokenStatus.INACTIVE.value == "inactive"

    def test_document_status_members(self):
        names = {e.name for e in DocumentStatus}
        assert "PENDING" in names
        assert "APPROVED" in names
        assert "CLASSIFIED" in names
