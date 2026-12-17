import html
import re
import smtplib
import ssl
from email.message import EmailMessage


class EmailError(Exception):
    pass


class EmailNotifier:
    name = "email"

    def __init__(self, user: str, password: str, to: str,
                 host: str = "smtp.gmail.com", port: int = 465, timeout: int = 30) -> None:
        if not user or not password or not to:
            raise ValueError("GMAIL_USER, GMAIL_APP_PASSWORD and EMAIL_TO are required")
        self._user, self._to = user, to
        self._password = password.replace(" ", "")      # Google shows the password in 4 groups
        self._host, self._port, self._timeout = host, port, timeout

    def send(self, text: str, subject: str | None = None) -> None:
        msg = EmailMessage()
        msg["Subject"] = subject or "signal-engine alert"
        msg["From"] = self._user
        msg["To"] = self._to
        msg.set_content(html.unescape(re.sub(r"<[^>]+>", "", text)))        # plain-text fallback
        msg.add_alternative(
            '<div style="font-family:sans-serif;font-size:15px">'
            + text.replace("\n", "<br>") + "</div>", subtype="html")
        try:
            with smtplib.SMTP_SSL(self._host, self._port, timeout=self._timeout,
                                  context=ssl.create_default_context()) as smtp:
                smtp.login(self._user, self._password)
                smtp.send_message(msg)
        except (smtplib.SMTPException, OSError) as exc:
            raise EmailError(f"email failed: {type(exc).__name__}: {exc}") from None