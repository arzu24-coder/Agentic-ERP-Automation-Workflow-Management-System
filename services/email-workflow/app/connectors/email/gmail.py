from app.connectors.email.imap import IMAPEmailConnector


class GmailConnector(IMAPEmailConnector):
    """Gmail connector using IMAP credentials or an app password."""

    default_host = "imap.gmail.com"
    default_port = 993
