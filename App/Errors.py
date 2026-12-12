CODES = {
    "LAB-001": "Python is too old",
    "LAB-002": "Missing system packages",
    "LAB-003": "Python environment problem",
    "LAB-004": "Repository files problem",
    "LAB-005": "Command Lab problem",
    "LAB-006": "Config files problem",
    "LAB-007": "Folder problem",
    "LAB-008": "Wrong line endings",
    "LAB-009": "Libcrypt not found",
    "LAB-010": "Time zone is UTC",
    "LAB-011": "Autostart is off",
    "WEB-001": "Panel does not answer",
    "WEB-002": "Panel is reachable from the whole network",
    "WEB-003": "Review list failed",
    "WEB-004": "Invoices failed",
    "WEB-005": "Page not found",
    "UPD-001": "Update failed",
    "UPD-002": "Update check failed",
    "DRV-001": "Messages in an unused folder",
    "DRV-002": "Gere-Drive was not updated",
    "WA-001": "WhatsApp settings are empty",
    "WA-002": "WhatsApp receiver does not answer",
    "WA-003": "WhatsApp signature check failed",
    "INQ-001": "Message file cannot be read",
    "INQ-002": "Inquiries failed to start",
    "INQ-003": "Inquiries cycle failed",
    "INQ-004": "Client profile was not created",
    "INV-001": "Invoice was not created",
}


def message(code, detail=None):
    text = code + ": " + CODES.get(code, "Unknown error")
    if detail:
        text += ": " + detail
    return text
