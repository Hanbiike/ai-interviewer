"""Database access layer for the AI interview bot using Google Sheets.

This module provides database operations using Google Sheets as storage.
It uses gspread library with service account authentication.

Sheets structure:
- users: id, telegram_id, name, created_at
- interviews: id, user_id, block_name, question, dialogue, completed_at

Setup:
1. Create a Google Cloud project
2. Enable Google Sheets API
3. Create a service account and download JSON credentials
4. Share your Google Sheet with the service account email
5. Set GOOGLE_SHEETS_CREDENTIALS_FILE and GOOGLE_SHEETS_ID env vars
"""

from __future__ import annotations

import json
import os
from datetime import datetime
from typing import List, Optional

import gspread
from google.oauth2.service_account import Credentials


# Column indices for users sheet (0-based)
USER_COLS = {
    "id": 0,
    "telegram_id": 1,
    "name": 2,
    "created_at": 3,
}

# Column indices for interviews sheet (0-based)
INTERVIEW_COLS = {
    "id": 0,
    "user_id": 1,
    "block_name": 2,
    "question": 3,
    "dialogue": 4,
    "completed_at": 5,
}


class Database:
    """Google Sheets database helper using gspread."""

    def __init__(
        self,
        credentials_file: Optional[str] = None,
        credentials_json: Optional[str] = None,
        spreadsheet_id: Optional[str] = None,
    ) -> None:
        """Initialize database with Google Sheets credentials.

        Args:
            credentials_file: Path to service account JSON file.
            credentials_json: JSON string with service account credentials.
            spreadsheet_id: Google Sheets document ID.
        """
        self._credentials_file = credentials_file
        self._credentials_json = credentials_json
        self._spreadsheet_id = spreadsheet_id
        self._client: Optional[gspread.Client] = None
        self._spreadsheet: Optional[gspread.Spreadsheet] = None
        self._users_sheet: Optional[gspread.Worksheet] = None
        self._interviews_sheet: Optional[gspread.Worksheet] = None

    @classmethod
    def from_env(cls) -> "Database":
        """Create a Database instance by reading environment variables.

        Expected environment variables:
            GOOGLE_SHEETS_CREDENTIALS_FILE: Path to service account JSON
            GOOGLE_SHEETS_CREDENTIALS_JSON: JSON string (alternative to file)
            GOOGLE_SHEETS_ID: Spreadsheet ID from the URL
        """
        credentials_file = os.getenv("GOOGLE_SHEETS_CREDENTIALS_FILE")
        credentials_json = os.getenv("GOOGLE_SHEETS_CREDENTIALS_JSON")
        spreadsheet_id = os.getenv("GOOGLE_SHEETS_ID")

        if not spreadsheet_id:
            raise RuntimeError("GOOGLE_SHEETS_ID is not set")
        if not credentials_file and not credentials_json:
            raise RuntimeError(
                "Either GOOGLE_SHEETS_CREDENTIALS_FILE or "
                "GOOGLE_SHEETS_CREDENTIALS_JSON must be set"
            )

        return cls(
            credentials_file=credentials_file,
            credentials_json=credentials_json,
            spreadsheet_id=spreadsheet_id,
        )

    async def connect(self) -> None:
        """Initialize Google Sheets connection."""
        if self._client is not None:
            return

        scopes = [
            "https://www.googleapis.com/auth/spreadsheets",
            "https://www.googleapis.com/auth/drive",
        ]

        if self._credentials_json:
            creds_data = json.loads(self._credentials_json)
            credentials = Credentials.from_service_account_info(
                creds_data, scopes=scopes
            )
        elif self._credentials_file:
            credentials = Credentials.from_service_account_file(
                self._credentials_file, scopes=scopes
            )
        else:
            raise RuntimeError("No credentials provided")

        self._client = gspread.authorize(credentials)
        self._spreadsheet = self._client.open_by_key(self._spreadsheet_id)

        # Get or create worksheets
        self._users_sheet = self._get_or_create_sheet("users")
        self._interviews_sheet = self._get_or_create_sheet("interviews")

    def _get_or_create_sheet(self, title: str) -> gspread.Worksheet:
        """Get worksheet by title or create if not exists."""
        assert self._spreadsheet is not None
        try:
            return self._spreadsheet.worksheet(title)
        except gspread.WorksheetNotFound:
            return self._spreadsheet.add_worksheet(title=title, rows=1000, cols=20)

    async def close(self) -> None:
        """Close connection (no-op for gspread)."""
        self._client = None
        self._spreadsheet = None
        self._users_sheet = None
        self._interviews_sheet = None

    async def ensure_schema(self) -> None:
        """Ensure sheets have headers."""
        await self.connect()
        assert self._users_sheet is not None

        # Check and set users headers
        try:
            first_row = self._users_sheet.row_values(1)
        except Exception:
            first_row = []

        if not first_row or first_row[0] != "id":
            self._users_sheet.update(
                "A1:D1", [["id", "telegram_id", "name", "created_at"]]
            )

        # Check and set interviews headers
        assert self._interviews_sheet is not None
        try:
            first_row = self._interviews_sheet.row_values(1)
        except Exception:
            first_row = []

        if not first_row or first_row[0] != "id":
            self._interviews_sheet.update(
                "A1:F1",
                [["id", "user_id", "block_name",
                  "question", "dialogue", "completed_at"]],
            )

    def _get_next_id(self, sheet: gspread.Worksheet) -> int:
        """Get next available ID for a sheet."""
        all_values = sheet.get_all_values()
        if len(all_values) <= 1:  # Only header or empty
            return 1
        # Find max ID
        max_id = 0
        for row in all_values[1:]:  # Skip header
            if row and row[0]:
                try:
                    max_id = max(max_id, int(row[0]))
                except ValueError:
                    pass
        return max_id + 1

    async def ensure_user(self, telegram_id: int, name: str) -> int:
        """Ensure a user exists; create if needed and return internal user id."""
        await self.connect()
        assert self._users_sheet is not None

        # Search for existing user
        all_values = self._users_sheet.get_all_values()
        for row in all_values[1:]:  # Skip header
            if row and len(row) > 1 and row[USER_COLS["telegram_id"]]:
                try:
                    if int(row[USER_COLS["telegram_id"]]) == telegram_id:
                        return int(row[USER_COLS["id"]])
                except ValueError:
                    pass

        # Create new user
        new_id = self._get_next_id(self._users_sheet)
        now = datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S")
        self._users_sheet.append_row([new_id, telegram_id, name, now])
        return new_id

    async def save_interview_answer(
        self,
        user_id: int,
        block_name: str,
        question: str,
        dialogue: str,
    ) -> int:
        """Persist a completed interview question with its full dialogue.

        Parameters
        ----------
        user_id:
            Internal user id from the users sheet.
        block_name:
            Name of the interview block (e.g. «Компьютерная грамотность»).
        question:
            The exact question text that was asked.
        dialogue:
            Full accumulated conversation for this question in
            ``[КАНДИДАТ] ... \\n[ИНТЕРВЬЮЕР] ...`` format.

        Returns
        -------
        int
            The ID of the newly created row.
        """
        if not question:
            raise ValueError("question cannot be empty")

        await self.connect()
        assert self._interviews_sheet is not None

        new_id = self._get_next_id(self._interviews_sheet)
        now = datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S")

        self._interviews_sheet.append_row([
            new_id,
            user_id,
            block_name,
            question,
            dialogue,
            now,
        ])
        return new_id


__all__ = ["Database"]
