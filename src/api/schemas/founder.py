"""Founder CSV upload validation and excerpt parsing."""

import csv
from datetime import date
from io import StringIO

from pydantic import BaseModel, ConfigDict, Field

from src.api.research.evidence import clean_comment
from src.api.schemas.evidence import Comment

MAX_CSV_BYTES = 1_048_576


MAX_CSV_ROWS = 500


class InvalidFounderCSV(ValueError):
    """Raised when a founder CSV fails format, size, or content validation."""
    pass


#: Validated upload body with the selected text and optional date columns.
class FounderCSV(BaseModel):
    model_config = ConfigDict(extra="forbid")
    filename: str = Field(max_length=255, repr=False)
    content: str = Field(repr=False)
    text_column: int = Field(strict=True, ge=0)
    date_column: int | None = Field(default=None, strict=True, ge=0)

    def comments(self, *, mock: bool = False) -> list[Comment]:
        """Return redacted CSV responses or raise InvalidFounderCSV for unusable data."""
        if not self.filename.lower().endswith(".csv") or "\0" in self.content:
            raise InvalidFounderCSV("Choose a UTF-8 .csv file.")
        rows: list[Comment] = []
        seen: set[str] = set()
        try:
            if len(self.content.encode("utf-8")) > MAX_CSV_BYTES:
                raise InvalidFounderCSV("The CSV must be 1 MB or smaller.")
            reader = csv.reader(StringIO(self.content.removeprefix("\ufeff"), newline=""), strict=True)
            header = next(reader, [])
            if (
                self.text_column >= len(header)
                or not header[self.text_column].strip()
                or (self.date_column is not None and (
                    self.date_column >= len(header) or self.date_column == self.text_column
                    or not header[self.date_column].strip()
                ))
            ):
                raise InvalidFounderCSV("Select a valid text column and, optionally, a different date column.")
            for number, row in enumerate(reader, 1):
                if number > MAX_CSV_ROWS:
                    raise InvalidFounderCSV("The CSV can have up to 500 data rows.")
                if not row:
                    continue
                if len(row) != len(header):
                    raise InvalidFounderCSV("Each CSV row must match the header.")
                text = clean_comment(row[self.text_column])
                if not text or text.casefold() in seen:
                    continue
                seen.add(text.casefold())
                raw_date = row[self.date_column].strip() if self.date_column is not None else ""
                if raw_date:
                    try:
                        review_date = date.fromisoformat(raw_date).isoformat()
                    except ValueError:
                        raise InvalidFounderCSV("Use YYYY-MM-DD dates in the selected date column.") from None
                else:
                    review_date = None
                rows.append(Comment(f"founder-{number}", text, "", is_fixture=mock,
                                    source="founder", date=review_date))
        except (csv.Error, UnicodeError):
            raise InvalidFounderCSV("The CSV could not be read. Check the formatting and use UTF-8.") from None
        if not rows:
            raise InvalidFounderCSV("The selected text column has no usable responses.")
        return rows
