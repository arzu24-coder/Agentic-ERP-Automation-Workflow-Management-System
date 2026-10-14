from app.connectors.email.imap import IMAPEmailConnector


class OutlookConnector(IMAPEmailConnector):
    """Microsoft Outlook connector using IMAP credentials."""

    default_host = "outlook.office365.com"
    default_port = 993
