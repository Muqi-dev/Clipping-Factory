class Blocked(Exception):
    """Platform ne aaj ke liye rok diya (daily limit/quota). Failure nahi, bas aaj ke liye rukna hai."""


class QuotaExceeded(Exception):
    """Gemini ki free quota sab keys/models par khatam. Failure nahi: kal dobara."""
