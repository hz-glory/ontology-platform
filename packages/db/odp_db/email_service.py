"""Transactional email with console and SMTP backends.

The ``console`` backend logs the message (development); the ``smtp`` backend
talks to regular SMTP (local MailHog / production relay). Delivery failures are
logged and swallowed: transactional mail must never break the user flow, and
the caller is expected to return the same response whether or not a user
existed (the endpoints are unauthenticated).
"""

from __future__ import annotations

import logging
import smtplib
from email.message import EmailMessage
from email.utils import formataddr

from odp_core.settings import Settings

logger = logging.getLogger("odp.email")

_SMTP_TIMEOUT_SECONDS = 10


class EmailSender:
    """Best-effort transactional email delivery."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def send(self, *, to: str, subject: str, body: str) -> None:
        backend = self.settings.email_backend
        try:
            if backend == "console":
                self._console(to=to, subject=subject, body=body)
            else:
                self._smtp(to=to, subject=subject, body=body)
        except Exception:
            logger.warning(
                "email.send_failed backend=%s to=%s subject=%s",
                backend,
                to,
                subject,
                exc_info=True,
            )

    # -- backends ----------------------------------------------------------------

    def _console(self, *, to: str, subject: str, body: str) -> None:
        logger.info("[console email] to=%s subject=%s\n---\n%s\n---", to, subject, body)

    def _smtp(self, *, to: str, subject: str, body: str) -> None:
        message = EmailMessage()
        message["From"] = formataddr((self.settings.smtp_from_name, self.settings.smtp_from))
        message["To"] = to
        message["Subject"] = subject
        message.set_content(body)

        with smtplib.SMTP(
            self.settings.smtp_host, self.settings.smtp_port, timeout=_SMTP_TIMEOUT_SECONDS
        ) as client:
            if self.settings.smtp_use_tls:
                client.starttls()
            if self.settings.smtp_user:
                client.login(self.settings.smtp_user, self.settings.smtp_password)
            client.send_message(message)
